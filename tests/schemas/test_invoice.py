from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.schemas import (
    CanonicalInvoice,
    DocumentStatus,
    Invoice,
    InvoiceTotals,
    LLMInvoiceExtraction,
    Party,
    VatSummaryRow,
)


def make_invoice(**overrides: Any) -> CanonicalInvoice:
    data: dict[str, Any] = {"document_type": "INVOICE", "calculation_mode": "NET"}
    return CanonicalInvoice.model_validate(data | overrides)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("3 075,00", "3075.00"),
        ("3\u00a0075,00", "3075.00"),
        ("3\u202f075,00", "3075.00"),
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1.234.567,89", "1234567.89"),
        ("7300.00", "7300.00"),
        ("-2 800,00", "-2800.00"),
        ("\u22122 800,00", "-2800.00"),
        (Decimal("1.10"), "1.10"),
        (5, "5"),
    ],
)
def test_amount_formats(raw: object, expected: str) -> None:
    totals = InvoiceTotals.model_validate({"total_net": raw})

    assert totals.total_net == Decimal(expected)


@pytest.mark.parametrize("raw", [0.1, "", "abc", "8979.00 - 7300.00", "NaN", True])
def test_invalid_amounts_are_rejected(raw: object) -> None:
    with pytest.raises(ValidationError):
        InvoiceTotals.model_validate({"total_net": raw})


@pytest.mark.parametrize(
    "raw",
    ["2026-10-05", "05.10.2026", "05-10-2026", "05/10/2026", "2026/10/05", "05.10.2026 r."],
)
def test_date_formats(raw: str) -> None:
    assert make_invoice(issue_date=raw).issue_date == date(2026, 10, 5)


def test_invalid_date_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_invoice(issue_date="31.02.2026")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, "PLN"), ("", "PLN"), ("zł", "PLN"), ("pln", "PLN"), (" eur ", "EUR")],
)
def test_currency_normalization(raw: str | None, expected: str) -> None:
    assert make_invoice(currency=raw).currency == expected
    assert Invoice.model_validate(LEGACY_INVOICE | {"currency": raw}).currency == expected


LEGACY_INVOICE: dict[str, Any] = dict.fromkeys(
    [
        "invoice_number",
        "issue_date",
        "seller_name",
        "seller_tax_id",
        "buyer_name",
        "buyer_tax_id",
        "net_amount",
        "tax_amount",
        "gross_amount",
    ]
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("PL 525-000-12-34", "5250001234"),
        ("nl854321098b01", "NL854321098B01"),
        ("123", "123"),  # invalid values are kept; the validation layer adds a warning
    ],
)
def test_tax_id_normalization(raw: str, expected: str) -> None:
    assert Party(tax_id=raw).tax_id == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("45 1020 1026 0000 9102 0345 6789", "PL45102010260000910203456789"),
        ("PL 45 1020 1026 0000 9102 0345 6789", "PL45102010260000910203456789"),
        ("PL 45 1020", "PL451020"),
    ],
)
def test_bank_account_normalization(raw: str, expected: str) -> None:
    assert make_invoice(bank_account=raw).bank_account == expected


@pytest.mark.parametrize(
    ("raw", "expected"), [("23%", "23"), ("23", "23"), ("zw", "ZW"), ("np.", "NP"), ("oo", "OO")]
)
def test_vat_rate_normalization(raw: str, expected: str) -> None:
    assert VatSummaryRow.model_validate({"vat_rate": raw}).vat_rate == expected


def test_unknown_vat_rate_is_rejected() -> None:
    with pytest.raises(ValidationError):
        VatSummaryRow.model_validate({"vat_rate": "19"})


def test_defaults_are_safe() -> None:
    invoice = make_invoice()

    assert invoice.line_items == []
    assert invoice.vat_summary == []
    assert invoice.correction is None
    # A document that nobody validated must never look valid.
    assert invoice.status is DocumentStatus.NEEDS_REVIEW


def test_correction_holds_signed_differences() -> None:
    """Values from faktura_testowa_4A.pdf."""
    invoice = make_invoice(
        document_type="CORRECTION",
        totals={"total_net": "-2 800,00", "total_vat": "-644,00", "total_gross": "-3 444,00"},
        correction={
            "corrected_invoices": [{"invoice_number": "FV/2026/09/145"}],
            "reason": "Zwrot części towaru",
            "totals_before": {"total_net": "8 500,00", "total_gross": "10 455,00"},
            "totals_after": {"total_net": "5 700,00", "total_gross": "7 011,00"},
        },
    )

    assert invoice.correction is not None
    before, after = invoice.correction.totals_before, invoice.correction.totals_after
    assert before is not None and before.total_net is not None
    assert after is not None and after.total_net is not None
    assert invoice.totals.total_net == after.total_net - before.total_net


def test_json_keeps_decimal_precision() -> None:
    invoice = make_invoice(totals={"total_net": "0.10"})

    assert '"total_net":"0.10"' in invoice.model_dump_json()
    assert CanonicalInvoice.model_validate_json(invoice.model_dump_json()) == invoice


def assert_same_shape(llm: dict[str, Any], canonical: dict[str, Any]) -> None:
    """Every object the LLM returns must have the same fields as its canonical counterpart."""
    pairs = {
        "LLMParty": "Party",
        "LLMTotals": "InvoiceTotals",
        "LLMVatSummaryRow": "VatSummaryRow",
        "LLMLineItem": "InvoiceLineItem",
        "LLMCorrectedInvoiceRef": "CorrectedInvoiceRef",
        "LLMCorrectionDetails": "CorrectionDetails",
    }
    assert set(llm["$defs"]) == set(pairs)
    for llm_name, canonical_name in pairs.items():
        assert set(llm["$defs"][llm_name]["properties"]) == set(
            canonical["$defs"][canonical_name]["properties"]
        ), llm_name


def test_llm_contract_matches_canonical_model() -> None:
    llm = LLMInvoiceExtraction.model_json_schema()
    canonical = CanonicalInvoice.model_json_schema()

    assert set(llm["properties"]) - {"totals_source"} == set(canonical["properties"]) - {
        "status",
        "validation_warnings",
        "computed_fields",
        "annex15_goods",
    }
    assert_same_shape(llm, canonical)


def test_llm_contract_requires_every_field() -> None:
    """Structured Outputs need every property to be required (missing data is null)."""
    schema = LLMInvoiceExtraction.model_json_schema()

    for definition in [schema, *schema["$defs"].values()]:
        assert set(definition["required"]) == set(definition["properties"])
        assert definition["additionalProperties"] is False
