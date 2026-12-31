import json
from collections.abc import Iterator

import pytest

from app.core.config import get_settings
from app.services.extraction.llm_parser import parse_invoice_text
from tests.conftest import LLM_INVOICE, FakeOpenAI

ITEM = {
    "name": "Laptop",
    "quantity": "1",
    "unit": None,
    "unit_price": None,
    "vat_rate": "23",
    "net_amount": "20000.00",
    "gross_amount": "24600.00",
}
TEXT = "[ROW] Laptop | 20 000,00 | 23% | 24 600,00\n[ROW] Razem: | 20 000,00 | 24 600,00"
LARGE = json.dumps(
    LLM_INVOICE
    | {
        "totals_source": "Razem: 20 000,00 24 600,00",
        "totals": LLM_INVOICE["totals"] | {"total_net": "20000", "total_gross": "24600"},
        "line_items": [ITEM],
    }
)
YES = json.dumps({"items": [{"name": "Laptop", "category": "computers", "in_annex_15": True}]})


@pytest.fixture(autouse=True)
def settings(fake_openai: FakeOpenAI, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{fake_openai.server_port}/v1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_large_invoice_is_classified_by_item_names(fake_openai: FakeOpenAI) -> None:
    fake_openai.answers = [LARGE, YES]

    invoice = await parse_invoice_text(TEXT)

    assert invoice.annex15_goods is True
    assert fake_openai.requests[1]["messages"][1]["content"] == "Laptop"


async def test_small_invoice_is_not_classified(fake_openai: FakeOpenAI) -> None:
    invoice = await parse_invoice_text(TEXT)

    assert invoice.annex15_goods is None
    assert len(fake_openai.requests) == 1


async def test_unusable_classification_leaves_it_unknown(fake_openai: FakeOpenAI) -> None:
    fake_openai.answers = [LARGE, "not a json"]

    invoice = await parse_invoice_text(TEXT)

    assert invoice.annex15_goods is None
    assert invoice.totals.total_gross is not None
