# Tally: multi-agent retrieval over insight cards

The project is called **Tally**, from the tally you keep by hand: the system
answers from the numbers you counted and wrote down, and from nothing else.

It is a small system that answers questions about a data-analysis project from
**insight cards** you wrote yourself, with citations, and refuses when the cards
do not cover the question. Point it at a folder of cards and it answers from
those. No vector database, no external service, no API key: the core is pure
Python 3.10+ standard library.

Ask it in Arabic and it answers in Arabic: the question is turned into an English
query internally (that is the step the trace shows), the search runs on the cards,
and the answer comes back rendered in Arabic with the numbers copied, not
translated.

It was built for the Data Mining course project. Requirement by requirement, with
where to see each one: **[docs/REQUIREMENTS_MAP.md](docs/REQUIREMENTS_MAP.md)**.

![The pipeline: question -> Retriever -> Analyst -> Critic, with a bounded retry loop](assets/pipeline.png)

## Quickstart

Three commands, no key, no install:

```bash
cd insight-rag
python3 tests/run_tests.py     # the six test questions, pass/fail table
python3 serve.py               # the page on http://localhost:8000
```

The first command proves the system works; the second opens the demo page. If you
would rather stay in the terminal:

```bash
python3 -m insight_rag.cli ask "Which city has the highest median price per square metre?" --project demo_houses
```

That prints the retrieved cards with their scores, the answer with its citations,
the Critic's verdict and the full trace of who did what.

## Use this on your own project

One command makes the folders and a starter file for a new project:

```bash
python3 tools/new_project.py cars     # data/cards/cars/_insights.md + web/pages/cars/
```

Fill that file in, then one plain markdown file in, ready cards out, then ask:

```bash
python3 tools/make_cards.py data/cards/cars/_insights.md   # -> CAR-001.md, CAR-002.md ...
python3 serve.py                                           # http://localhost:8000
# open the page, pick your project, ask a question
```

Starting on your own machine for the first time? [LOCAL_START.md](LOCAL_START.md)
is the same path in Arabic, step by step, including how many files a new dataset
adds (none of the existing ones change).

`examples/insights.md` is the file to copy: `# Project: <slug>` at the top, one
`## ` heading per insight, then `page:`, `metric:`, `evidence:` bullets, `method:`
and `so what:`, plus the optional Arabic block. Every card is read back through
the same parser and validator the pipeline uses, so a card that would fail is
reported and not written. The format, the rules, and a worked before/after:
[docs/MAKE_CARDS.md](docs/MAKE_CARDS.md).

## The page

![The Tally page: a question and its answer in one thread](assets/ui-answered.png)

The page is a chat thread. Your question sits on the right, the answer on the left
with its citation chips, the numbers and the so-what taken from the card that
answered, and the dashboard page that answer came from one click below it. Every
answer keeps the card IDs it was built from, so the card that answered is never
hidden.

The thread is saved on the server, one thread per project, in
`data/chat_history.json`: reload the page, open it in another browser, or stop and
start `serve.py`, and the same conversation comes back. **محادثة جديدة** starts a
clean one.

The page is set in the Cairo font, bundled in `web/static/fonts/` and served by
`serve.py` itself, so it renders the same with the network off.

Ask in Arabic and the whole card comes back Arabic:

![The same page answering an Arabic question](assets/ui-arabic-answered.png)

The `trace` row under the answer names the English query the system actually
searched (`Cairo highest price what`), and `assets/ui-arabic-trace.png` shows it
open, with that internal query and the English answer the Analyst wrote before the
Arabic one was rendered. `python3 serve.py` is all it takes; see
[docs/WEB_APP.md](docs/WEB_APP.md) for the states, the dashboard screenshots and
how to point a Power BI button at it.

## How it works

Three agents with one job each, wired as a **feedback loop**:

| Agent | Input -> output | Owns |
| --- | --- | --- |
| Retriever | question -> ranked cards | the retrieval tool (BM25 + project filter) |
| Analyst | cards -> answer with citations | the prompt; the only agent that talks to the model |
| Critic | answer -> verdict with reasons | validation; it never rewrites the answer |

