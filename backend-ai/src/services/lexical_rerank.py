"""Lexical reranking of the dense filing candidates.

Dense embeddings are good at recall and poor at ranking a page of table rows.
On the 58-question benchmark the gold statement page was inside the dense top
50 for 36 questions but inside the top 10 for only 15: the vector put a
highlights paragraph or an MD&A sentence above the statement, and the statement
itself was already in the candidate pool.

BM25 over those same 50 candidates lifts the top-10 count to 31 without
reindexing and without a second embedding call. The dense score is kept as a
small tie-breaker (0.2 on z-scores) so a paraphrase with no lexical overlap
falls back to semantic order instead of an arbitrary one.

The candidate pool is the caller's job: this module only reorders what it is
given, and never adds a chunk the dense search did not retrieve.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

TOKEN = re.compile(r"[a-z0-9]+")

# Question scaffolding and generic financial prose. The metric words
# (revenue, profit, income, earnings, share, consolidated) stay in: they are
# what separates one statement row from another.
STOPWORDS = frozenset(
    """
    a an the and or of to in on for with as at by from is was were be been
    being this that these those it its what which who whom whose how much many
    did do does report reported say said year years compared comparison
    previous change percentage approximately about please give show tell us
    """.split()
)

BM25_K1 = 1.2
BM25_B = 0.75
DENSE_WEIGHT = 0.2


def tokenise(text: str) -> list[str]:
    """Lower-case terms, with ``FY2025`` also searchable as ``2025``.

    A statement header prints "31st March, 2025", never "FY2025", so the year
    has to be normalised or it never matches the page it is meant to select.
    """
    tokens: list[str] = []
    for word in TOKEN.findall((text or "").lower()):
        if word in STOPWORDS:
            continue
        if word.startswith("fy") and word[2:].isdigit():
            tokens.append(word[2:])
        tokens.append(word)
    return tokens


def bm25_scores(
    query: str,
    documents: list[str],
    k1: float = BM25_K1,
    b: float = BM25_B,
) -> list[float]:
    """Okapi BM25 of ``query`` against each document, scored in place."""
    terms = set(tokenise(query))
    if not terms or not documents:
        return [0.0] * len(documents)

    tokenised = [tokenise(document) for document in documents]
    total = len(tokenised)
    average = sum(len(document) for document in tokenised) / max(1, total)

    document_frequency: Counter[str] = Counter()
    for document in tokenised:
        document_frequency.update(set(document))

    scores: list[float] = []
    for document in tokenised:
        frequencies = Counter(document)
        length = len(document)
        score = 0.0
        for term in terms:
            frequency = frequencies.get(term, 0)
            if not frequency:
                continue
            inverse = math.log(
                (total - document_frequency[term] + 0.5)
                / (document_frequency[term] + 0.5)
                + 1.0
            )
            score += inverse * (
                frequency * (k1 + 1)
                / (
                    frequency
                    + k1 * (1 - b + b * length / max(1.0, average))
                )
            )
        scores.append(score)
    return scores


def _zscore(values: list[float]) -> list[float]:
    if not values:
        return []
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    deviation = math.sqrt(variance)
    if deviation == 0:
        return [0.0] * len(values)
    return [(value - mean) / deviation for value in values]


def rerank(
    query: str,
    hits: list[dict[str, Any]],
    limit: int,
    dense_weight: float = DENSE_WEIGHT,
) -> list[dict[str, Any]]:
    """Reorder dense ``hits`` by BM25, with the dense score as a tie-breaker.

    The returned dicts keep every payload field, add ``dense_score``, and set
    ``score`` to the fused value so callers can still sort on one number.
    """
    if not hits:
        return []
    if len(hits) == 1:
        return [dict(hits[0])][:limit]

    dense = [
        float(hit.get("dense_score", hit.get("score", 0.0)) or 0.0)
        for hit in hits
    ]
    lexical = bm25_scores(query, [hit.get("text") or "" for hit in hits])
    lexical_z = _zscore(lexical)
    dense_z = _zscore(dense)
    fused = [
        lexical_z[index] + dense_weight * dense_z[index]
        for index in range(len(hits))
    ]

    order = sorted(range(len(hits)), key=lambda index: (-fused[index], index))
    ranked: list[dict[str, Any]] = []
    for index in order[:limit]:
        hit = dict(hits[index])
        hit["score"] = round(fused[index], 6)
        hit["dense_score"] = round(dense[index], 6)
        ranked.append(hit)
    return ranked
