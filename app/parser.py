"""Compatibility entry point for the deterministic parser."""

from app.services.extraction.rules.parser import parse_layout as parse_invoice

__all__ = ["parse_invoice"]
