"""Main ETL Transform task implementation."""

import logging
from typing import List, Dict, Any
from pathlib import Path

from src.etl.document_processor import DocumentProcessor
from src.etl.text_processor import TextCleaner, SemanticChunker
from src.etl.embedding_generator import EmbeddingGenerator
from src.etl.enricher import FilingEnricher

logger = logging.getLogger(__name__)

class ETLTransformTask:
    """Main ETL Transform task that processes filings through the pipeline."""
    
    def __init__(self):
        self.document_processor = DocumentProcessor()
        self.text_cleaner = TextCleaner()
        self.chunker = SemanticChunker()
        self.embedding_generator = EmbeddingGenerator("nomic-embed-text")
        self.enricher = FilingEnricher()
        
    def process_filing(self, file_path: str, **metadata) -> Dict[str, Any]:
        """Process a filing through the entire pipeline.

        Always returns ``{"chunks": [...], "enrichment": {...}}`` so callers can
        rely on the shape even when extraction fails.
        """
        empty = {"chunks": [], "enrichment": {}}

        processed_doc = self.document_processor.process_document(file_path)
        if not processed_doc or not processed_doc.get("text"):
            logger.error("No text extracted from %s", file_path)
            return empty

        # Generate timeline summary, metrics, and red flags via LLM
        enrichment_data = self.enricher.enrich_filing(processed_doc['text'], metadata)

        chunk_metadata = dict(metadata)
        chunk_metadata.setdefault(
            "has_red_flag", bool(enrichment_data.get("red_flags"))
        )

        pages = processed_doc.get("pages") or self._single_page(processed_doc["text"])
        cleaned_pages: List[Dict[str, Any]] = []
        for page in pages:
            cleaned = self.text_cleaner.normalize_text(
                self.text_cleaner.clean_text(page.get("text", ""))
            )
            if cleaned:
                cleaned_pages.append({
                    "page_number": page.get("page_number", 1),
                    "text": cleaned,
                    "headings": page.get("headings") or [],
                })

        if not cleaned_pages:
            logger.error("Cleaning removed all text from %s", file_path)
            return {"chunks": [], "enrichment": enrichment_data}

        chunks = self.chunker.chunk_pages(cleaned_pages, **chunk_metadata)
        embedded_chunks = self.embedding_generator.generate_document_embeddings(chunks)

        return {
            "chunks": embedded_chunks,
            "enrichment": enrichment_data,
        }

    @staticmethod
    def _single_page(text: str) -> List[Dict[str, Any]]:
        return [{"page_number": 1, "text": text}] if text else []

# Example usage
if __name__ == "__main__":
    # This would be used in the actual ETL pipeline
    pass
