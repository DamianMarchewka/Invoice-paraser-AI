"""Golden dataset: real model answers for the factory invoices. Costs money, so it is opt-in.

Run after every change of the prompt, the LLM schema or the model:
RUN_LIVE_LLM=1 .venv/bin/pytest tests/extraction/test_llm_golden.py
"""

import asyncio
import os
from pathlib import Path

import pytest

from app.schemas import CanonicalInvoice
from app.services.extraction.llm_parser import parse_invoice_text
from app.services.extraction.pdf_text import extract_text
from scripts.evaluate_parser import Sample, load_dataset

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_LLM") != "1", reason="calls the real OpenAI API, set RUN_LIVE_LLM=1"
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "factory"
SAMPLES = {sample.document_id: sample for sample in load_dataset(FIXTURES)}
MAX_PARALLEL_REQUESTS = 5


@pytest.fixture(scope="module")
def invoices() -> dict[str, CanonicalInvoice | BaseException]:
    async def parse_all() -> list[CanonicalInvoice | BaseException]:
        semaphore = asyncio.Semaphore(MAX_PARALLEL_REQUESTS)

        async def parse(name: str) -> CanonicalInvoice:
            text = extract_text(FIXTURES / "files" / f"{name}.pdf")
            async with semaphore:
                return await parse_invoice_text(text)

        return await asyncio.gather(*map(parse, SAMPLES), return_exceptions=True)

    return dict(zip(SAMPLES, asyncio.run(parse_all()), strict=True))


@pytest.mark.parametrize("name", SAMPLES, ids=lambda name: name[:8])
def test_key_fields(invoices: dict[str, CanonicalInvoice | BaseException], name: str) -> None:
    sample: Sample = SAMPLES[name]
    truth, invoice = sample.truth, invoices[name]
    if isinstance(invoice, BaseException):
        raise invoice

    assert invoice.document_type == truth.document_type
    assert invoice.invoice_number == truth.invoice_number
    assert (invoice.seller.tax_id, invoice.buyer.tax_id) == (
        truth.seller.tax_id,
        truth.buyer.tax_id,
    )
    assert invoice.totals.total_gross == truth.totals.total_gross
    assert len(invoice.line_items) == len(truth.line_items)
