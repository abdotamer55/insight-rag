#!/usr/bin/env python3
"""Turn one CSV into insight cards, with no model in the loop.

    python3 tools/from_csv.py data/raw/houses.csv
    python3 tools/from_csv.py houses.csv --project egypt_houses --prefix EH
    python3 tools/from_csv.py houses.csv --dry-run
    python3 tools/from_csv.py houses.csv --check
    python3 tools/from_csv.py houses.csv --out /tmp/cards --max-cards 4

Two modes, decided by the CSV itself:

1. **Explanation column.** If the CSV has a column of written insights
   (``insight``, ``explanation``, ``finding``, ``so what``, ``الانسايت``,
   ``الشرح`` ... see ``EXPLANATION_ALIASES``), every row that has text in it
   becomes one card: that text is the Statement, copied verbatim, and that row's
   own values are the Evidence. The human writes the meaning; the tool files it.

2. **Numbers only.** Without that column the tool computes the insight from the
   numbers: growth over time, the biggest change between two periods, the top
   and bottom group of a categorical column, and a profile of each numeric
   column. Deterministic: the same CSV gives the same cards.

Either way the tool writes what the numbers show, not what they mean. ``So what``
is left as a visible placeholder for a human, and the Arabic block is left empty.
Every card is written to a temp file and read back through the project's own
``insight_rag.cards.parse_card`` / ``validate_card`` before it is saved, so a card
the Critic would refuse is reported and not written.

What it works out on its own: encoding and delimiter, which columns are numbers,
dates, categories, text or identifiers, which numeric column is additive (sum)
and which is a measurement (median), the period grain, the top and bottom group,
the widest gap between groups, and the card ids that continue the project.

Category values are matched before grouping, so "Stand Alone Villa",
"Standalone Villa" and "stand-alone villa" are one group (case, spacing, hyphens
and underscores ignored, Arabic letter forms unified). The commonest spelling is
the label, the merge is named in the card's Method, and ``--no-normalize`` shows
the raw groups instead. The source CSV is only ever read, never rewritten.

Exit codes: 0 every card was written (warnings allowed), 1 at least one card was
refused, 2 the CSV itself could not be used.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _path in (ROOT, os.path.join(ROOT, "tools")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from insight_rag.cards import western_digits                      # noqa: E402
from insight_rag.lang import normalize_arabic                    # noqa: E402
from make_cards import (                                         # noqa: E402
    LIST_KEYS,
    SCALAR_KEYS,
    check_card_text,
    clean_text,
    derive_prefix,
    next_number,
    render_card,
    slugify,
)

DEFAULT_OUT = os.path.join(ROOT, "data", "cards")

SO_WHAT_PLACEHOLDER = (
    "Not generated: this card states what the numbers show. The decision, what to "
    "do about it and why it matters, is a human's to write here."
)

ENCODINGS = ("utf-8-sig", "utf-8", "cp1256", "latin-1")

IDENT_RE = re.compile(
    r"(^|_)(id|ids|code|sku|ref|reference|no|num|number|phone|mobile|zip|postal|index)($|_)",
    re.I,
)


def _norm(text: str) -> str:
    """'So what', 'So-What', 'التوصية' -> one comparison key."""
    text = normalize_arabic(text or "")
    text = re.sub(r"[^0-9a-z\u0600-\u06ff]+", "_", text.strip().lower())
    return text.strip("_")


def _alias_set(words: List[str]) -> set:
    return {_norm(word) for word in words}


EXPLANATION_ALIASES = _alias_set([
    "insight", "insights", "explanation", "explanations", "finding", "findings",
    "takeaway", "takeaways", "interpretation", "commentary", "comment", "comments",
    "note", "notes", "meaning", "story", "analysis", "observation", "observations",
    "summary", "conclusion", "read",
    "الانسايت", "الانسايتس", "الانشايت", "الاستنتاج", "الاستنتاجات", "الشرح",
    "التفسير", "التعليق", "التحليل", "الملاحظه", "الملاحظات", "ملحوظه", "الرؤيه",
    "الفكره", "المعني", "الخلاصه", "النتيجه", "الرساله", "الاكتشاف", "الاكتشافات",
])

SO_WHAT_ALIASES = _alias_set([
    "so what", "so_what", "sowhat", "recommendation", "recommendations", "action",
    "actions", "decision", "next step", "next steps", "why it matters",
    "التوصيه", "التوصيات", "القرار", "الاجراء", "الخطوه التاليه", "يعني ايه", "الاهميه",
])

PAGE_ALIASES = _alias_set([
    "page", "pages", "dashboard", "section", "sheet", "tab", "view",
    "الصفحه", "الصفحه", "القسم", "الشيت", "التاب",
])

METRIC_ALIASES = _alias_set([
    "metric", "kpi", "indicator", "measure", "المؤشر", "المقياس",
])

MONTH_NAMES = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

GROUP_HINTS = {
    "city", "cities", "region", "regions", "country", "countries", "state",
    "governorate", "province", "district", "zone", "neighborhood", "area",
    "category", "categories", "type", "segment", "channel", "source", "product",
    "products", "brand", "store", "shop", "department", "team", "plan", "tier",
    "gender", "group", "class", "grade", "method", "payment", "supplier", "vendor",
    "customer", "customer_type", "compound", "project", "seller", "status",
}

ADDITIVE_TOKENS = {
    "revenue", "sales", "sale", "qty", "quantity", "quantities", "units", "unit",
    "orders", "order", "count", "counts", "amount", "total", "cost", "costs",
    "profit", "spend", "spending", "items", "transactions", "visits", "clicks",
    "views", "downloads", "bookings", "tickets", "volume", "gmv", "customers",
    "users", "sessions", "impressions", "leads", "signups", "returns",
}


# --------------------------------------------------------------------------
# reading the CSV
# --------------------------------------------------------------------------

def read_csv(path: str) -> Tuple[List[str], List[Dict[str, str]], str, int]:
    text, encoding_used = None, ""
    for encoding in ENCODINGS:
        try:
            with open(path, "r", encoding=encoding, newline="") as handle:
                text = handle.read()
            encoding_used = encoding
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise OSError("could not decode %s" % path)

    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(io.StringIO(text), dialect)
    try:
        raw_header = next(reader)
    except StopIteration:
        return [], [], encoding_used, 0

    header: List[str] = []
    for index, name in enumerate(raw_header):
        header.append(clean_text(name) or "column_%d" % (index + 1))

    rows: List[Dict[str, str]] = []
    ragged = 0
    for values in reader:
        if not any(clean_text(value) for value in values):
            continue
        if len(values) > len(header):
            ragged += 1          # an unquoted comma in a text column
        row: Dict[str, str] = {}
        for index, name in enumerate(header):
            row[name] = clean_text(values[index]) if index < len(values) else ""
        rows.append(row)
    return header, rows, encoding_used, ragged


# --------------------------------------------------------------------------
# cell values -> numbers and periods
# --------------------------------------------------------------------------

def to_number(value: str) -> Optional[float]:
    text = western_digits(str(value or "")).strip()
    if not text or text.endswith("+"):        # "10+" is a bucket, not a number
        return None
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1].strip()
    text = text.replace("\u00a0", "").replace(" ", "")
    text = re.sub(r"^[^\d\-+.]*", "", text)    # leading currency or unit
    text = re.sub(r"[^\d.]*$", "", text)       # trailing %, unit
    text = text.replace(",", "")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return -number if negative else number


def to_period(value: str) -> Optional[Tuple[Tuple[int, int, int], str]]:
    """A cell -> ((year, month, day), label). Month or day may be 0 (coarser)."""
    text = western_digits(str(value or "")).strip()
    if not text:
        return None

    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if match:
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return (year, month, day), "%04d-%02d-%02d" % (year, month, day)

    match = re.fullmatch(r"(\d{4})[/-](\d{1,2})", text)
    if match and 1 <= int(match.group(2)) <= 12:
        year, month = int(match.group(1)), int(match.group(2))
        return (year, month, 0), "%04d-%02d" % (year, month)

    match = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if match:
        first, second, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if first > 12 >= second:
            return (year, second, first), "%04d-%02d-%02d" % (year, second, first)
        if second > 12 >= first:
            return (year, first, second), "%04d-%02d-%02d" % (year, first, second)
        return None                     # ambiguous: never guess a date

    match = re.fullmatch(r"([A-Za-z]{3,9})[ .\-/]*(\d{4})", text)
    if match and match.group(1).lower() in MONTH_NAMES:
        month, year = MONTH_NAMES[match.group(1).lower()], int(match.group(2))
        return (year, month, 0), "%04d-%02d" % (year, month)

    match = re.fullmatch(r"(\d{4})", text)
    if match and 1900 <= int(match.group(1)) <= 2200:
        year = int(match.group(1))
        return (year, 0, 0), "%04d" % year

    return None


def classify(header: List[str], rows: List[Dict[str, str]]) -> List[Dict]:
    columns: List[Dict] = []
    for name in header:
        values = [row.get(name, "") for row in rows]
        nonempty = [value for value in values if value]
        count = len(nonempty)
        if not count:
            columns.append({"name": name, "kind": "empty"})
            continue

        distinct = len(set(nonempty))
        numbers = [to_number(value) for value in nonempty]
        numeric_ok = sum(1 for number in numbers if number is not None)
        periods = [to_period(value) for value in nonempty]
        period_ok = sum(1 for period in periods if period is not None)
        average_length = sum(len(value) for value in nonempty) / count

        if distinct == 1:
            kind = "constant"
        elif numeric_ok / count >= 0.95:
            integers = all(float(number).is_integer() for number in numbers if number is not None)
            if IDENT_RE.search(name) or (integers and distinct == count and count > 20):
                kind = "identifier"
            else:
                kind = "numeric"
        elif period_ok / count >= 0.95:
            kind = "date"
        elif distinct <= 250 and average_length <= 60 and (
                count < 30 or distinct <= max(2, int(0.6 * count))):
            kind = "category"
        else:
            kind = "text"

        columns.append({
            "name": name, "kind": kind, "distinct": distinct,
            "filled": count, "missing": len(values) - count,
            "average_length": average_length,
        })
    return columns


# --------------------------------------------------------------------------
# small maths and formatting (one formatter, so Statement and Evidence match)
# --------------------------------------------------------------------------

def median(values: List[float]) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def aggregate(kind: str, values: List[float]) -> Optional[float]:
    if not values:
        return None
    if kind == "sum":
        return float(sum(values))
    return median(values)


def aggregate_for(name: str) -> str:
    tokens = set(re.split(r"[^a-z0-9]+", name.lower()))
    return "sum" if tokens & ADDITIVE_TOKENS else "median"


def aggregate_word(kind: str) -> str:
    return "total" if kind == "sum" else "median"


def fmt(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    if abs(value) >= 1000 or abs(value - round(value)) < 1e-9:
        return "{:,.0f}".format(value)
    if abs(value) >= 10:
        return "{:,.1f}".format(value)
    return "{:,.2f}".format(value)


def fmt_pct(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return "%s%.1f%%" % ("+" if value >= 0 else "-", abs(value))


def rows_word(count: int) -> str:
    return "1 row" if count == 1 else "%d rows" % count


def fmt_ratio(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return "{:,.1f}x".format(value)


def new_card(statement: str, evidence: List[str], method: str, page: str,
             metric: str, date_range: str, source: str) -> Dict:
    data: Dict = {key: "" for key in SCALAR_KEYS}
    data.update({key: [] for key in LIST_KEYS})
    data.update({
        "statement": statement, "evidence": evidence, "method": method,
        "so_what": SO_WHAT_PLACEHOLDER, "page": page, "metric": metric,
        "date_range": date_range, "source": source,
    })
    return data


def overall_range(rows: List[Dict[str, str]], date_columns: List[Dict]) -> str:
    for column in date_columns:
        labels = []
        for row in rows:
            period = to_period(row.get(column["name"], ""))
            if period is not None:
                labels.append(period)
        if len(labels) >= 2:
            labels.sort()
            return "%s..%s" % (labels[0][1], labels[-1][1])
        if labels:
            return labels[0][1]
    return "not stated"


# --------------------------------------------------------------------------
# mode 1: the human's own explanation column
# --------------------------------------------------------------------------

def find_column(columns: List[Dict], aliases: set) -> Optional[str]:
    for column in columns:
        if _norm(column["name"]) in aliases:
            return column["name"]
    for column in columns:                       # "Insight (Arabic)" and friends
        for alias in aliases:
            if alias and _norm(column["name"]).startswith(alias):
                return column["name"]
    return None


def explanation_specs(rows, columns, explanation_column, so_what_column,
                      page_column, metric_column, file_name, min_group) -> List[Dict]:
    specs: List[Dict] = []
    numeric = [c["name"] for c in columns if c["kind"] == "numeric"]
    dates = [c for c in columns if c["kind"] == "date"]
    default_range = overall_range(rows, dates)

    for index, row in enumerate(rows, start=1):
        statement = clean_text(row.get(explanation_column, ""))
        if not statement:
            continue

        evidence: List[str] = []
        for name in [c["name"] for c in columns if c["kind"] in ("numeric", "category", "date")][:8]:
            value = clean_text(row.get(name, ""))
            if not value:
                continue
            number = to_number(value)
            evidence.append("%s: %s" % (name, fmt(number) if number is not None else value))
        if not evidence:
            continue

        date_range = default_range
        for column in dates:
            period = to_period(row.get(column["name"], ""))
            if period is not None:
                date_range = period[1]
                break

        page = clean_text(row.get(page_column, "")) if page_column else ""
        metric = clean_text(row.get(metric_column, "")) if metric_column else ""
        if not metric and numeric:
            metric = numeric[0]
        so_what = clean_text(row.get(so_what_column, "")) if so_what_column else ""
        if not so_what:
            so_what = SO_WHAT_PLACEHOLDER

        method = (
            "Read from row %d of %s: the Statement is the text of the column '%s', "
            "copied verbatim, and Evidence is that same row's values. No calculation, "
            "no model." % (index, file_name, explanation_column)
        )
        data = new_card(statement, evidence, method, page or "Insights",
                        slugify(metric or (numeric[0] if numeric else "insight")),
                        date_range, "%s / row %d / column '%s'" % (file_name, index, explanation_column))
        data["so_what"] = so_what
        specs.append(data)
    return specs


# --------------------------------------------------------------------------
# mode 2: the numbers only
# --------------------------------------------------------------------------

def series_for(rows, date_name, number_name) -> Tuple[List[Tuple[str, float]], int]:
    buckets: Dict[Tuple[int, int, int], Dict] = {}
    used = 0
    for row in rows:
        period = to_period(row.get(date_name, ""))
        number = to_number(row.get(number_name, ""))
        if period is None or number is None:
            continue
        key, label = period
        buckets.setdefault(key, {"label": label, "values": []})["values"].append(number)
        used += 1
    series = [
        (buckets[key]["label"], aggregate(aggregate_for(number_name), buckets[key]["values"]))
        for key in sorted(buckets)
    ]
    return [(label, value) for label, value in series if value is not None], used


def trend_spec(rows, date_name, number_name, file_name, date_range) -> Optional[Dict]:
    series, used = series_for(rows, date_name, number_name)
    if len(series) < 3:
        return None
    kind = aggregate_for(number_name)
    first_label, first_value = series[0]
    last_label, last_value = series[-1]
    if not first_value:
        return None

    change = (last_value - first_value) / abs(first_value) * 100.0
    peak = max(series, key=lambda item: item[1])
    trough = min(series, key=lambda item: item[1])
    if change > 0.05:
        word = "rose"
    elif change < -0.05:
        word = "fell"
    else:
        word = ""

    if word:
        statement = "%s (%s) %s %s from %s in %s to %s in %s." % (
            number_name, aggregate_word(kind), word, fmt_pct(abs(change)),
            fmt(first_value), first_label, fmt(last_value), last_label)
    else:
        statement = "%s (%s) held flat at %s from %s to %s." % (
            number_name, aggregate_word(kind), fmt(first_value), first_label, last_label)

    evidence = [
        "%s in %s: %s" % (number_name, first_label, fmt(first_value)),
        "%s in %s: %s" % (number_name, last_label, fmt(last_value)),
        "Change from %s to %s: %s" % (first_label, last_label, fmt_pct(change)),
        "Peak: %s in %s" % (fmt(peak[1]), peak[0]),
        "Lowest: %s in %s" % (fmt(trough[1]), trough[0]),
        "Periods compared: %d, rows used: %d" % (len(series), used),
    ]
    method = (
        "Computed by tools/from_csv.py: %s of '%s' per '%s' period, over %d rows. "
        "Rows with a missing '%s' or an unreadable '%s' were skipped. No filters "
        "applied: the CSV is read as it is."
        % (aggregate_word(kind), number_name, date_name, used, number_name, date_name)
    )
    return new_card(statement, evidence, method, "Trend", slugify(number_name),
                    date_range, "%s / %d rows / column '%s'" % (file_name, used, number_name))


def change_spec(rows, date_name, number_name, file_name, date_range) -> Optional[Dict]:
    series, used = series_for(rows, date_name, number_name)
    if len(series) < 3:
        return None
    kind = aggregate_for(number_name)
    moves = []
    for (label_a, value_a), (label_b, value_b) in zip(series, series[1:]):
        if not value_a:
            continue
        moves.append(((value_b - value_a) / abs(value_a) * 100.0, label_a, value_a, label_b, value_b))
    if not moves:
        return None
    change, label_a, value_a, label_b, value_b = max(moves, key=lambda move: abs(move[0]))
    if abs(change) < 0.05:
        return None

    word = "rose" if change > 0 else "fell"
    statement = "The largest move in %s (%s) was between %s and %s, when it %s %s from %s to %s." % (
        number_name, aggregate_word(kind), label_a, label_b, word, fmt_pct(abs(change)),
        fmt(value_a), fmt(value_b))
    evidence = [
        "%s in %s: %s" % (number_name, label_a, fmt(value_a)),
        "%s in %s: %s" % (number_name, label_b, fmt(value_b)),
        "Change between %s and %s: %s" % (label_a, label_b, fmt_pct(change)),
        "Periods compared: %d, rows used: %d" % (len(series), used),
    ]
    method = (
        "Computed by tools/from_csv.py: %s of '%s' per '%s' period, then the "
        "period-over-period change with the largest absolute value. %d rows used, "
        "missing values skipped."
        % (aggregate_word(kind), number_name, date_name, used)
    )
    return new_card(statement, evidence, method, "Change over time", slugify(number_name),
                    date_range, "%s / %d rows / column '%s'" % (file_name, used, number_name))


def fold_key(text: str) -> str:
    """Matching key for one category value: case, space, hyphen, underscore blind.

    The separators are dropped rather than collapsed, so "Stand Alone Villa",
    "Standalone Villa" and "stand-alone villa" land on one key. Arabic letter
    forms are unified first, so القاهرة and القاهره match too.
    """
    text = normalize_arabic(str(text or ""))
    return re.sub(r"[\s\-_]+", "", text)


def group_stats(rows, group_name, number_name, min_group, normalize=True) -> Optional[Dict]:
    kind = aggregate_for(number_name)
    buckets: Dict[str, List[float]] = {}
    spellings: Dict[str, Dict[str, int]] = {}
    for row in rows:
        raw = clean_text(row.get(group_name, "")) or "(blank)"
        key = (fold_key(raw) or "(blank)") if normalize else raw
        number = to_number(row.get(number_name, ""))
        if number is None:
            continue
        if key not in buckets:
            buckets[key] = []
            spellings[key] = {}
        buckets[key].append(number)
        spellings[key][raw] = spellings[key].get(raw, 0) + 1

    kept = {key: values for key, values in buckets.items() if len(values) >= min_group}
    dropped = len(buckets) - len(kept)
    if len(kept) < 2:
        return None

    scored: List[Tuple[str, float, int, List[str]]] = []
    for key, values in kept.items():
        label, best = None, -1
        for spelling, count in spellings[key].items():   # the commonest spelling wins, first seen breaks a tie
            if count > best:
                label, best = spelling, count
        scored.append((label, aggregate(kind, values), len(values), list(spellings[key])))

    top = max(scored, key=lambda item: item[1])
    bottom = min(scored, key=lambda item: item[1])
    if top[0] == bottom[0]:
        return None
    ratio = (top[1] / bottom[1]) if bottom[1] else None
    return {
        "kind": kind, "top": top, "bottom": bottom, "ratio": ratio,
        "dropped": dropped, "used": sum(item[2] for item in scored),
        "groups": len(scored),
        "merged": [item[0] for item in scored if len(item[3]) > 1],
        "normalized": normalize,
    }


def merge_note(stats: Dict) -> str:
    """The sentence a Method line carries when near-duplicate spellings were merged."""
    if not stats["normalized"]:
        return "Category values used exactly as written: no normalization (--no-normalize). "
    top, bottom = stats["top"], stats["bottom"]
    notes = []
    for entry in (top, bottom):
        if len(entry[3]) > 1:
            notes.append("%d spellings merged into one group: %s"
                         % (len(entry[3]), ", ".join(entry[3])))
    other = [label for label in stats["merged"] if label not in (top[0], bottom[0])]
    if other:
        notes.append("%d other group%s merged the same way"
                     % (len(other), "" if len(other) == 1 else "s"))
    if not notes:
        return ""
    return ("Spellings matched case-, space- and hyphen-insensitively: "
            + "; ".join(notes) + ". ")


def group_spec(rows, group_name, number_name, file_name, date_range, min_group,
               normalize=True) -> Optional[Dict]:
    stats = group_stats(rows, group_name, number_name, min_group, normalize)
    if stats is None:
        return None
    kind = stats["kind"]
    top_group, top_value, top_rows = stats["top"][0], stats["top"][1], stats["top"][2]
    bottom_group, bottom_value, bottom_rows = stats["bottom"][0], stats["bottom"][1], stats["bottom"][2]
    ratio = stats["ratio"]
    gap = (top_value - bottom_value) / abs(bottom_value) * 100.0 if bottom_value else None

    if ratio is not None:
        statement = "%s (%s) is highest in %s at %s and lowest in %s at %s, a gap of %s." % (
            number_name, aggregate_word(kind), top_group, fmt(top_value),
            bottom_group, fmt(bottom_value), fmt_ratio(ratio))
    else:
        statement = "%s (%s) is highest in %s at %s and lowest in %s at %s." % (
            number_name, aggregate_word(kind), top_group, fmt(top_value),
            bottom_group, fmt(bottom_value))

    evidence = [
        "%s in %s: %s across %s" % (number_name, top_group, fmt(top_value), rows_word(top_rows)),
        "%s in %s: %s across %s" % (number_name, bottom_group, fmt(bottom_value), rows_word(bottom_rows)),
        "Gap between them: %s (%s)" % (fmt_ratio(ratio), fmt_pct(gap)),
        "Groups compared: %d, rows used: %d" % (stats["groups"], stats["used"]),
    ]
    if stats["dropped"]:
        evidence.append("Groups under %d rows dropped: %d" % (min_group, stats["dropped"]))

    method = (
        "Computed by tools/from_csv.py: %s of '%s' grouped by '%s', over %d rows. "
        "Groups with fewer than %d rows were dropped, and rows with a missing '%s' "
        "were skipped. No other filter. %s"
        % (aggregate_word(kind), number_name, group_name, stats["used"], min_group,
           number_name, merge_note(stats))
    ).strip()
    page = "By %s" % group_name
    return new_card(statement, evidence, method, page, slugify(number_name), date_range,
                    "%s / %d rows / column '%s' by '%s'"
                    % (file_name, stats["used"], number_name, group_name))


def profile_spec(rows, number_name, column, file_name, date_range) -> Optional[Dict]:
    values = [to_number(row.get(number_name, "")) for row in rows]
    numbers = [value for value in values if value is not None]
    if not numbers:
        return None
    kind = aggregate_for(number_name)
    middle = aggregate(kind, numbers)
    low, high = min(numbers), max(numbers)
    missing = column.get("missing", len(values) - len(numbers))

    statement = "%s across %s: %s %s, lowest %s, highest %s." % (
        number_name, rows_word(len(numbers)), aggregate_word(kind), fmt(middle), fmt(low), fmt(high))
    evidence = [
        "%s %s: %s" % (aggregate_word(kind), number_name, fmt(middle)),
        "Lowest %s: %s" % (number_name, fmt(low)),
        "Highest %s: %s" % (number_name, fmt(high)),
        "Rows with a value: %d" % len(numbers),
        "Rows with no value: %d" % missing,
    ]
    method = (
        "Computed by tools/from_csv.py over every row of the CSV: the %s of '%s' "
        "plus its range. Empty cells skipped, nothing filtered."
        % (aggregate_word(kind), number_name)
    )
    return new_card(statement, evidence, method, "Data profile", slugify(number_name),
                    date_range, "%s / %d rows / column '%s'" % (file_name, len(numbers), number_name))


def computed_specs(rows, columns, file_name, min_group, max_cards,
                   date_columns: Optional[List[str]], group_columns: Optional[List[str]],
                   metric_columns: Optional[List[str]], normalize: bool = True) -> List[Dict]:
    dates = [c for c in columns if c["kind"] == "date"]
    numbers = [c for c in columns if c["kind"] == "numeric"]
    categories = [c for c in columns if c["kind"] == "category"]

    if date_columns:
        dates = [c for c in dates if c["name"] in date_columns]
    if group_columns:
        categories = [c for c in categories if c["name"] in group_columns]
    if metric_columns:
        numbers = [c for c in numbers if c["name"] in metric_columns]

    date_range = overall_range(rows, dates)
    trends: List[Dict] = []
    changes: List[Dict] = []
    for date_column in dates[:2]:
        for number in numbers[:4]:
            spec = trend_spec(rows, date_column["name"], number["name"], file_name, date_range)
            if spec:
                trends.append(spec)
    for date_column in dates[:1]:
        for number in numbers[:2]:
            spec = change_spec(rows, date_column["name"], number["name"], file_name, date_range)
            if spec:
                changes.append(spec)

    def group_rank(column: Dict) -> Tuple[int, int]:
        tokens = set(re.split(r"[^a-z0-9]+", column["name"].lower()))
        hinted = 2 if tokens & GROUP_HINTS else 0
        return (-hinted, column.get("distinct", 0))

    categories = sorted(categories, key=group_rank)[:3]

    candidates: List[Tuple[float, Dict]] = []
    for category in categories:
        for number in numbers[:3]:
            stats = group_stats(rows, category["name"], number["name"], min_group, normalize)
            if stats is None:
                continue
            spec = group_spec(rows, category["name"], number["name"], file_name, date_range,
                              min_group, normalize)
            if spec:
                candidates.append((stats["ratio"] or 0.0, spec))
    candidates.sort(key=lambda item: item[0], reverse=True)
    groups = [spec for _ratio, spec in candidates[:3]]

    profiles = [profile_spec(rows, number["name"], number, file_name, date_range)
                for number in numbers[:4]]
    profiles = [spec for spec in profiles if spec]

    specs = trends + changes + groups + profiles
    return specs[:max_cards], len(specs)


# --------------------------------------------------------------------------
# the conversion
# --------------------------------------------------------------------------

def convert(source_path: str, project: Optional[str] = None, prefix: Optional[str] = None,
            out: str = DEFAULT_OUT, dry_run: bool = False, check_only: bool = False,
            max_cards: int = 8, min_group: Optional[int] = None,
            date_columns: Optional[List[str]] = None,
            group_columns: Optional[List[str]] = None,
            metric_columns: Optional[List[str]] = None,
            normalize: bool = True, quiet: bool = False) -> int:
    def say(message: str = "") -> None:
        if not quiet:
            print(message)

    header, rows, encoding, ragged = read_csv(source_path)
    if not header:
        print("no header row in %s" % source_path, file=sys.stderr)
        return 2
    if not rows:
        print("no data rows in %s" % source_path, file=sys.stderr)
        return 2
    if ragged:
        print("warning: %d row(s) have more fields than the header, so text with an "
              "unquoted comma was cut. Quote those cells in the CSV." % ragged,
              file=sys.stderr)

    file_name = os.path.basename(source_path)
    columns = classify(header, rows)
    if not min_group:
        # a group is worth comparing only if it carries real weight in the file
        min_group = max(5, int(0.01 * len(rows)))

    raw_project = project or os.path.splitext(file_name)[0]
    slug = slugify(raw_project)
    if slug != raw_project and not quiet:
        print("note: project %r written as slug %r" % (raw_project, slug))

    if prefix:
        card_prefix = clean_text(prefix).upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9]{0,9}", card_prefix):
            print("bad --prefix %r: use letters and digits, starting with a letter" % prefix,
                  file=sys.stderr)
            return 2
    else:
        card_prefix = derive_prefix(slug)

    explanation_column = find_column(columns, EXPLANATION_ALIASES)
    mode = "explanation" if explanation_column else "numbers"
    if explanation_column:
        specs = explanation_specs(
            rows, columns, explanation_column,
            find_column(columns, SO_WHAT_ALIASES),
            find_column(columns, PAGE_ALIASES),
            find_column(columns, METRIC_ALIASES),
            file_name, min_group)
        total = len(specs)
        if not specs:
            say("column '%s' is there but no row has text in it: falling back to the numbers"
                % explanation_column)
            mode = "numbers"
    if mode == "numbers":
        specs, total = computed_specs(rows, columns, file_name, min_group, max_cards,
                                      date_columns, group_columns, metric_columns, normalize)

    if not specs:
        print("nothing to make a card from in %s: no explanation column, no numeric "
              "column, no group to compare" % file_name, file=sys.stderr)
        return 2

    out_dir = os.path.join(out, slug)
    say("%s (%s, %d rows, %d columns) -> project %r, prefix %s, %s mode"
        % (file_name, encoding, len(rows), len(header), slug, card_prefix, mode))
    say("  numeric: %s" % (", ".join(c["name"] for c in columns if c["kind"] == "numeric") or "none"))
    say("  dates:   %s" % (", ".join(c["name"] for c in columns if c["kind"] == "date") or "none"))
    say("  groups:  %s" % (", ".join(c["name"] for c in columns if c["kind"] == "category") or "none"))
    if mode == "explanation":
        say("  insight column: '%s' (%d row(s) with text)" % (explanation_column, len(specs)))
    elif total > len(specs):
        say("  keeping %d of %d candidate cards (--max-cards %d)"
            % (len(specs), total, max_cards))
    if not check_only and not dry_run:
        shown = os.path.relpath(out_dir, os.getcwd())
        say("cards go to %s" % (out_dir if shown.startswith("..") else shown))

    written, failed, warned = 0, 0, 0
    taken: List[str] = []
    counter = next_number(out_dir, card_prefix, taken)

    for index, data in enumerate(specs, start=1):
        card_id = clean_text(str(data.get("id") or "")) or "%s-%03d" % (card_prefix, counter)
        if not data.get("id"):
            counter += 1
        label = "%s#%d" % (file_name, index)
        errors: List[str] = []
        warnings: List[str] = []

        if os.path.isfile(os.path.join(out_dir, card_id + ".md")):
            errors.append("card %s already exists in %s (move it or pass --out)"
                          % (card_id, out_dir))

        if not errors:
            card_text = render_card(slug, card_id, data)
            _card, card_errors, card_warnings = check_card_text(card_text, label, False)
            errors += card_errors
            warnings += card_warnings
            if not card_errors and not dry_run and not check_only:
                os.makedirs(out_dir, exist_ok=True)
                with open(os.path.join(out_dir, card_id + ".md"), "w", encoding="utf-8") as handle:
                    handle.write(card_text)

        taken.append(card_id)
        if errors:
            failed += 1
            say("  FAIL %-8s %s" % (card_id, errors[0]))
            for extra in errors[1:]:
                say("       %s" % extra)
            say("       the Statement must only use numbers this row supports: add the "
                "figure to the row, or add a column with it")
            for warning in warnings:
                say("       warning: %s" % warning)
        else:
            written += 1
            warned += 1 if warnings else 0
            card_path = os.path.join(out_dir, card_id + ".md")
            shown_card = os.path.relpath(card_path, os.getcwd())
            where = "" if (dry_run or check_only) else " -> %s" % (
                card_path if shown_card.startswith("..") else shown_card)
            say("  OK   %-8s %s%s" % (card_id, clean_text(str(data["statement"]))[:64], where))
            for warning in warnings:
                say("       warning: %s" % warning)

    verb = "checked" if check_only else ("would write" if dry_run else "wrote")
    say("%s %d card(s), %d refused%s"
        % (verb, written, failed, ", %d with warnings" % warned if warned else ""))
    say("every card still needs a human 'So what'%s"
        % ("" if mode == "numbers" else ", and the Arabic block is not written"))
    return 1 if failed else 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="from_csv.py",
        description="Turn one CSV into insight cards for the Tally pipeline, no model needed.",
    )
    parser.add_argument("source", help="the CSV file, e.g. data/raw/houses.csv")
    parser.add_argument("--project", help="project slug; default: the file name")
    parser.add_argument("--prefix", help="card id prefix, e.g. EH -> EH-001; default: from the slug")
    parser.add_argument("--out", default=DEFAULT_OUT,
                        help="cards root; cards go to <out>/<project>/ (default: data/cards)")
    parser.add_argument("--dry-run", action="store_true", help="show the cards, write nothing")
    parser.add_argument("--check", action="store_true", help="validate only, write nothing")
    parser.add_argument("--max-cards", type=int, default=8,
                        help="cap on computed cards (default: 8)")
    parser.add_argument("--min-group", type=int, default=None,
                        help="smallest group worth comparing (default: 1%% of the rows, at least 5)")
    parser.add_argument("--date-column", action="append", help="use only this date column")
    parser.add_argument("--group-column", action="append", help="use only this grouping column")
    parser.add_argument("--metric-column", action="append", help="use only this numeric column")
    parser.add_argument("--no-normalize", dest="normalize", action="store_false",
                        help="keep category values exactly as written (no spelling merge)")
    parser.add_argument("--quiet", action="store_true", help="print only failures")
    args = parser.parse_args(argv)

    if not os.path.isfile(args.source):
        print("no such file: %s" % args.source, file=sys.stderr)
        return 2
    try:
        return convert(
            args.source, project=args.project, prefix=args.prefix, out=args.out,
            dry_run=args.dry_run, check_only=args.check, max_cards=args.max_cards,
            min_group=args.min_group, date_columns=args.date_column,
            group_columns=args.group_column, metric_columns=args.metric_column,
            normalize=args.normalize, quiet=args.quiet,
        )
    except OSError as exc:
        print("could not read %s: %s" % (args.source, exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
