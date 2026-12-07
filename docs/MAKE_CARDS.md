# One `insights.md` file -> ready cards

The system answers from cards. Writing cards by hand means learning a schema
before you can ask your first question, which is the wrong order for anyone who
just wants to try this on their own dashboard. So there is one converter:

```bash
python3 tools/make_cards.py examples/insights.md
python3 serve.py
# open http://localhost:8000, pick the project, ask
```

`tools/make_cards.py` reads **one plain markdown file**, one insight after
another, and writes the cards into `data/cards/<project>/`. Every card it writes
has been read back through the same parser and validator the pipeline uses
(`insight_rag/cards.py`), so the converter and the system can never disagree
about what a valid card is. The core is still stdlib-only.

## The input format

| What | Required | Example | Becomes |
| --- | --- | --- | --- |
| `# Project: <slug>` | yes (or `--project`) | `# Project: egypt_house_prices` | the folder `data/cards/egypt_house_prices/` and the project filter |
| `## <heading>` | yes, one per insight | `## Cairo has the highest price per m2` | starts the card; the heading is the Statement |
| `statement:` | no | `statement: Cairo reaches 32,500 EGP per m2.` | replaces the heading as the Statement |
| `page:` | yes | `Cities` | front matter `page`; also the screenshot name `web/pages/<project>/cities.png` |
| `metric:` | yes | `price_per_sqm_egp` | front matter `metric` (snake_case) |
| `date_range:` | yes | `2024-01..2025-06` | front matter `date_range` |
| `source:` | yes | `houses.pbix / Cities / bar chart median price per m2` | front matter `source` |
| `evidence:` | yes | a bullet list under it | the Evidence section, one bullet per number |
| `method:` | no | `Median of price/area per listing, then aggregated.` | the Method section (a placeholder is written if missing) |
| `so what:` | no | `Cairo is the price ceiling of the market.` | the So what section (a placeholder is written if missing) |
| `id:` | no | `EH-001` | the card id; otherwise `<PREFIX>-001` upwards |
| `statement_ar:` | no | `القاهرة عندها أعلى سعر للمتر: 32,500 EGP.` | the Arabic block, answered in Arabic offline |
| `evidence_ar:` | no | bullet list | the Arabic evidence bullets |
| `so_what_ar:` | no | one line | the Arabic so-what |
| `--prefix` | no | `--prefix EH` | card ids `EH-001`, `EH-002`, ... (default: from the slug, `egypt_house_prices` -> `EHP`) |

The Arabic block is optional and all-or-nothing in practice: with
`statement_ar` + `evidence_ar` an Arabic question is answered in Arabic straight
from the card, numbers copied character for character. Without it the card
answers in English (and a real model key can translate the answer at the end).

## What the converter is forgiving about

Real notes are messy, so the reader is not a strict grammar:

- **Arabic or English labels.** `الصفحة`, `الأدلة`, `الطريقة`, `التوصية`,
  `يعني إيه`, `الانسايت` work the same as `page`, `evidence`, `method`, `so what`,
  `statement`.
- **Bullets.** `-`, `*`, `•`, `1.` all work, and a bullet in front of a label
  (`* page: Returns`) is read as the label, not as evidence.
- **Whitespace.** Tabs, indentation, and any number of blank lines are ignored.
- **Sub-headings.** `### Evidence` inside an insight switches to Evidence just
  like an `evidence:` line.
- **A short block.** An insight with only a statement and evidence is still
  written; Method and So what get a visible placeholder and a warning, because
  the card schema requires all four sections.

## What it refuses, and what it only warns about

A card is **not written** when it would fail:

| Refused | Why |
| --- | --- |
| a number in the Statement that the card does not support | it appears nowhere in Evidence, Method, So what or the front matter, and it is not a difference or a ratio of two Evidence numbers. That is a typo or an invented figure, and nobody can check an answer built on it |
| a number used more often in an Arabic section than in the English card | translation drift: `32,000` written where the English says `32,500` |
| no Evidence bullets, no Statement | the schema needs both; the pipeline would have nothing to cite |
| a missing `page`, `metric`, `date_range` or `source` | the schema needs them, and the page and source are what a reader checks the number against |
| a duplicate id, or an id that already exists on disk | the pipeline refuses duplicate ids, and an existing file is somebody's card, not a draft to overwrite |

A card **is written**, with the gap named on the line below it, when:

| Warning | Meaning |
| --- | --- |
| `number X is in the Statement but not in Evidence` | the guide asks for every statement number to be in Evidence. A derived figure ("fell 8%") often is not, so this does not block. Add `--strict` to refuse it instead |
| `Arabic block has statement_ar but no evidence_ar` | the Arabic answer will have no evidence bullets |
| `no method / no so what, a placeholder was written` | the section is missing from the file |

