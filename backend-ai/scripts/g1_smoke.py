"""G1 smoke test: one filing through ETL -> embeddings -> Qdrant, twice.

Runs without Postgres, Qdrant, or Ollama by substituting an in-memory fake
client and a deterministic fake embedder. Verifies the properties G1 asks for:

  chunks > 0
  embeddings non-zero and configured-dim
  Qdrant point count == chunk count
  a second run does not duplicate points
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/data/backend-ai")

from src.etl.document_processor import DocumentProcessor
from src.etl.text_processor import TextCleaner, SemanticChunker
from src.config import get_settings
from src.etl.load_task import ETLLoadTask


class FakeEmbedder:
    def __init__(self):
        self.dim = get_settings().embedding_dim

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def _vec(self, text):
        # Deterministic, non-zero, length = the configured dimension.
        seed = sum(ord(c) for c in text) % 97 + 1
        return [((seed + i) % 100) / 100.0 for i in range(self.dim)]


class FakeQdrant:
    def __init__(self):
        self.store = {}

    def get_collections(self):
        class C:
            name = ETLLoadTask.COLLECTION_NAME

        class R:
            collections = [C()]

        return R()

    def upsert(self, collection_name, points):
        for p in points:
            self.store[p.id] = p


FILING = """\
Tata Consultancy Services Limited
Annual Report FY2024

Business Overview
TCS reported consolidated revenue of Rs. 240,893 crore for the year ended
March 31, 2024, compared with Rs. 225,458 crore in the prior year. Growth was
led by the banking, financial services and insurance vertical.

Risk Factors
The company is exposed to currency volatility, client concentration, and
changes in immigration policy in key markets. Cybersecurity incidents could
also affect operations and reputation.

Financial Statements
Consolidated revenue: 240,893 crore
Consolidated net profit: 45,908 crore
Operating margin: 24.6 percent
Earnings per share: 125.4 rupees
"""


def main():
    tmp = Path(tempfile.mkdtemp(prefix="g1_"))
    filing = tmp / "tcs_fy24.txt"
    filing.write_text(FILING, encoding="utf-8")

    doc = DocumentProcessor().process_document(str(filing))
    assert doc and doc["text"], "document extraction returned nothing"
    assert doc.get("pages"), "document extraction lost page structure"

    cleaner = TextCleaner()
    pages = [
        {
            "page_number": page["page_number"],
            "text": cleaner.normalize_text(cleaner.clean_text(page["text"])),
        }
        for page in doc["pages"]
    ]

    chunks = SemanticChunker().chunk_pages(
        pages, company_id="tcs", filing_type="annual_report", year=2024
    )
    assert chunks, "chunking produced zero chunks"
    assert all(c.get("page_number") == 1 for c in chunks)

    embedder = FakeEmbedder()
    vectors = embedder.embed_documents([c["text"] for c in chunks])
    for chunk, vector in zip(chunks, vectors):
        chunk["embedding"] = vector

    assert all(len(c["embedding"]) == embedder.dim for c in chunks)
    assert all(any(v != 0.0 for v in c["embedding"]) for c in chunks)

    client = FakeQdrant()
    loader = ETLLoadTask()
    loader._get_qdrant = lambda: client
    loader._ensure_collection = lambda vector_size=embedder.dim: None

    first = loader.load_chunks(chunks)
    count_after_first = len(client.store)

    second = loader.load_chunks(chunks)
    count_after_second = len(client.store)

    print(f"chunks            : {len(chunks)}")
    print(f"embedding dim     : {len(chunks[0]['embedding'])}")
    print(f"loaded (run 1)    : {first}")
    print(f"points (run 1)    : {count_after_first}")
    print(f"loaded (run 2)    : {second}")
    print(f"points (run 2)    : {count_after_second}")

    assert first == len(chunks)
    assert count_after_first == len(chunks)
    assert count_after_second == count_after_first, "re-index duplicated points"
    print("G1 PASS")


if __name__ == "__main__":
    main()
