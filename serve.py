#!/usr/bin/env python3
"""The Tally page, served by the standard library.

    python3 serve.py                       # http://127.0.0.1:8000
    python3 serve.py --port 9000           # a different port
    python3 serve.py --provider gemini     # default model for the page

No Flask, no pip install: ``http.server`` only. The page (``web/index.html``)
posts a question to ``/ask``; this server runs the real pipeline
(``insight_rag.pipeline.InsightRAG``: Retriever -> Analyst -> Critic, with the
bounded retry loop) and returns the structured result the page renders: the
answer, its citations, the numbers block, the Critic verdict, the trace, and
which dashboard page the answer came from.

Endpoints
    GET  /                 the page
    GET  /api/bootstrap    projects, card counts, suggestion chips, dashboard images
    GET  /api/chat         ?project=<id>  the saved thread for that project
    POST /ask              {"question": ..., "project": ..., "provider": ...}
    POST /api/chat/clear   {"project": ...}  start a clean thread
    GET  /pages/...        dashboard screenshots: web/pages/<project>/<page-slug>.png
    GET  /static/...       bundled assets: the Cairo font in web/static/fonts/

Every answer is written to ``data/chat_history.json`` (one thread per project)
before it is returned, so the thread survives a reload, a new browser and a
restart of this server.

The model never sees anything the pipeline would not give it: this server only
formats the pipeline's own output for the page.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import traceback
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from insight_rag.cards import CardError, load_cards, split_sentences  # noqa: E402
from insight_rag.lang import AR, reason_ar, suggestion_question  # noqa: E402
from insight_rag.llm import get_llm  # noqa: E402
from insight_rag.pipeline import InsightRAG  # noqa: E402

CARDS_DIR = os.path.join(ROOT, "data", "cards")
DATA_DIR = os.path.join(ROOT, "data")
CHAT_FILE = os.path.join(DATA_DIR, "chat_history.json")
CHAT_LIMIT = 200  # exchanges kept per project
WEB_DIR = os.path.join(ROOT, "web")
PAGES_DIR = os.path.join(WEB_DIR, "pages")
INDEX_FILE = os.path.join(WEB_DIR, "index.html")

PROVIDERS = ["mock", "openai", "gemini"]

# Trailing unit words in a metric name: price_per_sqm_egp -> "price per sqm".
UNIT_WORDS = {"egp", "usd", "eur", "sar", "aed", "pct", "pp", "count"}

SETTINGS = {
    "k": 5,
    "min_coverage": 0.6,
    "max_rounds": 3,
    "max_tokens": 6000,
    "default_provider": "mock",
}


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def ar_count(n: int, one: str, two: str, many: str) -> str:
    """Arabic counting: 1 -> 'لفة واحدة', 2 -> 'لفتين', 3+ -> '3 لفات'."""
    if n == 1:
        return one
    if n == 2:
        return two
    return many.format(n=n)


def page_slug(page: str) -> str:
    """'Cities' -> 'cities', 'Price & Margin' -> 'price_margin'."""
    slug = re.sub(r"\s+", "_", (page or "").strip().lower())
    return re.sub(r"[^a-z0-9_\-]", "_", slug).strip("_") or "page"


def metric_words(metric: str) -> str:
    parts = [p for p in (metric or "").split("_") if p and p.lower() not in UNIT_WORDS]
    return " ".join(parts) or (metric or "")


def page_image(project: str, page: str):
    """The screenshot for a dashboard page, or None when it is not there yet."""
    slug = page_slug(page)
    rel = "/pages/{}/{}.png".format(project, slug)
    if os.path.isfile(os.path.join(PAGES_DIR, project, slug + ".png")):
        return rel
    return None


def project_pages(rag: InsightRAG, project: str):
    pages = []
    for card in rag.cards:
        if card.project == project and card.page not in pages:
            pages.append(card.page)
    return pages


# --------------------------------------------------------------------------
# the pipeline cache
# --------------------------------------------------------------------------

class RagCache:
    """One InsightRAG per (cards folder, provider), rebuilt when cards change."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache = {}
        self._signature = None

    def _cards_signature(self):
        items = []
        for dirpath, _dirs, files in os.walk(CARDS_DIR):
            for name in sorted(files):
                if name.endswith(".md"):
                    path = os.path.join(dirpath, name)
                    try:
                        items.append((path, os.path.getmtime(path)))
                    except OSError:
                        pass
        return tuple(items)

    def get(self, provider: str) -> InsightRAG:
        provider = (provider or SETTINGS["default_provider"]).lower()
        if provider not in PROVIDERS:
            raise ValueError("unknown provider {!r} (use mock, openai or gemini)".format(provider))
        signature = self._cards_signature()
        key = (provider, signature)
        with self._lock:
            if self._signature != signature:
                self._cache.clear()
                self._signature = signature
            rag = self._cache.get(key)
            if rag is None:
                cards = load_cards(CARDS_DIR)
                if not cards:
                    raise CardError("no cards found under {}".format(CARDS_DIR))
                rag = InsightRAG(
                    cards,
                    llm=get_llm(provider),
                    k=SETTINGS["k"],
                    min_coverage=SETTINGS["min_coverage"],
                    max_rounds=SETTINGS["max_rounds"],
                    max_tokens=SETTINGS["max_tokens"],
                )
                self._cache[key] = rag
            return rag


