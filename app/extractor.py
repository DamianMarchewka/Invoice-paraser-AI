"""Compatibility shim, removed once the CLI uses the workflow service."""

from app.services.extraction.pdf_text import extract_text as extractor_text

__all__ = ["extractor_text"]