When the Critic rejects, its reasons go back to the Analyst for another attempt,
bounded by a round and token budget. After the last attempt the system refuses and
says why, instead of shipping an unverified answer. The argument for a loop over a
plain pipeline or an orchestrator is in the docstring of
`insight_rag/pipeline.py`.

Language sits around that loop, not inside it. `insight_rag/lang.py` turns an
Arabic question into an English query before the Retriever runs, and renders the
Analyst's English answer in Arabic before the Critic checks it, so the guardrail
validates the text that actually ships. The internal English query and the English
answer stay in the trace.

Three guardrails run at the three places where things actually go wrong:

1. **Untrusted text** at retrieval: card content is data, never instructions.
   Instruction-like lines are neutralised before any model call, and the card is
   flagged in the trace.
2. **Budget** on the loop: rounds and tokens are capped, and going past either one
   stops the run.
3. **Validation** inside the Critic: every citation must resolve to a retrieved
   card, every sentence with a number must carry a citation, every number must
   appear literally in a cited card, and no injected payload may come back out.

## Repo layout

```
insight-rag/
├── README.md
├── LOCAL_START.md            the same steps in Arabic, for a first local run
├── serve.py                  the page's server: stdlib http.server, no framework
├── app.py                    optional Streamlit UI
├── requirements.txt          nothing for the core; streamlit for app.py only
├── .env.example              optional model keys, never committed
├── .gitignore
├── assets/                   pipeline diagram and page screenshots
├── examples/
│   └── insights.md           one plain file -> cards, the copy-me template
├── tools/
│   ├── new_project.py        one command: a new project's folders + starter insights.md
│   └── make_cards.py         insights.md -> data/cards/<project>/<ID>.md
├── data/
│   └── cards/                one folder per project, one markdown file per insight
│       ├── demo_houses/      HS-001 .. HS-006
│       ├── demo_retail/      RT-001 .. RT-005
│       └── README.md
├── docs/
│   ├── REQUIREMENTS_MAP.md   the assignment sheet, line by line
│   ├── TEST_RESULTS.md       the six tests, real output, two full traces
│   ├── WEB_APP.md            the page, the dashboard panel, the Power BI button
│   ├── DEMO_SCRIPT.md        what to show and say
│   ├── GUIDE_MAKING_CARDS.md how to turn one dashboard page into cards
│   ├── MAKE_CARDS.md         one insights.md -> cards: format, rules, before/after
│   ├── QUICKSTART_AR.md      the quickstart in Arabic
│   └── cards_template.md     copy this to start a new card
├── insight_rag/
│   ├── agents.py             Retriever, Analyst, Critic
│   ├── cards.py              card schema, parsing, validation
│   ├── cli.py                projects / cards / ask
│   ├── guardrails.py         untrusted text, budget, validation
│   ├── lang.py               detect Arabic, English query in, Arabic answer out
│   ├── llm.py                mock (offline) / OpenAI-compatible / Gemini
│   ├── pipeline.py           the bounded feedback loop
│   ├── retrieval.py          BM25 + project metadata filter (the RAG-lite tool)
│   └── test_suite.py         the six cases and their pass/fail checks
├── tests/
│   ├── run_tests.py          the six test questions plus the language check
│   ├── test_make_cards.py    the converter: converts, refuses, answers
│   └── test_new_project.py   the scaffolder: creates, refuses, stays isolated
└── web/
    ├── index.html            the page: one file, no CDN, no external fonts
    ├── static/fonts/         Cairo bundled as two woff2 files, served locally
    └── pages/                dashboard screenshots, one folder per project
        ├── demo_houses/
        └── demo_retail/
```

## Adding your own project (no code change)

```bash
python3 tools/new_project.py my_project                      # folders + starter insights.md
# fill in data/cards/my_project/_insights.md, then:
python3 tools/make_cards.py data/cards/my_project/_insights.md
python3 -m insight_rag.cli projects                          # my_project appears
python3 -m insight_rag.cli ask "your question" --project my_project
```