RAG = RagCache()


# --------------------------------------------------------------------------
# chat history: one JSON file, one thread per project
# --------------------------------------------------------------------------

class ChatStore:
    """Per-project chat history in a plain JSON file.

    The file is the only copy, so it is written the careful way: a full dump to
    ``chat_history.json.tmp``, fsync, then ``os.replace`` over the real file.
    A crash between those steps leaves the previous file intact, never a half
    written one. A file that cannot be parsed at all is moved aside to
    ``chat_history.json.broken`` so the page still opens, and nothing is
    silently overwritten.
    """

    def __init__(self, path: str = CHAT_FILE) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._data = None

    # -- disk ---------------------------------------------------------
    def _blank(self):
        return {"version": 1, "projects": {}}

    def _load(self):
        if self._data is not None:
            return self._data
        data = self._blank()
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict) and isinstance(raw.get("projects"), dict):
                data["projects"] = {
                    key: [row for row in rows if isinstance(row, dict)]
                    for key, rows in raw["projects"].items()
                    if isinstance(rows, list)
                }
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as exc:
            print("  chat history unreadable ({}), moved aside".format(exc), file=sys.stderr)
            try:
                os.replace(self.path, self.path + ".broken")
            except OSError:
                pass
        self._data = data
        return data

    def _save(self, data):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    # -- api ----------------------------------------------------------
    def thread(self, project: str):
        with self._lock:
            return list(self._load()["projects"].get(project, []))

    def append(self, project: str, exchange: dict):
        with self._lock:
            data = self._load()
            rows = data["projects"].setdefault(project, [])
            rows.append(exchange)
            del rows[:-CHAT_LIMIT]  # keep the newest CHAT_LIMIT exchanges
            self._save(data)
            return exchange

    def clear(self, project: str) -> int:
        with self._lock:
            data = self._load()
            rows = data["projects"].get(project, [])
            data["projects"][project] = []
            self._save(data)
            return len(rows)


CHAT = ChatStore()


# --------------------------------------------------------------------------
# payload builders
# --------------------------------------------------------------------------

def provider_options():
    ready = {
        "mock": True,
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
    }
    return [{"name": name, "ready": ready[name]} for name in PROVIDERS]


