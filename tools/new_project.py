#!/usr/bin/env python3
"""Scaffold a new project in one command.

    python3 tools/new_project.py cars
    python3 tools/new_project.py "Cars Market"        -> slug cars_market
    python3 tools/new_project.py cars --dry-run       show, write nothing
    python3 tools/new_project.py cars --root /tmp/x   scaffold somewhere else

What it creates (and nothing else - no code, no config, no existing file
changes):

    data/cards/<slug>/_insights.md   the file you fill in, then run make_cards.py
    data/cards/<slug>/               the cards land here, next to it
    web/pages/<slug>/README.md       where the dashboard screenshots go

The insights file is ignored by the card loader (every ``_*.md`` is), so a
half-filled project never breaks the app.

It refuses a slug that already has a cards folder or a pages folder instead of
overwriting anything.

Exit codes: 0 created, 1 refused (already exists), 2 bad slug / bad usage.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from typing import List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.path.join(ROOT, "tools") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "tools"))

from make_cards import derive_prefix, normalize_arabic, slugify  # noqa: E402

SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

INSIGHTS_TEMPLATE = """# Project: {slug}

<!--
  ده ملف الإنسايتس بتاع مشروعك. املأه وبعدين شغّل:

      python3 tools/make_cards.py data/cards/{slug}/_insights.md

  كل إنسايت تبدأ بسطر "## " والجملة اللي فيه هي الـ Statement.
  أي رقم تكتبه في العنوان لازم يتكرر في evidence بنفس الشكل بالظبط.
  عايز إنسايت تانية؟ كرر البلوك كله من "## " لحد "so what:".

  الكروت هتطلع جنب الملف ده باسم {prefix}-001.md و {prefix}-002.md ...
  الصيغة الكاملة والأمثلة: docs/MAKE_CARDS.md

  عايز رد عربي؟ زوّد statement_ar و evidence_ar (و so_what_ar لو حبيت)
  بنفس الأرقام والوحدات بالحرف.
-->

## اكتب الإنسايت في سطر واحد، والرقم اللي بيخليها إنسايت يكون جواه
page: Overview
metric: replace_with_metric_name
date_range: 2025-01..2025-12
source: your_dashboard.pbix / Overview / KPI "replace me"
evidence:
- first number you compared: 0
- second number you compared: 0
- size of the sample if it matters: 0
method: how you computed it, the filters, what you excluded.
so what: what someone should do about it.
"""

PAGES_TEMPLATE = """# web/pages/{slug}/

حط هنا صور صفحات الداشبورد بتاعك. اسم الملف = اسم الصفحة اللي في الكارت،
حروف صغيرة والمسافات بشرطة سفلية:

    page: Overview            ->  overview.png
    page: Analysis            ->  analysis.png
    page: Price & Margin      ->  price_margin.png

الصفحة بتلاقي الصورة لوحدها. لو مش موجودة، بتكتب لك المسار اللي المفروض
تحطها فيه: `web/pages/{slug}/overview.png`.

الصور مش إجبارية: الكروت بتشتغل من غيرها، بس الداشبورد اللي جنب الإجابة
هيفضل فاضي.
"""


def plan(root: str, slug: str) -> List[tuple]:
    """[(path, content)] for a slug, without touching the disk."""
    cards_dir = os.path.join(root, "data", "cards", slug)
    pages_dir = os.path.join(root, "web", "pages", slug)
    prefix = derive_prefix(slug)
    return [
        (os.path.join(cards_dir, "_insights.md"), INSIGHTS_TEMPLATE.format(slug=slug, prefix=prefix)),
        (os.path.join(pages_dir, "README.md"), PAGES_TEMPLATE.format(slug=slug)),
    ]


def existing(root: str, slug: str) -> List[str]:
    hits = []
    for rel in (os.path.join("data", "cards", slug), os.path.join("web", "pages", slug)):
        path = os.path.join(root, rel)
        if os.path.exists(path):
            hits.append(rel + ("/" if os.path.isdir(path) else ""))
    return hits


def known_projects(root: str) -> List[str]:
    cards_root = os.path.join(root, "data", "cards")
    if not os.path.isdir(cards_root):
        return []
    names = []
    for name in sorted(os.listdir(cards_root)):
        folder = os.path.join(cards_root, name)
        if not os.path.isdir(folder):
            continue
        if any(f.endswith(".md") and not f.startswith("_") and f.lower() != "readme.md"
               for f in os.listdir(folder)):
            names.append(name)
    return names


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="new_project.py",
        description="Create data/cards/<slug>/ and web/pages/<slug>/ plus a starter insights.md.",
    )
    parser.add_argument("slug", help="project name, e.g. cars -> data/cards/cars/")
    parser.add_argument("--root", default=ROOT, help="repo root to scaffold into (default: this repo)")
    parser.add_argument("--dry-run", action="store_true", help="show what would be created, write nothing")
    parser.add_argument("--quiet", action="store_true", help="print only errors")
    args = parser.parse_args(argv)

    root = os.path.abspath(args.root)
    raw = (args.slug or "").strip()
    slug = slugify(raw)
    usable = re.sub(r"[^a-z0-9]", "", normalize_arabic(raw).lower())
    if not usable or not SLUG_RE.match(slug):
        print("bad project name %r: use 2-40 English letters, digits or underscores, "
              "starting with a letter" % raw, file=sys.stderr)
        print("  examples: cars, cars_market, retail_2026", file=sys.stderr)
        return 2

    hits = existing(root, slug)
    if hits:
        print("refused: %r already exists (%s) - nothing was touched" % (slug, ", ".join(hits)),
              file=sys.stderr)
        names = known_projects(root)
        if names:
            print("  projects already here: " + ", ".join(names), file=sys.stderr)
        print("  pick another name, or delete that folder first", file=sys.stderr)
        return 1

    files = plan(root, slug)
    prefix = derive_prefix(slug)

    if not args.quiet:
        if slug != raw:
            print("note: %r written as slug %r" % (raw, slug))
        print("%s project %r (cards %s-001, %s-002 ...)"
              % ("would create" if args.dry_run else "created", slug, prefix, prefix))
        for path, content in files:
            print("  %-42s %s" % (os.path.relpath(path, root),
                                  "fill this in" if path.endswith("_insights.md") else "dashboard screenshots go here"))

    if args.dry_run:
        return 0

    for path, content in files:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)

    if not args.quiet:
        print("")
        print("next:")
        print("  1. edit data/cards/%s/_insights.md" % slug)
        print("  2. python3 tools/make_cards.py data/cards/%s/_insights.md" % slug)
        print("  3. python3 serve.py    ->  http://localhost:8000  (pick %r in the dropdown)" % slug)
    return 0


if __name__ == "__main__":
    sys.exit(main())
