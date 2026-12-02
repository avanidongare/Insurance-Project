"""Lexical retrieval (Okapi BM25) — the technical building block for RAG components.

Deterministic, dependency-free and offline, like the agents' rules backends (AR-11). It knows nothing about
insurance: callers index their own documents and add any domain boosts themselves.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence

_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "for", "from", "had", "has", "have", "he",
    "her", "his", "i", "if", "in", "into", "is", "it", "its", "me", "my", "of", "on", "or", "our", "she", "so",
    "that", "the", "their", "them", "then", "there", "they", "this", "to", "was", "we", "were", "which", "while",
    "with", "you", "your",
})  # fmt: skip
_SUFFIXES = ("ing", "ed", "es", "s")


def _stem(token: str) -> str:
    """Very light suffix stripping so 'flooded' / 'floods' / 'flooding' meet 'flood'."""
    for suffix in _SUFFIXES:
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 1 and t not in _STOPWORDS]


class Bm25Index:
    """Okapi BM25 over a fixed list of documents. ``scores`` returns one score per document, in input order."""

    def __init__(self, documents: Sequence[str], *, k1: float = 1.5, b: float = 0.75) -> None:
        self._k1, self._b = k1, b
        self._docs = [Counter(tokenize(d)) for d in documents]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._avgdl = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0
        df: Counter[str] = Counter()
        for doc in self._docs:
            df.update(doc.keys())
        n = len(self._docs)
        self._idf = {term: math.log(1 + (n - freq + 0.5) / (freq + 0.5)) for term, freq in df.items()}

    def __len__(self) -> int:
        return len(self._docs)

    def scores(self, query: str) -> list[float]:
        terms = set(tokenize(query))  # each query term counts once: repeating a word must not inflate a match
        out: list[float] = []
        for doc, length in zip(self._docs, self._lengths, strict=True):
            norm = self._k1 * (1 - self._b + self._b * (length / self._avgdl if self._avgdl else 0.0))
            score = 0.0
            for term in terms:
                tf = doc.get(term, 0)
                if tf:
                    score += self._idf[term] * tf * (self._k1 + 1) / (tf + norm)
            out.append(score)
        return out
