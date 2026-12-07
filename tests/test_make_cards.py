#!/usr/bin/env python3
"""Tests for tools/make_cards.py, the insights.md -> cards converter.

    python3 tests/test_make_cards.py            # table of results
    python3 tests/test_make_cards.py --verbose  # plus the converter's own output

What is checked: the example file converts into cards the pipeline accepts, the
converter writes nothing in --check / --dry-run, a card that fails validation is
refused (Arabic number drift, a missing page, a Statement number the card does
not support), messy input is still read, and the generated cards answer a real
question - English and Arabic - through the real pipeline with a citation the
Critic accepts.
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

from insight_rag.cards import extract_citations, load_cards, validate_card  # noqa: E402
from insight_rag.llm import get_llm                                          # noqa: E402
from insight_rag.pipeline import InsightRAG                                  # noqa: E402

MAKE = os.path.join(ROOT, "tools", "make_cards.py")
EXAMPLE = os.path.join(ROOT, "examples", "insights.md")

BROKEN_ARABIC = """# Project: broken_arabic

## Cairo has the highest median price per square metre
page: Cities
metric: price_per_sqm_egp
date_range: 2024-01..2025-06
source: demo.pbix / Cities / bar chart "Median price per m2"
evidence:
- Cairo: 32,500 EGP per m2
- National median: 21,400 EGP per m2
method: Median of price divided by area, per listing, then aggregated.
so what: Cairo is the price ceiling of the market.
statement_ar: مدينة Cairo عندها أعلى وسيط لسعر المتر: 32,000 EGP للمتر.
evidence_ar:
- Cairo: 32,000 EGP للمتر
- الوسيط القومي: 21,400 EGP للمتر
"""

BROKEN_PAGE = """# Project: broken_page

## Return rate in the north is double the national average
metric: return_rate_pct
date_range: 2025-01..2025-06
source: demo.pbix / Returns / bar chart
evidence:
- North region: 12%
- National average: 6%
method: Returns per order within 30 days.
so what: Staff the north returns desk for double volume.
"""

DERIVED_NUMBER = """# Project: derived_number

## Average order value fell 8% after the discount campaign
page: Pricing
metric: avg_order_value_egp
date_range: 2025-01..2025-06
source: demo.pbix / Pricing / KPI "AOV"
evidence:
- AOV February: 1,850 EGP
- AOV April: 1,700 EGP
method: AOV = net revenue / orders, per month.
so what: Cap the discount depth at 10%.
"""

MESSY = """# Project: messy_project

## الإنسايت
Return rate in the north is 12%, against 6% nationally.
* Page: Returns
* Metric: return_rate_pct
* date_range: 2025-01..2025-06
* source: messy.pbix / Returns / KPI

