from decimal import Decimal

import pytest

from app.schemas import CanonicalInvoice, InvoiceTotals
from app.services.extraction.grounding import (
    ground_invoice,
    is_amount_printed,
    is_vat_rate_printed,
)


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        ("16500.00", "Suma Netto: 16 500,00 PLN"),
        ("16500.00", "Suma Netto: 16.500,00 PLN"),
        ("16500.00", "16,500.00"),
        ("16500", "16500.00"),
        ("1234567.80", "1 234 567,8"),
        ("276.75", "| 276.75 zł"),
        ("-2800.00", "-2 800,00 PLN"),
        ("0.00", "| 0,00 |"),
        ("5.5", "5,50"),
        ("500.00", "[ROW] 12 | 500,00"),
    ],
)
def test_printed_amounts(amount: str, text: str) -> None:
    assert is_amount_printed(Decimal(amount), text)


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        ("16200.00", "Suma Netto: 16 500,00 PLN"),
        ("12.00", "000,00"),
        ("12.00", "12,50"),
        ("75.00", "3075,00"),
        ("444.00", "-3 444,00 PLN"),
        ("5.00", "15,00 5,01 05.10.2026"),
    ],
)
def test_amounts_that_are_not_printed(amount: str, text: str) -> None:
    assert not is_amount_printed(Decimal(amount), text)


@pytest.mark.parametrize(
    ("rate", "text", "expected"),
    [
        ("23", "| 23% |", True),
        ("23", "| 23 % |", True),
        ("23", "1 | 23 | 1,00", True),
        ("23", "tel: 22 123 45 23", False),
        ("8", "18%", False),
        ("ZW", "zwolnione", True),
    ],
)
def test_vat_rates(rate: str, text: str, expected: bool) -> None:
    assert is_vat_rate_printed(rate, text) is expected


def make_invoice() -> CanonicalInvoice:
    return CanonicalInvoice.model_validate(
        {
            "document_type": "INVOICE",
            "calculation_mode": "NET",
            "totals": {"total_net": "100.00", "total_gross": "123.00"},
            "vat_summary": [{"vat_rate": "23", "vat_amount": "99.00"}],
            "line_items": [{"name": "Audyt", "quantity": "7", "gross_amount": "123.00"}],
        }
    )


def test_only_invented_values_are_cleared() -> None:
    invoice = make_invoice()

    ground_invoice(invoice, "Razem: 123,00 PLN", "[ROW] Audyt | 23% | 123,00\nRazem: | 123,00 zł")

    assert invoice.totals == InvoiceTotals(total_gross=Decimal("123.00"))
    assert invoice.vat_summary == []
    assert invoice.line_items[0].gross_amount == Decimal("123.00")
    assert invoice.line_items[0].quantity == Decimal(7)


@pytest.mark.parametrize("quote", [None, "", "123,00 PLN", "Razem: 123,00 PLN"])
def test_totals_are_cleared_without_a_real_summary_line(quote: str | None) -> None:
    invoice = make_invoice()

    ground_invoice(invoice, quote, "[ROW] Audyt | 100,00 | 123,00")

    assert invoice.totals == InvoiceTotals()


def test_reordered_quote_of_a_wrapped_line_is_accepted() -> None:
    invoice = make_invoice()
    text = "[ROW] KWOTA DO ZWROTU DLA | -100,00 PLN | -123,00 PLN\nNABYWCY:"

    ground_invoice(invoice, "Kwota do zwrotu dla nabywcy: -100,00 PLN -123,00 PLN", text)

    assert invoice.totals.total_net == Decimal("100.00")


def test_zero_vat_is_cleared_when_net_differs_from_gross() -> None:
    invoice = make_invoice()
    invoice.totals.total_vat = Decimal("0.00")
    text = "[ROW] Rabat | 0,00\nRazem: | 100,00 | 123,00"

    ground_invoice(invoice, "Razem: 100,00 123,00", text)

    assert invoice.totals.total_vat is None
    assert invoice.totals.total_net == Decimal("100.00")


def test_vat_rate_that_is_not_printed_is_cleared() -> None:
    invoice = make_invoice()
    invoice.line_items[0].vat_rate = "23"

    ground_invoice(invoice, None, "[ROW] Audyt | 100,00 | 123,00")

    assert invoice.line_items[0].vat_rate is None


@pytest.mark.parametrize(
    ("header", "mode"),
    [("Cena netto", "NET"), ("Cena brutto", "GROSS"), ("Cena\njedn. brutto", "GROSS")],
)
def test_gross_mode_needs_a_gross_price_column(header: str, mode: str) -> None:
    invoice = make_invoice()
    invoice.calculation_mode = "GROSS"

    ground_invoice(invoice, None, header)

    assert invoice.calculation_mode == mode


def test_value_is_moved_to_the_only_value_column() -> None:
    invoice = make_invoice()
    invoice.line_items[0].net_amount = Decimal("123.00")
    invoice.line_items[0].gross_amount = None

    ground_invoice(invoice, None, "Cena netto | Wartość brutto\nAudyt | 100,00 | 123,00")

    assert invoice.line_items[0].net_amount is None
    assert invoice.line_items[0].gross_amount == Decimal("123.00")


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Termin płatności: 14 dni", 14), ("Termin płatności: 114 dni", None), ("14 szt.", None)],
)
def test_payment_term_must_be_printed(text: str, expected: int | None) -> None:
    invoice = make_invoice()
    invoice.payment_term_days = 14

    ground_invoice(invoice, None, text)

    assert invoice.payment_term_days == expected


def test_calculated_gross_is_replaced_by_the_printed_value() -> None:
    """The model puts the printed gross value in net_amount and adds VAT to it once more."""
    invoice = make_invoice()
    invoice.line_items[0].net_amount = Decimal("123.00")
    invoice.line_items[0].gross_amount = Decimal("151.29")

    ground_invoice(invoice, None, "Cena netto | Wartość brutto\nAudyt | 100,00 | 123,00")

    assert invoice.line_items[0].gross_amount == Decimal("123.00")


def test_gross_value_in_the_vat_field_is_moved() -> None:
    invoice = make_invoice()
    invoice.totals = InvoiceTotals(total_net=Decimal(-2800), total_vat=Decimal(-3444))

    ground_invoice(invoice, "Razem: -2 800,00 -3 444,00", "Razem: | -2 800,00 | -3 444,00")

    assert invoice.totals == InvoiceTotals(total_net=Decimal(-2800), total_gross=Decimal(-3444))