def suggestions_for(rag: InsightRAG, project: str, limit: int = 3):
    """Chips derived from the cards: one Arabic question per dashboard page.

    Each chip is a real Arabic question the system can answer: the offline
    vocabulary in ``insight_rag/lang.py`` maps its words onto the card's own
    English vocabulary before retrieval, so clicking a chip takes the same path a
    typed Arabic question takes.
    """
    out, seen = [], set()
    for card in rag.cards:
        if card.project != project or card.page in seen:
            continue
        seen.add(card.page)
        out.append(suggestion_question(card.page, card.metric, metric_words(card.metric)))
        if len(out) >= limit:
            break
    return out


def bootstrap(project=None):
    rag = RAG.get(SETTINGS["default_provider"])
    projects = rag.projects
    if not projects:
        raise CardError("no projects found in the cards folder")
    chosen = project if project in projects else projects[0]
    pages = project_pages(rag, chosen)
    cards = [c for c in rag.cards if c.project == chosen]
    return {
        "projects": [
            {
                "id": name,
                "cards": sum(1 for c in rag.cards if c.project == name),
                "pages": project_pages(rag, name),
            }
            for name in projects
        ],
        "project": chosen,
        "cards": len(cards),
        "page_count": len(pages),
        "pages": [
            {"page": page, "slug": page_slug(page), "image": page_image(chosen, page)}
            for page in pages
        ],
        "suggestions": suggestions_for(rag, chosen),
        "providers": provider_options(),
        "provider": SETTINGS["default_provider"],
        "min_coverage": rag.min_coverage,
        "max_rounds": rag.max_rounds,
    }


def flow_steps(trace):
    """The agents that ran, in order, for the strip under the answer."""
    parts = []
    for step in (trace.steps if trace else []):
        if step.agent == "System" and step.action == "translate":
            parts.append("Translate")
        elif step.agent == "Retriever" and step.action == "search":
            parts.append("Retriever")
        elif step.agent == "Analyst" and step.action in ("write", "refuse"):
            parts.append("Analyst")
        elif step.agent == "Critic" and step.action == "verify":
            verdict = str(step.data.get("verdict", ""))
            parts.append("Critic " + ("PASS" if verdict.startswith("PASS") else "FAIL"))
    return parts


def display_answer(text: str) -> str:
    """The claim sentences only.

    The mock model (and sometimes a real one) appends an "Evidence: ..." and a
    "So what: ..." sentence to the answer. The page renders those two from the
    card itself, in their own blocks, so repeating them in the answer bubble
    would only add height. The untouched text is still in the trace.
    """
    parts = split_sentences(text or "")
    keep = [
        p for p in parts
        if not re.match(r"^(evidence|so what|الأدلة|يعني إيه)\s*:", p.strip(), re.I)
    ]
    return " ".join(keep) if keep else (text or "")


def dashboard_payload(project: str, page: str, card_id=None):
    slug = page_slug(page)
    return {
        "page": page,
        "slug": slug,
        "card_id": card_id,
        "image": page_image(project, page),
        "expected_path": "web/pages/{}/{}.png".format(project, slug),
    }


def answered_extras(result, rag: InsightRAG):
    cited = result.cited
    primary = rag.cards_by_id.get(cited[0]) if cited else None
    arabic = result.answer_language == AR
    relevant = sum(1 for h in result.hits if h.coverage >= rag.min_coverage)
    extras = {
        "meta_ar": "{} · {} كروت اترجعوا · {} عدّى حد الصلة".format(
            ar_count(result.rounds, "لفة واحدة", "لفتين", "{n} لفات"),
            len(result.hits),
            ar_count(relevant, "كارت واحد", "كارتين", "{n} كروت"),
        ),
        "answer_display": display_answer(result.answer),
        "numbers": [],
        "so_what": None,
        "footer": {},
        "dashboard": None,
    }
    if not primary:
        return extras

    for cid in cited[:2]:
        card = rag.cards_by_id.get(cid)
        if not card:
            continue
        evidence = card.arabic_section("evidence") if arabic and card.has_arabic() else card.section("evidence")
        bullets = [
            line.strip().lstrip("-* ").strip()
            for line in evidence.splitlines()
            if line.strip().startswith(("-", "*"))
        ]
        for bullet in bullets[:4]:
            extras["numbers"].append({"text": bullet, "card": card.id})

    so_what_text = (
        primary.arabic_section("so_what") if arabic and primary.has_arabic() else primary.section("so_what")
    )
    sentences = split_sentences(so_what_text)
    extras["so_what"] = sentences[0] if sentences else so_what_text
    extras["footer"] = {
        "card": "{} · {} · {}".format(primary.id, primary.page, primary.metric),
        "page": primary.page,
        "source": primary.source,
    }
    extras["dashboard"] = dashboard_payload(primary.project, primary.page, primary.id)
    return extras


