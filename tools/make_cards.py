#!/usr/bin/env python3
"""Turn one plain insights.md into insight cards.

    python3 tools/make_cards.py examples/insights.md
    python3 tools/make_cards.py insights.md --project egypt_house_prices --prefix EH
    python3 tools/make_cards.py insights.md --out /tmp/cards --dry-run
    python3 tools/make_cards.py insights.md --check

The input is one markdown file, not a folder of cards:

    # Project: my_project

    ## Return rate in the north is double the national average
    page: Returns
    metric: return_rate_pct
    date_range: 2025-01..2025-06
    source: sales_dashboard.pbix / Returns / bar chart "Return rate by region"
    evidence:
    - North region return rate: 12%
    - National return rate: 6%
    method: Returns counted per order within 30 days of delivery, per region.
    so what: Staff the north returns desk for double volume.

    ## 34% of customers order again within 90 days
    page: Customers
    ...
    statement_ar: 34% من العملاء بيعملوا طلب تاني خلال 90 يوم.
    evidence_ar:
    - نسبة تكرار الشراء خلال 90 يوم: 34%

Each `## ` heading starts one insight: the heading is the statement unless a
`statement:` line overrides it. The `key: value` lines are the card's front
matter and prose sections. `evidence:` starts a bullet list. The Arabic block
(`statement_ar`, `evidence_ar`, `so_what_ar`) is optional.

Every generated card is written to a temporary file and read back through the
project's own parser and validator (`insight_rag.cards.parse_card` and
`validate_card`). A card that would fail is reported and not written; the rest
still are. Nothing here re-implements the schema, so the converter and the
pipeline can never disagree about what a valid card is.

Output: `<out>/<project>/<PREFIX>-001.md`, `-002.md`, ... where `<out>` is
`data/cards` by default and `<PREFIX>` comes from `--prefix` or the project slug.

Exit codes: 0 every card was written (warnings allowed), 1 at least one card was
refused, 2 the input file itself could not be used.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from typing import Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from insight_rag.cards import (  # noqa: E402
    REQUIRED_META,
    CardError,
    parse_card,
    validate_card,
)
from insight_rag.lang import normalize_arabic  # noqa: E402

DEFAULT_OUT = os.path.join(ROOT, "data", "cards")

SCALAR_KEYS = [
    "id", "statement", "method", "so_what", "statement_ar", "so_what_ar",
    "page", "metric", "date_range", "source",
]
LIST_KEYS = ["evidence", "evidence_ar"]

# Every way a line may be labelled, normalised (lowercase, no parentheses, spaces
# and dashes to underscores, Arabic letters unified). Arabic and English mix
# freely: the point is that a writer does not have to learn a format.
ALIASES = {
    # the insight itself
    "statement": "statement", "insight": "statement", "the_insight": "statement",
    "الانسايت": "statement", "الاستنتاج": "statement", "النتيجه": "statement",
    "الخلاصه": "statement", "الفكره": "statement",
    # evidence
    "evidence": "evidence", "proof": "evidence", "الادله": "evidence",
    "الدليل": "evidence", "الارقام": "evidence", "البيانات": "evidence",
    # method
    "method": "method", "methodology": "method", "how": "method",
    "الطريقه": "method", "المنهجيه": "method", "طريقه_الحساب": "method",
    # so what
    "so_what": "so_what", "sowhat": "so_what", "recommendation": "so_what",
    "action": "so_what", "التوصيه": "so_what", "يعني_ايه": "so_what",
    "الاهميه": "so_what",
    # the Arabic block
    "statement_ar": "statement_ar", "statement_arabic": "statement_ar",
    "الانسايت_بالعربي": "statement_ar", "الانسايت_عربي": "statement_ar",
    "evidence_ar": "evidence_ar", "evidence_arabic": "evidence_ar",
    "الادله_بالعربي": "evidence_ar", "الادله_عربي": "evidence_ar",
    "so_what_ar": "so_what_ar", "so_what_arabic": "so_what_ar",
    "التوصيه_بالعربي": "so_what_ar", "التوصيه_عربي": "so_what_ar",
    # the card's front matter
    "page": "page", "الصفحه": "page", "صفحه": "page",
    "metric": "metric", "kpi": "metric", "المؤشر": "metric", "المقياس": "metric",
    "date_range": "date_range", "dates": "date_range", "period": "date_range",
    "الفتره": "date_range", "المده": "date_range", "التاريخ": "date_range",
    "source": "source", "المصدر": "source", "مصدر": "source",
    "id": "id", "card_id": "id", "code": "id", "الكود": "id",
}

PROJECT_RE = re.compile(r"^#\s*(?:project|المشروع)\s*[:\uff1a]\s*(.+)$", re.I)
BARE_PROJECT_RE = re.compile(r"^(?:project|المشروع)\s*[:\uff1a]\s*(.+)$", re.I)
SUBHEAD_RE = re.compile(r"^#{3,6}\s*(.+?)\s*$")
KEY_RE = re.compile(r"^([^:\uff1a]{1,60})[:\uff1a]\s*(.*)$")
BULLET_RE = re.compile(r"^(?:[-*\u2022\u00b7]|\d+[.)])\s+(.*)$")

METHOD_PLACEHOLDER = "Not provided in insights.md - add a method: line and re-run."
SO_WHAT_PLACEHOLDER = "Not provided in insights.md - add a so what: line and re-run."


# --------------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------------

def normalise_key(text: str) -> str:
    """'So what', 'so-what', 'So What:', 'التوصية' -> one canonical key."""
    text = normalize_arabic(text or "")
    text = re.sub(r"[()\[\]{}]", " ", text)
    text = re.sub(r"[\s\-\u2013\u2014_]+", "_", text.strip())
    return text.strip("_")


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\t", " ")).strip()


def clean_bullet(text: str) -> str:
    return clean_text(text).lstrip("-*\u2022\u00b7 ").strip()


def split_file(text: str) -> Tuple[Optional[str], List[Dict]]:
    """(project, blocks) where a block is {'heading': str, 'lines': [...]}."""
    project: Optional[str] = None
    blocks: List[Dict] = []
    current: Optional[Dict] = None

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()

        if stripped.startswith("## "):
            if current is not None:
                blocks.append(current)
            current = {"heading": stripped[3:].strip(), "lines": []}
            continue

        if current is None:
            # the header area, before the first insight
            match = PROJECT_RE.match(stripped) or BARE_PROJECT_RE.match(stripped)
            if match:
                project = clean_text(match.group(1)).strip("\"'`")
            continue

        current["lines"].append(line)

    if current is not None:
        blocks.append(current)
    return project, blocks


def parse_block(block: Dict) -> Dict:
    """One `## ` block -> the fields of one card."""
    data: Dict = {key: "" for key in SCALAR_KEYS}
    data.update({key: [] for key in LIST_KEYS})

    heading_key = ALIASES.get(normalise_key(block["heading"]))
    heading_statement = "" if heading_key is not None else clean_text(block["heading"])
    if heading_statement:
        data["statement"] = heading_statement
    current: Optional[str] = heading_key

    def append_scalar(key: str, text: str) -> None:
        if not text:
            return
        separator = "\n" if key == "method" else " "
        data[key] = (str(data[key]) + separator + text).strip() if data[key] else text

    for raw in block["lines"]:
        stripped = raw.replace("\t", "    ").strip()
        if not stripped:
            continue

        sub = SUBHEAD_RE.match(stripped)
        if sub:
            current = ALIASES.get(normalise_key(sub.group(1)))
            continue

        bullet = BULLET_RE.match(stripped)
        content = clean_text(bullet.group(1)) if bullet else stripped

        # a labelled line, with or without a bullet in front ("- page: Returns")
        match = KEY_RE.match(content)
        key = ALIASES.get(normalise_key(match.group(1))) if match else None
        if key and (not bullet or current not in LIST_KEYS):
            value = clean_text(match.group(2))
            if key in LIST_KEYS:
                if value:
                    data[key].append(clean_bullet(value))
                current = key
            elif value:
                if key == "statement" and data["statement"] == heading_statement:
                    # an explicit statement: line wins over the heading
                    data["statement"] = value
                else:
                    append_scalar(key, value)
                current = None
            else:
                current = key
            continue

        if bullet:
            text = clean_bullet(content)
            if current in LIST_KEYS:
                data[current].append(text)
            elif current in SCALAR_KEYS:
                append_scalar(current, text)
            else:
                data["evidence"].append(text)
            continue

        text = clean_text(stripped)
        if current in LIST_KEYS:
            data[current].append(text)
        elif current in SCALAR_KEYS:
            append_scalar(current, text)
        else:
            append_scalar("statement", text)

    return data


# --------------------------------------------------------------------------
# ids and paths
# --------------------------------------------------------------------------

def slugify(text: str) -> str:
    slug = normalize_arabic(clean_text(text)).strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "_", slug).strip("_")
    return slug or "project"


def derive_prefix(slug: str) -> str:
    """'egypt_house_prices' -> 'EHP', 'my_project' -> 'MP', 'retail' -> 'RET'."""
    parts = [part for part in re.split(r"[^a-z0-9]+", slug) if part]
    initials = "".join(part[0] for part in parts).upper()
    if 2 <= len(initials) <= 4:
        return initials
    return re.sub(r"[^A-Z0-9]", "", slug.upper())[:3] or "CARD"


def next_number(out_dir: str, prefix: str, taken: List[str]) -> int:
    highest = 0
    pattern = re.compile(r"^%s-(\d+)$" % re.escape(prefix))
    names = []
    if os.path.isdir(out_dir):
        names = [name[:-3] for name in os.listdir(out_dir) if name.endswith(".md")]
    for name in names + list(taken):
        match = pattern.match(name.upper())
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------

def render_card(project: str, card_id: str, data: Dict) -> str:
    def meta(name: str) -> str:
        return clean_text(str(data.get(name) or ""))

    lines = ["---"]
    lines.append("id: " + card_id)
    lines.append("project: " + project)
    for name in REQUIRED_META:
        if name in ("id", "project"):
            continue
        lines.append("%s: %s" % (name, meta(name)))
    lines += ["---", "", "## Statement", meta("statement"), "", "## Evidence"]
    for item in data["evidence"]:
        lines.append("- " + item)
    lines += ["", "## Method", meta("method"), "", "## So what", meta("so_what")]

    if meta("statement_ar"):
        lines += ["", "## Statement (AR)", meta("statement_ar")]
        if data["evidence_ar"]:
            lines += ["", "## Evidence (AR)"] + ["- " + item for item in data["evidence_ar"]]
        if meta("so_what_ar"):
            lines += ["", "## So what (AR)", meta("so_what_ar")]
    return "\n".join(lines).rstrip() + "\n"


def check_card_text(text: str, label: str, strict: bool):
    """Write the card to a temp file and read it back with the project's parser."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "card.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        try:
            card = parse_card(path)
        except CardError as exc:
            return None, [str(exc).replace(path, label)], []
        issues = validate_card(card, strict=strict)
        return card, issues.errors, issues.warnings


