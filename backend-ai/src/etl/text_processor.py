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
        """Chunk ``[{page_number, text, headings?}, ...]`` with page provenance.

        Words are flattened across pages so a chunk may span a page boundary.
        ``page_number`` is the page the chunk starts on and ``page_end`` the
        page it ends on, which is what a citation needs. ``headings`` is the
        optional per-page list produced by the PDF extractor; the topmost one
        becomes the section label for that page and every page after it until
        the next heading.
        """
        words: List[str] = []
        word_pages: List[int] = []
        page_sections: Dict[int, str] = {}
        current_section = "general"

        for page in pages:
            page_number = page.get("page_number", 1)
            headings = page.get("headings") or []
            if headings:
                slug = self._heading_slug(headings[0])
                if slug:
                    current_section = slug
            page_sections[page_number] = current_section

            page_words = (page.get("text") or "").split()
            if not page_words:
                continue
            words.extend(page_words)
            word_pages.extend([page_number] * len(page_words))

        if not words:
            return []
        return self._chunk_words(
            words, word_pages, page_sections=page_sections, **metadata
        )

    def _chunk_words(
        self,
        words: List[str],
        word_pages: Optional[List[int]],
        page_sections: Optional[Dict[int, str]] = None,
        **metadata,
    ) -> List[Dict[str, Any]]:
        """Chunk a word list, optionally tracking the page of each word.

        Chunks are cut at a fixed stride over the whole document and the
        section is attached as a *label*. Headings used to restart the stride,
        which fragmented the document: ``Financial Statements`` occurs 219
        times in a 236-page annual report, so every mention ended a chunk. A
        single HUL filing produced 876 chunks averaging 318 words instead of
        560 averaging 462, and 64% of them were labelled
        ``financial_statements`` — including the MD&A.
        """
        if not words:
            return []

        chunks = self._create_chunks(
            words,
            "general",
            base_start=0,
            word_pages=word_pages,
            **metadata,
        )

        if page_sections and any(
            section != "general" for section in page_sections.values()
        ):
            for chunk in chunks:
                chunk["section"] = page_sections.get(
                    chunk.get("page_number"), "general"
                )
            return chunks

        # No font-derived headings (plain text, or a PDF whose fonts carry no
        # size information). Fall back to the first mention of each known
        # heading, which cannot fragment because there are at most as many
        # boundaries as patterns.
        boundaries = self._pattern_boundaries(words, word_pages)
        for chunk in chunks:
            chunk["section"] = self._section_at(
                boundaries, chunk["start_position"], chunk["end_position"]
            )
        return chunks

    def _pattern_boundaries(
        self,
        words: List[str],
        word_pages: Optional[List[int]],
    ) -> List[tuple]:
        """Word index of the first mention of each known heading."""
        full_text = " ".join(words)
        boundaries: List[tuple] = []
        # A table of contents only exists in a multi-page document. Skipping
        # pages 1-2 unconditionally would drop every heading in a one-page
        # text filing.
        multi_page = bool(word_pages) and len(set(word_pages)) > 1

        for pattern in self.section_patterns:
            for match in re.finditer(pattern, full_text, re.IGNORECASE):
                index = full_text.count(" ", 0, match.start())
                if multi_page:
                    page = word_pages[index]
                    # Pages 1-2 are covers and contents; a heading listed
                    # there is a table-of-contents entry, not the section.
                    if page <= 2:
                        continue
                boundaries.append((index, self._slug(match.group())))
                break

        boundaries.sort()
        merged: List[tuple] = []
        for index, name in boundaries:
            if merged and index - merged[-1][0] < self.chunk_size:
                continue
            merged.append((index, name))
        return merged

    @staticmethod
    def _section_at(
        boundaries: List[tuple], position: int, end: Optional[int] = None
    ) -> str:
        section = "general"
        for start, name in boundaries:
            if start > position:
                # A short document can be a single chunk that begins before
                # its first heading; label it with the heading it contains.
                if end is not None and start < end:
                    return name
                break
            section = name
        return section

    def _heading_slug(self, heading: str) -> str:
        """Label a heading, preferring the paper's canonical section names."""
        for pattern in self.section_patterns:
            match = re.search(pattern, heading or "", re.IGNORECASE)
            if match:
                return self._slug(match.group())
        return self._slug(heading)[:60].strip("_")

    @staticmethod
    def _slug(section_name: str) -> str:
        cleaned = (section_name or "").lower().replace("'", "").replace("’", "")
        return re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")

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