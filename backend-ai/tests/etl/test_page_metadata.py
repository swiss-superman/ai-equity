"""Tests for page-aware extraction and chunking."""

import sys
import types

from src.etl.document_processor import DocumentProcessor
from src.etl.text_processor import SemanticChunker


def test_text_document_gets_single_page(tmp_path):
    path = tmp_path / "filing.txt"
    path.write_text("Revenue was 100 crore. Net profit was 10 crore.", encoding="utf-8")

    doc = DocumentProcessor().process_document(str(path))

    assert doc["text"].startswith("Revenue")
    assert doc["pages"] == [
        {"page_number": 1, "text": doc["text"]},
    ]


def test_pdf_pages_keep_numbers_and_tables(monkeypatch):
    class FakePage:
        def __init__(self, text, tables=None):
            self._text = text
            self._tables = tables or []

        def extract_text(self):
            return self._text

        def extract_tables(self):
            return self._tables

    class FakePdf:
        def __init__(self, pages):
            self.pages = pages

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    pages = [
        FakePage("Page one text"),
        FakePage("", [[["Metric", "Value"], ["Revenue", "100"]]]),
    ]
    fake_module = types.SimpleNamespace(open=lambda _path: FakePdf(pages))
    monkeypatch.setitem(sys.modules, "pdfplumber", fake_module)

    extracted = DocumentProcessor().extract_pages_from_pdf("ignored.pdf")

    assert [p["page_number"] for p in extracted] == [1, 2]
    assert extracted[0]["text"] == "Page one text"
    # Table content is preserved as markdown so it survives chunking.
    assert "| Metric | Value |" in extracted[1]["text"]
    assert "| Revenue | 100 |" in extracted[1]["text"]


def test_empty_pages_are_dropped(monkeypatch):
    class FakePage:
        def __init__(self, text):
            self._text = text

        def extract_text(self):
            return self._text

        def extract_tables(self):
            return []

    class FakePdf:
        pages = [FakePage(""), FakePage("real text"), FakePage("   ")]

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake_module = types.SimpleNamespace(open=lambda _path: FakePdf())
    monkeypatch.setitem(sys.modules, "pdfplumber", fake_module)

    extracted = DocumentProcessor().extract_pages_from_pdf("ignored.pdf")

    assert [p["page_number"] for p in extracted] == [2]


def test_chunk_pages_records_page_span():
    pages = [
        {"page_number": 1, "text": "a b c"},
        {"page_number": 2, "text": "d e f"},
    ]
    chunks = SemanticChunker(chunk_size=4, overlap=0).chunk_pages(pages)

    assert len(chunks) == 2
    assert chunks[0]["page_number"] == 1
    assert chunks[0]["page_end"] == 2      # chunk crosses the page boundary
    assert chunks[1]["page_number"] == 2
    assert chunks[1]["page_end"] == 2


def test_chunk_pages_keeps_sections():
    pages = [{
        "page_number": 3,
        "text": "Business Overview the company sells software. Risk Factors "
                "currency and client concentration.",
    }]
    chunks = SemanticChunker(chunk_size=6, overlap=0).chunk_pages(pages)

    sections = [c["section"] for c in chunks]
    assert "business_overview" in sections
    assert "risk_factors" in sections
    assert all(c["page_number"] == 3 for c in chunks)


def test_chunk_text_has_no_page_keys():
    chunks = SemanticChunker(chunk_size=50, overlap=0).chunk_text("plain text here")

    assert chunks
    assert "page_number" not in chunks[0]
    assert "page_end" not in chunks[0]


def test_overlap_equal_to_chunk_size_terminates():
    chunker = SemanticChunker(chunk_size=5, overlap=5)
    chunks = chunker.chunk_text(" ".join(str(i) for i in range(20)))

    assert len(chunks) > 0
    assert chunks[-1]["end_position"] == 20


def test_start_position_is_global_across_sections():
    text = "intro words here Business Overview alpha beta gamma Risk Factors delta epsilon"
    chunks = SemanticChunker(chunk_size=100, overlap=0).chunk_text(text)

    starts = [c["start_position"] for c in chunks]
    assert starts == sorted(starts)
    assert len(set(starts)) == len(starts)
