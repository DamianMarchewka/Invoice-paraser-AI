import json
import logging
from collections.abc import Iterator
from decimal import Decimal

import pytest

from app.core.config import get_settings
from app.schemas import InvoiceTotals
from app.services.extraction.errors import LLMExtractionError
from app.services.extraction.llm_parser import parse_invoice_text
from tests.conftest import LLM_INVOICE, FakeOpenAI

TEXT = "FAKTURA VAT\n[ROW] Razem: | 7 300,00 PLN | 8 979,00 PLN"
VALID = json.dumps(LLM_INVOICE)
BAD_DATE = json.dumps(LLM_INVOICE | {"issue_date": "31.02.2026"})


@pytest.fixture(autouse=True)
def settings(fake_openai: FakeOpenAI, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{fake_openai.server_port}/v1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_returns_canonical_invoice(fake_openai: FakeOpenAI) -> None:
    invoice = await parse_invoice_text(TEXT)

    assert invoice.invoice_number == "FV/2026/09/104"
    assert invoice.totals.total_net == Decimal("7300.00")
    assert invoice.totals.total_vat is None
    assert len(fake_openai.requests) == 1


async def test_invented_totals_are_dropped(fake_openai: FakeOpenAI) -> None:
    invoice = await parse_invoice_text("FAKTURA VAT\n[ROW] Audyt | 7 300,00 zł | 8 979,00 zł")

    assert invoice.totals == InvoiceTotals()


async def test_placeholders_instead_of_null_are_accepted(fake_openai: FakeOpenAI) -> None:
    totals = LLM_INVOICE["totals"] | {"total_vat": "null", "total_vat_pln": "-"}
    fake_openai.answers = [json.dumps(LLM_INVOICE | {"totals": totals, "due_date": ""})]

    invoice = await parse_invoice_text(TEXT)

    assert (invoice.totals.total_vat, invoice.due_date) == (None, None)
    assert len(fake_openai.requests) == 1


async def test_model_corrects_itself(fake_openai: FakeOpenAI) -> None:
    fake_openai.answers = [BAD_DATE, VALID]

    invoice = await parse_invoice_text(TEXT)

    assert invoice.issue_date is not None
    first, second = fake_openai.requests
    assert len(first["messages"]) == 2
    assert second["messages"][-2] == {"role": "assistant", "content": BAD_DATE}
    assert "issue_date" in second["messages"][-1]["content"]
    assert "31.02.2026" in second["messages"][-1]["content"]


async def test_answer_that_is_not_json_is_retried(fake_openai: FakeOpenAI) -> None:
    fake_openai.answers = ["not a json", VALID]

    await parse_invoice_text(TEXT)

    assert len(fake_openai.requests) == 2


async def test_gives_up_after_retries_without_leaking_data(
    fake_openai: FakeOpenAI, caplog: pytest.LogCaptureFixture
) -> None:
    fake_openai.answers = [BAD_DATE]

    with caplog.at_level(logging.DEBUG, logger="app"), pytest.raises(LLMExtractionError) as error:
        await parse_invoice_text(TEXT)

    assert len(fake_openai.requests) == 3
    assert "issue_date" in caplog.text
    for secret in ("31.02.2026", "5250001234", "TechSol"):
        assert secret not in caplog.text + str(error.value)


async def test_api_error_is_wrapped(fake_openai: FakeOpenAI) -> None:
    fake_openai.status = 401

    with pytest.raises(LLMExtractionError, match="AuthenticationError"):
        await parse_invoice_text(TEXT)

    assert len(fake_openai.requests) == 1
