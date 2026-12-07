"""The three agents.

Each agent has one job, one input and one output:

* ``RetrieverAgent`` - question (+ optional project filter) -> ranked cards.
  Owns the retrieval tool; the Analyst never searches by itself.
* ``AnalystAgent``    - question + cards -> a written answer with citations.
  Owns the prompt; it is the only agent that talks to the LLM.
* ``CriticAgent``     - answer + cards -> a verdict with reasons. It never
  rewrites the answer, it only accepts or rejects it.

The pattern that wires them is a feedback loop: the Critic's reasons go back to
the Analyst as retry feedback, bounded by the budget guardrail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .cards import Card, LLMCard, extract_citations
from .guardrails import Verdict, guard_card, leak_markers, validate_answer
from .retrieval import BM25Index, SearchHit
from .llm import BaseLLM


@dataclass
class TraceStep:
    index: int
    agent: str
    action: str
    detail: str
    data: dict = field(default_factory=dict)


class Trace:
    """Ordered record of who did what. This is what the demo shows."""

    def __init__(self) -> None:
        self.steps: List[TraceStep] = []

    def add(self, agent: str, action: str, detail: str, **data) -> TraceStep:
        step = TraceStep(len(self.steps) + 1, agent, action, detail, data)
        self.steps.append(step)
        return step

    def to_dicts(self) -> List[dict]:
        return [
            {
                "step": s.index,
                "agent": s.agent,
                "action": s.action,
                "detail": s.detail,
                **s.data,
            }
            for s in self.steps
        ]

    def render(self) -> str:
        lines = []
        for s in self.steps:
            lines.append(f"{s.index:>2}. [{s.agent}] {s.action}: {s.detail}")
        return "\n".join(lines)


class RetrieverAgent:
    name = "Retriever"

    def __init__(self, index: BM25Index, k: int = 5, min_coverage: float = 0.6):
        self.index = index
        self.k = k
        self.min_coverage = min_coverage

    def run(self, question: str, project: Optional[str], trace: Trace) -> List[SearchHit]:
        hits = self.index.search(question, k=self.k, project=project)
        shown = ", ".join(f"{h.card.id}({h.score:.1f}, cov={h.coverage:.2f})" for h in hits[: self.k])
        trace.add(
            self.name,
            "search",
            f"k={self.k} project={project or 'all'} -> {shown or 'no hits'}",
            question=question,
            hits=[
                {
                    "id": h.card.id,
                    "score": round(h.score, 3),
                    "coverage": round(h.coverage, 3),
                    "relevant": h.coverage >= self.min_coverage,
                }
                for h in hits
            ],
        )
        return hits


@dataclass
class AnalystOutput:
    answer: str
    cards: List[LLMCard]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    refused: bool = False


class AnalystAgent:
    name = "Analyst"

    def __init__(self, llm: BaseLLM, min_coverage: float = 0.6):
        self.llm = llm
        self.min_coverage = min_coverage

    def select(self, hits: Sequence[SearchHit]) -> List[LLMCard]:
        """Keep only cards that actually cover the question, then sanitise them."""
        return [guard_card(h.card, h.coverage) for h in hits if h.coverage >= self.min_coverage]

    def run(
        self,
        question: str,
        hits: Sequence[SearchHit],
        trace: Trace,
        feedback: Optional[str] = None,
    ) -> AnalystOutput:
        selected = self.select(hits)
        if not selected:
            answer = (
                "I could not find this in the insight cards. None of the cards covers enough of "
                "the question to answer it, so I am not going to guess."
            )
            trace.add(
                self.name,
                "refuse",
                f"no card above coverage {self.min_coverage:.2f}",
            )
            return AnalystOutput(answer, [], 0, 0, refused=True)

        guarded = [c for c in selected if c.guard_flags]
        trace.add(
            self.name,
            "select",
            f"{len(selected)} card(s) above coverage {self.min_coverage:.2f}: "
            + ", ".join(c.id for c in selected)
            + (f" | guardrail neutralised text in: {', '.join(c.id for c in guarded)}" if guarded else ""),
            selected=[c.id for c in selected],
            guard_flags={c.id: c.guard_flags for c in guarded},
        )

        result = self.llm.answer(question, selected, feedback=feedback)
        trace.add(
            self.name,
            "write",
            f"{result.total_tokens} tokens"
            + (f" (retry with critic feedback: {feedback[:80]}...)" if feedback else ""),
            answer=result.text,
        )
        return AnalystOutput(result.text, selected, result.prompt_tokens, result.completion_tokens)


class CriticAgent:
    name = "Critic"

    def __init__(self) -> None:
        self.attempts = 0

    def run(
        self,
        answer: str,
        cards_by_id: Dict[str, Card],
        retrieved_ids: Sequence[str],
        trace: Trace,
    ) -> Verdict:
        markers: List[str] = []
        for cid in retrieved_ids:
            if cid in cards_by_id:
                markers.extend(leak_markers(cards_by_id[cid].raw))
        verdict = validate_answer(answer, retrieved_ids, cards_by_id, markers)
        cited = extract_citations(answer)
        trace.add(
            self.name,
            "verify",
            f"{'PASS' if verdict.passed else 'FAIL'} | citations={cited or 'none'} | "
            + (", ".join(f"{k}={v}" for k, v in verdict.checks.items())),
            verdict=verdict.summary(),
            reasons=verdict.reasons,
            checks=verdict.checks,
        )
        return verdict

