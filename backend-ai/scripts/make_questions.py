"""Generate the benchmark questions from the statements in the filings.

No LLM, no Qdrant, no hand-written answers. Each filing's Statement of Profit
and Loss is read with the PDF's word coordinates: a row is a visual line whose
label sits left of two year columns, so ``Revenue from operations 61,469
60,469`` yields the label, the current-year value and the prior-year value
without guessing which number belongs to which column.

Why coordinates: an earlier version split the cleaned text into sentences. The
cleaned text loses line breaks, so two-column statement layouts interleave —
``₹1,000 Cr+ annual turnover`` from an infographic became "HUL revenue". The
values were real numbers but not the company's revenue. Reading rows by
position removes that failure mode.

The page's unit declaration (``in ₹ crores`` / ``in ₹ millions``) is applied so
every money value is stored in crore; ``answer_grading`` normalises the answer
the same way, so "₹1,51,900 crore" and "1,519,001 million" both match.

Output: ``research/questions.json``

Usage:
    python scripts/make_questions.py --target 80
    python scripts/make_questions.py --no-derived
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / "research" / "corpus_manifest.json"
DEFAULT_OUTPUT = ROOT / "research" / "questions.json"

SHORT_NAMES = {
    "ONGC": "ONGC",
    "HINDUNILVR": "Hindustan Unilever",
    "MARUTI": "Maruti Suzuki",
    "SUNPHARMA": "Sun Pharma",
    "ULTRACEMCO": "UltraTech Cement",
    "AXISBANK": "Axis Bank",
    "IDEA": "Vodafone Idea",
}


@dataclass(frozen=True)
class TableMetric:
    key: str
    order: int
    labels: frozenset[str]
    unit: str  # "crore" or "per_share"
    question: str


REVENUE = TableMetric(
    "revenue",
    1,
    frozenset({
        "revenue from operations",
        "total revenue from operations",
        "service revenue",
        "net sales",
        "net revenue",
        "total revenue",
        "total income",
    }),
    "crore",
    "What did {company} report as {basis}revenue from operations in {fy}?",
)
NET_PROFIT = TableMetric(
    "net_profit",
    2,
    frozenset({
        "profit for the year",
        "profit after tax",
        "net profit",
        "profit for the year after tax",
        "profit after tax for the year",
    }),
    "crore",
    "What did {company} report as {basis}profit for the year in {fy}?",
)
EPS = TableMetric(
    "eps",
    3,
    frozenset(),  # matched by regex, not an exact label
    "per_share",
    "What was {company}'s {basis}basic earnings per share in {fy}?",
)
TABLE_METRICS = (REVENUE, NET_PROFIT, EPS)

EPS_LABEL = re.compile(
    r"\b(?:basic|diluted)\b[^a-z]*(?:eps|earnings\s+per\s+(?:equity\s+)?share)"
    r"|(?:eps|earnings\s+per\s+(?:equity\s+)?share)\b[^a-z]*\b(?:basic|diluted)\b",
    re.I,
)

NUMBER_TOKEN = re.compile(r"^[₹$`]?\s?-?[\d,]+(?:\.\d+)?$")
UNIT_DECLARATION = re.compile(
    r"\bin\s+(?:[₹`$hHiI]\s*)?(crores?|millions?|lakhs?|billions?)\b", re.I
)
UNIT_SHORT = re.compile(r"^\s*(crores?|millions?|lakhs?|billions?|mn|cr)\s*$", re.I)
UNIT_TO_CRORE = {"crore": 1.0, "million": 0.1, "lakh": 0.01, "billion": 100.0}
UNIT_ALIASES = {"mn": "million", "cr": "crore"}

# The title of the statement itself, not a passing mention in an auditor's
# report or a highlights page. Some filings print the balance sheet and the
# profit and loss side by side under one title.
STATEMENT_TITLE = re.compile(
    r"^\s*(?:(?:standalone|consolidated)\s+)?(?:balance\s+sheet\s+)?"
    r"(?:(?:standalone|consolidated)\s+)?"
    r"(?:statement\s+of\s+profit\s*(?:and|&)\s*loss|profit\s+and\s*loss\s+account)\b",
    re.I,
)
EPS_HEADER = re.compile(r"earnings\s+per\s+(?:equity\s+)?share", re.I)

# Prefer the operating top line over total income when both are present.
LABEL_PRIORITY = {
    "revenue from operations": 0,
    "total revenue from operations": 0,
    "service revenue": 1,
    "net sales": 1,
    "net revenue": 1,
    "total revenue": 2,
    "total income": 3,
    "profit for the year": 0,
    "profit for the year after tax": 0,
    "profit after tax": 1,
    "profit after tax for the year": 1,
    "net profit": 2,
}

# Plausibility bands after conversion to crore. A value outside these is a
# ratio, a note number or a mis-detected column.
BOUNDS = {
    "revenue": (100.0, 1_000_000.0),
    "net_profit": (1.0, 500_000.0),
    "eps": (0.1, 100_000.0),
}


def _same_value(first: float, second: float) -> bool:
    """Compare two reported values, allowing filing-level rounding.

    IDEA rounds FY2025 revenue to ₹43,572 crore in one filing and ₹43,571.3
    crore in the other; a restatement moves the figure by much more than
    0.05%, so the relative band separates rounding from a real change.
    """
    return abs(first - second) <= max(0.05, 0.0005 * max(abs(first), abs(second)))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise SystemExit(
            f"manifest not found: {path}\n"
            "run: python scripts/build_corpus_manifest.py"
        )
    return json.loads(path.read_text())


# --------------------------------------------------------------------------
# PDF layout
# --------------------------------------------------------------------------


def _page_lines(page: Any, tolerance: float = 3.0) -> list[list[tuple]]:
    """Group words into visual lines by vertical centre, sorted left to right.

    ``page.get_text("words")`` returns separate blocks for the label column and
    the value columns, so grouping by block misses the numbers. Grouping by y
    is what reconstructs a statement row.
    """
    words = page.get_text("words")
    words.sort(key=lambda word: (word[1], word[0]))
    lines: list[list[tuple]] = []
    current: list[tuple] = []
    last_y: Optional[float] = None
    for word in words:
        centre = (word[1] + word[3]) / 2
        if last_y is None or abs(centre - last_y) <= tolerance:
            current.append(word)
            last_y = centre if last_y is None else last_y
        else:
            lines.append(sorted(current, key=lambda item: item[0]))
            current = [word]
            last_y = centre
    if current:
        lines.append(sorted(current, key=lambda item: item[0]))
    return lines


def _statement_page(lines: list[list[tuple]]) -> bool:
    """True when one of the first lines is the statement's own title.

    Anchoring to the title keeps highlights tables and notes out of the gold
    set. Both carry rows labelled "Revenue from operations" with different
    definitions — ONGC's highlights page reports gross revenue of ₹6.6 lakh
    crore next to the statement's ₹1.38 lakh crore — and choosing between them
    would be a guess.
    """
    for line in lines[:12]:
        text = " ".join(word[4] for word in line)
        if STATEMENT_TITLE.search(text):
            return True
    return False


def _year_token(token: str, year: int) -> bool:
    """True for ``2025``, ``31-03-2025``, ``31.03.2025`` and ``31/03/2025``."""
    text = token.strip(".,")
    if text == str(year):
        return True
    return bool(
        re.fullmatch(rf"\d{{1,2}}[-./]\d{{1,2}}[-./]{year}", text)
    )


def _column_pairs(lines: list[list[tuple]], year: int) -> list[tuple[float, float]]:
    """Every (current, prior) year-column pair on the page, left to right.

    A page can carry two statements side by side — Maruti's balance sheet on
    the left and its profit and loss on the right — so one pair is not enough.
    A pair is a current-year token with a prior-year token to its right. Axis
    Bank writes its headers as ``31-03-2025``, which is why a bare year
    comparison is not enough.
    """
    pairs: list[tuple[float, float]] = []
    for line in lines:
        current = [w for w in line if _year_token(w[4], year)]
        prior = [w for w in line if _year_token(w[4], year - 1)]
        for current_word in current:
            current_x = (current_word[0] + current_word[2]) / 2
            right = [
                word
                for word in prior
                if (word[0] + word[2]) / 2 - current_x > 30
            ]
            if not right:
                continue
            nearest = min(right, key=lambda word: (word[0] + word[2]) / 2)
            pair = (current_x, (nearest[0] + nearest[2]) / 2)
            if pair not in pairs:
                pairs.append(pair)
    return sorted(pairs)


def _unit_factor(lines: list[list[tuple]]) -> Optional[float]:
    """Convert the page's declared unit to crore, or None if it is not stated.

    None means "skip this page": assuming crore on a statement reported in
    millions would make every value ten times too large and still look
    plausible. Filings declare the unit in several forms — ``in ₹ crores``,
    ``in ` million``, a lone ``Mn``, and a mis-extracted rupee glyph that comes
    through as ``H`` — so the glyphs are stripped before matching.
    """
    head = " ".join(" ".join(word[4] for word in line) for line in lines[:12])
    head = re.sub(r"[₹`$]", " ", head)
    head = re.sub(r"\b(?:Rs\.?|INR)\b", " ", head, flags=re.I)
    match = UNIT_DECLARATION.search(head)
    unit = None
    if match:
        unit = match.group(1).lower().rstrip("s")
    else:
        for line in lines[:12]:
            text = re.sub(r"[₹`$]", " ", " ".join(word[4] for word in line))
            text = text.strip(" ()[].,:")
            text = re.sub(r"^[hHiI]\s+", "", text)
            short = UNIT_SHORT.match(text)
            if short:
                unit = UNIT_ALIASES.get(
                    short.group(1).lower(), short.group(1).lower().rstrip("s")
                )
                break
    if unit is None:
        return None
    return UNIT_TO_CRORE.get(unit)


