"""The orchestration pattern: a bounded feedback loop.

    Retriever -> Analyst -> Critic
                   ^          |
                   +----------+   (only while the budget allows)

Chosen over a plain pipeline because the Critic can send a rejected answer back
with reasons, which is what makes the number/citation guardrail useful. Chosen
over an orchestrator because the steps never change: every question goes
through the same three agents, so a router would add a model call and a failure
mode for nothing. The loop is bounded by the budget guardrail so a model that
keeps failing cannot run forever.

Language sits around the loop, not inside it: an Arabic question is turned into
an English query before the Retriever sees it, and the Analyst's English answer
is rendered in Arabic before the Critic sees it. The Critic therefore always
validates the text that actually ships, in whichever language that is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .agents import AnalystAgent, CriticAgent, RetrieverAgent, Trace
from .cards import Card
from .guardrails import Budget, BudgetExceeded, Verdict
from .lang import (
    AR,
    EN,
    LIMITATION_AR_EN,
    QueryTranslation,
    detect_language,
    refusal_not_found,
    refusal_rejected,
    render_answer,
    to_english_query,
)
from .llm import AGGREGATION_RE, BaseLLM, get_llm
from .retrieval import BM25Index, SearchHit

LIMITATION_TEXT = LIMITATION_AR_EN


@dataclass
class PipelineResult:
    question: str
    project: Optional[str]
    status: str  # answered | insufficient_evidence | rejected
    answer: str
    verdict: Optional[Verdict]
    hits: List[SearchHit] = field(default_factory=list)
    trace: Optional[Trace] = None
    rounds: int = 0
    tokens_used: int = 0
    limitation: Optional[str] = None
    # -- language -------------------------------------------------------
    question_language: str = EN
    answer_language: str = EN
    internal_query: str = ""      # the English query the Retriever actually ran
    internal_answer: str = ""     # the Analyst's English answer, before rendering
    language_mode: str = ""       # passthrough | dictionary | model | cards_ar | fallback_en
    language_note: str = ""

    @property
    def cited(self) -> List[str]:
        from .cards import extract_citations

        return extract_citations(self.answer)


class InsightRAG:
    """Facade: build once from a folder of cards, then ask questions."""

    def __init__(
        self,
        cards: Sequence[Card],
        llm: Optional[BaseLLM] = None,
        k: int = 5,
        min_coverage: float = 0.6,
        max_rounds: int = 3,
        max_tokens: int = 6000,
    ):
        self.cards: List[Card] = list(cards)
        self.cards_by_id: Dict[str, Card] = {c.id: c for c in cards}
        self.index = BM25Index(cards)
        self.llm = llm or get_llm("mock")
        self.retriever = RetrieverAgent(self.index, k=k, min_coverage=min_coverage)
        self.analyst = AnalystAgent(self.llm, min_coverage=min_coverage)
        self.critic = CriticAgent()
        self.min_coverage = min_coverage
        self.max_rounds = max_rounds
        self.max_tokens = max_tokens

    @property
    def projects(self) -> List[str]:
        return self.index.projects()

    def coverage(self, project: str) -> List[dict]:
        """What a project's cards can answer: pages and metrics, for refusals."""
        rows = []
        for card in self.cards:
            if card.project == project:
                rows.append({"id": card.id, "page": card.page, "metric": card.metric})
        return rows

    # -- the language step ----------------------------------------------
    def english_query(self, question: str) -> QueryTranslation:
        """What the Retriever and the Analyst will see for this question."""
        if detect_language(question) != AR:
            return QueryTranslation(question, "passthrough")
        return to_english_query(question, self.llm)

    def ask(
        self,
        question: str,
        project: Optional[str] = None,
        answer_language: Optional[str] = None,
    ) -> PipelineResult:
        trace = Trace()
        budget = Budget(max_rounds=self.max_rounds, max_tokens=self.max_tokens)

        question_language = detect_language(question)
        answer_language = (answer_language or question_language).lower()
        translation = self.english_query(question)
        query = translation.query

        trace.add(
            "System",
            "start",
            f"provider={getattr(self.llm, 'name', 'unknown')} project={project or 'all'} "
            f"language={question_language}->{answer_language} "
            f"max_rounds={self.max_rounds} max_tokens={self.max_tokens}",
        )
        if question_language == AR:
            # The internal step, on the record: this is the query that was searched.
            trace.add(
                "System",
                "translate",
                f"Arabic question -> English query ({translation.mode}): {query}",
                internal_query=query,
                mode=translation.mode,
                note=translation.note,
            )

        hits = self.retriever.run(query, project, trace)
        retrieved_ids = [h.card.id for h in hits]

        # Guardrail: the Analyst refuses before any model call when nothing is relevant.
        if not self.analyst.select(hits):
            available = self.coverage(project) if project else []
            answer = refusal_not_found(answer_language, available)
            trace.add("System", "finish", "status=insufficient_evidence")
            return PipelineResult(
                question=question,
                project=project,
                status="insufficient_evidence",
                answer=answer,
                verdict=None,
                hits=hits,
                trace=trace,
                limitation="not_in_documents",
                question_language=question_language,
                answer_language=answer_language,
                internal_query=query,
                internal_answer="",
                language_mode=translation.mode,
            )

        # Aggregation intent is decided once, from the question as asked and from
        # the English query, and it rules out rendering the answer from the card:
        # that would answer a "total" question with the card's statement instead
        # of failing honestly.
        aggregation = bool(AGGREGATION_RE.search(question)) or bool(AGGREGATION_RE.search(query))

        feedback: Optional[str] = None
        last_answer = ""
        last_verdict: Optional[Verdict] = None
        last_rendered = None
        last_english = ""

        while True:
            try:
                budget.start_round()
            except BudgetExceeded as exc:
                trace.add("System", "budget", f"hard stop: {exc}")
                break

            out = self.analyst.run(query, hits, trace, feedback=feedback)
            last_english = out.answer

            # Render in the question's language *before* validation, so the Critic
            # checks the Arabic text too, not only the English one behind it.
            rendered = render_answer(
                answer_language,
                out.answer,
                self.cards_by_id,
                self.llm,
                allow_cards=not aggregation,
            )
            last_rendered = rendered
            if answer_language != EN:
                trace.add(
                    "System",
                    "language",
                    f"answer rendered in {rendered.language} ({rendered.mode})",
                    english_answer=out.answer,
                    rendered=rendered.text,
                    mode=rendered.mode,
                    note=rendered.note,
                )
            last_answer = rendered.text

            try:
                budget.spend(out.prompt_tokens, out.completion_tokens)
            except BudgetExceeded as exc:
                trace.add("System", "budget", f"hard stop after spending: {exc}")
                break

            last_verdict = self.critic.run(last_answer, self.cards_by_id, retrieved_ids, trace)
            if last_verdict.passed:
                trace.add("System", "finish", f"status=answered in {budget.rounds_used} round(s)")
                return PipelineResult(
                    question=question,
                    project=project,
                    status="answered",
                    answer=last_answer,
                    verdict=last_verdict,
                    hits=hits,
                    trace=trace,
                    rounds=budget.rounds_used,
                    tokens_used=budget.tokens_used,
                    question_language=question_language,
                    answer_language=rendered.language,
                    internal_query=query,
                    internal_answer=last_english,
                    language_mode=rendered.mode,
                    language_note=rendered.note,
                )

            feedback = "; ".join(last_verdict.reasons)
            if budget.rounds_used >= budget.max_rounds:
                trace.add(
                    "System",
                    "budget",
                    f"round budget exhausted after {budget.rounds_used} rejected attempt(s)",
                )
                break

        # Rejected: never ship an unverified answer.
        reasons = list(last_verdict.reasons) if last_verdict else ["no verified answer"]
        answer = refusal_rejected(answer_language, reasons, aggregation)
        trace.add("System", "finish", "status=rejected")
        return PipelineResult(
            question=question,
            project=project,
            status="rejected",
            answer=answer,
            verdict=last_verdict,
            hits=hits,
            trace=trace,
            rounds=budget.rounds_used,
            tokens_used=budget.tokens_used,
            limitation="aggregation_not_supported" if aggregation else "unverified_answer",
            question_language=question_language,
            answer_language=answer_language,
            internal_query=query,
            internal_answer=last_english,
            language_mode=(last_rendered.mode if last_rendered else translation.mode),
        )
