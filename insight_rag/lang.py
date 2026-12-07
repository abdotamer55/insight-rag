"""Language: detect it, translate the question in, render the answer out.

The retriever matches Latin words, and the cards' primary text is English. So an
Arabic question takes one internal step before anything is searched:

    Arabic question --to_english_query--> English query --BM25--> cards
                                                                   |
    Arabic answer <--render_answer-- English answer <--Analyst------+

``to_english_query`` uses the configured model when there is one, and otherwise
a domain vocabulary table that maps the words the cards actually use (سعر، متر،
نمو، إيجار، دقة، عدد الوحدات، أسماء المدن، الشهور) onto their English tokens. The
dictionary is a bridge over dashboard vocabulary, not a translator: with a model
key the translation is real, without one it is honest and predictable.

``render_answer`` writes the answer in the question's language. If the cited
card carries the optional Arabic block (``statement_ar`` / ``evidence_ar`` /
``so_what_ar``) the Arabic answer is built from the card itself, so every number
is copied character for character. If the card has no Arabic block and a model
is configured, the English answer is translated with the numbers and the
``[CARD-ID]`` citations locked. If neither is available the answer stays English
and says plainly why.

Whichever path produced it, the Critic validates the answer that ships: the
citations must resolve and every number must appear literally in the cited card.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .cards import Card, extract_citations, extract_numbers, split_sentences

ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_RE = re.compile(r"[A-Za-z]")
DIACRITICS_RE = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]")
TATWEEL = "\u0640"
ARABIC_WORD = "\u0621-\u064A"

AR = "ar"
EN = "en"

AR_EVIDENCE_LABEL = "الأدلة:"
AR_SO_WHAT_LABEL = "يعني إيه:"

ARABIC_NEEDS_HELP = (
    "Arabic output needs either Arabic fields on the card "
    "(statement_ar, evidence_ar, so_what_ar) or a model key; this answer is in English."
)

LIMITATION_AR = (
    "السؤال ده تجميع على كل الداتا (مجموع أو متوسط أو عدد)، والنظام بيشوف كروت "
    "قليلة بس، فمش بيقدر يحسبه صح. الحل أداة حساب تانية (pandas أو SQL) على الداتا "
    "الأصلية، وبنفس قاعدة الـ citation."
)


# --------------------------------------------------------------------------
# detection and normalisation
# --------------------------------------------------------------------------

def detect_language(text: str) -> str:
    """'ar' or 'en'. Arabic letters anywhere means the answer comes back Arabic."""
    text = text or ""
    arabic = len(ARABIC_RE.findall(text))
    latin = len(LATIN_RE.findall(text))
    if arabic == 0:
        return EN
    if latin == 0:
        return AR
    return AR if arabic >= latin else EN


def normalize_arabic(text: str) -> str:
    """Strip diacritics, unify alef/ya/ta-marbuta, lowercase.

    Only used for dictionary lookup, never for the text that gets shown or
    checked, so the original spelling of a number or a city survives.
    """
    text = DIACRITICS_RE.sub("", text or "").replace(TATWEEL, "")
    for src, dst in (
        ("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"),
        ("ى", "ي"), ("ئ", "ي"), ("ؤ", "و"), ("ة", "ه"),
    ):
        text = text.replace(src, dst)
    return text.lower()


# --------------------------------------------------------------------------
# the offline vocabulary bridge
# --------------------------------------------------------------------------

# Arabic phrase (already normalised: no hamza forms, ة -> ه, ى -> ي) -> the
# English words the cards use. Longer phrases win, so "سعر المتر" beats "سعر".
ARABIC_VOCABULARY: Dict[str, str] = {
    # question frame
    "ايه": "what", "ايش": "what", "ماذا": "what", "ليه": "why", "لماذا": "why",
    "ليش": "why", "ازاي": "how", "كيف": "how", "فين": "where", "وين": "where",
    "امتي": "when", "متي": "when", "مين": "who", "كام": "how many",
    "قارن": "compare", "مقارنه": "comparison compare", "الفرق": "difference",
    "بتقول": "say", "بيقول": "say", "يقول": "say", "معني": "mean",
    "اكتر": "more", "اعلي": "highest", "اعلى": "highest", "اكبر": "highest",
    "اغلي": "highest", "اقل": "lowest", "اصغر": "lowest", "ارخص": "cheapest",
    # metrics
    "سعر الطلب": "asking price", "سعر المتر المربع": "price per square metre",
    "سعر المتر": "price per square metre", "المتر المربع": "square metre",
    "سعر": "price", "اسعار": "price", "الاسعار": "price", "متر": "square metre",
    "نمو الاسعار": "price growth", "نمو": "growth", "زياده": "increase growth",
    "ايجار": "rent", "ايجارات": "rent", "دقه": "error", "خطا": "error",
    "الخطا": "error", "عدد الوحدات": "number of units listings",
    "الوحدات": "units listings", "وحدات": "units", "وحده": "unit",
    "معروضه": "listings", "المعروض": "listings", "عروض": "listings",
    "فيلا": "villa", "فيلل": "villas", "شقه": "apartment", "شقق": "apartments",
    "دوبلكس": "duplex", "هامش الربح": "gross margin", "هامش": "margin",
    "الربح": "profit margin", "ارباح": "profit", "ايراد": "revenue",
    "ايرادات": "revenue", "الايرادات": "revenue", "عملاء": "customers",
    "العملاء": "customers", "عميل": "customer", "تسرب": "churn",
    "فقدان العملاء": "churn", "تكرار الشراء": "repeat purchase",
    "قيمه الطلب": "order value", "الطلب": "order", "طلبات": "orders",
    "خصم": "discount", "الخصم": "discount", "شهر": "month", "شهور": "months",
    "الشهور": "months", "سنه": "year", "سنوي": "year", "سنويا": "year",
    "عقار": "property", "عقارات": "property", "السوق": "market",
    "دقه الموديل": "model error", "موديل": "model", "الموديل": "model",
    "شهري": "monthly", "الشهري": "monthly", "تسعير": "pricing",
    "التسعير": "pricing",
    "مجموع": "total", "اجمالي": "total", "الاجمالي": "total", "عدد": "count",
    "كل الشهور": "across all months", "الشهور كلها": "across all months",
    "داشبورد": "dashboard", "كارت": "card", "كروت": "cards",
    "مشروع": "project", "بيانات": "data", "داتا": "data",
    # cities
    "القاهره الجديده": "New Cairo", "القاهره": "Cairo", "الاسكندريه": "Alexandria",
    "اسكندريه": "Alexandria", "السادس من اكتوبر": "6th of October",
    "6 اكتوبر": "6th of October", "اكتوبر": "October", "المنصوره": "Mansoura",
    "مدينه": "city", "مدن": "cities", "المدن": "cities",
    # months
    "يناير": "January", "فبراير": "February", "مارس": "March", "ابريل": "April",
    "مايو": "May", "يونيو": "June", "يوليو": "July", "اغسطس": "August",
    "سبتمبر": "September", "نوفمبر": "November", "ديسمبر": "December",
}

# Words that carry no retrieval signal; mapped to nothing on purpose.
ARABIC_DROP = {
    "هل", "يعني", "بين", "في", "من", "عن", "علي", "على", "اللي", "ده", "دي",
    "هو", "هي", "او", "ولا", "بتاع", "بتاعه", "رايك", "قولي", "قول", "لو",
    "سمحت", "ممكن", "عايز", "اعرف", "وريني", "الكروت", "الكارت", "صفحه",
}

_KNOWN: set = set(ARABIC_VOCABULARY) | ARABIC_DROP

_PHRASES: List[str] = sorted(
    set(ARABIC_VOCABULARY) | ARABIC_DROP,
    key=lambda p: (-len(p.split()), -len(p)),
)

LATIN_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]*")


def _split_conjunctions(text: str) -> str:
    """'والاسكندريه' -> 'و الاسكندريه', so an attached و/ف does not hide a word."""

    def repl(match: "re.Match") -> str:
        word = match.group(0)
        if len(word) > 3 and word[0] in "وف" and word[1:] in _KNOWN:
            return word[0] + " " + word[1:]
        return word

    return re.sub(r"[%s]+" % ARABIC_WORD, repl, text)


def dictionary_translate(text: str) -> str:
    """Map the Arabic dashboard vocabulary onto the English words the cards use."""
    working = _split_conjunctions(normalize_arabic(text))
    words: List[str] = []
    for phrase in _PHRASES:
        pattern = r"(?<![%s])%s(?![%s])" % (ARABIC_WORD, re.escape(phrase), ARABIC_WORD)
        if not re.search(pattern, working):
            continue
        english = ARABIC_VOCABULARY.get(phrase, "")
        if english:
            words.extend(english.split())
        working = re.sub(pattern, " ", working)
    # Whatever Latin text the question already had is kept: "سعر المتر في Cairo".
    words.extend(LATIN_TOKEN_RE.findall(working))
    seen, out = set(), []
    for word in words:
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(word)
    return " ".join(out)


# --------------------------------------------------------------------------
# the question, in English
# --------------------------------------------------------------------------

@dataclass
class QueryTranslation:
    query: str
    mode: str = "passthrough"  # passthrough | dictionary | model
    note: str = ""

    def describe(self) -> str:
        if self.mode == "model":
            return "translated by the model"
        if self.mode == "dictionary":
            return "mapped with the offline vocabulary"
        return "already English"


def to_english_query(text: str, llm=None) -> QueryTranslation:
    """The English query the retriever and the Analyst actually see."""
    if detect_language(text) != AR:
        return QueryTranslation(text, "passthrough")

    if getattr(llm, "can_translate", False):
        translated = llm.translate(text, purpose="query")
        if translated:
            return QueryTranslation(translated.strip(), "model")

    mapped = dictionary_translate(text)
    if mapped:
        return QueryTranslation(mapped, "dictionary")
    return QueryTranslation(text, "dictionary", "no known vocabulary in the question")


# --------------------------------------------------------------------------
# the answer, in the question's language
# --------------------------------------------------------------------------

@dataclass
class RenderedAnswer:
    text: str
    language: str
    mode: str  # en | cards_ar | model | fallback_en
    note: str = ""


def _cite(sentence: str, card_id: str) -> str:
    """Attach the citation before the final stop, like the Analyst does."""
    sentence = (sentence or "").strip()
    if not sentence:
        return ""
    if sentence.endswith((".", "!", "?", "\u061F", "\u06D4")):
        return "%s [%s]." % (sentence[:-1], card_id)
    return "%s [%s]." % (sentence, card_id)


def _bullets(text: str) -> List[str]:
    return [
        line.strip().lstrip("-* ").strip().rstrip(".")
        for line in (text or "").splitlines()
        if line.strip().startswith(("-", "*"))
    ]


def arabic_block(card: Card) -> Optional[str]:
    """The Arabic answer for one card, built from the card's Arabic block."""
    statement = card.section("statement_ar").strip()
    if not statement:
        return None
    parts = [_cite(statement, card.id)]
    bullets = _bullets(card.section("evidence_ar"))
    if bullets:
        parts.append(_cite(AR_EVIDENCE_LABEL + " " + "؛ ".join(bullets), card.id))
    so_what = split_sentences(card.section("so_what_ar"))
    if so_what:
        parts.append(_cite(AR_SO_WHAT_LABEL + " " + so_what[0], card.id))
    return " ".join(part for part in parts if part)


