"""Numeric and citation grading shared by question generation and analysis.

The benchmark gold is a number and a page. Both sides must be normalised the
same way or the accuracy number measures formatting rather than retrieval:
``₹ 60,000 crore``, ``Rs. 60,000 Cr`` and ``60000 crore`` are one value;
``7%`` and ``7 per cent`` are one value. Indian grouping (``1,23,456``) is
handled by the same parser.

Nothing here judges prose quality. It answers three narrow questions: does the
answer contain the gold number, does it cite the gold page, and does it say it
could not find the figure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

# `1,23,456` (Indian) and `1,234,567` (Western) both match the grouped branch.
NUMBER_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?")

CURRENCY_BEFORE = re.compile(r"(₹|\brs\.?\b|\binr\b)", re.IGNORECASE)
MULTIPLIER_RE = re.compile(
    r"\b(crores?|crs?\.?|lakhs?|lacs?|millions?|mns?|billions?|bns?|thousands?)\b",
    re.IGNORECASE,
)
PERCENT_AFTER = re.compile(r"^\s*(%|per\s*cent|percent|p\.c\.)", re.IGNORECASE)
PER_SHARE_AFTER = re.compile(r"^\s*(per\s+share|/\s*share|a\s+share)", re.IGNORECASE)
LAKH_CRORE_AFTER = re.compile(
    r"^\s*(lakhs?|lacs?)\s+(crores?|crs?)\b", re.IGNORECASE
)
COUNT_WORDS = re.compile(
    r"\b(employees?|people|workforce|headcount|stores?|outlets?|dealers?|"
    r"customers?|shareholders?|branches?|distributors?)\b",
    re.IGNORECASE,
)

CRORE_MULTIPLIER = {
    "crore": 1.0,
    "cr": 1.0,
    "lakh": 0.01,
    "lac": 0.01,
    "lacs": 0.01,
    "million": 0.1,
    "mn": 0.1,
    "billion": 100.0,
    "bn": 100.0,
    "thousand": 0.0001,
}

ABSTENTION_PHRASES = (
    "not available",
    "not disclosed",
    "not provided",
    "not mentioned",
    "not reported",
    "does not contain",
    "do not contain",
    "could not find",
    "couldn't find",
    "cannot find",
    "can't find",
    "unable to find",
    "unable to retrieve",
    "unable to locate",
    "no filing",
    "no annual report",
    "not indexed",
    "no data",
    "not in the indexed",
    "i don't have",
    "i do not have",
)


@dataclass(frozen=True)
class Number:
    """One numeric mention, normalised to a comparison unit."""

    value: float
    unit: str  # crore | percent | inr | inr_per_share | count | bare
    raw: str
    start: int
    end: int


def _unit_for(text: str, start: int, end: int) -> tuple[str, float]:
    """Return ``(unit, value_in_unit)`` for the number at ``[start, end)``."""
    before = text[max(0, start - 18):start]
    after = text[end:end + 32]

    if PERCENT_AFTER.match(after):
        return "percent", 1.0
    if PER_SHARE_AFTER.match(after):
        return "inr_per_share", 1.0
    if LAKH_CRORE_AFTER.match(after):
        # "₹1.5 lakh crore" is 150,000 crore, not 0.015 crore.
        return "crore", 100_000.0

    multiplier = MULTIPLIER_RE.search(after[:24])
    has_currency = bool(CURRENCY_BEFORE.search(before))
    if multiplier:
        word = multiplier.group(1).lower().rstrip(".")
        word = {
            "crores": "crore",
            "crs": "cr",
            "lakhs": "lakh",
            "lacs": "lac",
            "millions": "million",
            "mns": "mn",
            "billions": "billion",
            "bns": "bn",
            "thousands": "thousand",
        }.get(word, word)
        if word in CRORE_MULTIPLIER:
            return "crore", CRORE_MULTIPLIER[word]
    if has_currency:
        return "inr", 1.0
    if COUNT_WORDS.search(after[:30]) or COUNT_WORDS.search(before[-30:]):
        return "count", 1.0
    return "bare", 1.0


def parse_numbers(text: str) -> list[Number]:
    """Every number in ``text`` with its normalised unit."""
    numbers: list[Number] = []
    for match in NUMBER_RE.finditer(text):
        raw = match.group(0)
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        unit, multiplier = _unit_for(text, match.start(), match.end())
        numbers.append(
            Number(
                value=value * multiplier,
                unit=unit,
                raw=raw,
                start=match.start(),
                end=match.end(),
            )
        )
    return numbers


def _close(actual: float, expected: float, rel_tol: float) -> bool:
    if expected == 0:
        return abs(actual) <= rel_tol
    return abs(actual - expected) / abs(expected) <= rel_tol


def _within(actual: float, expected: float, unit: str, rel_tol: float) -> bool:
    """Unit-aware agreement.

    One relative tolerance for every unit is either too loose for per-share
    values or too tight for a crore figure quoted after a million-to-crore
    conversion. The bands below are wider than filing rounding and narrower
    than a different line item: Axis Bank's total net profit (28,111.74) and
    the portion attributable to the group (28,055.11) differ by 0.2%, and that
    is a different figure, not a rounding.
    """
    if unit == "percent":
        return abs(actual - expected) <= max(0.05, rel_tol * abs(expected))
    if unit in {"inr_per_share", "per_share"}:
        return abs(actual - expected) <= 0.01
    if unit in {"crore", "inr"}:
        return abs(actual - expected) <= max(0.05, 0.0002 * abs(expected))
    return _close(actual, expected, rel_tol)


DECLINE = re.compile(
    r"\b(?:decreas\w*|declin\w*|fell|fall\w*|drop\w*|down|lower\w*|"
    r"contract\w*|negative|reduc\w*|loss)\b",
    re.I,
)
INCREASE = re.compile(
    r"\b(?:increas\w*|grew|grow\w*|rise|rose|risen|up|higher|"
    r"expand\w*|positive|gain\w*)\b",
    re.I,
)


def match_numeric(
    answer: str,
    gold_value: float,
    gold_unit: str,
    rel_tol: float = 0.005,
) -> bool:
    """True when the answer states the gold value in the gold's unit.

    A count also accepts a bare number (``12,345 employees`` and ``12,345``),
    because prose often drops the noun. A year is never a count. A per-share
    value accepts ``₹85.28``, ``85.28 per share`` and a bare ``85.28``: EPS is
    quoted all three ways in practice, and the number itself is the check.
    """
    if gold_unit == "per_share":
        gold_unit = "inr_per_share"

    accepted = {gold_unit}
    if gold_unit == "count":
        accepted.add("bare")
    if gold_unit == "inr_per_share":
        accepted.update({"inr", "bare"})

    for number in parse_numbers(answer):
        if number.unit not in accepted:
            continue
        if gold_unit == "count" and 1900 <= number.value <= 2100:
            continue
        candidates = [number.value]
        if number.unit == "percent":
            # Prose carries the sign in words: "profit decreased by 6%" states
            # -6%. Reading only the digits would reject a correct decline.
            before = answer[max(0, number.start - 40):number.start]
            if DECLINE.search(before):
                candidates.append(-abs(number.value))
            if INCREASE.search(before):
                candidates.append(abs(number.value))
        for candidate in candidates:
            if _within(candidate, float(gold_value), gold_unit, rel_tol):
                return True
    return False


PAGE_PATTERNS = (
    re.compile(r"\(?\bpage\s*(?:no\.?\s*)?(\d{1,4})\b", re.IGNORECASE),
    re.compile(r"\bpp?\.\s*(\d{1,4})\b", re.IGNORECASE),
)
PAGE_RANGE = re.compile(
    r"\b(?:pages?|pp?\.)\s*(\d{1,4})\s*(?:-|–|—|\bto\b)\s*(\d{1,4})\b",
    re.IGNORECASE,
)


def page_citations(answer: str) -> list[int]:
    """Page numbers the answer cites, in order, without duplicates.

    A range is expanded: a chunk that starts on 492 and ends on 493 is cited
    as ``pages 492–493``, and a figure on either page is inside the span. A
    pathological range is capped so a typo cannot claim the whole report.
    """
    pages: list[int] = []
    for match in PAGE_RANGE.finditer(answer):
        first, last = int(match.group(1)), int(match.group(2))
        if first > last:
            first, last = last, first
        if last - first > 20:
            continue
        for page in range(first, last + 1):
            if page not in pages:
                pages.append(page)
    for pattern in PAGE_PATTERNS:
        for match in pattern.finditer(answer):
            page = int(match.group(1))
            if page not in pages:
                pages.append(page)
    return pages


def page_match(citations: Iterable[int], page_number: int, page_end: Optional[int]) -> bool:
    """A citation inside the gold chunk's page span counts as a match."""
    last = page_end if page_end is not None else page_number
    low, high = min(page_number, last), max(page_number, last)
    return any(low <= page <= high for page in citations)


def looks_abstained(answer: str) -> bool:
    lowered = answer.lower()
    return any(phrase in lowered for phrase in ABSTENTION_PHRASES)
