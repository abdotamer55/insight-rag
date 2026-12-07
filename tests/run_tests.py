#!/usr/bin/env python3
"""Run the six test questions and print a pass/fail table.

    python3 tests/run_tests.py               # offline mock model
    python3 tests/run_tests.py --provider openai
    python3 tests/run_tests.py --verbose     # full trace for every case
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from insight_rag.cards import load_cards                       # noqa: E402
from insight_rag.llm import get_llm                           # noqa: E402
from insight_rag.pipeline import InsightRAG                   # noqa: E402
from insight_rag.test_suite import LANGUAGE_CHECKS, QUESTIONS, run_language_checks  # noqa: E402

CARDS_DIR = os.path.join(ROOT, "data", "cards")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default="mock")
    parser.add_argument("--cards", default=CARDS_DIR)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    cards = load_cards(args.cards)
    rag = InsightRAG(cards, llm=get_llm(args.provider))

    print(f"cards: {len(cards)} from {args.cards}")
    print(f"projects: {', '.join(rag.projects)}")
    print(f"provider: {getattr(rag.llm, 'name', args.provider)}\n")

    rows = []
    failures = 0
    for case in QUESTIONS:
        result = rag.ask(case["question"], project=case["project"])
        passed, note = case["expect"](result)
        failures += 0 if passed else 1
        rows.append((case, result, passed, note))

    header = f"{'#':<3} {'Type':<32} {'Question':<58} {'Got':<22} {'Result':<6}"
    print(header)
    print("-" * len(header))
    for case, result, passed, _note in rows:
        print(
            f"{case['n']:<3} {case['kind'][:32]:<32} {case['question'][:58]:<58} "
            f"{result.status[:22]:<22} {'PASS' if passed else 'FAIL':<6}"
        )

    print("\nDetail")
    print("------")
    for case, result, passed, note in rows:
        print(f"{case['n']}. {case['question']}")
        print(f"   expected: {case['expected']}")
        print(f"   got     : {note}")
        print(f"   answer  : {result.answer[:300]}")
        if args.verbose and result.trace:
            print("   trace   :")
            for line in result.trace.render().splitlines():
                print("     " + line)
        print()

    print(f"{len(rows) - failures}/{len(rows)} passed")

    # The language check is extra: it is not one of the six assignment cases, it
    # proves the Arabic path did not cost anything and that it is guarded too.
    print("\nLanguage check (Arabic question -> English query -> Arabic answer)")
    print("-----------------------------------------------------------------")
    language_failures = 0
    for case, result, passed, note in run_language_checks(rag):
        language_failures += 0 if passed else 1
        print(f"{case['n']}  {case['kind']:<40} {'PASS' if passed else 'FAIL'}   {note}")
        print(f"    question: {case['question']}")
        print(f"    answer  : {result.answer[:220]}")
    print(f"{len(LANGUAGE_CHECKS) - language_failures}/{len(LANGUAGE_CHECKS)} language checks passed")
    return 0 if failures == 0 and language_failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