def refused_extras(result, rag: InsightRAG, project: str):
    available = rag.coverage(project) if project else []
    best = max([h.coverage for h in result.hits], default=0.0)
    reasons = list(result.verdict.reasons) if result.verdict else []
    if result.rounds:
        meta_ar = "{} · {} كروت اترجعوا · أعلى تغطية {}%".format(
            ar_count(result.rounds, "لفة واحدة", "لفتين", "{n} لفات"),
            len(result.hits),
            int(round(best * 100)),
        )
    else:
        meta_ar = "{} كروت اترجعوا · أعلى تغطية {}% · وقفة قبل أي لفة".format(
            len(result.hits), int(round(best * 100))
        )
    extras = {
        "reason": result.limitation or result.status,
        "meta_ar": meta_ar,
        "best_coverage": round(best, 2),
        "available": available,
        "reasons": [{"en": r, "ar": reason_ar(r)} for r in reasons],
        "suggested_question": None,
        "limitation_ar": None,
    }

    if result.question_language == AR:
        extras["internal_query"] = result.internal_query

    if result.status == "insufficient_evidence":
        extras["title_ar"] = "مش لاقي الإجابة في الكروت"
        extras["explanation_ar"] = (
            "أعلى تغطية لأي كارت في المشروع كانت {}% والسقف المطلوب {}%. "
            "يعني مفيش كارت فيه كلام كفاية عن السؤال، فالنظام وقف وقال «مش لاقي» بدل ما يخترع رقم."
        ).format(int(round(best * 100)), int(round(rag.min_coverage * 100)))
    else:
        extras["title_ar"] = "مش هجاوب على السؤال ده"
        extras["explanation_ar"] = (
            "الـ Critic رفض {} ومافيش إجابة عدّت التحقق، فالنظام مش هيعرضها. "
            "القاعدة: كل رقم لازم يكون حرفيًا جوه كارت مستشهد بيه، وكل جملة فيها رقم لازم يكون معاها citation."
        ).format(ar_count(result.rounds or 1, "محاولة واحدة", "محاولتين", "{n} محاولات"))

    if result.limitation == "aggregation_not_supported":
        extras["limitation_ar"] = (
            "السؤال ده تجميع على كل الداتا (مجموع/متوسط/عدد)، والكروت المسترجعة جزء صغير منها. "
            "الحل إنك تضيف compute tool (pandas أو SQL) على الداتا الأصلية، وبنفس قاعدة الـ citation."
        )

    extras["dashboard"] = None
    return extras


def resolve_project(project):
    """The project a request belongs to: the one it names, else the first one."""
    rag = RAG.get(SETTINGS["default_provider"])
    projects = rag.projects
    if project:
        if project not in projects:
            raise ValueError("unknown project {!r} (available: {})".format(project, ", ".join(projects)))
        return project
    return projects[0] if projects else "default"


def exchange_record(project: str, payload: dict) -> dict:
    """One question and its answer, exactly as the page rendered it."""
    return {
        "id": "ex-" + uuid.uuid4().hex[:12],
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project": project,
        "question": payload.get("question") or "",
        "status": payload.get("status") or "error",
        "payload": payload,
    }