Nothing else changes: no code, no config, no existing file. The scaffolder refuses
a slug that already has cards or a pages folder, so it never overwrites a project.
If you would rather write the cards by hand, `docs/cards_template.md` is the shape
and `data/cards/my_project/MY-001.md` the place.

The loader enforces the schema (`insight_rag/cards.py`): front matter with `id`,
`project`, `page`, `metric`, `date_range`, `source`; sections `Statement`,
`Evidence`, `Method`, `So what`; unique ids. Three optional sections,
`Statement (AR)`, `Evidence (AR)` and `So what (AR)`, carry the same insight in
Arabic and are what makes an Arabic question answerable offline. Numbers, units
and city names stay identical between the two languages. Files starting with `_` and
`README.md` are ignored, so you can keep notes next to the cards. The page picks
the project up on reload, and its suggestion chips come from the new cards.

`docs/GUIDE_MAKING_CARDS.md` is the procedure for turning one dashboard page into
cards, including what makes a card answerable. If you would rather write one
plain file than card files, `python3 tools/make_cards.py insights.md` converts it
for you: see [docs/MAKE_CARDS.md](docs/MAKE_CARDS.md).

## Known limitation: aggregation

A question like "what is the total revenue across all months?" cannot be answered
from the five cards a retriever hands over, so the system refuses instead of
adding numbers up. That is deliberate, and it is the handled failure in the demo.
The fix is a second tool: a compute tool (pandas or SQL) over the raw data that
the Analyst can call for aggregation questions, with the same citation rule
applied to its query and its result.

Two smaller knobs worth knowing:

- **BM25, not embeddings.** Keyword matching is enough for 10-50 cards and keeps
  the project dependency-free. Past a few hundred cards, add embeddings and keep
  BM25 as the fallback.
- **The coverage threshold is a knob, not a truth.** `--min-coverage 0.6` means "a
  card must contain 60% of the question's content words". Too high and the system
  refuses good questions; too low and it answers from weak matches.

## Optional: a real model

The mock model is deterministic and offline, which is what the tests and the demo
use. For real prose, point the system at a model with environment variables:

```bash
export OPENAI_API_KEY=...            # any OpenAI-compatible endpoint
export OPENAI_BASE_URL=https://api.openai.com/v1
export OPENAI_MODEL=gpt-4o-mini
python3 tests/run_tests.py --provider openai

export GEMINI_API_KEY=...            # or Gemini
python3 -m insight_rag.cli ask "..." --provider gemini
```

`.env.example` lists every variable. No key belongs in the repo: the code reads
the environment, and `.env` is git-ignored. With a real model the Critic earns its
keep, because models compute, round and drift off the cards, and the guardrail
catches exactly that.

## Docs

| Doc | What is in it |
| --- | --- |
| [docs/REQUIREMENTS_MAP.md](docs/REQUIREMENTS_MAP.md) | the assignment sheet line by line, where each requirement lives, how to see it |
| [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) | the six tests with real output and two full traces |
| [docs/WEB_APP.md](docs/WEB_APP.md) | the page, its five states, dashboard screenshots, the Power BI button |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | the demo, in order, with what to say |
| [docs/GUIDE_MAKING_CARDS.md](docs/GUIDE_MAKING_CARDS.md) | dashboard page -> cards, step by step |
| [docs/MAKE_CARDS.md](docs/MAKE_CARDS.md) | one `insights.md` -> cards: the format, the rules, a worked before/after |
| [docs/QUICKSTART_AR.md](docs/QUICKSTART_AR.md) | the quickstart in Arabic |

## Demo data warning

Everything under `data/cards/demo_houses` and `data/cards/demo_retail` is
**invented sample data**. The two projects do not exist. They are shaped like a
real dashboard project on purpose (pages, KPIs, city comparisons, date ranges,
recommendations) so that replacing them with real cards is a copy-and-edit job,
and so that the project-agnostic claim is testable: same code, two card sets,
filtered by `project`. The dashboard images in `web/pages/` are generated
placeholders that say so in the corner; replace them with real screenshots.
