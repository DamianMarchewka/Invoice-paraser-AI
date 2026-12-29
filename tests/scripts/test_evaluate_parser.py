import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.core.config import get_settings
from app.schemas import CanonicalInvoice
from scripts.evaluate_parser import Outcome, compare, is_critical, main
from tests.conftest import FakeOpenAI

ROOT = Path(__file__).resolve().parents[2]
PDF = (ROOT / "data" / "sample_invoice.pdf").read_bytes()
FIXTURES = ROOT / "tests" / "fixtures" / "factory"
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

    assert main([str(make_dataset(dataset, {}, override)), "--engine", "llm"]) == 1
    assert fake_openai.requests == []


def test_dry_run_sends_nothing(tmp_path: Path, fake_openai: FakeOpenAI) -> None:
    assert main([str(make_dataset(tmp_path)), "--engine", "llm", "--dry-run"]) == 0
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

    arguments = [str(make_dataset(dataset)), "--engine", "llm", "--runs", "2", "--out", str(out)]
    assert main(arguments) == 0

    assert "API requests: 2" in capsys.readouterr().out
    assert len(json.loads(out.read_text(encoding="utf-8"))["documents"]) == 2


def test_rules_are_the_default_and_send_nothing(
    tmp_path: Path, fake_openai: FakeOpenAI, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(make_dataset(tmp_path))]) == 0

    assert fake_openai.requests == []
    assert "API requests" not in capsys.readouterr().out


def factory_dataset(directory: Path, **totals: str) -> Path:
    """Copy one factory invoice that the rules accept as VALID, optionally with another truth."""
    lines = (FIXTURES / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    [row] = [json.loads(line) for line in lines if '"document_id": "94b414' in line]
    row["ground_truth"]["totals"] |= totals
    (directory / "files").mkdir()
    (directory / row["file"]).write_bytes((FIXTURES / row["file"]).read_bytes())
    (directory / "manifest.jsonl").write_text(json.dumps(row), encoding="utf-8")
    return directory


@pytest.mark.parametrize(
    ("totals", "count"), [({}, 0), ({"total_gross": "1.00"}, 1)], ids=["correct", "wrong"]
)
def test_valid_documents_with_wrong_values_are_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], totals: dict[str, str], count: int
) -> None:
    assert main([str(factory_dataset(tmp_path, **totals))]) == 0

    printed = capsys.readouterr().out
    assert "status: {'VALID': 1}" in printed
    assert f"VALID with a wrong amount, date, tax ID or account: {count}" in printed


@pytest.mark.parametrize(
    ("field", "critical"),
    [
        ("totals.total_gross", True),
        ("line_items[].quantity", True),
        ("seller.tax_id", True),
        ("issue_date", True),
        ("bank_account", True),
        ("invoice_number", True),
        ("seller.name", False),
        ("line_items[].unit", False),
        ("correction.reason", False),
    ],
)
def test_critical_fields(field: str, critical: bool) -> None:
    assert is_critical(field) == critical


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
