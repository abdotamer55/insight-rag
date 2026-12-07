"""Insight card loading and validation.

One card = one markdown file:

    ---
    id: DR-001
    project: demo_retail
    page: Pricing
    metric: avg_order_value
    date_range: 2025-01..2025-06
    source: demo_retail_dashboard.pbix / page 2
    ---
    ## Statement
    ## Evidence
    ## Method
    ## So what
    ## Statement (AR)   <- optional: statement_ar
    ## Evidence (AR)    <- optional: evidence_ar
    ## So what (AR)     <- optional: so_what_ar

The Arabic block is optional and backwards compatible: a card without it keeps
working exactly as before, it just answers in English. With it, an Arabic
question is answered in Arabic straight from the card, with the numbers copied
character for character (see ``insight_rag/lang.py``).

The front matter is parsed with a tiny hand-written parser (flat key: value
only) so the core has no third-party dependency. Cards are the only input the
agents ever see.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List

REQUIRED_META = ["id", "project", "page", "metric", "date_range", "source"]
REQUIRED_SECTIONS = ["statement", "evidence", "method", "so_what"]

# Optional Arabic rendering of the three prose sections. Numbers, units and
# [CARD-ID] tokens stay exactly as they are in the English sections.
ARABIC_SECTIONS = ["statement_ar", "evidence_ar", "so_what_ar"]

# Numbers as they appear in dashboards: 18, 3.2, 1,240,000, 12%, 0.34
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

# Arabic-Indic and Persian digits, so a translated answer that writes ٣٢٥٠٠ is
# still compared as 32500 instead of slipping past the number check.
EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
CITATION_RE = re.compile(r"\[([A-Za-z][A-Za-z0-9_\-]*)\]")


class CardError(Exception):
    """A card file does not follow the schema."""


@dataclass
class Card:
    id: str
    project: str
    page: str
    metric: str
    date_range: str
    source: str
    path: str
    sections: Dict[str, str] = field(default_factory=dict)
    raw: str = ""

    # -- helpers ---------------------------------------------------------
    def section(self, name: str) -> str:
        return self.sections.get(name, "")

    def searchable_text(self) -> str:
        """Everything the retriever indexes for this card."""
        parts = [self.id, self.project, self.page, self.metric, self.date_range]
        parts += [self.sections.get(s, "") for s in REQUIRED_SECTIONS]
        return "\n".join(parts)

    def numbers(self) -> List[str]:
        """Normalised numeric strings found anywhere in the card."""
        return normalise_numbers(NUMBER_RE.findall(western_digits(self.raw)))

    # -- Arabic block (optional) ----------------------------------------
    def has_arabic(self) -> bool:
        return bool(self.sections.get("statement_ar", "").strip())

    def arabic_section(self, name: str) -> str:
        return self.sections.get(name + "_ar", "")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "project": self.project,
            "page": self.page,
            "metric": self.metric,
            "date_range": self.date_range,
            "source": self.source,
            **{s: self.sections.get(s, "") for s in REQUIRED_SECTIONS},
            **{s: self.sections.get(s, "") for s in ARABIC_SECTIONS if self.sections.get(s)},
        }


@dataclass
class LLMCard:
    """What an LLM is allowed to see: sanitised text, no raw instructions.

    Built by the Analyst after the untrusted-text guardrail has run, so the
    model never receives instruction-like lines lifted from a document.
    """

    id: str
    project: str
    page: str
    metric: str
    date_range: str
    source: str
    statement: str
    evidence: str
    method: str
    so_what: str
    coverage: float = 0.0
    guard_flags: List[str] = field(default_factory=list)
    leak_markers: List[str] = field(default_factory=list)


def western_digits(text: str) -> str:
    """Arabic-Indic digits -> ASCII digits, everything else untouched."""
    return (text or "").translate(EASTERN_DIGITS)


def normalise_numbers(values: List[str]) -> List[str]:
    """'1,240,000' -> '1240000', '12%' -> '12'. Used for exact comparison."""
    out = []
    for v in values:
        cleaned = v.replace(",", "").strip()
        if cleaned.endswith("."):
            cleaned = cleaned[:-1]
        if cleaned:
            out.append(cleaned)
    return out


def extract_numbers(text: str) -> List[str]:
    return normalise_numbers(NUMBER_RE.findall(western_digits(text)))


def extract_citations(text: str) -> List[str]:
    """Citation ids in order of appearance, de-duplicated."""
    seen, out = set(), []
    for cid in CITATION_RE.findall(text or ""):
        if cid not in seen:
            seen.add(cid)
            out.append(cid)
    return out


def split_sentences(text: str) -> List[str]:
    # The Arabic question mark and full stop end a sentence too, otherwise an
    # Arabic answer would be checked as one long sentence.
    return [s.strip() for s in re.split(r"(?<=[.!?\u061F\u06D4])\s+", (text or "").strip()) if s.strip()]


def _parse_front_matter(block: str, path: str) -> Dict[str, str]:
    meta: Dict[str, str] = {}
    for line in block.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise CardError(f"{path}: front-matter line is not 'key: value': {line!r}")
        key, value = line.split(":", 1)
        meta[key.strip().lower()] = value.strip().strip('"').strip("'")
    return meta


def _parse_sections(body: str) -> Dict[str, str]:
    sections: Dict[str, str] = {}
    current = None
    buf: List[str] = []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if current:
                sections[current] = "\n".join(buf).strip()
            # "Statement (AR)" and "Statement AR" both become "statement_ar"
            heading = re.sub(r"[()]", "", m.group(1).strip().lower())
            current = re.sub(r"[\s\-]+", "_", heading)
            buf = []
        elif current:
            buf.append(line)
    if current:
        sections[current] = "\n".join(buf).strip()
    return sections


def parse_card(path: str) -> Card:
    with open(path, "r", encoding="utf-8") as fh:
        raw = fh.read()

    if not raw.lstrip().startswith("---"):
        raise CardError(f"{path}: missing '---' front matter block")
    after = raw.lstrip()[3:]
    if "\n---" not in after:
        raise CardError(f"{path}: front matter is not closed with '---'")
    meta_block, body = after.split("\n---", 1)
    meta = _parse_front_matter(meta_block, path)

    missing = [k for k in REQUIRED_META if not meta.get(k)]
    if missing:
        raise CardError(f"{path}: missing front-matter keys: {', '.join(missing)}")

    sections = _parse_sections(body)
    missing_sections = [s for s in REQUIRED_SECTIONS if not sections.get(s)]
    if missing_sections:
        raise CardError(f"{path}: missing sections: {', '.join(missing_sections)}")

    return Card(
        id=meta["id"],
        project=meta["project"],
        page=meta["page"],
        metric=meta["metric"],
        date_range=meta["date_range"],
        source=meta["source"],
        path=path,
        sections=sections,
        raw=raw,
    )


def load_cards(root: str) -> List[Card]:
    """Load every *.md under root, skipping templates and partials (_*.md)."""
    cards: List[Card] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in sorted(filenames):
            if not name.endswith(".md") or name.startswith("_"):
                continue
            if name.lower() in {"cards_template.md", "readme.md"}:
                continue
            cards.append(parse_card(os.path.join(dirpath, name)))

    ids: Dict[str, str] = {}
    for card in cards:
        if card.id in ids:
            raise CardError(f"duplicate card id {card.id!r}: {ids[card.id]} and {card.path}")
        ids[card.id] = card.path
    return cards


# --------------------------------------------------------------------------
# consistency validation
# --------------------------------------------------------------------------

@dataclass
class CardIssues:
    """What a card gets wrong. ``errors`` block a card, ``warnings`` do not."""

    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def lines(self) -> List[str]:
        return ["error: " + e for e in self.errors] + ["warning: " + w for w in self.warnings]


def _meta_numbers(card: Card) -> List[str]:
    """Numbers in the front matter, e.g. the years inside ``date_range``."""
    return extract_numbers(" ".join([card.page, card.metric, card.date_range, card.source]))


def _derived_from(number: str, values: List[str]) -> bool:
    """True when ``number`` is a difference or a ratio of two evidence numbers.

    "AOV fell 8%, from 1,850 to 1,700" states a figure the dashboard never
    printed: it is derived from two numbers that are in Evidence. That is a
    normal insight sentence, so it must not be refused. A number that no pair of
    evidence numbers produces, and that appears nowhere else in the card, is a
    typo or an invented figure, and that is refused.
    """
    try:
        target = float(number)
    except ValueError:
        return False
    numbers = []
    for value in values:
        try:
            numbers.append(float(value))
        except ValueError:
            continue
    for i, a in enumerate(numbers):
        for b in numbers[i + 1:]:
            candidates = [abs(a - b)]
            for x, y in ((a, b), (b, a)):
                if y:
                    candidates += [abs(x - y) / abs(y), abs(x - y) / abs(y) * 100, x / y, x / y * 100]
            for candidate in candidates:
                if abs(candidate - target) <= max(0.05, 0.05 * abs(target)):
                    return True
    return False


def validate_card(card: Card, strict: bool = False) -> CardIssues:
    """Consistency checks on a parsed card, beyond the schema ``parse_card`` enforces.

    This is what ``tools/make_cards.py`` runs before it writes a generated card,
    so a card the system would answer badly from is never written.

    Errors (the card is refused):

    * a number in the Statement that the card does not support: it appears
      nowhere in Evidence, Method, So what or the front matter, and no pair of
      Evidence numbers produces it (see ``_derived_from``). That is a typo or an
      invented figure, and no reader or Critic can check an answer built from it.
    * a number used in an Arabic section more often than it appears in the
      English card. That is translation drift: 32,000 written where the English
      says 32,500.
    * empty Evidence.

    Warnings (the card is written, the gap is named):

    * a Statement number that is in the card but not in Evidence. The guide asks
      for it in Evidence; a derived figure often is not there, and the demo cards
      themselves work this way, so it does not block by default.
    * an Arabic block with ``statement_ar`` but no ``evidence_ar``, which leaves
      the Arabic answer without evidence bullets.

    ``strict=True`` promotes the first warning to an error, for cards that are the
    graded deliverable rather than a first draft.
    """
    issues = CardIssues()

    statement = card.section("statement")
    evidence = card.section("evidence")
    statement_numbers = extract_numbers(statement)
    evidence_numbers = extract_numbers(evidence)

    if not evidence.strip():
        issues.errors.append("Evidence is empty")

    supported = set(evidence_numbers)
    supported |= set(extract_numbers(card.section("method")))
    supported |= set(extract_numbers(card.section("so_what")))
    supported |= set(_meta_numbers(card))

    for number in dict.fromkeys(statement_numbers):
        if number not in supported and not _derived_from(number, evidence_numbers):
            issues.errors.append(
                "number %s is in the Statement but the card does not support it "
                "(add it to Evidence)" % number
            )
        elif number not in evidence_numbers:
            if strict:
                issues.errors.append("number %s is in the Statement but not in Evidence (strict)" % number)
            else:
                issues.warnings.append("number %s is in the Statement but not in Evidence" % number)

    if card.has_arabic():
        english = list(_meta_numbers(card))
        for name in REQUIRED_SECTIONS:
            english += extract_numbers(card.section(name))
        english_counts = Counter(english)
        for name in ARABIC_SECTIONS:
            text = card.section(name)
            if not text.strip():
                continue
            for number, count in Counter(extract_numbers(text)).items():
                if count > english_counts.get(number, 0):
                    issues.errors.append(
                        "number %s in %s does not match the English card "
                        "(used %d time(s) in Arabic, %d in English)"
                        % (number, name, count, english_counts.get(number, 0))
                    )
        if not card.section("evidence_ar").strip():
            issues.warnings.append(
                "Arabic block has statement_ar but no evidence_ar "
                "(the Arabic answer will carry no evidence bullets)"
            )

    return issues