def numbers_preserved(source: str, candidate: str) -> bool:
    """Every number in the source appears literally in the candidate."""
    return set(extract_numbers(source)).issubset(set(extract_numbers(candidate)))


def render_answer(
    language: str,
    english_answer: str,
    cards_by_id: Dict[str, Card],
    llm=None,
    allow_cards: bool = True,
) -> RenderedAnswer:
    """The answer that ships, in the language the question was asked in.

    ``allow_cards=False`` is used for aggregation questions: rendering those from
    the card would quietly turn "total across all months" into the card's own
    statement and hide the failure the Critic is there to catch, so they go
    through the model path (or stay English) and get rejected honestly.
    """
    if language != AR:
        return RenderedAnswer(english_answer, EN, "en")

    cited = [cid for cid in extract_citations(english_answer) if cid in cards_by_id]
    blocks = []
    if allow_cards:
        blocks = [block for block in (arabic_block(cards_by_id[cid]) for cid in cited) if block]
    if blocks:
        return RenderedAnswer(" ".join(blocks), AR, "cards_ar")

    if getattr(llm, "can_translate", False):
        translated = llm.translate(english_answer, purpose="answer")
        if translated and numbers_preserved(english_answer, translated):
            return RenderedAnswer(translated.strip(), AR, "model")

    return RenderedAnswer(english_answer + " " + ARABIC_NEEDS_HELP, EN, "fallback_en", ARABIC_NEEDS_HELP)


