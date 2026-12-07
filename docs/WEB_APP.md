# The Tally page

One HTML file and one standard-library server. No Flask, no build step, no CDN,
no internet connection, nothing to install. Even the font is in the project: Cairo
ships as two woff2 files in `web/static/fonts/`.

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

The page is one chat thread per project.

- **A project switcher** in the header, filled from the folders in `data/cards`,
  defaulting to the first one. Each project has its own thread: a question asked
  on `demo_houses` never shows up under `demo_retail`.
- **Your question** as a bubble on the right, the **answer** on the left, with a
  small time under each. The thread scrolls on its own and lands on the newest
  answer.
- **The answer** with inline citation chips, a numbers block and a so-what block
  taken from the card the answer cited. The footer chip repeats the card ID with
  its page and metric, so the card that answered is always visible.
- **The trace row**: which agents ran (`Translate -> Retriever -> Analyst ->
  Critic`), how many tokens, and the round budget. Opening it shows the full step
  list, including the internal English query, the Analyst's English answer and
  the Arabic answer that shipped.
- **The dashboard row**: a collapsed thumbnail of the dashboard page the answer
  came from; opening it shows the screenshot inside that answer.
- **Suggestion chips** built from the cards, one Arabic question per dashboard
  page, shown while the thread is empty. They are worded so the offline
  vocabulary can map them onto the card's own words.
- **محادثة جديدة** in the header starts a clean thread for the current project.
- **The gear** in the header opens the model picker (`mock`, `openai`, `gemini`).
  It is folded away because it is a setting, not something a first-time viewer
  needs: `mock` is offline and needs no key, and the other two need one in the
  environment. `serve.py --provider gemini` sets the same default from the
  terminal.

## The thread is saved on the server

Every answer is written to `data/chat_history.json` before it is sent back to the
page, one thread per project:

```json
{"version": 1,
 "projects": {"demo_retail": [
   {"id": "ex-...", "ts": "2026-12-07T19:05:23+00:00", "project": "demo_retail",
    "question": "...", "status": "answered", "payload": {"...": "the whole /ask response"}}
 ]}}
```

That file is the whole story: reload the page, open it in another browser or stop
and start `serve.py`, and the thread comes back with the same answers, the same
citations and the same dashboard screenshots. Writes go to
`chat_history.json.tmp`, are flushed to disk and then moved over the real file,
so a crash mid-write leaves the previous file intact instead of a half-written
one. A file that cannot be parsed at all is moved to `chat_history.json.broken`
and the page starts with an empty thread rather than failing to open. The newest
200 exchanges per project are kept.

The file is plain JSON on purpose: it is easy to inspect, easy to back up before
a demo, and easy to delete. **محادثة جديدة** empties the current project's thread
in that file; to keep a copy first, copy the file.

| Endpoint | What it does |
| --- | --- |
| `GET /` | the page |
| `GET /api/bootstrap?project=<id>` | projects, card counts, suggestion chips, dashboard images |
| `GET /api/chat?project=<id>` | the saved thread for that project |
| `POST /ask` | `{"question": ..., "project": ..., "provider": ...}`: runs the pipeline, saves the exchange, returns the payload |
| `POST /api/chat/clear` | `{"project": ...}`: empties that project's thread |
| `GET /pages/<project>/<page>.png` | dashboard screenshots |

## The five states

| State | When | What you see |
| --- | --- | --- |
| empty | no saved thread and no question yet | a centred card with the three suggestion chips |
| loading | while `/ask` is running | your bubble, then a skeleton in the answer bubble |
| answered | the Critic passed | answer bubble with citation chips, numbers, so what, footer chips, dashboard row, trace row |
| refused | the Critic rejected every attempt, or no card covered the question | the reason in Arabic, the Critic's own reasons underneath, and the cards the project does have |
| error | the server or the model failed | the exception, and what to do about it (usually: pick `mock`) |

The first four are saved; the error state is shown but not written to the thread
file, because a failed request is not an answer.

A refusal is a result, not a bug: the system says "not in the cards" instead of
inventing a number.

## The font

The page is set in Cairo, and the font is part of the project, not a link to
Google Fonts: `serve.py` serves `web/static/fonts/cairo-arabic.woff2` and
`cairo-latin.woff2` under `/static/`, and `web/index.html` declares them with
`@font-face` and `font-display: swap`.

Two files, not one per weight: both are variable fonts covering weights 200 to
1000, so the body (400), the labels (600), the pills (700) and the marks (800) all
come from the same file. The `unicode-range` on each face is what keeps a line in
one family: Arabic characters come from the Arabic file and Latin letters and
digits from the Latin file, so `19,353 EGP` inside an Arabic sentence stays in
Cairo instead of dropping to a system font mid-sentence.

Nothing is fetched from the internet at any point, which is the point: the demo
machine can be offline. The fallback stack after Cairo is `Segoe UI`, `Tahoma`,
`Noto Kufi Arabic`, `Arial`, `sans-serif`, so a missing file degrades to the old
look rather than to nothing.

## The dashboard screenshot and its files

The row under each answer shows `web/pages/<project>/<page-slug>.png`, where
`<page-slug>` is the card's `page` lowercased with spaces turned into underscores
(`Cities` -> `cities.png`, `Price & Margin` -> `price_margin.png`).

To add a real one, export the page from Power BI (or take a screenshot) and drop
it in:

```bash
web/pages/my_project/cities.png
```

That is the whole procedure: no code change, no config. If the file is missing the
row opens on a placeholder that names the page and the exact path to save. The
images shipped with the demo projects are generated placeholders that say so in
the corner; replace them with your own Power BI screenshots.

## Deep links

The page accepts a question in the URL, which is handy for a demo or a button:

```
http://localhost:8000/?q=Which%20city%20has%20the%20highest%20median%20price%20per%20square%20metre%3F
http://localhost:8000/?q=...&project=demo_retail&provider=mock
```

Repeat `q` to ask more than one question in a row, which is how the screenshots
in `assets/` were taken:

```
http://localhost:8000/?project=demo_retail&q=...&q=...
```

A question asked from a link is saved in the thread like any other.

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
