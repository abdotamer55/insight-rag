"""Minimal Streamlit demo.

    streamlit run app.py

Shows the whole chain for one question: retrieved cards, the answer with its
citations, the Critic's verdict and the trace of who called what.
"""

from __future__ import annotations

import os
import sys

import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from insight_rag.cards import load_cards  # noqa: E402
from insight_rag.llm import get_llm  # noqa: E402
from insight_rag.pipeline import InsightRAG  # noqa: E402

CARDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cards")

st.set_page_config(page_title="Insight RAG", page_icon="🗂️", layout="wide")

st.sidebar.header("Settings")
cards_dir = st.sidebar.text_input("Cards folder", CARDS_DIR)
provider = st.sidebar.selectbox(
    "Model provider",
    ["mock", "openai", "gemini"],
    help="mock runs fully offline with no API key. openai needs OPENAI_API_KEY, gemini needs GEMINI_API_KEY.",
)
k = st.sidebar.slider("Cards to retrieve (k)", 1, 10, 5)
min_coverage = st.sidebar.slider(
    "Minimum coverage to answer", 0.0, 1.0, 0.6, 0.05,
    help="Fraction of the question's content words a card must contain. Below it the Analyst refuses.",
)
max_rounds = st.sidebar.slider("Max critic rounds", 1, 5, 3)
max_tokens = st.sidebar.number_input("Token budget", 500, 50000, 6000, step=500)


@st.cache_resource(show_spinner=False)
def build_rag(path: str, provider_name: str, k_cards: int, coverage: float,
              rounds: int, tokens: int):
    cards = load_cards(path)
    return InsightRAG(
        cards,
        llm=get_llm(provider_name),
        k=k_cards,
        min_coverage=coverage,
        max_rounds=rounds,
        max_tokens=tokens,
    )


try:
    rag = build_rag(cards_dir, provider, k, min_coverage, max_rounds, max_tokens)
except Exception as exc:  # card schema errors, missing API key
    st.error(f"Could not load the system: {exc}")
    st.stop()

st.title("Insight RAG")
st.caption("Multi-agent retrieval over insight cards: Retriever -> Analyst -> Critic, with a bounded retry loop.")

project = st.selectbox("Project", ["all"] + rag.projects)
question = st.text_input(
    "Question",
    placeholder="e.g. Which city has the highest median price per square metre?",
)

col_a, col_b = st.columns([1, 3])
with col_a:
    ask = st.button("Ask", type="primary")
with col_b:
    st.write(f"{len(rag.cards)} cards loaded from `{cards_dir}`")

if ask and question.strip():
    result = rag.ask(question.strip(), project=None if project == "all" else project)

    status_color = {"answered": "green", "insufficient_evidence": "orange", "rejected": "red"}
    st.markdown(f"**Status:** :{status_color.get(result.status, 'grey')}[{result.status}]  "
                f"**Rounds:** {result.rounds}  **Tokens approx** {result.tokens_used}")

    st.subheader("Answer")
    st.write(result.answer)

    if result.verdict:
        st.subheader("Critic verdict")
        if result.verdict.passed:
            st.success("PASS: every number is in a cited card and every number carries a citation.")
        else:
            st.error("FAIL: " + "; ".join(result.verdict.reasons))
        st.json(result.verdict.checks)

    st.subheader("Retrieved cards")
    st.dataframe(
        [
            {
                "id": h.card.id,
                "page": h.card.page,
                "metric": h.card.metric,
                "score": round(h.score, 2),
                "coverage": round(h.coverage, 2),
                "relevant": h.coverage >= min_coverage,
            }
            for h in result.hits
        ],
        hide_index=True,
    )

    with st.expander("Trace: who called what"):
        st.code(result.trace.render(), language="text")

    with st.expander("Cards used"):
        for hit in result.hits:
            if hit.coverage >= min_coverage:
                st.markdown(f"**{hit.card.id}** - {hit.card.page} / {hit.card.metric}")
                st.markdown(f"_{hit.card.section('statement')}_")
                st.markdown(f"Source: `{hit.card.source}`")
                st.divider()

st.divider()
with st.expander("Browse all cards"):
    for card in rag.cards:
        st.markdown(f"**{card.id}** - {card.project} - {card.page} - {card.metric} - {card.date_range}")
        st.caption(card.section("statement"))
