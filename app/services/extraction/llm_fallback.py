"""The only way into the optional LLM parser.

Nothing here runs unless the user asks for it. The `openai` library is imported on first use and
is installed with `requirements-llm.txt`.
"""

from pydantic import ValidationError

from app.schemas import CanonicalInvoice
from app.services.extraction.errors import LLMExtractionError


async def parse_with_llm(text: str) -> CanonicalInvoice:
    """Send the document text to the language model.

    Raises:
        LLMExtractionError: the model cannot be used or gave no usable answer.
    """
    try:
        from app.services.extraction.llm_parser import parse_invoice_text
    except ImportError as error:
        raise LLMExtractionError("Install requirements-llm.txt to use the fallback") from error

    try:
        return await parse_invoice_text(text)
    except ValidationError as error:
        # Model answers are validated inside the parser, so this comes from the settings.
        raise LLMExtractionError("Invalid OpenAI settings") from error
