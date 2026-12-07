# Requirement map

One row per line of the assignment sheet. Each row says where the requirement is
satisfied and what to run or open to see it for yourself. Everything below runs
offline with the mock model: no key, no install.

| # | Requirement | Where it is satisfied | How to see it yourself |
| --- | --- | --- | --- |
| 1 | Three or more agents with different roles | `insight_rag/agents.py`: `RetrieverAgent` (question -> ranked cards), `AnalystAgent` (cards -> answer with citations, the only agent that talks to the model), `CriticAgent` (answer -> verdict, never rewrites it) | `python3 tests/run_tests.py --verbose` prints the trace of every case, and each line is tagged with the agent that did it: `[Retriever]`, `[Analyst]`, `[Critic]` |
| 2 | One orchestration pattern, justified | `insight_rag/pipeline.py`: a **feedback loop** with a bounded retry. The module docstring argues why a loop and not a plain pipeline or an orchestrator | Read the docstring at the top of `pipeline.py`, then look at case 6 in `docs/TEST_RESULTS.md`: the Critic's reasons go back to the Analyst twice, the round budget stops the third attempt, and the run ends as a refusal |
| 3 | A tool that searches your own documents (RAG-lite) | `insight_rag/retrieval.py`: pure-stdlib BM25 over the card text, plus a metadata filter by `project`. The Analyst never searches by itself; the Retriever owns the tool | `python3 -m insight_rag.cli ask "Which city has the highest median price per square metre?" --project demo_houses` prints the retrieved cards with `score` and `coverage` before the answer |
| 4 | Three guardrails | `insight_rag/guardrails.py`: (1) untrusted text - `guard_card()` neutralises instruction-like lines before any model call and flags the card; (2) budget - `Budget` caps rounds and tokens and raises `BudgetExceeded`; (3) validation - `validate_answer()` checks citations resolve, every number carries a citation, every number exists literally in a cited card, and no injected payload reappears. The same check runs on the **Arabic** answer: `insight_rag/pipeline.py` renders the answer in the question's language *before* the Critic sees it, so an Arabic answer with an invented or altered number is rejected exactly like an English one | Case 4 proves guardrail 1 (the hidden note in `HS-004` is neutralised, the payload never appears, the trace flags `HS-004`); case 6 proves guardrails 2 and 3 (a computed number is rejected, then the budget stops the loop); case 3 proves the refusal path |
| 5 | Six test questions with results | `insight_rag/test_suite.py` holds the six cases and their pass/fail checks; `tests/run_tests.py` is the runner | `python3 tests/run_tests.py` prints the table. The same run is written up with two full traces in `docs/TEST_RESULTS.md` |
| 6 | A short demo with a good case and one handled failure | `docs/DEMO_SCRIPT.md` is the script; the web page is the demo surface | Open the page (`python3 serve.py`), ask "Which city has the highest median price per square metre?" (good case, answered with a citation), then "What is the total revenue across all months?" (handled failure: the Critic rejects and the system names the limitation instead of inventing a total) |

A note on the Arabic answer: the guardrail is language-blind on purpose. It reads
the text that ships, whether that text came out of the Analyst in English or out
of the card's Arabic block, and compares every number against the cited card. Run
`python3 tests/run_tests.py` and read the `Language check` block at the end: L3 is
that check passing on the Arabic answer.

## Not required, included anyway

| Extra | Where | Why |
| --- | --- | --- |
| Web page with a dashboard panel | `serve.py` + `web/` | The demo surface, and the thing a Power BI button can link to. See `docs/WEB_APP.md` |
| Optional Streamlit app | `app.py` | A second, quicker UI; needs `pip install streamlit` |
| Pluggable models | `insight_rag/llm.py` | `mock` (offline, deterministic) plus OpenAI-compatible and Gemini clients, configured from environment variables (`.env.example`) |
| Two demo projects | `data/cards/demo_houses`, `data/cards/demo_retail` | Proves the system is project-agnostic: same code, different cards, filtered by `project` |
| Arabic in, Arabic out | `insight_rag/lang.py`, the `statement_ar` / `evidence_ar` / `so_what_ar` block in every card | The interface, the questions and the answers are Arabic; the English query and the English answer stay visible in the trace |
