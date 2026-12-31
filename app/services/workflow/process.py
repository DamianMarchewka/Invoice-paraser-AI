"""Turn a source document into a validated canonical invoice."""

import asyncio
import logging
from pathlib import Path

from app.schemas import CanonicalInvoice, DocumentStatus
from app.services.extraction.document import load_document
from app.services.extraction.errors import LLMExtractionError
from app.services.extraction.llm_fallback import parse_with_llm
from app.services.extraction.pdf_text import extract_text
from app.services.extraction.rules.parser import parse_layout
from app.services.validation.validator import missing_required_fields, validate_invoice

logger = logging.getLogger(__name__)

FALLBACK_NOTE = "llm_fallback: data read by a language model, check every field"


async def process_document(path: str | Path, use_llm_fallback: bool = False) -> CanonicalInvoice:
    """Read the document with deterministic rules and validate the result.

    With `use_llm_fallback` the language model reads the document again if the rules reported
    problems or a required field is missing.

    Raises:
        PDFExtractionError: the document cannot be read at all.
    """
    result, problems = await asyncio.to_thread(_read_with_rules, path)
    if not (use_llm_fallback and (problems or missing_required_fields(result))):
        return result

    try:
        invoice = await parse_with_llm(await asyncio.to_thread(extract_text, path))
    except LLMExtractionError as error:
        # The message never contains invoice data.
        logger.warning("LLM fallback failed: %s", error)
        result.validation_warnings.append(f"llm_fallback: failed ({error})")
        result.status = DocumentStatus.NEEDS_REVIEW
        return result
    return validate_invoice(invoice, [FALLBACK_NOTE])


def _read_with_rules(path: str | Path) -> tuple[CanonicalInvoice, list[str]]:
    invoice, warnings = parse_layout(load_document(path))
    return validate_invoice(invoice, warnings), warnings
