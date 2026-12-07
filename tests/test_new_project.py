#!/usr/bin/env python3
"""Tests for tools/new_project.py, the one-command project scaffolder.

    python3 tests/test_new_project.py            # table of results
    python3 tests/test_new_project.py --verbose  # plus the scaffolder's output

What is checked: the two folders and the starter insights.md are created, a slug
that already exists is refused without touching anything, a name that cannot be a
slug is refused, --dry-run writes nothing, a spaced name becomes a slug, the
starter file converts into a card the pipeline accepts, and a second project
answers from its own cards only - it neither answers for, nor borrows from, the
projects already in the repo.

Everything is scaffolded under a temporary root, so the repo itself is untouched.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from insight_rag.cards import load_cards, validate_card  # noqa: E402
from insight_rag.pipeline import InsightRAG             # noqa: E402

NEW = os.path.join(ROOT, "tools", "new_project.py")
MAKE = os.path.join(ROOT, "tools", "make_cards.py")

FIXTURE = """# Project: sales_demo

## Zamalek brings 52.2% of chain revenue
page: Revenue
metric: revenue_share_pct
date_range: 2025-07..2025-09
source: cafe_sales.csv / branch revenue, July to September 2025
evidence:
- Zamalek share: 52.2%
- Dokki share: 15.0%
- Chain revenue: 400,800 EGP
method: Revenue summed per branch over every row in the CSV.
so what: Zamalek pays for the whole chain, so a bad month there is a chain problem.
"""


def run(script, *args, **kwargs):
    return subprocess.run(
        [sys.executable, script] + list(args),
        cwd=ROOT, capture_output=True, text=True, timeout=120, **kwargs
    )


def snapshot(root):
    """{relative path: (bytes, mtime_ns)} for every file under root."""
    seen = {}
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            path = os.path.join(dirpath, name)
            stat = os.stat(path)
            with open(path, "rb") as handle:
                seen[os.path.relpath(path, root)] = (handle.read(), stat.st_mtime_ns)
    return seen


def test_scaffold_creates(tmp):
    done = run(NEW, "cars", "--root", tmp)
    cards = os.path.join(tmp, "data", "cards", "cars", "_insights.md")
    pages = os.path.join(tmp, "web", "pages", "cars", "README.md")
    ok = (
        done.returncode == 0
        and os.path.isfile(cards)
        and os.path.isfile(pages)
        and "# Project: cars" in open(cards, encoding="utf-8").read()
    )
    note = "exit=%d, cards=%s, pages=%s" % (done.returncode, os.path.isfile(cards), os.path.isfile(pages))
    return ok, note


def test_refuses_existing(tmp):
    run(NEW, "cars", "--root", tmp)
    before = snapshot(tmp)
    done = run(NEW, "cars", "--root", tmp)
    after = snapshot(tmp)
    ok = done.returncode == 1 and before == after and "already exists" in done.stderr
    note = "exit=%d, nothing changed=%s, said=%r" % (
        done.returncode, before == after, done.stderr.strip().splitlines()[0] if done.stderr.strip() else "")
    return ok, note


def test_refuses_unusable_name(tmp):
    done = run(NEW, "!!!", "--root", tmp)
    wrote = os.path.exists(os.path.join(tmp, "data", "cards", "project"))
    ok = done.returncode == 2 and not wrote
    note = "exit=%d, wrote anything=%s" % (done.returncode, wrote)
    return ok, note


def test_dry_run_writes_nothing(tmp):
    done = run(NEW, "cars", "--root", tmp, "--dry-run")
    wrote = os.path.exists(os.path.join(tmp, "data", "cards", "cars"))
    ok = done.returncode == 0 and not wrote and "would create" in done.stdout
    note = "exit=%d, wrote anything=%s" % (done.returncode, wrote)
    return ok, note


def test_spaced_name_becomes_slug(tmp):
    done = run(NEW, "Cars Market", "--root", tmp)
    made = os.path.join(tmp, "data", "cards", "cars_market", "_insights.md")
    ok = done.returncode == 0 and os.path.isfile(made) and "# Project: cars_market" in open(made, encoding="utf-8").read()
    note = "exit=%d, slug folder=%s" % (done.returncode, os.path.isdir(os.path.join(tmp, "data", "cards", "cars_market")))
    return ok, note


def test_starter_converts_and_answers(tmp):
    run(NEW, "sales_demo", "--root", tmp)
    starter = os.path.join(tmp, "data", "cards", "sales_demo", "_insights.md")
    with open(starter, "w", encoding="utf-8") as handle:
        handle.write(FIXTURE)
    cards_root = os.path.join(tmp, "data", "cards")
    done = run(MAKE, starter, "--out", cards_root)
    cards = load_cards(cards_root)
    issues = [line for card in cards for line in validate_card(card).lines() if line.startswith("error:")]
    rag = InsightRAG(cards=cards + load_cards(os.path.join(ROOT, "data", "cards")))
    mine = rag.ask("Which branch brings in the most revenue?", project="sales_demo")
    cross = rag.ask("Which city has the highest median price per square metre?", project="sales_demo")
    leaked = rag.ask("Which branch brings in the most revenue?", project="demo_houses")
    ok = (
        done.returncode == 0
        and [c.id for c in cards] == ["SD-001"]
        and not issues
        and mine.status == "answered" and mine.cited == ["SD-001"]
        and cross.status == "insufficient_evidence"
        and leaked.status == "insufficient_evidence"
    )
    note = "ids=%s, own=%s/%s, other-project question=%s, same question elsewhere=%s" % (
        [c.id for c in cards], mine.status, mine.cited, cross.status, leaked.status)
    return ok, note


CASES = [
    ("the two folders and the starter file are created", test_scaffold_creates),
    ("an existing slug is refused, untouched", test_refuses_existing),
    ("a name that cannot be a slug is refused", test_refuses_unusable_name),
    ("--dry-run writes nothing", test_dry_run_writes_nothing),
    ("a spaced name is written as a slug", test_spaced_name_becomes_slug),
    ("the starter converts and the project answers from its own cards", test_starter_converts_and_answers),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    failures = 0
    rows = []
    tmp = tempfile.mkdtemp(prefix="new-project-tests-")
    try:
        for index, (name, case) in enumerate(CASES):
            case_tmp = os.path.join(tmp, "case%d" % index)
            os.makedirs(case_tmp, exist_ok=True)
            try:
                passed, note = case(case_tmp)
            except Exception as exc:  # a crashing test is a failing test
                passed, note = False, "%s: %s" % (type(exc).__name__, exc)
            failures += 0 if passed else 1
            rows.append((name, passed, note))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    width = max(len(name) for name, _p, _n in rows)
    for name, passed, note in rows:
        print("%-*s  %-4s  %s" % (width, name, "PASS" if passed else "FAIL", note))
        if args.verbose and not passed:
            print("      " + note)
    print("\n%d/%d scaffolder tests passed" % (len(rows) - failures, len(rows)))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
