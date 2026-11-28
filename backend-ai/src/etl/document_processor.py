"""Document processing pipeline implementation for the ETL Transform layer."""

import hashlib
import logging
import re
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple
import fitz  # PyMuPDF
import PyPDF2
import docx
import pandas as pd
from PyPDF2 import PdfReader
from docx import Document as DocxDocument
from pptx import Presentation

logger = logging.getLogger(__name__)

class DocumentProcessor:
    """Main document processing class for handling different document types."""
    
    def __init__(self):
        self.processed_dir = Path("uploads/filings")
        self.processed_dir.mkdir(exist_ok=True)

    def process_document(self, file_path: str) -> Optional[Dict[str, Any]]:
        """Process a document and return extracted content.

        ``text`` is the whole document (backwards compatible); ``pages`` is the
        per-page breakdown that citations and page filtering need.
        """
        try:
            path = Path(file_path)
            if not path.exists():
                logger.error(f"Document not found: {file_path}")
                return None

            suffix = path.suffix.lower()

            if suffix == '.pdf':
                pages = self.extract_pages_from_pdf(str(path))
                return {
                    "text": self._join_pages(pages),
                    "pages": pages,
                    "file_type": "pdf",
                }
            elif suffix == '.docx':
                text = self.extract_text_from_docx(str(path))
                return {
                    "text": text,
                    "pages": self._single_page(text),
                    "file_type": "docx",
                }
            elif suffix == '.pptx':
                pages = self.extract_pages_from_pptx(str(path))
                return {
                    "text": self._join_pages(pages),
                    "pages": pages,
                    "file_type": "pptx",
                }
            elif suffix in ['.txt', '.text']:
                text = self.parse_text(str(path))
                return {
                    "text": text,
                    "pages": self._single_page(text),
                    "file_type": "text",
                }
            else:
                logger.warning(f"Unsupported file type: {path.suffix}")
                return None

        except Exception as e:
            logger.error(f"Error processing document {file_path}: {e}")
            return None

    @staticmethod
    def _single_page(text: str) -> List[Dict[str, Any]]:
        if not text or not text.strip():
            return []
        return [{"page_number": 1, "text": text}]

    @staticmethod
    def _join_pages(pages: List[Dict[str, Any]]) -> str:
        return "\n".join(page["text"] for page in pages)

    def extract_pages_from_pdf(self, file_path: str) -> List[Dict[str, Any]]:
        """Extract text and tables per page, keeping 1-based page numbers."""
        pages: List[Dict[str, Any]] = []
        try:
            import pdfplumber

            with pdfplumber.open(file_path) as pdf:
                for page_number, page in enumerate(pdf.pages, start=1):
                    text = page.extract_text() or ""

                    tables = page.extract_tables()
                    for table in tables:
                        if not table:
                            continue
                        text += "\n"
                        for i, row in enumerate(table):
                            clean_row = [
                                str(cell).replace('\n', ' ') if cell else ''
                                for cell in row
                            ]
                            text += "| " + " | ".join(clean_row) + " |\n"
                            if i == 0:  # Add markdown table header separator
                                text += "|" + "|".join(["---"] * len(clean_row)) + "|\n"
                        text += "\n"

                    if text.strip():
                        pages.append({"page_number": page_number, "text": text})
        except Exception as e:
            logger.error(f"Error extracting text from PDF {file_path}: {e}")
            return []
        return pages

    def extract_text_from_pdf(self, file_path: str) -> str:
        """Extract text and tables from PDF using pdfplumber."""
        return self._join_pages(self.extract_pages_from_pdf(file_path))

    def extract_text_from_docx(self, file_path: str) -> str:
        """Extract text from DOCX file."""
        try:
            doc = DocxDocument(file_path)
            text = ""
            for paragraph in doc.paragraphs:
                text += paragraph.text + "\n"
            return text
        except Exception as e:
            logger.error(f"Error extracting text from DOCX {file_path}: {e}")
            return ""

    def extract_pages_from_pptx(self, file_path: str) -> List[Dict[str, Any]]:
        """Extract text per slide, using the 1-based slide number as page."""
        pages: List[Dict[str, Any]] = []
        try:
            prs = Presentation(file_path)
            for slide_number, slide in enumerate(prs.slides, start=1):
                text = ""
                for shape in slide.shapes:
                    if hasattr(shape, "text"):
                        text += shape.text + "\n"
                if text.strip():
                    pages.append({"page_number": slide_number, "text": text})
        except Exception as e:
            logger.error(f"Error extracting text from PPTX {file_path}: {e}")
            return []
        return pages

    def extract_text_from_pptx(self, file_path: str) -> str:
        """Extract text from PPTX file."""
        return self._join_pages(self.extract_pages_from_pptx(file_path))

    def parse_text(self, file_path: str) -> str:
        """Parse text file and return content."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return f.read()
        except Exception as e:
            logger.error(f"Error reading text file {file_path}: {e}")
            return ""