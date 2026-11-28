"""Text processing utilities for cleaning and chunking financial documents."""

import re
import logging
from typing import List, Dict, Any, Optional
import hashlib

logger = logging.getLogger(__name__)

class TextCleaner:
    """Clean and preprocess text for financial document processing."""
    
    def __init__(self):
        # Common patterns for financial documents
        self.headers_footers_patterns = [
            r'Page \d+ of \d+',
            r'\b(Page\s+\d+(?:\s+of\s+\d+)?)\b',
            r'\b(\d{1,2}/\d{1,2}/\d{4})\b',  # Dates
            r'\b(\d{1,2}-\d{1,2}-\d{4})\b',   # Alternative date format
        ]
        
    def clean_text(self, text: str) -> str:
        """Clean text by removing headers, footers, and noise."""
        if not text:
            return ""
            
        # Remove excessive whitespace
        text = re.sub(r'\s+', ' ', text)
        
        # Remove common headers/footers
        for pattern in self.headers_footers_patterns:
            text = re.sub(pattern, '', text, flags=re.IGNORECASE)
            
        # Remove extra spaces
        text = re.sub(r'\s+', ' ', text).strip()
        return text
        
    def normalize_text(self, text: str) -> str:
        """Normalize text formatting and currency."""
        if not text:
            return ""
            
        # Normalize currency formats
        text = re.sub(r'Rs\.?\s*', '₹', text)  # Indian Rupee symbol
        text = re.sub(r'\$\s*', '$', text)      # USD symbol
        text = re.sub(r'USD\s*', 'USD ', text)  # USD text
        
        # Normalize whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        return text

class SemanticChunker:
    """Chunk text into semantic sections for better retrieval."""
    
    def __init__(self, chunk_size: int = 512, overlap: int = 50):
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.section_patterns = [
            r'(Management\s+Discussion\s+and\s+Analysis)',
            r'(Risk\s+Factors)',
            r'(Financial\s+Statements?)',
            r'(Directors\'\s+Report)',
            r'(Auditors?\'\s+Report)',
            r'(Corporate\s+Governance)',
            r'(Business\s+Overview)',
            r'(Operations\s+Review)',
            r'(Financial\s+Performance)',
            r'(Key\s+Management\s+Personnel)',
            r'(Related\s+Party\s+Transactions?)',
            r'(Internal\s+Controls?)',
            r'(Compliance\s+with\s+Listing\s+Requirements?)'
        ]
        
    def chunk_text(self, text: str, **metadata) -> List[Dict[str, Any]]:
        """Chunk a plain string. Chunks carry no page numbers."""
        if not text:
            return []
        return self._chunk_words(text.split(), None, **metadata)

    def chunk_pages(
        self, pages: List[Dict[str, Any]], **metadata
    ) -> List[Dict[str, Any]]:
        """Chunk ``[{page_number, text}, ...]`` and keep page provenance.

        Words are flattened across pages so a chunk may span a page boundary.
        ``page_number`` is the page the chunk starts on and ``page_end`` the
        page it ends on, which is what a citation needs.
        """
        words: List[str] = []
        word_pages: List[int] = []

        for page in pages:
            page_words = (page.get("text") or "").split()
            if not page_words:
                continue
            words.extend(page_words)
            word_pages.extend([page.get("page_number", 1)] * len(page_words))

        if not words:
            return []
        return self._chunk_words(words, word_pages, **metadata)

    def _chunk_words(
        self,
        words: List[str],
        word_pages: Optional[List[int]],
        **metadata,
    ) -> List[Dict[str, Any]]:
        """Chunk a word list, optionally tracking the page of each word."""
        if not words:
            return []

        full_text = " ".join(words)
        section_matches = []
        for pattern in self.section_patterns:
            for match in re.finditer(pattern, full_text, re.IGNORECASE):
                # full_text is single-space joined, so counting spaces before a
                # character offset gives the word index directly.
                section_matches.append((
                    full_text.count(" ", 0, match.start()),
                    full_text.count(" ", 0, match.end()),
                    match.group(),
                ))

        section_matches.sort(key=lambda x: x[0])

        if section_matches:
            ranges: List[tuple] = []
            first_start = section_matches[0][0]
            if first_start > 0:
                ranges.append((
                    0,
                    first_start,
                    "introduction_" + self._slug(section_matches[0][2]),
                ))
            for i, (start, _end, section_name) in enumerate(section_matches):
                next_start = (
                    section_matches[i + 1][0]
                    if i + 1 < len(section_matches)
                    else len(words)
                )
                if next_start > start:
                    ranges.append((start, next_start, self._slug(section_name)))
        else:
            ranges = [(0, len(words), "general")]

        chunks: List[Dict[str, Any]] = []
        for start, end, section in ranges:
            page_slice = word_pages[start:end] if word_pages is not None else None
            chunks.extend(self._create_chunks(
                words[start:end],
                section,
                base_start=start,
                word_pages=page_slice,
                **metadata,
            ))
        return chunks

    @staticmethod
    def _slug(section_name: str) -> str:
        return section_name.lower().replace(" ", "_").replace("'", "")

    def _create_chunks(
        self,
        words: List[str],
        section: str = "general",
        base_start: int = 0,
        word_pages: Optional[List[int]] = None,
        **metadata,
    ) -> List[Dict[str, Any]]:
        """Create individual chunks from a word slice."""
        if not words:
            return []

        chunks = []
        start = 0
        step = max(self.chunk_size - self.overlap, 1)

        while start < len(words):
            end = min(start + self.chunk_size, len(words))
            chunk_text = " ".join(words[start:end])

            # Create chunk ID
            chunk_id = hashlib.md5(chunk_text.encode()).hexdigest()[:16]

            chunk_data = {
                "chunk_id": chunk_id,
                "text": chunk_text,
                "section": section,
                "start_position": base_start + start,
                "end_position": base_start + end,
            }

            if word_pages:
                pages_in_chunk = word_pages[start:end]
                chunk_data["page_number"] = pages_in_chunk[0]
                chunk_data["page_end"] = pages_in_chunk[-1]

            chunk_data.update(metadata)
            chunks.append(chunk_data)

            if end == len(words):
                break

            start += step

        return chunks