def ask_payload(question: str, project=None, provider=None):
    rag = RAG.get(provider or SETTINGS["default_provider"])
    projects = rag.projects
    chosen = project if project in projects else (project if project else None)
    if chosen and chosen not in projects:
        raise ValueError("unknown project {!r} (available: {})".format(chosen, ", ".join(projects)))

    result = rag.ask(question, project=chosen)
    payload = {
        "status": result.status,
        "question": result.question,
        "project": result.project,
        "rounds": result.rounds,
        "tokens": result.tokens_used,
        "max_rounds": rag.max_rounds,
        "provider": getattr(rag.llm, "name", "unknown"),
        "hits": [
            {
                "id": h.card.id,
                "page": h.card.page,
                "metric": h.card.metric,
                "score": round(h.score, 2),
                "coverage": round(h.coverage, 2),
                "relevant": h.coverage >= rag.min_coverage,
            }
            for h in result.hits
        ],
        "citations": result.cited,
        "answer": result.answer,
        "verdict": None,
        "trace": result.trace.to_dicts() if result.trace else [],
        "flow": flow_steps(result.trace),
        # The language step, so the page can show it: the English query that was
        # searched and the English answer the Analyst wrote before rendering.
        "question_lang": result.question_language,
        "answer_lang": result.answer_language,
        "language_mode": result.language_mode,
        "language_note": result.language_note,
        "internal_query": result.internal_query if result.question_language == AR else None,
        "internal_answer": result.internal_answer if result.question_language == AR else None,
    }
    if result.verdict:
        payload["verdict"] = {
            "passed": result.verdict.passed,
            "reasons": result.verdict.reasons,
            "checks": result.verdict.checks,
        }
    if result.status == "answered":
        payload.update(answered_extras(result, rag))
    else:
        payload.update(refused_extras(result, rag, chosen or (projects[0] if projects else "")))
    return payload


