"""Collapsing copies: N syndicated or templated texts are one voice, not N."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Sequence

NEAR_DUPLICATE = 0.80
_MIN_WORDS = 12
_MIN_SHARED_PHRASES = 5
_TEMPLATE_OVERLAP = 0.40


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9$%']+", text.lower())


def _groups(n: int, same: Callable[[int, int], bool]) -> list[list[int]]:
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if find(i) != find(j) and same(i, j):
                parent[find(j)] = find(i)
    out: dict[int, list[int]] = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return list(out.values())


def near_duplicates(texts: Sequence[str], threshold: float = NEAR_DUPLICATE) -> list[list[int]]:
    """Groups of indices whose TF-IDF vectors (words and word pairs) nearly coincide."""
    docs = []
    for text in texts:
        words = _words(text)[:4000]
        docs.append(Counter(words) + Counter(map(" ".join, zip(words, words[1:], strict=False))))
    df = Counter(term for doc in docs for term in doc)
    vectors: list[dict[str, float]] = []
    for doc in docs:
        v = {t: c * (1 + math.log((1 + len(docs)) / (1 + df[t]))) for t, c in doc.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vectors.append({t: x / norm for t, x in v.items()})
    long_enough = [len(_words(t)) >= _MIN_WORDS for t in texts]

    def same(i: int, j: int) -> bool:
        if not (long_enough[i] and long_enough[j]):
            return False
        a, b = sorted((vectors[i], vectors[j]), key=len)
        return sum(x * b.get(t, 0.0) for t, x in a.items()) >= threshold

    return _groups(len(texts), same)


def shared_templates(texts: Sequence[str], names: Sequence[str]) -> list[list[int]]:
    """Groups that reuse the same phrases once product names are masked.

    Looser than ``near_duplicates``: scripted posts vary the filler around a fixed skeleton.
    """
    phrases = []
    for text in texts:
        for name in names:
            text = re.sub(re.escape(name), "PRODUCT", text, flags=re.I)
        words = _words(text)
        phrases.append(set(zip(words, words[1:], words[2:], strict=False)))

    def same(i: int, j: int) -> bool:
        shared = len(phrases[i] & phrases[j])
        smaller = min(len(phrases[i]), len(phrases[j]))
        return shared >= _MIN_SHARED_PHRASES and shared / smaller >= _TEMPLATE_OVERLAP

    return [g for g in _groups(len(texts), same) if len(g) > 1]
