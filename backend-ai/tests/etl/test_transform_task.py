"""Tests for the transform task's page propagation and return shape."""

from src.etl.transform_task import ETLTransformTask


class _FakeDocProcessor:
    def __init__(self, doc):
        self.doc = doc

    def process_document(self, _path):
        return self.doc


class _FakeEnricher:
    def __init__(self, enrichment):
        self.enrichment = enrichment

    def enrich_filing(self, _text, _metadata):
        return self.enrichment


class _FakeEmbeddings:
    def __init__(self):
        self.seen = None

    def generate_document_embeddings(self, chunks):
        self.seen = chunks
        for chunk in chunks:
            chunk["embedding"] = [0.1] * 4
        return chunks


def _task(monkeypatch, doc, enrichment):
    task = ETLTransformTask()
    task.document_processor = _FakeDocProcessor(doc)
    task.enricher = _FakeEnricher(enrichment)
    task.embedding_generator = _FakeEmbeddings()
    return task


def test_pages_and_red_flag_reach_the_chunks(monkeypatch):
    doc = {
        "text": "Business Overview alpha beta. Risk Factors gamma delta.",
        "pages": [
            {"page_number": 1, "text": "Business Overview alpha beta."},
            {"page_number": 2, "text": "Risk Factors gamma delta."},
        ],
    }
    task = _task(monkeypatch, doc, {"red_flags": ["auditor resigned"], "metrics": {}})

    result = task.process_filing("/tmp/x.pdf", company_id="c1", filing_id="f1")

    chunks = result["chunks"]
    assert chunks
    # Eight words fit in one chunk, and it spans both pages. Chunking used to
    # restart at every heading, which is why this produced two chunks before.
    assert len(chunks) == 1
    assert chunks[0]["page_number"] == 1
    assert chunks[0]["page_end"] == 2
    assert all(c["has_red_flag"] is True for c in chunks)
    assert all(c["company_id"] == "c1" for c in chunks)
    assert all(c["embedding"] == [0.1] * 4 for c in chunks)


def test_no_red_flags_sets_false(monkeypatch):
    doc = {"text": "hello world", "pages": [{"page_number": 1, "text": "hello world"}]}
    task = _task(monkeypatch, doc, {"red_flags": [], "metrics": {}})

    result = task.process_filing("/tmp/x.txt")

    assert result["chunks"][0]["has_red_flag"] is False


def test_extraction_failure_returns_dict_not_list(monkeypatch):
    task = _task(monkeypatch, None, {})

    result = task.process_filing("/tmp/missing.pdf")

    assert result == {"chunks": [], "enrichment": {}}


def test_document_without_pages_falls_back_to_single_page(monkeypatch):
    doc = {"text": "Revenue was 100 crore."}
    task = _task(monkeypatch, doc, {"red_flags": [], "metrics": {}})

    result = task.process_filing("/tmp/x.txt")

    assert result["chunks"][0]["page_number"] == 1
