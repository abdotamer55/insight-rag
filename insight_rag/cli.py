"""Command line interface.

    python -m insight_rag.cli projects
    python -m insight_rag.cli cards --project demo_houses
    python -m insight_rag.cli ask "Which city has the highest price per m2?" --project demo_houses
    python -m insight_rag.cli ask "..." --provider openai     # needs OPENAI_API_KEY
    python -m insight_rag.cli ask "إيه أعلى سعر للمتر في القاهرة؟"   # answers in Arabic
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from .cards import CardError, load_cards
from .llm import get_llm
from .pipeline import InsightRAG

DEFAULT_CARDS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "cards")


def build(cards_dir: str, provider: str, k: int, min_coverage: float,
          max_rounds: int, max_tokens: int) -> InsightRAG:
    cards = load_cards(cards_dir)
    if not cards:
        raise SystemExit(f"no cards found under {cards_dir}")
    return InsightRAG(
        cards,
        llm=get_llm(provider),
        k=k,
        min_coverage=min_coverage,
        max_rounds=max_rounds,
        max_tokens=max_tokens,
    )


def print_result(result, show_trace: bool = True) -> None:
    print("=" * 78)
    print(f"QUESTION: {result.question}")
    if result.internal_query and result.internal_query != result.question:
        print(f"INTERNAL: {result.internal_query}")
        print("          (the English query the Retriever actually searched)")
    print(f"PROJECT : {result.project or 'all'}")
    print(f"STATUS  : {result.status}   rounds={result.rounds}  tokens~{result.tokens_used}"
          f"  lang={result.answer_language}")
    print("-" * 78)
    print("RETRIEVED:")
    for hit in result.hits:
        flag = "relevant" if hit.coverage >= 0.6 else "below threshold"
        print(f"  {hit.card.id:<8} score={hit.score:5.2f} coverage={hit.coverage:4.2f} "
              f"[{flag}] {hit.card.page} / {hit.card.metric}")
    print("-" * 78)
    print("ANSWER:")
    print(result.answer)
    if result.internal_answer and result.answer_language != "en":
        print("-" * 78)
        print("ANSWER (EN, before rendering):")
        print(result.internal_answer)
    if result.language_note:
        print("-" * 78)
        print(f"LANGUAGE: {result.language_note}")
    if result.verdict:
        print("-" * 78)
        print(f"CRITIC  : {result.verdict.summary()}")
    if show_trace and result.trace:
        print("-" * 78)
        print("TRACE:")
        print(result.trace.render())
    print("=" * 78)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="insight_rag", description="Multi-agent RAG over insight cards")
    parser.add_argument("--cards", default=DEFAULT_CARDS, help="folder with insight card markdown files")
    parser.add_argument("--provider", default="mock", help="mock | openai | gemini")
    parser.add_argument("--k", type=int, default=5, help="cards to retrieve")
    parser.add_argument("--min-coverage", type=float, default=0.6,
                        help="fraction of the question's content words a card must contain")
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=6000)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("projects", help="list projects found in the card folder")

    p_cards = sub.add_parser("cards", help="list cards")
    p_cards.add_argument("--project")

    p_ask = sub.add_parser("ask", help="ask a question")
    p_ask.add_argument("question")
    p_ask.add_argument("--project")
    p_ask.add_argument("--no-trace", action="store_true")
    p_ask.add_argument("--lang", choices=["ar", "en"],
                       help="answer language; default: the language the question was asked in")

    args = parser.parse_args(argv)

    try:
        rag = build(args.cards, args.provider, args.k, args.min_coverage, args.max_rounds, args.max_tokens)
    except CardError as exc:
        print(f"card error: {exc}", file=sys.stderr)
        return 2

    if args.command == "projects":
        for project in rag.projects:
            count = sum(1 for c in rag.cards if c.project == project)
            print(f"{project}  ({count} cards)")
        return 0

    if args.command == "cards":
        for card in rag.cards:
            if args.project and card.project != args.project:
                continue
            print(f"{card.id:<8} {card.project:<12} {card.page:<12} {card.metric:<28} {card.source}")
        return 0

    result = rag.ask(args.question, project=args.project, answer_language=args.lang)
    print_result(result, show_trace=not args.no_trace)
    return 0 if result.status == "answered" else 1


if __name__ == "__main__":
    raise SystemExit(main())
