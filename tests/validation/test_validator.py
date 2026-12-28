from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.schemas import CanonicalInvoice, DocumentStatus
from app.services.validation.validator import validate_invoice

SELLER_NIP = "5260001246"


def make_invoice(**overrides: Any) -> CanonicalInvoice:
    data: dict[str, Any] = {
        "document_type": "INVOICE",
        "calculation_mode": "NET",
        "invoice_number": "FV/1",
        "issue_date": "2026-10-05",
        "seller": {"tax_id": SELLER_NIP},
        "totals": {"total_net": "100.00", "total_vat": "23.00", "total_gross": "123.00"},
    }
    return CanonicalInvoice.model_validate(data | overrides)


def item(**values: Any) -> dict[str, Any]:
    return {"name": "Item", "quantity": "1"} | values


def money(*values: str) -> tuple[Decimal, ...]:
    return tuple(map(Decimal, values))


def totals_of(invoice: CanonicalInvoice) -> tuple[Decimal | None, ...]:
    totals = invoice.totals
    return (totals.total_net, totals.total_vat, totals.total_gross)


def test_consistent_invoice_is_valid() -> None:
    invoice = validate_invoice(make_invoice())

    assert invoice.validation_warnings == []
    assert invoice.status is DocumentStatus.VALID
    assert invoice.computed_fields == []


def test_input_is_not_modified() -> None:
    original = make_invoice(totals={}, line_items=[item(unit_price="100", vat_rate="23")])
    before = original.model_dump()

    validate_invoice(original)

    assert original.model_dump() == before


def test_missing_amounts_are_calculated_from_lines_without_a_vat_rate() -> None:
    """Values from faktura_testowa_1A.pdf: only unit prices and gross values are printed."""
    invoice = validate_invoice(
        make_invoice(
            totals={},
            line_items=[
                item(quantity="10", unit_price="250.00", gross_amount="3075.00"),
                item(unit_price="4000.00", gross_amount="4920.00"),
            ],
        )
    )

    assert totals_of(invoice) == money("6500", "1495", "7995")
    assert [line.vat_rate for line in invoice.line_items] == ["23", "23"]
    assert "totals.total_gross" in invoice.computed_fields
    assert invoice.validation_warnings == [
        "totals.total_gross: not printed, calculated from line items"
    ]


def test_net_and_vat_are_calculated_and_checked_against_the_printed_total() -> None:
    lines = [
        item(quantity="10", unit_price="22.50", vat_rate="23", gross_amount="276.75"),
        item(quantity="12", unit_price="18.90", vat_rate="23", gross_amount="278.96"),
    ]

    invoice = validate_invoice(make_invoice(totals={"total_gross": "555.71"}, line_items=lines))

    assert totals_of(invoice) == money("451.80", "103.91", "555.71")
    assert invoice.status is DocumentStatus.VALID


def test_printed_total_that_does_not_match_lines_is_kept_and_reported() -> None:
    invoice = validate_invoice(
        make_invoice(
            totals={"total_gross": "200.00"},
            line_items=[item(unit_price="100", vat_rate="23", gross_amount="123.00")],
        )
    )

    assert invoice.totals.total_gross == Decimal("200.00")
    assert invoice.vat_summary == []
    assert "line_items: do not add up to the printed totals" in invoice.validation_warnings


def test_discounted_line_is_calculated_from_gross_and_reported() -> None:
    invoice = validate_invoice(
        make_invoice(line_items=[item(unit_price="120", vat_rate="23", gross_amount="123.00")])
    )

    assert invoice.line_items[0].net_amount == Decimal("100.00")
    assert invoice.validation_warnings == [
        "line_items.1: quantity times price does not match the value"
    ]


def test_rows_of_one_rate_are_merged() -> None:
    row = {"vat_rate": "23", "net_amount": "50.00", "vat_amount": "11.50"}

    invoice = validate_invoice(make_invoice(vat_summary=[row, row]))

    [merged] = invoice.vat_summary
    assert (merged.net_amount, merged.gross_amount) == money("100.00", "123.00")
    assert invoice.status is DocumentStatus.VALID


def test_descriptive_sub_items_are_ignored() -> None:
    lines = [item(unit_price="100", vat_rate="23"), item(name="- detail", quantity=None)]

    invoice = validate_invoice(make_invoice(totals={}, line_items=lines))

    assert totals_of(invoice) == money("100", "23", "123")


def test_item_without_a_known_rate_blocks_calculated_totals() -> None:
    lines = [item(unit_price="100", gross_amount="100.00")]

    invoice = validate_invoice(make_invoice(totals={}, line_items=lines))

    assert totals_of(invoice) == (None, None, None)
    assert "totals.total_gross: missing" in invoice.validation_warnings


def test_gross_mode_calculates_net_from_gross() -> None:
    invoice = validate_invoice(
        make_invoice(
            calculation_mode="GROSS",
            totals={},
            line_items=[item(quantity="2", unit_price="61.50", vat_rate="23")],
        )
    )

    assert totals_of(invoice) == money("100", "23", "123")


def test_correction_is_checked_against_totals_before_and_after() -> None:
    correction = {
        "corrected_invoices": [{"invoice_number": "FV/0"}],
        "totals_before": {"total_net": "8500", "total_gross": "10455"},
        "totals_after": {"total_net": "5700", "total_gross": "7011"},
    }
    totals = {"total_net": "-2800", "total_gross": "-3444"}

    invoice = validate_invoice(
        make_invoice(document_type="CORRECTION", totals=totals, correction=correction)
    )

    assert invoice.totals.total_vat == Decimal(-644)
    assert invoice.status is DocumentStatus.VALID

    wrong = validate_invoice(
        make_invoice(
            document_type="CORRECTION",
            totals={"total_net": "-100", "total_gross": "-123"},
            correction=correction,
        )
    )
    assert "totals.total_net: differs from after minus before" in wrong.validation_warnings