# --------------------------------------------------------------------------
# refusals, in the question's language
# --------------------------------------------------------------------------

def refusal_not_found(language: str, available: Optional[Sequence[dict]] = None) -> str:
    if language != AR:
        text = (
            "I could not find this in the insight cards. No card covers enough of the "
            "question to answer it, so I will not guess."
        )
        if available:
            text += " Cards available in this project: " + ", ".join(
                "%s (%s)" % (row["id"], row["page"]) for row in available
            ) + "."
        return text

    text = "مش لاقي ده في كروت الإنسايتس: مفيش كارت بيغطي السؤال كفاية، فمش هخمّن."
    if available:
        text += " الكروت المتاحة في المشروع: " + "، ".join(
            "%s (%s)" % (row["id"], row["page"]) for row in available
        ) + "."
    return text


# The Critic's reasons, in Arabic. The technical detail after a colon is kept as
# it is, because it names the number or the citation the Critic objected to.
REASON_AR = [
    ("carries no [CARD-ID] citation", "الإجابة مش فيها citation لأي كارت"),
    ("not in the retrieved set", "الـ citation مش من الكروت اللي اترجعت"),
    ("has no citation", "في جملة فيها رقم من غير citation"),
    ("not found literally in a cited card", "أرقام مش موجودة حرفيًا في الكارت المستشهد بيه"),
    ("injected payload", "الإجابة كررت نص محقون من مستند، والـ guardrail وقّفه"),
]


