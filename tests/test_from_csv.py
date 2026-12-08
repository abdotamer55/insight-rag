#!/usr/bin/env python3
"""Tests for tools/from_csv.py, the CSV -> cards tool.

    python3 tests/test_from_csv.py            # table of results
    python3 tests/test_from_csv.py --verbose  # plus the tool's own output

What is checked: a CSV with a date column produces a growth card and a group
card that the project's own validator accepts; a CSV with a written insight
column uses that text verbatim as the Statement (English header and Arabic
header); an insight column that is present but empty falls back to the numbers;
an insight whose number the row does not support is refused, not written; and a
second run never overwrites the cards of the first.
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

from insight_rag.cards import load_cards  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "from_csv.py")

SALES = """month,region,revenue,orders
2025-01,North,1000,10
2025-01,South,500,5
2025-02,North,1200,12
2025-02,South,600,6
2025-03,North,1500,15
2025-03,South,300,3
2025-04,North,1800,18
2025-04,South,400,4
"""

WRITTEN = """city,price,insight
New Cairo,6500000,"New Cairo sells at 6,500,000, the highest asking price in the file."
Giza,3000000,
"""

WRITTEN_AR = """city,price,الشرح
New Cairo,6500000,"القاهرة الجديدة عندها أعلى سعر طلب: 6,500,000."
Giza,3000000,
"""

EMPTY_COLUMN = """city,price,insight
New Cairo,6500000,
Giza,3000000,
6th of October,1500000,
"""

VARIANTS = """type,price
Stand Alone Villa,9000000
Standalone Villa,8000000
stand-alone villa,8500000
Apartment,1500000
apartment,1600000
Villa,5000000
Villa,5200000
"""

UNSUPPORTED = """city,price,insight
New Cairo,6500000,"New Cairo sells at 6,500,000, four times Giza at 1,625,000."
Giza,3000000,
"""


def write(path: str, text: str) -> str:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def run(args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True)


def cards_in(folder: str):
    return load_cards(folder) if os.path.isdir(folder) else []


def test_numbers_mode(tmp: str):
    csv_path = write(os.path.join(tmp, "sales.csv"), SALES)
    out = os.path.join(tmp, "cards")
    result = run([csv_path, "--project", "sales", "--prefix", "SL", "--out", out,
                  "--min-group", "2", "--max-cards", "6"])
    cards = cards_in(os.path.join(out, "sales"))
    if result.returncode != 0:
        return False, "exit %d: %s" % (result.returncode, result.stdout.strip().splitlines()[-1:])
    if len(cards) < 2:
        return False, "only %d card(s) written" % len(cards)
    text = "\n".join(card.section("statement") for card in cards)
    if "rose" not in text or "highest" not in text:
        return False, "no growth card and no group card: %r" % text[:120]
    growth = [card for card in cards if "rose" in card.section("statement")]
    if not growth:
        return False, "growth card missing"
    statement = growth[0].section("statement")
    if "1,500" not in statement or "2,200" not in statement:
        return False, "growth card has the wrong numbers: %s" % statement
    if "Not generated" not in growth[0].section("so_what"):
        return False, "So what was filled in by the tool"
    return True, "%d cards, growth: %s" % (len(cards), statement[:58])


def test_explanation_verbatim(tmp: str):
    csv_path = write(os.path.join(tmp, "written.csv"), WRITTEN)
    out = os.path.join(tmp, "cards")
    result = run([csv_path, "--project", "written", "--out", out])
    cards = cards_in(os.path.join(out, "written"))
    if result.returncode != 0 or len(cards) != 1:
        return False, "expected 1 card, got %d (exit %d)" % (len(cards), result.returncode)
    expected = "New Cairo sells at 6,500,000, the highest asking price in the file."
    if cards[0].section("statement") != expected:
        return False, "Statement is not verbatim: %r" % cards[0].section("statement")
    if "6,500,000" not in cards[0].section("evidence"):
        return False, "Evidence does not carry the row values"
    if cards[0].project != "written":
        return False, "wrong project %r" % cards[0].project
    return True, "Statement copied verbatim, evidence from the row"


def test_arabic_header(tmp: str):
    csv_path = write(os.path.join(tmp, "arabic.csv"), WRITTEN_AR)
    out = os.path.join(tmp, "cards")
    result = run([csv_path, "--project", "arabic", "--out", out])
    cards = cards_in(os.path.join(out, "arabic"))
    if result.returncode != 0 or len(cards) != 1:
        return False, "expected 1 card, got %d (exit %d)" % (len(cards), result.returncode)
    if not cards[0].section("statement").startswith("القاهرة الجديدة"):
        return False, "the Arabic column was not read as the insight column"
    return True, "Arabic header recognised, text copied verbatim"


def test_empty_column_falls_back(tmp: str):
    csv_path = write(os.path.join(tmp, "empty.csv"), EMPTY_COLUMN)
    out = os.path.join(tmp, "cards")
    result = run([csv_path, "--project", "empty", "--out", out, "--min-group", "2"])
    cards = cards_in(os.path.join(out, "empty"))
    if result.returncode != 0 or not cards:
        return False, "no fallback card written (exit %d)" % result.returncode
    if "falling back" not in result.stdout:
        return False, "the fallback was not reported"
    if not any("6,500,000" in card.section("statement") for card in cards):
        return False, "fallback card does not mention the price"
    return True, "%d computed card(s) after the empty insight column" % len(cards)


def test_unsupported_number_refused(tmp: str):
    csv_path = write(os.path.join(tmp, "bad.csv"), UNSUPPORTED)
    out = os.path.join(tmp, "cards")
    result = run([csv_path, "--project", "bad", "--out", out])
    cards = cards_in(os.path.join(out, "bad"))
    if result.returncode != 1:
        return False, "expected exit 1, got %d" % result.returncode
    if cards:
        return False, "a card with an unsupported number was written anyway"
    if "1,625,000" not in result.stdout and "1625000" not in result.stdout:
        return False, "the refusal does not name the number: %s" % result.stdout.strip()[-160:]
    return True, "refused, nothing written, the number is named"


def test_second_run_keeps_first(tmp: str):
    csv_path = write(os.path.join(tmp, "sales.csv"), SALES)
    out = os.path.join(tmp, "cards")
    args = [csv_path, "--project", "twice", "--out", out, "--min-group", "2", "--max-cards", "2"]
    first = run(args)
    before = len(cards_in(os.path.join(out, "twice")))
    second = run(args)
    after = len(cards_in(os.path.join(out, "twice")))
    if first.returncode != 0 or second.returncode != 0:
        return False, "a run failed: %d then %d" % (first.returncode, second.returncode)
    if before == 0 or after <= before:
        return False, "the second run did not continue the numbering (%d -> %d)" % (before, after)
    return True, "%d then %d cards, nothing overwritten" % (before, after)


def test_spellings_merged(tmp: str):
    csv_path = write(os.path.join(tmp, "variants.csv"), VARIANTS)
    out = os.path.join(tmp, "cards")
    result = run([csv_path, "--project", "variants", "--out", out,
                  "--min-group", "2", "--max-cards", "1"])
    cards = cards_in(os.path.join(out, "variants"))
    if result.returncode != 0 or not cards:
        return False, "no card written (exit %d)" % result.returncode
    card = cards[0]
    if "highest in Stand Alone Villa" not in card.section("statement"):
        return False, "the merged group is not the top one: %s" % card.section("statement")
    expected = ("3 spellings merged into one group: Stand Alone Villa, "
                "Standalone Villa, stand-alone villa")
    if expected not in card.section("method"):
        return False, "Method does not name the merge: %s" % card.section("method")
    if "across 3 rows" not in card.section("evidence"):
        return False, "the three spellings were not counted as one group: %s" % card.section("evidence")

    raw_out = os.path.join(tmp, "raw")
    raw = run([csv_path, "--project", "variants_raw", "--out", raw_out,
               "--min-group", "1", "--max-cards", "1", "--no-normalize"])
    raw_cards = cards_in(os.path.join(raw_out, "variants_raw"))
    if raw.returncode != 0 or not raw_cards:
        return False, "raw mode wrote nothing (exit %d)" % raw.returncode
    if "no normalization" not in raw_cards[0].section("method"):
        return False, "raw mode is not stated in the Method"
    if "across 1 row" not in raw_cards[0].section("evidence"):
        return False, "raw mode still merged the spellings: %s" % raw_cards[0].section("evidence")
    return True, "3 spellings -> one group of 3 rows; --no-normalize keeps them apart"


CASES = [
    ("numbers mode writes growth and group cards", test_numbers_mode),
    ("a written insight column is copied verbatim", test_explanation_verbatim),
    ("an Arabic insight header is recognised", test_arabic_header),
    ("an empty insight column falls back to the numbers", test_empty_column_falls_back),
    ("an unsupported number in the insight is refused", test_unsupported_number_refused),
    ("a second run continues the ids", test_second_run_keeps_first),
    ("near-duplicate spellings are merged, --no-normalize keeps them", test_spellings_merged),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    failures = 0
    rows = []
    tmp = tempfile.mkdtemp(prefix="from-csv-tests-")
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
    print("\n%d/%d from_csv tests passed" % (len(rows) - failures, len(rows)))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