Exit codes: `0` everything was written (warnings allowed), `1` at least one card
was refused, `2` the input file itself could not be used (no insights, no
project, unreadable). A refused card never stops the others.

## Flags

| Flag | Effect |
| --- | --- |
| `--project <slug>` | the project, when the file has no `# Project:` line |
| `--prefix <P>` | card ids: `EH` -> `EH-001` |
| `--out <dir>` | cards root, default `data/cards`; cards go to `<out>/<project>/` |
| `--dry-run` | print what would be written, write nothing |
| `--check` | validate only, write nothing, exit `1` if a card would be refused |
| `--strict` | also refuse a Statement number that is missing from Evidence |
| `--quiet` | only failures |

## Worked before / after

Input, one block of `examples/insights.md`:

```markdown
## Retention: repeat purchase rate
page: Customers
metric: repeat_purchase_rate_pct
date_range: 2025-01..2025-06
source: sales_dashboard.pbix / Customers / funnel repeat purchase
statement: 34% of customers place a second order within 90 days.
evidence:
- Repeat purchase rate within 90 days: 34%
- First-time buyers in the period: 12,400
- Second order within 90 days: 4,216
- Customers with no second order within 90 days: 66%
method: Cohort of customers whose first order landed between January and March 2025, followed for 90 days. Guest orders matched by phone number.
so what: The 66% who never return are the cheapest growth available, so fund a second-order incentive before spending more on acquisition.
statement_ar: نسبة تكرار الشراء 34%، يعني تقريبًا واحد من كل تلاتة عملاء بيعمل طلب تاني خلال 90 يوم.
evidence_ar:
- نسبة تكرار الشراء خلال 90 يوم: 34%
- عملاء بيشتروا أول مرة في الفترة: 12,400
- طلب تاني خلال 90 يوم: 4,216
- عملاء من غير طلب تاني خلال 90 يوم: 66%
so_what_ar: الـ 66% اللي ما بيرجعوش هم أرخص نمو متاح، فابدأ بحافز على الطلب التاني قبل ما تصرف أكتر على جذب عملاء جدد.
```

Output, `data/cards/my_project/MP-002.md`:

```markdown
---
id: MP-002
project: my_project
page: Customers
metric: repeat_purchase_rate_pct
date_range: 2025-01..2025-06
source: sales_dashboard.pbix / Customers / funnel repeat purchase
---

## Statement
34% of customers place a second order within 90 days.

## Evidence
- Repeat purchase rate within 90 days: 34%
- First-time buyers in the period: 12,400
- Second order within 90 days: 4,216
- Customers with no second order within 90 days: 66%

## Method
Cohort of customers whose first order landed between January and March 2025, followed for 90 days. Guest orders matched by phone number.

## So what
The 66% who never return are the cheapest growth available, so fund a second-order incentive before spending more on acquisition.

## Statement (AR)
نسبة تكرار الشراء 34%، يعني تقريبًا واحد من كل تلاتة عملاء بيعمل طلب تاني خلال 90 يوم.

## Evidence (AR)
- نسبة تكرار الشراء خلال 90 يوم: 34%
- عملاء بيشتروا أول مرة في الفترة: 12,400
- طلب تاني خلال 90 يوم: 4,216
- عملاء من غير طلب تاني خلال 90 يوم: 66%

## So what (AR)
الـ 66% اللي ما بيرجعوش هم أرخص نمو متاح، فابدأ بحافز على الطلب التاني قبل ما تصرف أكتر على جذب عملاء جدد.
```

And the run itself:

```
$ python3 tools/make_cards.py examples/insights.md
insights.md -> project 'my_project', prefix MP, 2 insight(s)
cards go to data/cards/my_project
  OK   MP-001   Return rate in the north region is double the national average -> data/cards/my_project/MP-001.md
  OK   MP-002   34% of customers place a second order within 90 days. -> data/cards/my_project/MP-002.md
wrote 2 card(s), 0 refused
```

The tests for all of this are `python3 tests/test_make_cards.py` (8 checks: the
example converts, `--check` and `--dry-run` write nothing, an Arabic number that
drifted is refused, a missing page is refused, `--strict` refuses a statement
number missing from Evidence, messy input is read, and the generated cards answer
a real question - English and Arabic - through the pipeline with a citation the
Critic accepts).

## After the cards exist

```bash
python3 -m insight_rag.cli projects                      # your slug is there
python3 -m insight_rag.cli ask "your question" --project <slug>
python3 serve.py                                          # the page picks it up on reload
```

Dashboard screenshots go in `web/pages/<project>/<page-slug>.png` (`page_slug`
lowercases the page name and turns spaces into `_`: `Price & Margin` ->
`price_margin`). Without them the page still answers; it just shows no image next
to the answer.
