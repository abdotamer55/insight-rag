"""Pure-stdlib BM25 retrieval over insight cards (the RAG-lite tool).

No vector database, no external service. Two signals are returned per hit:

* ``score``    - classic BM25 ranking score, used for ordering.
* ``coverage`` - fraction of the question's content words that actually occur
                 in the card. This is what the Analyst uses to decide whether
                 the cards support an answer at all, so an out-of-scope
                 question is refused instead of answered with the least bad
                 card. BM25 alone would always return *something*.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import List, Optional, Sequence

from .cards import Card

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_\-]*")

# Words that carry no retrieval signal in a question about dashboards.
STOPWORDS = set(
    """a an the and or of in on at to for from by with is are was were be been
    being do does did doing have has had what which who whom how why when where
    this that these those it its as if then than about into over under across
    all any some more most other such no not only own same so too very can will
    just should now say says said tell me card cards insight insights happened
    happen use used using give show please there their them they i you your we
    our us he she his her many much number""".split()
)


def _stem(token: str) -> str:
    """Very light plural stripping so 'months' matches 'month', 'villas' 'villa'.

    Deliberately not a real stemmer: it only removes a trailing 's' from words
    longer than four characters, which is enough for dashboard vocabulary and
    keeps the code readable.
    """
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str) -> List[str]:
    out = []
    for raw in TOKEN_RE.findall((text or "").lower()):
        if raw in STOPWORDS:
            continue
        stemmed = _stem(raw)
        if stemmed in STOPWORDS:
            continue
        out.append(stemmed)
    return out


@dataclass
class SearchHit:
    card: Card
    score: float
    coverage: float

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"SearchHit({self.card.id}, score={self.score:.2f}, coverage={self.coverage:.2f})"


class BM25Index:
    def __init__(self, cards: Sequence[Card], k1: float = 1.5, b: float = 0.75):
        self.cards: List[Card] = list(cards)
        self.k1, self.b = k1, b
        self.docs = [tokenize(c.searchable_text()) for c in self.cards]
        self.tfs = [Counter(d) for d in self.docs]
        self.lengths = [len(d) for d in self.docs]
        self.n_docs = len(self.cards)
        self.avgdl = (sum(self.lengths) / self.n_docs) if self.n_docs else 0.0
        self.df: Counter = Counter()
        for d in self.docs:
            self.df.update(set(d))

    # -- BM25 pieces -----------------------------------------------------
    def idf(self, term: str) -> float:
        n = self.df.get(term, 0)
        return math.log(1 + (self.n_docs - n + 0.5) / (n + 0.5))

    def _score(self, idx: int, query_terms: Sequence[str]) -> float:
        tf = self.tfs[idx]
        dl = self.lengths[idx] or 1
        total = 0.0
        for term in set(query_terms):
            f = tf.get(term, 0)
            if not f:
                continue
            denom = f + self.k1 * (1 - self.b + self.b * dl / max(self.avgdl, 1e-9))
            total += self.idf(term) * (f * (self.k1 + 1)) / denom
        return total

    # -- public API ------------------------------------------------------
    def search(
        self,
        query: str,
        k: int = 5,
        project: Optional[str] = None,
    ) -> List[SearchHit]:
        """Top-k cards for the query, optionally filtered to one project."""
        terms = tokenize(query)
        unique_terms = set(terms)
        hits: List[SearchHit] = []
        for i, card in enumerate(self.cards):
            if project and card.project != project:
                continue
            score = self._score(i, terms)
            if unique_terms:
                covered = sum(1 for t in unique_terms if t in self.tfs[i])
                coverage = covered / len(unique_terms)
            else:
                coverage = 0.0
            hits.append(SearchHit(card, score, coverage))
        hits.sort(key=lambda h: (-h.score, h.card.id))
        return hits[:k]

    def projects(self) -> List[str]:
        return sorted({c.project for c in self.cards})
