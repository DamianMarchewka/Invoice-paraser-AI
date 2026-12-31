"""Compatibility entry point for reading document text."""

from app.services.extraction.pdf_text import extract_text as extractor_text

__all__ = ["extractor_text"]
