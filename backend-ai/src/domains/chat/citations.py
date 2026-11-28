"""Page-level citations for chat answers.

The retrieval tools already return ``page_number`` and ``section`` for every
filing hit, and ``/chat/query`` returns them in ``sources``. The prose often
does not repeat them: asked about revenue growth, the agent wrote a correct
answer with no page at all, so the paper's "page-level citations" claim was
only true of the JSON, not of the answer.

Two layers:

* the sub-agent prompt asks for ``(page N)`` after every filing-derived claim;
* :func:`ensure_page_citations` is the deterministic fallback. If the answer
  contains no page reference and the turn retrieved at least one page, a short
  footer is appended. It never rewrites the model's prose, and it is a no-op
  when the model already cited a page or when nothing was retrieved.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

# "page 1", "pages 2-3", "p. 4", "pp. 5-6". Deliberately narrow: a bare "page"
# in prose ("on the next page") is not a citation.
_PAGE_REFERENCE = re.compile(r"\b(?:pages?|pp?\.)\s*\d+", re.IGNORECASE)

_SECTION_WORDS = {
    "mda": "MD&A",
    "md&a": "MD&A",
}


def mentions_page(text: str) -> bool:
    return bool(_PAGE_REFERENCE.search(text or ""))


def _section_label(section: str) -> str:
    cleaned = (section or "").strip()
    if not cleaned:
        return ""
    words = cleaned.replace("-", " ").replace("_", " ").split()
    return " ".join(_SECTION_WORDS.get(word.lower(), word) for word in words).strip()


def _source_lines(sources: Iterable[dict[str, Any]]) -> list[str]:
    """One line per distinct page, ordered by page number."""
    seen: dict[tuple[Any, Any, Any], str] = {}
    for source in sources or []:
        page = source.get("page_number")
        if page is None:
            continue
        page_end = source.get("page_end")
        kind = source.get("type") or "document"
        key = (kind, page, page_end)
        if key in seen:
            continue

        if page_end is not None and page_end != page:
            label = f"- pages {page}–{page_end}"
        else:
            label = f"- page {page}"
        section = _section_label(source.get("section") or "")
        if section:
            label += f" — {section}"
        if source.get("slide_title"):
            label += f" — {source['slide_title']}"
        if source.get("filing_date"):
            label += f" (filing dated {source['filing_date']})"
        if kind == "upload":
            label += " [uploaded document]"
        seen[key] = label

    return [seen[key] for key in sorted(seen, key=lambda item: (item[1], item[0]))]


def ensure_page_citations(answer: str, sources: Iterable[dict[str, Any]]) -> str:
    """Append a page footer when the answer cites no page but pages were read."""
    if mentions_page(answer):
        return answer

    lines = _source_lines(sources)
    if not lines:
        return answer

    body = answer.rstrip()
    separator = "\n\n" if body else ""
    return f"{body}{separator}**Sources**\n" + "\n".join(lines)