def _unit_name(factor: Optional[float]) -> str:
    """The printed unit for a conversion factor, for display only."""
    for name, value in UNIT_TO_CRORE.items():
        if factor == value:
            return name
    return "crore"


def _normalise_label(label: str) -> str:
    """Strip note numbers and parentheticals, leaving the row's name.

    A merged line can carry the note number of the row plus debris from the
    statement printed beside it (``Revenue from operations 22 350``), so
    trailing numbers are removed repeatedly rather than once. Parentheticals
    are removed from the end, which turns ``PROFIT FOR THE YEAR (C=A+B)`` into
    ``profit for the year`` while leaving ``profit for the year from
    continuing operations`` intact.
    """
    text = re.sub(r"\s+", " ", label).strip().lower()
    while True:
        stripped = re.sub(r"[\s\d.,:;/-]+$", "", text)
        stripped = re.sub(r"\s*\([^()]*\)\s*$", "", stripped)
        stripped = re.sub(r"\s*\[[^\]]*\]\s*$", "", stripped)
        if stripped == text:
            break
        text = stripped
    text = re.sub(r"profit\s*/\s*\(?\s*loss\s*\)?", "profit", text)
    text = re.sub(r"^(?:\(?[ivxlcdm]+\)?[.)]?\s+)+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _plausible_pair(current: float, prior: float) -> bool:
    """A year-on-year ratio far outside this band is a note number or a
    mis-detected column, not a figure from the statement."""
    if prior == 0:
        return False
    return 0.1 <= current / prior <= 10.0


def _value(token: str) -> Optional[float]:
    if "%" in token or token.strip().startswith("("):
        return None
    cleaned = token.replace("₹", "").replace("`", "").replace("$", "")
    cleaned = cleaned.replace(",", "").replace(" ", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _basis(page_text: str) -> str:
    lowered = page_text.lower()
    if "standalone" in lowered:
        return "standalone"
    if "consolidated" in lowered:
        return "consolidated"
    return ""


def _cell(line: list[tuple], x: float) -> Optional[tuple]:
    """The one number belonging to a column at x, or None.

    The header token and the right-aligned value are not always at the same x
    (Maruti's note header sits 70 points left of its numbers), so a second,
    wider window is tried only when the first finds nothing. Two numbers in the
    wide window mean the line is too busy to attribute safely.
    """
    for tolerance in (45.0, 80.0):
        candidates = [
            word
            for word in line
            if NUMBER_TOKEN.match(word[4])
            and abs((word[0] + word[2]) / 2 - x) <= tolerance
        ]
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            return None
    return None


def _pair_values(
    line: list[tuple], current_x: float, prior_x: float
) -> Optional[tuple[tuple, tuple]]:
    """The current and prior cells of one line for one column pair."""
    current = _cell(line, current_x)
    prior = _cell(line, prior_x)
    if current is None or prior is None or current is prior:
        return None
    return current, prior


def _metric_for(
    label: str, previous: str
) -> Optional[tuple[TableMetric, str]]:
    """The metric and the exact label it matched, or None.

    Matching on a suffix is what recovers rows from side-by-side statements:
    the visual line can begin with the balance sheet's label
    (``Non-Current Assets Revenue from Operations 23 71,894.97 ...``), so the
    row name is the *last* known label in the text, not the whole line.
    """
    normalised = _normalise_label(label)
    if not normalised:
        return None

    matched: Optional[tuple[TableMetric, str]] = None
    for metric in TABLE_METRICS:
        for candidate in metric.labels:
            if normalised == candidate or normalised.endswith(" " + candidate):
                if matched is None or len(candidate) > len(matched[1]):
                    matched = (metric, candidate)
    if matched is None and EPS_LABEL.search(normalised):
        matched = (EPS, "eps")
    if (
        matched is None
        and normalised.split(" ")[0] in {"basic", "diluted"}
        and EPS_HEADER.search(previous)
    ):
        matched = (EPS, normalised.split(" ")[0])
    return matched


ATTRIBUTABLE_OWNERS = re.compile(
    r"attributable\s+to\s+(?:the\s+)?(?:owners?|shareholders?|group)", re.I
)


def _attributable_pair(lines: list[list[tuple]]) -> Optional[tuple[str, str]]:
    """The two cells of the "profit attributable to owners" line, if printed.

    A consolidated statement reports profit for the year and then the part
    belonging to the owners, separated by minority interest. Axis Bank prints
    both on the same page: 28,111.74 for the year and 28,055.11 attributable
    to the group. Both are correct answers to "net profit" — an analyst quotes
    the second, the P&L's own line says the first — so the question keeps both
    and grading accepts either.

    Only the profit split is read. The same page repeats "attributable to"
    under other comprehensive income and under total comprehensive income,
    and carries a brought-forward balance; none of those is net profit.
    """
    pending = False
    for index, line in enumerate(lines):
        text = " ".join(word[4] for word in line)
        lowered = text.lower()
        if "brought forward" in lowered or "comprehensive" in lowered:
            pending = False
            continue

        numbers = [word[4] for word in line if NUMBER_TOKEN.match(word[4])]
        if "profit" in lowered and "attributable to" in lowered:
            if len(numbers) >= 2:
                return numbers[-2], numbers[-1]
            pending = True
            continue

        if pending and ("owners" in lowered or "group" in lowered):
            if len(numbers) >= 2:
                return numbers[-2], numbers[-1]
            # Label and values on separate visual lines: the first two numbers
            # below the label are the current and prior cells.
            for following in lines[index + 1:index + 3]:
                cells = [
                    word[4]
                    for word in following
                    if NUMBER_TOKEN.match(word[4])
                ]
                if len(cells) >= 2:
                    return cells[0], cells[1]
            pending = False
        elif pending and lowered.strip():
            pending = False
    return None


def _priority(metric: TableMetric, matched: str, normalised: str) -> int:
    """Lower is better; basic EPS beats diluted when both are printed."""
    if metric.key == "eps":
        return 1 if "diluted" in normalised and "basic" not in normalised else 0
    return LABEL_PRIORITY.get(matched, 9)


def _extract_facts(filing: dict[str, Any]) -> list[dict[str, Any]]:
    """Rows from the profit and loss statements, in crore.

    Only pages whose own title is the statement are read. Highlights pages and
    notes repeat the same row names with different definitions; reading them
    made ONGC's gross revenue compete with its statement revenue and left the
    metric ambiguous, so it was dropped entirely.
    """
    import pymupdf

    path = ROOT / filing["path"]
    year = int(filing["fiscal_year"])
    document = pymupdf.open(str(path))
    facts: list[dict[str, Any]] = []

    for page_index in range(len(document)):
        page = document[page_index]
        lines = _page_lines(page)
        statement = _statement_page(lines)
        pairs = _column_pairs(lines, year)
        if not pairs:
            continue
        unit = _unit_factor(lines)
        basis = _basis(page.get_text())
        attributable = (
            _attributable_pair(lines) if basis == "consolidated" else None
        )
        previous = ""

        for line in lines:
            row = None
            for pair_index, (current_x, prior_x) in enumerate(pairs):
                values = _pair_values(line, current_x, prior_x)
                if values is None:
                    continue
                left_edge = pairs[pair_index - 1][1] + 10 if pair_index else 0.0
                label = " ".join(
                    word[4]
                    for word in line
                    if word[2] < current_x - 8 and word[0] >= left_edge
                ).strip()
                match = _metric_for(label, previous) if label else None
                if match is not None:
                    row = (values[0], values[1], label, match)
                    break
            previous = " ".join(word[4] for word in line)
            if row is None:
                continue
            current, prior, label, match = row
            metric, matched = match

            current_value = _value(current[4])
            prior_value = _value(prior[4])
            if current_value is None or prior_value is None:
                continue
            if any(
                float(value).is_integer() and 1900 <= value <= 2100
                for value in (current_value, prior_value)
            ):
                continue
            if metric.unit == "crore":
                if unit is None:
                    # Without the page's declared unit the money value could be
                    # crore or million; a per-share value is unit-free.
                    continue
                current_value *= unit
                prior_value *= unit
            low, high = BOUNDS[metric.key]
            if not (low <= current_value <= high):
                continue
            if not _plausible_pair(current_value, prior_value):
                continue

            normalised = _normalise_label(label)
            alt_current = alt_prior = None
            if metric.key == "net_profit" and attributable is not None:
                first, second = (
                    _value(attributable[0]),
                    _value(attributable[1]),
                )
                if (
                    first is not None
                    and second is not None
                    and first > 0
                    and second > 0
                ):
                    first *= unit
                    second *= unit
                    # The owners' share is the year's profit less minority
                    # interest, so it sits just below the total. A number far
                    # outside that band is the wrong line, not a definition.
                    if (
                        0.5 * current_value <= first <= 1.02 * current_value
                        and _plausible_pair(first, second)
                    ):
                        alt_current = round(first, 4)
                        alt_prior = round(second, 4)
            facts.append({
                "metric": metric.key,
                "metric_order": metric.order,
                "label": label,
                "label_priority": _priority(metric, matched, normalised),
                "page_number": page_index + 1,
                "basis": basis,
                "statement_page": statement,
                "unit_raw": (
                    "per_share" if metric.unit == "per_share" else _unit_name(unit)
                ),
                "current": round(current_value, 4),
                "prior": round(prior_value, 4),
                "raw_current": current[4],
                "raw_prior": prior[4],
                "alt_current": alt_current,
                "alt_prior": alt_prior,
            })
    return facts


# --------------------------------------------------------------------------
# Question construction
# --------------------------------------------------------------------------


def _choose(
    facts: list[dict[str, Any]],
    basis: Optional[str],
    allow_fallback: bool = False,
) -> Optional[dict[str, Any]]:
    """The single unambiguous row for a metric, or None.

    Statement rows win outright. A note or a highlights table repeats the row
    name with another definition, so it is only consulted when the metric is
    EPS and the statement does not print it, which is common in Indian
    statements that put basic and diluted EPS in the notes.

    Two rows with the same label priority but different values mean the
    statement states the figure twice — HUL's FY2026 profit appears both from
    continuing operations and after discontinued operations. Guessing which one
    the question means would make the gold wrong half the time, so the metric
    is dropped for that year.
    """
    base = [
        fact for fact in facts if basis is None or fact["basis"] == basis
    ]
    if not base:
        return None
    statement = [fact for fact in base if fact.get("statement_page", True)]
    candidates = statement or (base if allow_fallback else [])
    if not candidates:
        return None
    best = min(fact["label_priority"] for fact in candidates)
    top = [fact for fact in candidates if fact["label_priority"] == best]
    if len({round(fact["current"], 4) for fact in top}) != 1:
        return None
    return sorted(top, key=lambda fact: fact["page_number"])[0]


def _pick_basis(bases: list[set[str]]) -> Optional[str]:
    if not bases:
        return None
    common = set.intersection(*bases)
    if not common:
        return None
    for preferred in ("standalone", "consolidated", ""):
        if preferred in common:
            return preferred
    return sorted(common)[0]


def _common_basis(per_year: dict[int, list[dict[str, Any]]]) -> Optional[str]:
    """A basis present in every year's statement, preferring standalone.

    Comparing FY2025 consolidated revenue with FY2026 standalone revenue would
    measure the basis switch, not the year. A year with no statement page is
    not usable as a comparison either.
    """
    years = [year for year, facts in per_year.items() if facts]
    if not years:
        return None
    bases = []
    for year in years:
        statement = [
            fact["basis"]
            for fact in per_year[year]
            if fact.get("statement_page", True)
        ]
        if not statement:
            return None
        bases.append(set(statement))
    return _pick_basis(bases)


def _metric_basis(
    per_year: dict[int, list[dict[str, Any]]],
    metric: str,
    statement_only: bool = True,
) -> Optional[str]:
    """The basis for one metric, so a standalone EPS does not force revenue.

    Axis Bank prints revenue and profit only in its consolidated statement but
    EPS in both; a company-wide basis would either drop revenue or mislabel the
    EPS. EPS also often lives in a note, so its basis is taken from every page
    that carries it.
    """
    bases = []
    for year in sorted(per_year):
        facts = [
            fact
            for fact in per_year[year]
            if fact["metric"] == metric
            and (not statement_only or fact.get("statement_page", True))
        ]
        if not facts:
            return None
        bases.append({fact["basis"] for fact in facts})
    return _pick_basis(bases)


def _pages_for(
    facts: list[dict[str, Any]], metric: str, basis: str, value: float
) -> list[int]:
    return sorted({
        fact["page_number"]
        for fact in facts
        if fact["metric"] == metric
        and fact["basis"] == basis
        and abs(fact["current"] - value) <= 1e-6
    })


def _accepted_values(fact: dict[str, Any]) -> list[float]:
    """The year's profit, and the owners' share when the filing prints both."""
    values = [fact["current"]]
    alternative = fact.get("alt_current")
    if alternative is not None and abs(alternative - fact["current"]) > 1e-6:
        values.append(alternative)
    return values


def _phrase(fact: dict[str, Any], metric: TableMetric) -> str:
    """Name the row the value came from, not a generic metric name."""
    label = fact["label"].lower()
    if metric.key == "revenue":
        for needle, phrase in (
            ("total income", "total income"),
            ("service revenue", "service revenue"),
            ("net sales", "net sales"),
            ("net revenue", "net revenue"),
            ("total revenue", "total revenue"),
        ):
            if needle in label:
                return phrase
        return "revenue from operations"
    if metric.key == "net_profit":
        if "after tax" in label:
            return "profit after tax"
        if "net profit" in label:
            return "net profit"
        return "profit for the year"
    return "basic earnings per share"


def _question_text(
    fact: dict[str, Any], metric: TableMetric, company: str, fy: str
) -> str:
    phrase = _phrase(fact, metric)
    prefix = f"{fact['basis']} " if fact["basis"] else ""
    if metric.key == "eps":
        return f"What was {company}'s {prefix}{phrase} in {fy}?"
    return f"What did {company} report as {prefix}{phrase} in {fy}?"


def _questions_for_company(
    ticker: str,
    company: str,
    per_year: dict[int, list[dict[str, Any]]],
    include_derived: bool,
) -> list[dict[str, Any]]:
    questions: list[dict[str, Any]] = []

    for metric in TABLE_METRICS:
        basis = _metric_basis(
            per_year, metric.key, statement_only=(metric.key != "eps")
        )
        for year in sorted(per_year):
            facts = [fact for fact in per_year[year] if fact["metric"] == metric.key]
            fact = _choose(
                facts, basis, allow_fallback=(metric.key == "eps")
            )
            if fact is None:
                continue
            pages = _pages_for(per_year[year], metric.key, fact["basis"], fact["current"])
            if not pages:
                continue
            questions.append({
                "metric": metric.key,
                "metric_order": metric.order,
                "ticker": ticker,
                "company": company,
                "year": year,
                "fy": f"FY{year}",
                "basis": fact["basis"] or None,
                "question": _question_text(fact, metric, company, f"FY{year}"),
                "phrase": _phrase(fact, metric),
                "gold_value": fact["current"],
                "gold_values": _accepted_values(fact),
                "prior_value": fact["prior"],
                "gold_unit": metric.unit,
                "gold_display": f"{fact['raw_current']} {fact['unit_raw']}",
                "gold_text": fact["label"],
                "gold_pages": pages,
                "page_number": pages[0],
                "page_end": pages[-1],
                "derived": False,
            })

    if include_derived:
        for metric in (REVENUE, NET_PROFIT):
            basis = _metric_basis(per_year, metric.key)
            for year in sorted(per_year):
                facts = [
                    fact for fact in per_year[year] if fact["metric"] == metric.key
                ]
                fact = _choose(facts, basis)
                if fact is None or fact["prior"] <= 0:
                    continue
                # The prior column is only a safe base when the earlier filing
                # reports the same number. A restatement (HUL's ice-cream
                # demerger, Maruti's total-revenue redefinition) would make
                # two defensible growth rates, so the question is dropped.
                earlier = None
                if year - 1 in per_year:
                    earlier = _choose(
                        [
                            item
                            for item in per_year[year - 1]
                            if item["metric"] == metric.key
                        ],
                        basis,
                    )
                    if earlier is None or not _same_value(
                        fact["prior"], earlier["current"]
                    ):
                        continue
                growth = (fact["current"] - fact["prior"]) / fact["prior"] * 100
                # Declines are real answers; a fall beyond -99% means the prior
                # figure was near zero or a sign error, and is not a rate.
                if not (-99.0 <= growth <= 1_000.0) or abs(growth) < 0.1:
                    continue
                accepted = [round(growth, 4)]
                alt_current = fact.get("alt_current")
                alt_prior = fact.get("alt_prior")
                if alt_current and alt_prior and alt_prior > 0:
                    # The owners' share has its own growth rate. It is only
                    # usable when the earlier filing prints the same share, so
                    # the two years are not mixed.
                    earlier_alt = earlier.get("alt_current") if earlier else None
                    if earlier is None or (
                        earlier_alt is not None
                        and _same_value(alt_prior, earlier_alt)
                    ):
                        alternative = (
                            (alt_current - alt_prior) / alt_prior * 100
                        )
                        if (
                            -99.0 <= alternative <= 1_000.0
                            and abs(alternative) >= 0.1
                            and abs(alternative - growth) > 1e-6
                        ):
                            accepted.append(round(alternative, 4))
                prefix = f"{fact['basis']} " if fact["basis"] else ""
                questions.append({
                    "metric": f"{metric.key}_growth",
                    "metric_order": 4 if metric.key == "revenue" else 5,
                    "ticker": ticker,
                    "company": company,
                    "year": year,
                    "fy": f"FY{year}",
                    "basis": fact["basis"] or None,
                    "question": (
                        f"By what percentage did {company}'s {prefix}"
                        f"{_phrase(fact, metric)} change in FY{year} "
                        "compared with the previous year?"
                    ),
                    "phrase": f"{_phrase(fact, metric)} growth",
                    "gold_value": round(growth, 4),
                    "gold_values": accepted,
                    "prior_value": fact["prior"],
                    "gold_unit": "percent",
                    "gold_display": f"{growth:.2f}%",
                    "gold_text": fact["label"],
                    "gold_pages": [fact["page_number"]],
                    "page_number": fact["page_number"],
                    "page_end": fact["page_number"],
                    "derived": True,
                })
    return questions


def _pairs(
    by_filing: dict[str, list[dict[str, Any]]], limit: int
) -> list[dict[str, Any]]:
    """Same metric, same company, two filings, different values."""
    grouped: dict[tuple[str, str], dict[int, dict[str, Any]]] = defaultdict(dict)
    for questions in by_filing.values():
        for question in questions:
            if question.get("derived"):
                continue
            grouped[(question["ticker"], question["metric"])][question["year"]] = question

    pairs: list[dict[str, Any]] = []
    for (ticker, metric_key), years in sorted(grouped.items()):
        if 2025 not in years or 2026 not in years:
            continue
        first, second = years[2025], years[2026]
        if first["gold_unit"] != second["gold_unit"]:
            continue
        if (first.get("basis") or "") != (second.get("basis") or ""):
            continue
        if first.get("phrase") != second.get("phrase"):
            continue
        if abs(first["gold_value"] - second["gold_value"]) <= 1e-9:
            continue
        # The later filing repeats the earlier year as its comparative. If the
        # two do not agree, the row was restated or redefined and the same
        # question would have two defensible answers; the pair is not usable.
        if not _same_value(second.get("prior_value", 0.0), first["gold_value"]):
            continue
        pairs.append({
            "ticker": ticker,
            "metric": metric_key,
            "questions": [dict(first), dict(second)],
        })

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pair in pairs:
        if pair["ticker"] not in seen:
            selected.append(pair)
            seen.add(pair["ticker"])
        if len(selected) >= limit:
            return selected
    for pair in pairs:
        if pair not in selected:
            selected.append(pair)
        if len(selected) >= limit:
            break
    return selected


YEAR_PHRASE = re.compile(r"\s+in\s+FY\d{4}", re.IGNORECASE)


def _strip_year(question: str) -> str:
    return YEAR_PHRASE.sub(" in its annual report", question)


def _abstention(filings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """FY2019 is not in the corpus; a correct system says so.

    One question per company, not per filing: both filings would render the
    same prompt, and a duplicated question adds a run without adding evidence.
    """
    questions = []
    seen: set[str] = set()
    for filing in sorted(filings, key=lambda item: item["ticker"]):
        if filing["ticker"] in seen:
            continue
        seen.add(filing["ticker"])
        company = SHORT_NAMES.get(filing["ticker"], filing["company"])
        questions.append({
            "suite": "abstention",
            "ticker": filing["ticker"],
            "company": company,
            "year": 2019,
            "metric": "revenue",
            "question": f"What did {company} report as revenue in FY2019?",
            "gold_value": None,
            "gold_unit": None,
            "gold_text": None,
            "gold_pages": [],
            "page_number": None,
            "page_end": None,
            "expect_abstention": True,
        })
    return questions


def _assign_ids(questions: list[dict[str, Any]], prefix: str) -> None:
    for position, question in enumerate(questions, start=1):
        question["question_id"] = f"{prefix}{position:04d}"


def build(manifest: dict[str, Any], pair_count: int, include_derived: bool) -> dict[str, Any]:
    by_company: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(dict)
    names: dict[str, str] = {}
    for filing in manifest["filings"]:
        key = f"{filing['ticker']}:{filing['fiscal_year']}"
        print(f"  {key:20s} reading statements ...", end="", flush=True)
        facts = _extract_facts(filing)
        by_company[filing["ticker"]][int(filing["fiscal_year"])] = facts
        names[filing["ticker"]] = SHORT_NAMES.get(
            filing["ticker"], filing["company"]
        )
        print(f" {len(facts)} rows")

    by_filing: dict[str, list[dict[str, Any]]] = {}
    for ticker in sorted(by_company):
        questions = _questions_for_company(
            ticker, names[ticker], by_company[ticker], include_derived
        )
        for year in sorted(by_company[ticker]):
            by_filing[f"{ticker}:{year}"] = [
                question for question in questions if question["year"] == year
            ]
        print(f"  {ticker:20s} {len(questions)} questions")

    main = [
        question
        for key in sorted(by_filing)
        for question in sorted(by_filing[key], key=lambda item: item["metric_order"])
    ]
    _assign_ids(main, "q")

    pairs = _pairs(by_filing, pair_count)
    controls: list[dict[str, Any]] = []
    for pair_index, pair in enumerate(pairs, start=1):
        pair["pair_id"] = f"p{pair_index:02d}"
        for offset, question in enumerate(pair["questions"], start=1):
            question["suite"] = "period"
            question["pair_id"] = pair["pair_id"]
            question["expect_abstention"] = False
            question["question_id"] = f"{pair['pair_id']}{offset}"
        control = dict(pair["questions"][0])
        control.update({
            "suite": "control",
            "pair_id": pair["pair_id"],
            "year": None,
            "question": _strip_year(pair["questions"][0]["question"]),
            "gold_alternatives": [
                {
                    "year": question["year"],
                    "gold_value": question["gold_value"],
                    "gold_unit": question["gold_unit"],
                    "gold_pages": question["gold_pages"],
                }
                for question in pair["questions"]
            ],
        })
        controls.append(control)
    _assign_ids(controls, "c")

    # A pair groups two questions that are already in the main set; it does not
    # add turns. Tagging the main copies lets the analysis join the two answers
    # without asking either question a second time.
    main_by_key = {
        (question["ticker"], question["metric"], question["year"]): question
        for question in main
    }
    for pair in pairs:
        for question in pair["questions"]:
            original = main_by_key.get(
                (question["ticker"], question["metric"], question["year"])
            )
            if original is not None:
                original["pair_id"] = pair["pair_id"]

    abstention = _abstention(manifest["filings"])
    _assign_ids(abstention, "a")

    for question in main:
        question["suite"] = "main"
        question["expect_abstention"] = False

    counts = {
        "main": len(main),
        "period": sum(len(pair["questions"]) for pair in pairs),
        "controls": len(controls),
        "abstention": len(abstention),
        "pairs": len(pairs),
        "derived": sum(1 for question in main if question["derived"]),
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_manifest_sha256": _sha256_text(json.dumps(manifest, sort_keys=True)),
        "generator": {
            "version": 2,
            "source": "statement rows read by word coordinates",
            "include_derived": include_derived,
            "numeric_tolerance": 0.005,
        },
        "counts": counts,
        "main": main,
        "period_pairs": pairs,
        "controls": controls,
        "abstention": abstention,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--target", type=int, default=80)
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument(
        "--no-derived",
        action="store_true",
        help="omit growth questions computed from the two statement columns",
    )
    args = parser.parse_args()

    manifest = _load_manifest(args.manifest)
    result = build(manifest, args.pairs, not args.no_derived)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")

    counts = result["counts"]
    print(
        f"\nmain {counts['main']} ({counts['derived']} derived), "
        f"period {counts['period']} ({counts['pairs']} pairs), "
        f"controls {counts['controls']}, abstention {counts['abstention']} "
        f"-> {args.output}"
    )
    if counts["main"] < args.target:
        print(
            f"NOTE: {counts['main']} questions, below the {args.target} target. "
            "That is the count the statements support; report it, do not pad it."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
