import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.schemas import DocumentStatus
from app.services.workflow.process import process_document
from scripts.evaluate_parser import Sample, load_dataset
from tests.conftest import FakeOpenAI

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "factory"
SAMPLES = load_dataset(FIXTURES)
# Its table has no borders, so the rules cannot read the items.
UNREADABLE = ROOT / "data" / "sample_invoice.pdf"
FALLBACK_NOTE = "llm_fallback: data read by a language model, check every field"


@pytest.fixture(autouse=True)
def settings(fake_openai: FakeOpenAI, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{fake_openai.server_port}/v1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def path_of(sample: Sample) -> Path:
    return FIXTURES / "files" / f"{sample.document_id}.pdf"


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: f"{s.template}-{s.document_id[:6]}")
async def test_factory_invoice_needs_review_only_for_split_payment(
    sample: Sample, fake_openai: FakeOpenAI
) -> None:
    invoice = await process_document(path_of(sample), use_llm_fallback=True)

    # Without a language model it is unknown whether the goods are listed in annex 15.
    allowed = "split_payment: check whether the split payment mechanism is required"
    assert set(invoice.validation_warnings) <= {allowed}
    expected = DocumentStatus.NEEDS_REVIEW if invoice.validation_warnings else DocumentStatus.VALID
    assert invoice.status == expected
    assert fake_openai.requests == []


async def test_two_runs_give_the_same_result() -> None:
    path = path_of(SAMPLES[0])

    assert await process_document(path) == await process_document(path)


async def test_model_is_not_asked_by_default(fake_openai: FakeOpenAI) -> None:
    invoice = await process_document(UNREADABLE)

    assert invoice.status == DocumentStatus.NEEDS_REVIEW
    assert "line_items: no table of items was recognized" in invoice.validation_warnings
    assert fake_openai.requests == []


async def test_fallback_result_always_needs_review(fake_openai: FakeOpenAI) -> None:
    invoice = await process_document(UNREADABLE, use_llm_fallback=True)

    assert len(fake_openai.requests) == 1
    assert invoice.totals.total_gross is not None
    assert invoice.status == DocumentStatus.NEEDS_REVIEW
    assert FALLBACK_NOTE in invoice.validation_warnings


@pytest.mark.parametrize("problem", ["api-error", "no-key"])
async def test_failed_fallback_keeps_the_result_of_the_rules(
    problem: str, fake_openai: FakeOpenAI, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_openai.status = 401
    if problem == "no-key":
        monkeypatch.setenv("OPENAI_API_KEY", "")
    fake_openai.answers = [json.dumps({})]

    invoice = await process_document(UNREADABLE, use_llm_fallback=True)

    assert invoice.invoice_number == "FV/2026/09/104"
    [warning] = [w for w in invoice.validation_warnings if w.startswith("llm_fallback")]
    assert warning.startswith("llm_fallback: failed")
    if problem == "no-key":
        assert "OPENAI_API_KEY" in warning
        assert fake_openai.requests == []