def reason_ar(reason: str) -> str:
    """One Critic reason in Arabic, keeping any ': detail' tail."""
    head, sep, tail = (reason or "").partition(":")
    for needle, arabic in REASON_AR:
        if needle in head:
            return arabic + (sep + tail if sep else "")
    return "سبب تقني من الـ Critic" + (":" + tail if sep else "")


def reasons_ar(reasons: Sequence[str]) -> str:
    return "؛ ".join(reason_ar(r) for r in reasons)


def refusal_rejected(language: str, reasons: Sequence[str], aggregation: bool = False) -> str:
    reasons = list(reasons) or ["no verified answer"]
    if language != AR:
        text = (
            "I could not answer this reliably from the insight cards, so I am not giving an answer. "
            "The Critic rejected every attempt: " + "; ".join(reasons) + "."
        )
        return text + (" " + LIMITATION_AR_EN if aggregation else "")

    text = (
        "مش هوصل لإجابة موثوقة من الكروت، فمش هعرض إجابة. "
        "الـ Critic رفض كل المحاولات: " + reasons_ar(reasons) + "."
    )
    return text + (" " + LIMITATION_AR if aggregation else "")


LIMITATION_AR_EN = (
    "This looks like an aggregation over the full dataset (a total, average or count). "
    "A card-retrieval system only sees the few cards it retrieved, so it cannot compute that "
    "correctly. The fix is a second tool: a compute tool (pandas or SQL) over the raw data that "
    "the Analyst can call for aggregation questions, with the same citation rule applied to its "
    "query and result."
)


# --------------------------------------------------------------------------
# labels for the page (suggestion chips, cards without an Arabic block)
# --------------------------------------------------------------------------

PAGE_AR = {
    "overview": "نظرة عامة",
    "cities": "المدن",
    "listings": "الوحدات المعروضة",
    "model": "الموديل",
    "pricing": "التسعير",
    "customers": "العملاء",
    "monthly": "الشهري",
}

METRIC_AR = {
    "median_asking_price_egp": "سعر الطلب الوسيط",
    "price_per_sqm_egp": "سعر المتر",
    "price_growth_pct": "نمو الأسعار",
    "listing_mix_pct": "توزيع الوحدات المعروضة",
    "model_error_egp": "دقة الموديل",
    "avg_order_value_egp": "متوسط قيمة الطلب",
    "gross_margin_pct": "هامش الربح",
    "repeat_purchase_rate_pct": "نسبة تكرار الشراء",
    "revenue_egp": "الإيرادات",
    "churn_rate_pct": "نسبة فقدان العملاء",
}


def page_ar(page: str) -> str:
    return PAGE_AR.get((page or "").strip().lower(), page or "")


def metric_ar(metric: str, fallback: str = "") -> str:
    return METRIC_AR.get((metric or "").strip().lower(), fallback or (metric or "").replace("_", " "))


def suggestion_question(page: str, metric: str, fallback_metric: str = "") -> str:
    """An Arabic question the retriever can actually answer for this card."""
    return "إيه اللي صفحة {} بتقوله عن {}؟".format(page_ar(page), metric_ar(metric, fallback_metric))
