import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.core.config import get_settings
from app.schemas import CanonicalInvoice
from scripts.evaluate_parser import Outcome, compare, main
from tests.conftest import FakeOpenAI

ROOT = Path(__file__).resolve().parents[2]
PDF = (ROOT / "data" / "sample_invoice.pdf").read_bytes()
TRUTH = {"document_type": "INVOICE", "calculation_mode": "NET", "invoice_number": "FV/1"}


@pytest.fixture(autouse=True)
def settings(fake_openai: FakeOpenAI, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{fake_openai.server_port}/v1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def make_dataset(directory: Path, *overrides: dict[str, Any]) -> Path:
    (directory / "a.pdf").write_bytes(PDF)
    row = {
        "document_id": "doc",
        "file": "a.pdf",
        "sha256": hashlib.sha256(PDF).hexdigest(),
        "synthetic": True,
        "ground_truth": TRUTH,
    }
    lines = [json.dumps(row | override) for override in overrides or ({},)]
    (directory / "manifest.jsonl").write_text("\n".join(lines), encoding="utf-8")
    return directory


@pytest.mark.parametrize(
    "override",
    [
        {"synthetic": False},
        {"synthetic": "true"},
        {"sha256": "0" * 64},
        {"file": "../outside.pdf"},
        {"file": "missing.pdf"},
    ],
    ids=["real", "text-flag", "hash", "outside", "missing"],
)
def test_one_bad_row_stops_everything(
    tmp_path: Path, fake_openai: FakeOpenAI, override: dict[str, Any]
) -> None:
    dataset = tmp_path / "set"
    dataset.mkdir()
    (tmp_path / "outside.pdf").write_bytes(PDF)

    assert main([str(make_dataset(dataset, {}, override))]) == 1
    assert fake_openai.requests == []


def test_dry_run_sends_nothing(tmp_path: Path, fake_openai: FakeOpenAI) -> None:
    assert main([str(make_dataset(tmp_path)), "--dry-run"]) == 0
    assert fake_openai.requests == []


def test_report_is_not_written_into_the_dataset(tmp_path: Path, fake_openai: FakeOpenAI) -> None:
    out = tmp_path / "report.json"

    assert main([str(make_dataset(tmp_path)), "--out", str(out)]) == 1
    assert not out.exists()


def test_full_run(
    tmp_path: Path, fake_openai: FakeOpenAI, capsys: pytest.CaptureFixture[str]
) -> None:
    dataset = tmp_path / "set"
    dataset.mkdir()
    out = tmp_path / "report.json"

    assert main([str(make_dataset(dataset)), "--runs", "2", "--out", str(out)]) == 0

    assert "API requests: 2" in capsys.readouterr().out
    assert len(json.loads(out.read_text(encoding="utf-8"))["documents"]) == 2


def invoice(**values: Any) -> CanonicalInvoice:
    return CanonicalInvoice.model_validate(TRUTH | values)


def outcomes(truth: CanonicalInvoice, actual: CanonicalInvoice | None) -> dict[str, list[Outcome]]:
    found: dict[str, list[Outcome]] = {}
    for result in compare(truth, actual):
        found.setdefault(result.field, []).append(result.outcome)
    return found


def test_outcomes_of_single_fields() -> None:
    truth = invoice(
        issue_date="2026-01-02",
        seller={"name": "A  B", "address": "ul. Prosta 1, 00-001 Łódź"},
        totals={"total_net": "10.00", "total_vat": "2.30"},
    )
    actual = invoice(
        seller={"name": "A B", "address": "ul Prosta 1 00 001 Łódź", "tax_id": "1"},
        totals={"total_net": "10", "total_vat": "2.31"},
    )

    found = outcomes(truth, actual)

    assert found["seller.name"] == found["seller.address"] == [Outcome.CORRECT]
    assert found["totals.total_net"] == [Outcome.CORRECT]
    assert found["totals.total_vat"] == [Outcome.WRONG]
    assert found["issue_date"] == [Outcome.MISSING]
    assert found["seller.tax_id"] == [Outcome.INVENTED]
    assert found["totals.total_gross"] == [Outcome.BOTH_NULL]


def test_items_are_paired_by_name_not_by_order() -> None:
    truth = invoice(line_items=[{"name": "Papier A4"}, {"name": "Toner HP"}, {"name": "Lampa"}])
    actual = invoice(line_items=[{"name": "Toner HP"}, {"name": "Papier A4"}, {"name": "Xyz"}])

    assert outcomes(truth, actual)["line_items[].name"] == [
        Outcome.CORRECT,
        Outcome.CORRECT,
        Outcome.MISSING,
        Outcome.INVENTED,
    ]


def test_unparsed_document_counts_as_missing() -> None:
    found = outcomes(invoice(correction={"reason": "x"}), None)

    assert found["invoice_number"] == found["correction.reason"] == [Outcome.MISSING]
