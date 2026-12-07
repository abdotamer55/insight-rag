# The web page

One HTML file and one standard-library server. No Flask, no build step, no CDN,
no internet connection, nothing to install.

```bash
python3 serve.py                     # http://localhost:8000
python3 serve.py --port 9000         # another port
python3 serve.py --provider gemini   # default model for the page
```

`serve.py` serves `web/index.html` at `/` and answers `POST /ask` by running the
real pipeline (`insight_rag.pipeline.InsightRAG`, the same code the CLI and the
tests use). Nothing is faked in the page: every answer, refusal and error you see
came out of the pipeline on that request.

## What the page shows

- **A project switcher** in the header, filled from the folders in `data/cards`,
  defaulting to the first one.
- **Suggestion chips** built from the cards: one Arabic question per dashboard
  page, worded so the offline vocabulary can map it onto the card's own words.
- **The answer** with inline citation chips, a numbers block and a so-what block
  taken from the card the answer cited.
- **The trace strip**: which agents ran (`Translate -> Retriever -> Analyst ->
  Critic`), how many tokens, and the round budget. The `trace` chip opens the full
  step list, including the internal English query, the Analyst's English answer
  and the Arabic answer that shipped.
- **The dashboard panel** on the side: the screenshot of the dashboard page the
  answer came from.

## The five states

| State | When | What you see |
| --- | --- | --- |
| idle | before the first question | the hero, the ask bar and the chips |
| loading | while `/ask` is running | a skeleton in the answer card |
| answered | the Critic passed | question bubble, answer with citation chips, numbers, so what, footer chips, trace strip, dashboard panel |
| refused | the Critic rejected every attempt, or no card covered the question | the reason in Arabic, the Critic's own reasons underneath, and the list of cards the project does have |
| error | the server or the model failed | the exception, and what to do about it (usually: pick `mock`) |

A refusal is a result, not a bug: the system says "not in the cards" instead of
inventing a number.

## The dashboard panel and its screenshots

The panel shows `web/pages/<project>/<page-slug>.png`, where `<page-slug>` is the
card's `page` lowercased with spaces turned into underscores (`Cities` ->
`cities.png`, `Price & Margin` -> `price_margin.png`).

To add a real one, export the page from Power BI (or take a screenshot) and drop
it in:

```bash
web/pages/my_project/cities.png
```

That is the whole procedure: no code change, no config. If the file is missing the
panel shows a placeholder that names the page and the exact path to save. The
images shipped with the demo projects are generated placeholders that say so in
the corner; replace them with your own Power BI screenshots.

## Deep links

The page accepts a question in the URL, which is handy for a demo or a button:

```
http://localhost:8000/?q=Which%20city%20has%20the%20highest%20median%20price%20per%20square%20metre%3F
http://localhost:8000/?q=...&project=demo_retail&provider=mock
```

## Pointing a Power BI button at it

In Power BI Desktop: **Insert > Buttons > Blank** (or any button), then in the
Format pane set **Action > Type = Web URL** and **Web URL = `http://localhost:8000`**.
Clicking the button in the report opens the page in the default browser, and the
page runs the agent on that machine.

Two things to know: a `localhost` URL only works on the machine running
`serve.py`, so the button works on your laptop and nowhere else; and a report
published to the Power BI service needs a hosted URL instead of localhost. If you
later want it online, the same `serve.py` deploys to a free host (Render or
Railway) straight from GitHub, and then you swap the button's URL for the hosted
one.

The demo order (what to click and what to say) is in `docs/DEMO_SCRIPT.md`.

## Language: Arabic question in, Arabic answer out

The chrome is Arabic, and so is the answer. Under the hood there is one extra
step, and the page shows it instead of hiding it:

```
سؤال عربي --(تحويل داخلي)--> English query --(BM25)--> cards
                                                        |
    رد عربي <--(من الكارت العربي أو من الموديل)-- English answer
```

1. `insight_rag/lang.py` detects the language. An Arabic question is turned into
   an English query before anything is searched: by the configured model when
   there is a key, and otherwise by a vocabulary table that maps the words the
   cards actually use (سعر، متر، نمو، إيجار، دقة، عدد الوحدات، أسماء المدن،
   الشهور) onto their English tokens.
2. The answer is rendered back in Arabic. If the cited card has the optional
   Arabic block, the Arabic answer is built from the card itself, so the numbers
   are copied character for character. If it has no Arabic block and a model key
   is configured, the English answer is translated with the numbers and the
   `[CARD-ID]` citations locked. With neither, the answer stays English and says
   why.
3. The Critic validates whatever ships, so the Arabic answer is checked for
   citations that resolve and numbers that exist literally in the cited card.

The page shows this: a line under the answer names the English query that was
searched, and the `trace` panel carries the internal English query and the
Analyst's English answer. Add `&trace=1` to the URL to open that panel on load.
`assets/ui-arabic-answered.png` is the Arabic answered state and
`assets/ui-arabic-trace.png` is the same state with that panel open.

## Notes and limits

- The offline vocabulary is a bridge over dashboard vocabulary, not a translator:
  an unusual Arabic phrasing can miss a card that a model key would have found.
  With `OPENAI_API_KEY` or `GEMINI_API_KEY` the translation is real.
- The answer bubble shows the claim sentences; the `Evidence:` and `So what:`
  sentences the mock model appends are rendered in their own blocks from the
  card, and the untouched text is in the `trace` panel.
- No authentication and no hosting on purpose: it binds `127.0.0.1` and is meant
  to run on your own machine.
