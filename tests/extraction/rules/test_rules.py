"""Rules on hand-built layouts, for cases the factory does not produce."""

from datetime import date
from decimal import Decimal

import pytest

from app.services.extraction.pdf_layout import Line, PdfLayout, PdfPage, Region, Span, Table
from app.services.extraction.rules.parser import parse_layout

ITEMS_HEADER = ("Lp.", "Nazwa", "Ilość", "Cena netto", "VAT", "Wartość netto")


def line(*texts: str, top: float = 0.0, x: float = 0.0) -> Line:
    spans = tuple(Span(text, x + 250 * i, x + 250 * i + 100) for i, text in enumerate(texts))
    return Line(top=top, words=spans, cells=spans)


def layout(*lines: Line, tables: tuple[Table, ...] = ()) -> PdfLayout:
    return PdfLayout((PdfPage(1, (Region("body", lines, tables),)),))


def items(*rows: tuple[str, ...], header: tuple[str, ...] = ITEMS_HEADER) -> Table:
    return Table(top=100.0, rows=(header, *rows))


def test_np_and_oo_rates() -> None:
    table = items(
        ("1", "Licence", "1", "10,00", "np.", "10,00"),
        ("2", "Steel", "1", "20,00", "oo", "20,00"),
    )

    invoice, warnings = parse_layout(layout(tables=(table,)))

    assert [item.vat_rate for item in invoice.line_items] == ["NP", "OO"]
    assert "line_items" not in " ".join(warnings)


def test_unit_printed_with_the_quantity() -> None:
    table = items(("1", "Work", "1 000,5 m2", "1,00", "23%", "1 000,50"))

    invoice, _ = parse_layout(layout(tables=(table,)))

    assert invoice.line_items[0].quantity == Decimal("1000.5")
    assert invoice.line_items[0].unit == "m2"


def test_unreadable_value_becomes_a_warning_without_the_value() -> None:
    table = items(("1", "Secret item", "1", "abc", "17%", "10,00"))

    invoice, warnings = parse_layout(layout(line("Data wystawienia: 45.13.2026"), tables=(table,)))

    assert invoice.issue_date is None
    assert invoice.line_items[0].unit_price is None
    assert invoice.line_items[0].vat_rate is None
    assert "issue_date: unreadable value" in warnings
    assert "line_items.1.unit_price: unreadable value" in warnings
    assert "line_items.1.vat_rate: unreadable value" in warnings
    for secret in ("45.13", "abc", "17", "Secret"):
        assert secret not in " ".join(warnings)


def test_conflicting_values_are_dropped() -> None:
    invoice, warnings = parse_layout(
        layout(line("Do zapłaty: 100,00 PLN"), line("Należność ogółem: 120,00 PLN", top=20))
    )

    assert invoice.totals.total_gross is None
    assert "totals.total_gross: conflicting values" in warnings


def test_value_printed_apart_from_its_label() -> None:
    invoice, _ = parse_layout(
        layout(line("Data wystawienia:", "05.12.2026"), line("Do zapłaty", "1 234,50 zł", top=20))
    )

    assert invoice.issue_date == date(2026, 12, 5)
    assert invoice.totals.total_gross == Decimal("1234.50")


def test_missing_item_table_and_parties_are_reported() -> None:
    _, warnings = parse_layout(layout(line("Some letter")))

    assert "line_items: no table of items was recognized" in warnings
    assert "seller: not recognized" in warnings
    assert "buyer: not recognized" in warnings


def test_unknown_table_is_reported() -> None:
    table = Table(top=0.0, rows=(("Foo", "Bar"), ("1", "2")))

    _, warnings = parse_layout(layout(tables=(table,)))

    assert "tables: an unrecognized table was skipped" in warnings


def test_row_without_a_name_is_reported() -> None:
    table = items(("1", "", "1", "10,00", "23%", "10,00"))

    invoice, warnings = parse_layout(layout(tables=(table,)))

    assert invoice.line_items == []
    assert "line_items: a row without a name was skipped" in warnings


def test_vat_table_split_over_two_pages() -> None:
    header = ("Stawka VAT", "Netto", "VAT", "Brutto")
    first = Table(top=700.0, rows=(header, ("23%", "100,00", "23,00", "123,00")))
    second = Table(top=40.0, rows=(header, ("8%", "10,00", "0,80", "10,80")))
    pages = PdfLayout(
        (
            PdfPage(1, (Region("body", (), (first,)),)),
            PdfPage(2, (Region("body", (), (second,)),)),
        )
    )

    invoice, _ = parse_layout(pages)

    assert [row.vat_rate for row in invoice.vat_summary] == ["23", "8"]


def test_party_with_a_wrapped_name() -> None:
    invoice, _ = parse_layout(
        layout(
            line("Sprzedawca:", top=0),
            line("Very Long Company Name", top=11),
            line("Test Sp. z o.o.", top=22),
            line("ul. Prosta 1, 00-001 Warszawa", top=33),
            line("NIP: PL 100-095-59-23", top=44),
        )
    )

    assert invoice.seller.name == "Very Long Company Name Test Sp. z o.o."
    assert invoice.seller.address == "ul. Prosta 1, 00-001 Warszawa"
    assert invoice.seller.tax_id == "1000955923"


@pytest.mark.parametrize(
    ("printed", "tax_id", "warned"),
    [
        ("NIP: NL854321098B01", "NL854321098B01", False),
        ("NIP 100-095-59-23 REGON 123456789", "1000955923", False),
        ("NIP: FRXX999999999", None, True),
    ],
    ids=["foreign", "followed-by-text", "unsupported"],
)
def test_tax_id_is_never_cut_short(printed: str, tax_id: str | None, warned: bool) -> None:
    invoice, warnings = parse_layout(
        layout(line("Sprzedawca", top=0), line("Company", top=11), line(printed, top=22))
    )

    assert invoice.seller.tax_id == tax_id
    assert invoice.seller.address is None
    assert ("seller.tax_id: unreadable value" in warnings) == warned