### الأدلة
* North region: 12%
* National average: 6%
"""


def run(*args):
    return subprocess.run([sys.executable, MAKE] + list(args), capture_output=True, text=True)


def write(tmp, name, text):
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def test_example_converts(tmp):
    out = os.path.join(tmp, "cards")
    result = run(EXAMPLE, "--out", out)
    if result.returncode != 0:
        return False, "exit=%d %s" % (result.returncode, result.stdout.strip()[:200])
    cards = load_cards(out)
    ids = [card.id for card in cards]
    ok = (
        ids == ["MP-001", "MP-002"]
        and all(card.project == "my_project" for card in cards)
        and all(validate_card(card).ok for card in cards)
        and cards[1].has_arabic()
        and cards[0].section("statement").startswith("Return rate in the north")
        and "method:" not in cards[0].section("statement")
    )
    return ok, "exit=0, cards=%s, arabic block on MP-002=%s" % (ids, cards[1].has_arabic() if cards else "-")


def test_check_writes_nothing(tmp):
    out = os.path.join(tmp, "check-cards")
    result = run(EXAMPLE, "--out", out, "--check")
    wrote = os.path.isdir(out) and any(os.listdir(out))
    ok = result.returncode == 0 and not wrote
    return ok, "exit=%d, wrote anything=%s" % (result.returncode, bool(wrote))


def test_dry_run_writes_nothing(tmp):
    out = os.path.join(tmp, "dry-cards")
    result = run(EXAMPLE, "--out", out, "--dry-run")
    wrote = os.path.isdir(out) and any(os.listdir(out))
    ok = result.returncode == 0 and not wrote and "MP-001" in result.stdout
    return ok, "exit=%d, wrote anything=%s" % (result.returncode, bool(wrote))


def test_arabic_drift_refused(tmp):
    source = write(tmp, "broken_arabic.md", BROKEN_ARABIC)
    out = os.path.join(tmp, "broken-arabic-cards")
    result = run(source, "--out", out)
    files = os.listdir(os.path.join(out, "broken_arabic")) if os.path.isdir(os.path.join(out, "broken_arabic")) else []
    ok = result.returncode == 1 and not files and "32000" in result.stdout
    return ok, "exit=%d, files=%s, said=%s" % (
        result.returncode, files, [line.strip() for line in result.stdout.splitlines() if "FAIL" in line][:1]
    )


def test_missing_page_refused(tmp):
    source = write(tmp, "broken_page.md", BROKEN_PAGE)
    out = os.path.join(tmp, "broken-page-cards")
    result = run(source, "--out", out)
    files = os.listdir(os.path.join(out, "broken_page")) if os.path.isdir(os.path.join(out, "broken_page")) else []
    ok = result.returncode == 1 and not files and "page" in result.stdout
    return ok, "exit=%d, files=%s" % (result.returncode, files)


def test_strict_refuses_derived_number(tmp):
    source = write(tmp, "derived_number.md", DERIVED_NUMBER)
    loose_out = os.path.join(tmp, "derived-loose")
    strict_out = os.path.join(tmp, "derived-strict")
    loose = run(source, "--out", loose_out)
    strict = run(source, "--out", strict_out, "--strict")
    loose_files = os.listdir(os.path.join(loose_out, "derived_number")) if os.path.isdir(os.path.join(loose_out, "derived_number")) else []
    strict_files = os.listdir(os.path.join(strict_out, "derived_number")) if os.path.isdir(os.path.join(strict_out, "derived_number")) else []
    ok = (
        loose.returncode == 0 and loose_files == ["DN-001.md"] and "warning" in loose.stdout
        and strict.returncode == 1 and not strict_files
    )
    return ok, "loose exit=%d files=%s, strict exit=%d files=%s" % (
        loose.returncode, loose_files, strict.returncode, strict_files
    )


def test_messy_input_read(tmp):
    source = write(tmp, "messy.md", MESSY)
    out = os.path.join(tmp, "messy-cards")
    result = run(source, "--out", out)
    folder = os.path.join(out, "messy_project")
    files = os.listdir(folder) if os.path.isdir(folder) else []
    if result.returncode != 0 or not files:
        return False, "exit=%d files=%s out=%s" % (result.returncode, files, result.stdout.strip()[:200])
    card = load_cards(out)[0]
    ok = (
        card.section("statement").startswith("Return rate in the north is 12%")
        and card.page == "Returns"
        and "not provided" in card.section("method").lower()
        and len(card.section("evidence").splitlines()) == 2
    )
    return ok, "page=%s, evidence lines=%d, placeholder method=%s" % (
        card.page, len(card.section("evidence").splitlines()), "not provided" in card.section("method").lower()
    )


def test_pipeline_answers_from_generated_cards(tmp):
    out = os.path.join(tmp, "pipeline-cards")
    result = run(EXAMPLE, "--out", out)
    if result.returncode != 0:
        return False, "conversion failed"
    rag = InsightRAG(load_cards(out), llm=get_llm("mock"))
    english = rag.ask("What is the repeat purchase rate within 90 days?", project="my_project")
    arabic = rag.ask("إيه نسبة تكرار الشراء؟", project="my_project")
    ok = (
        english.status == "answered"
        and "MP-002" in extract_citations(english.answer)
        and english.verdict is not None and english.verdict.passed
        and arabic.status == "answered"
        and arabic.answer_language == "ar"
        and "MP-002" in extract_citations(arabic.answer)
        and arabic.verdict is not None and arabic.verdict.passed
    )
    return ok, "en=%s/%s ar=%s/%s" % (
        english.status, extract_citations(english.answer), arabic.status, extract_citations(arabic.answer)
    )


CASES = [
    ("the example converts into valid cards", test_example_converts),
    ("--check validates without writing", test_check_writes_nothing),
    ("--dry-run shows the cards, writes nothing", test_dry_run_writes_nothing),
    ("an Arabic number that drifted is refused", test_arabic_drift_refused),
    ("a card with no page is refused", test_missing_page_refused),
    ("--strict refuses a Statement number missing from Evidence", test_strict_refuses_derived_number),
    ("messy input (tabs, *, Arabic labels) is still read", test_messy_input_read),
    ("the generated cards answer through the pipeline", test_pipeline_answers_from_generated_cards),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    failures = 0
    rows = []
    tmp = tempfile.mkdtemp(prefix="make-cards-tests-")
    try:
        for name, case in CASES:
            case_tmp = os.path.join(tmp, name.split()[0].strip("-"))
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
    print("\n%d/%d converter tests passed" % (len(rows) - failures, len(rows)))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