def error_payload(exc: Exception):
    message = "{}: {}".format(type(exc).__name__, exc)
    hint = "السيرفر أو الموديل وقع. جرّب تاني، أو رجّع الموديل لـ mock."
    if "API key" in str(exc) or "api key" in str(exc).lower():
        hint = (
            "الموديل ده محتاج مفتاح في البيئة: شغّل السيرفر بـ OPENAI_API_KEY أو GEMINI_API_KEY، "
            "أو اختار mock اللي بيشتغل أوفلاين."
        )
    return {"status": "error", "title_ar": "حصل خطأ", "message": message, "hint_ar": hint}


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "Tally/1.0"
    protocol_version = "HTTP/1.1"

    # -- plumbing ------------------------------------------------------
    def log_message(self, fmt, *args):  # quieter, one line per request
        sys.stderr.write("  %s %s\n" % (self.log_date_time_string(), fmt % args))

    def _send(self, status, body: bytes, content_type: str, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _file(self, path):
        with open(path, "rb") as fh:
            body = fh.read()
        ctype = "text/html; charset=utf-8" if path.endswith(".html") else "application/octet-stream"
        if path.lower().endswith(".png"):
            ctype = "image/png"
        elif path.lower().endswith((".jpg", ".jpeg")):
            ctype = "image/jpeg"
        elif path.lower().endswith(".svg"):
            ctype = "image/svg+xml"
        elif path.lower().endswith((".css", ".js")):
            ctype = "text/plain; charset=utf-8"
        elif path.lower().endswith(".woff2"):
            ctype = "font/woff2"
        elif path.lower().endswith(".woff"):
            ctype = "font/woff"
        elif path.lower().endswith((".ttf", ".otf")):
            ctype = "font/ttf"
        self._send(200, body, ctype)

    # -- routes --------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path in ("/", "/index.html"):
                if not os.path.isfile(INDEX_FILE):
                    self._json(500, error_payload(FileNotFoundError(INDEX_FILE)))
                    return
                self._file(INDEX_FILE)
                return

            if path == "/api/bootstrap":
                params = parse_qs(parsed.query)
                project = (params.get("project") or [None])[0]
                self._json(200, bootstrap(project))
                return

            if path == "/api/chat":
                params = parse_qs(parsed.query)
                project = (params.get("project") or [None])[0]
                project = resolve_project(project)
                rows = CHAT.thread(project)
                self._json(200, {"project": project, "count": len(rows), "exchanges": rows})
                return

            if path == "/api/health":
                self._json(200, {"ok": True})
                return

            if path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
                return

            if path.startswith("/static/"):
                target = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
                if target.startswith(WEB_DIR + os.sep) and os.path.isfile(target):
                    self._file(target)
                    return
                self._json(404, {"status": "error", "title_ar": "الملف مش موجود", "message": path})
                return

            if path.startswith("/pages/"):
                target = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
                if target.startswith(WEB_DIR + os.sep) and os.path.isfile(target):
                    self._file(target)
                    return
                self._json(404, {"status": "error", "title_ar": "الصورة مش موجودة", "message": path})
                return

            self._json(404, {"status": "error", "title_ar": "الصفحة مش موجودة", "message": path})
        except Exception as exc:  # never leave the browser hanging
            traceback.print_exc()
            self._json(500, error_payload(exc))

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/ask", "/api/chat/clear"):
            self._json(404, {"status": "error", "title_ar": "المسار مش موجود", "message": path})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except ValueError as exc:
                self._json(400, error_payload(ValueError("bad JSON body: {}".format(exc))))
                return
            if not isinstance(body, dict):
                body = {}

            project = resolve_project(str(body.get("project") or "").strip() or None)

            if path == "/api/chat/clear":
                removed = CHAT.clear(project)
                self._json(200, {"status": "ok", "project": project, "cleared": removed})
                return

            question = str(body.get("question") or "").strip()
            if not question:
                self._json(400, {
                    "status": "error",
                    "title_ar": "مفيش سؤال",
                    "message": "the request has no question",
                    "hint_ar": "اكتب سؤال الأول.",
                })
                return

            payload = ask_payload(question, project, body.get("provider"))
            # saved before it is returned: a reload, another browser or a restart
            # of this server shows the same thread.
            exchange = CHAT.append(project, exchange_record(project, payload))
            payload["exchange"] = {"id": exchange["id"], "ts": exchange["ts"], "project": project}
            self._json(200, payload)
        except (ValueError, CardError) as exc:
            self._json(400, error_payload(exc))
        except Exception as exc:
            traceback.print_exc()
            self._json(500, error_payload(exc))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serve the Tally page")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--provider", default=os.environ.get("INSIGHT_RAG_PROVIDER", "mock"),
                        help="default model for the page: mock | openai | gemini")
    parser.add_argument("--k", type=int, default=SETTINGS["k"])
    parser.add_argument("--min-coverage", type=float, default=SETTINGS["min_coverage"])
    parser.add_argument("--max-rounds", type=int, default=SETTINGS["max_rounds"])
    parser.add_argument("--max-tokens", type=int, default=SETTINGS["max_tokens"])
    args = parser.parse_args(argv)

    SETTINGS.update({
        "k": args.k,
        "min_coverage": args.min_coverage,
        "max_rounds": args.max_rounds,
        "max_tokens": args.max_tokens,
        "default_provider": args.provider.lower(),
    })

    try:
        boot = bootstrap()
    except Exception as exc:
        print("could not load the cards: {}".format(exc), file=sys.stderr)
        return 2

    url = "http://{}:{}".format("localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host, args.port)
    print("Tally page: {}".format(url))
    print("  projects: {}  (default: {})".format(", ".join(p["id"] for p in boot["projects"]), boot["project"]))
    print("  model   : {}".format(SETTINGS["default_provider"]))
    print("  cards   : {}".format(os.path.join(CARDS_DIR)))
    print("  chat    : {}".format(CHAT_FILE))
    print("  Ctrl+C to stop")

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
