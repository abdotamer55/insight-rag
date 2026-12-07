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