# --------------------------------------------------------------------------
# the conversion
# --------------------------------------------------------------------------

def convert(
    source_path: str,
    project: Optional[str] = None,
    prefix: Optional[str] = None,
    out: str = DEFAULT_OUT,
    dry_run: bool = False,
    check_only: bool = False,
    strict: bool = False,
    quiet: bool = False,
) -> int:
    def say(message: str = "") -> None:
        if not quiet:
            print(message)

    with open(source_path, "r", encoding="utf-8") as handle:
        text = handle.read()

    header_project, blocks = split_file(text)
    if not blocks:
        print("no insights found: %s has no '## ' block" % source_path, file=sys.stderr)
        return 2

    raw_project = project or header_project
    if not raw_project:
        print(
            "no project: add '# Project: <slug>' at the top of %s or pass --project" % source_path,
            file=sys.stderr,
        )
        return 2

    slug = slugify(raw_project)
    if slug != raw_project and not quiet:
        print("note: project %r written as slug %r" % (raw_project, slug))

    if prefix:
        card_prefix = clean_text(prefix).upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9]{0,9}", card_prefix):
            print("bad --prefix %r: use letters and digits, starting with a letter" % prefix, file=sys.stderr)
            return 2
    else:
        card_prefix = derive_prefix(slug)

    out_dir = os.path.join(out, slug)
    parsed = [(block, parse_block(block)) for block in blocks]
    explicit_ids = [
        clean_text(str(data["id"])).upper()
        for _block, data in parsed
        if clean_text(str(data["id"]))
    ]
    counter = next_number(out_dir, card_prefix, explicit_ids)

    say("%s -> project %r, prefix %s, %d insight(s)"
        % (os.path.basename(source_path), slug, card_prefix, len(parsed)))
    if not check_only and not dry_run:
        shown = os.path.relpath(out_dir, os.getcwd())
        say("cards go to %s" % (out_dir if shown.startswith("..") else shown))

    written, failed, warned = 0, 0, 0
    seen: List[str] = []

    for index, (_block, data) in enumerate(parsed, start=1):
        label = "%s#%d" % (os.path.basename(source_path), index)
        problems: List[str] = []

        if not data["evidence"]:
            problems.append("no evidence bullets (add an 'evidence:' list)")
        if not clean_text(str(data["statement"])):
            problems.append("no statement (write the insight as the '## ' heading or a 'statement:' line)")
        for name in ("method", "so_what"):
            if not clean_text(str(data[name])):
                data[name] = METHOD_PLACEHOLDER if name == "method" else SO_WHAT_PLACEHOLDER
                problems.append("warning: no %s, a placeholder was written" % name.replace("_", " "))

        given_id = clean_text(str(data["id"])).upper()
        if given_id:
            card_id = given_id
        else:
            card_id = "%s-%03d" % (card_prefix, counter)
            counter += 1

        if card_id in seen:
            problems.append("duplicate card id %s in this file" % card_id)

        errors = [p for p in problems if not p.startswith("warning:")]
        warnings = [p[len("warning: "):] for p in problems if p.startswith("warning:")]

        if not errors and os.path.isfile(os.path.join(out_dir, card_id + ".md")):
            errors.append("card %s already exists in %s (give this insight its own id)" % (card_id, out_dir))

        if not errors:
            card_text = render_card(slug, card_id, data)
            _card, card_errors, card_warnings = check_card_text(card_text, label, strict)
            errors += card_errors
            warnings += card_warnings
            if not card_errors and not dry_run and not check_only:
                os.makedirs(out_dir, exist_ok=True)
                with open(os.path.join(out_dir, card_id + ".md"), "w", encoding="utf-8") as handle:
                    handle.write(card_text)

        seen.append(card_id)

        if errors:
            failed += 1
            say("  FAIL %-8s %s" % (card_id, errors[0]))
            for extra in errors[1:]:
                say("       %s" % extra)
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
    return 1 if failed else 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="make_cards.py",
        description="Turn one insights.md into insight cards for the Insight RAG pipeline.",
    )
    parser.add_argument("source", help="the insights markdown file, e.g. examples/insights.md")
    parser.add_argument("--project", help="project slug; default: the '# Project:' line in the file")
    parser.add_argument("--prefix", help="card id prefix, e.g. EH -> EH-001; default: from the slug")
    parser.add_argument("--out", default=DEFAULT_OUT,
                        help="cards root; cards go to <out>/<project>/ (default: data/cards)")
    parser.add_argument("--dry-run", action="store_true", help="show the cards, write nothing")
    parser.add_argument("--check", action="store_true", help="validate only, write nothing")
    parser.add_argument("--strict", action="store_true",
                        help="also refuse a Statement number that is missing from Evidence")
    parser.add_argument("--quiet", action="store_true", help="print only failures")
    args = parser.parse_args(argv)

    if not os.path.isfile(args.source):
        print("no such file: %s" % args.source, file=sys.stderr)
        return 2
    try:
        return convert(
            args.source,
            project=args.project,
            prefix=args.prefix,
            out=args.out,
            dry_run=args.dry_run,
            check_only=args.check,
            strict=args.strict,
            quiet=args.quiet,
        )
    except OSError as exc:
        print("could not read %s: %s" % (args.source, exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
