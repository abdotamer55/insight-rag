# Turning one dashboard page into insight cards

The system answers from cards, so the quality of the demo is the quality of the
cards. One card per **insight**, not per page and not per chart.

If you would rather write one plain `insights.md` and let a script make the card
files, `python3 tools/make_cards.py insights.md` does exactly this procedure for
you: [MAKE_CARDS.md](MAKE_CARDS.md).

## Why not one card per page

A dashboard page contains several visuals, axis labels and numbers that mean
nothing without the chart around them. A retriever that gets a whole page back
cannot tell which sentence answers the question, and the Critic cannot check a
number against "the page". An insight card is one meaning, one number set, one
recommendation. That is the right size for retrieval.

## The four sections, and what belongs in each

| Section | Question it answers | Test |
| --- | --- | --- |
| Statement | What happened? | Could a manager repeat this sentence to someone else? |
| Evidence | Which numbers prove it? | Is every number in the statement here? |
| Method | How did you compute it? | Could someone else reproduce the number from this? |
| So what | Why does it matter? | Does it tell someone to do something? |

## The procedure, page by page

1. Open one dashboard page. Write down the page name; it goes in `page`.
2. For each visual, ask: what decision does this change? If there is no answer,
   the visual is decoration, skip it.
3. For each decision-changing visual, write one card:
   - copy the exact numbers from the visual into **Evidence** (same rounding as
     the dashboard, do not re-round by hand),
   - write **Statement** from those numbers in one sentence,
   - write **Method** from your Power Query / SQL step, including filters,
   - write **So what** as the recommendation.
4. Set `metric` to the single KPI the card is about, using snake_case:
   `median_price_egp`, `price_per_sqm_egp`, `churn_rate_pct`, `aov_egp`.
5. Set `date_range` to the period the numbers cover, `YYYY-MM..YYYY-MM` or a
   single month.
6. Set `source` to `file.pbix / Page / visual name` so a human can go and check.

## How many cards is enough

Aim for 2-4 cards per dashboard page. Ten to fifteen cards is a good size for a
course demo: enough that retrieval has something to choose between, small enough
that you can read all of them in a review.

## Rules that keep the tests meaningful

- **One insight per card.** Two unrelated findings in one card make both the
  citation and the number check ambiguous.
- **Numbers verbatim.** The Critic compares numbers as strings. If the card says
  `32,500` write `32,500` in the answer, not `32.5k`.
- **Every number in Statement must be in Evidence.** Otherwise the Critic will
  (correctly) reject an answer built from the statement.
- **Keep the recommendation honest.** "So what" is your analysis, not a fact;
  the Critic only checks numbers, so this is the part where you can be wrong
  without being caught.
- **Do not paste raw data dumps.** A card is an insight, not a table export.

## The Arabic block (optional)

A card can carry an Arabic rendering of its three prose sections:

```markdown
## Statement (AR)
مدينة Cairo عندها أعلى وسيط لسعر المتر بين المدن المتابَعة: 32,500 EGP للمتر.

## Evidence (AR)
- Cairo: 32,500 EGP للمتر
- الوسيط القومي: 21,400 EGP للمتر

## So what (AR)
Cairo هي سقف السوق.
```

What the block changes:

- An Arabic question is answered in Arabic straight from the card, so the offline
  demo answers Arabic without a model key.
- The numbers are copied, not translated: the Critic requires every number in the
  Arabic answer to appear literally in the cited card, exactly as it does for the
  English answer.

What stays English inside the block, on purpose: the digits (`32,500`, `+52%`),
the units (`EGP`, `m2`), city names (`Cairo`, `New Cairo`, `6th of October`) and
the card id. Only the prose is Arabic, so the number check never has to guess.

A card without the block still works: it answers in English, and if a model key is
configured the English answer is translated back to Arabic at the end instead.

## Adding a project to the system

1. Make a folder: `data/cards/<your_project_slug>/`.
2. Drop the card `.md` files in it. Front matter is required; the four sections
   are required.
3. Run `python -m insight_rag.cli projects`. Your slug appears.
4. Ask a question with `--project <your_project_slug>`.

No code changes, no re-indexing step, no configuration file. Cards are loaded at
startup and indexed in memory.