def test_due_date_is_calculated_from_the_payment_term() -> None:
    invoice = validate_invoice(make_invoice(payment_term_days=14))

    assert invoice.due_date == date(2026, 10, 19)
    assert invoice.computed_fields == ["due_date"]


@pytest.mark.parametrize(
    ("overrides", "warning"),
    [
        ({"seller": {"tax_id": "5250001234"}}, "seller.tax_id: invalid NIP"),
        ({"buyer": {"tax_id": "5250001234"}}, "buyer.tax_id: invalid NIP"),
        ({"bank_account": "PL451020"}, "bank_account: invalid IBAN"),
        ({"invoice_number": None}, "invoice_number: missing"),
        ({"sale_date": "2026-11-20"}, "sale_date: more than 30 days"),
        ({"due_date": "2026-10-01"}, "due_date: earlier"),
        ({"currency": "EUR"}, "currency: exchange rate"),
        ({"document_type": "CORRECTION"}, "correction: the corrected invoice"),
        (
            {"totals": {"total_net": "100", "total_vat": "20", "total_gross": "123"}},
            "totals: net plus VAT differs from gross",
        ),
        (
            {"vat_summary": [{"vat_rate": "8", "net_amount": "100", "vat_amount": "23"}]},
            "vat_summary.8: VAT does not match the rate",
        ),
        (
            {"totals": {"total_net": "20000", "total_gross": "24600"}},
            "split_payment:",
        ),
    ],
)
def test_warnings(overrides: dict[str, Any], warning: str) -> None:
    invoice = validate_invoice(make_invoice(**overrides))

    assert any(text.startswith(warning) for text in invoice.validation_warnings)
    assert invoice.status is DocumentStatus.NEEDS_REVIEW
    assert "5250001234" not in " ".join(invoice.validation_warnings)


def test_foreign_tax_id_is_not_checked_as_nip() -> None:
    invoice = validate_invoice(make_invoice(seller={"tax_id": "NL854321098B01"}))

    assert invoice.status is DocumentStatus.VALID


def test_incomplete_summary_row_that_contradicts_lines_is_replaced() -> None:
    """The model reads the "Przeniesienie" page subtotal as the net amount."""
    row = {"vat_rate": "23", "net_amount": "120.00", "gross_amount": "123.00"}
    lines = [item(unit_price="100", vat_rate="23", gross_amount="123.00")]

    invoice = validate_invoice(make_invoice(totals={}, vat_summary=[row], line_items=lines))

    assert totals_of(invoice) == money("100", "23", "123")
    assert "vat_summary.23.net_amount: does not match the line items" in invoice.validation_warnings


def test_printed_summary_values_survive_rounding_differences() -> None:
    row = {"vat_rate": "23", "vat_amount": "23.01"}
    lines = [item(unit_price="100", vat_rate="23", gross_amount="123.00")]

    invoice = validate_invoice(make_invoice(totals={}, vat_summary=[row], line_items=lines))

    assert invoice.vat_summary[0].vat_amount == Decimal("23.01")


def test_printed_totals_win_over_misread_line_items() -> None:
    lines = [item(unit_price="100", vat_rate="23", gross_amount="1230.00")]

    invoice = validate_invoice(
        make_invoice(totals={"total_net": "100", "total_gross": "123"}, line_items=lines)
    )

    assert totals_of(invoice) == money("100", "23", "123")


@pytest.mark.parametrize(
    ("annex15_goods", "split_payment", "warned"),
    [(False, None, False), (True, None, True), (None, None, True), (True, True, False)],
)
def test_split_payment_is_required_only_for_annex_15(
    annex15_goods: bool | None, split_payment: bool | None, warned: bool
) -> None:
    invoice = validate_invoice(
        make_invoice(
            totals={"total_net": "20000", "total_gross": "24600"},
            annex15_goods=annex15_goods,
            split_payment=split_payment,
        )
    )

    assert any("split_payment" in text for text in invoice.validation_warnings) is warned


def test_page_subtotal_is_not_used_when_lines_are_misread_too() -> None:
    row = {"vat_rate": "23", "net_amount": "120.00", "gross_amount": "123.00"}
    lines = [item(unit_price="100", vat_rate="23", gross_amount="61.50")]

    invoice = validate_invoice(
        make_invoice(totals={"total_gross": "123.00"}, vat_summary=[row], line_items=lines)
    )

    assert totals_of(invoice) == (None, None, Decimal("123.00"))
    assert "totals.total_net: missing" in invoice.validation_warnings


def test_missing_difference_of_a_correction_comes_from_before_and_after() -> None:
    correction = {
        "corrected_invoices": [{"invoice_number": "FV/0"}],
        "totals_before": {"total_net": "8500", "total_gross": "10455"},
        "totals_after": {"total_net": "5700", "total_gross": "7011"},
    }

    invoice = validate_invoice(
        make_invoice(
            document_type="CORRECTION", totals={"total_net": "-2800"}, correction=correction
        )
    )

    assert totals_of(invoice) == money("-2800", "-644", "-3444")
    assert invoice.status is DocumentStatus.VALID
