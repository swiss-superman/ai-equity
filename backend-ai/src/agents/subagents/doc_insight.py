"""Document insight sub-agent definition."""

from src.agents.prompts.doc_analysis import DOC_ANALYSIS_PROMPT
from src.agents.tools.vector_search import search_user_upload
from src.agents.tools.document import parse_pdf, parse_ppt, fetch_url


def get_doc_insight_subagent() -> dict:
    """Return the doc-insight sub-agent configuration."""
    return {
        "name": "doc-insight",
        "description": (
            "Analyse a document the user uploaded in THIS conversation, or a "
            "file path / URL they name here, with page-level citations. "
            "Requires an upload_id, a path, or a URL. "
            "Do NOT use for a company's published filings (annual reports, "
            "quarterly results): those are already indexed and belong to "
            "company-analysis."
        ),
        "system_prompt": DOC_ANALYSIS_PROMPT,
        "tools": [
            search_user_upload,
            parse_pdf,
            parse_ppt,
            fetch_url,
        ],
    }
