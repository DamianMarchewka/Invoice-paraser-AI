"""Correction rules on hand-built layouts, for cases the factory does not produce."""

from datetime import date
from decimal import Decimal

from app.services.extraction.pdf_layout import Line, PdfLayout, PdfPage, Region, Span, Table
from app.services.extraction.rules.parser import parse_layout

ITEMS_HEADER = ("Lp.", "Nazwa", "Stan", "Ilość", "Cena netto", "VAT", "Netto", "Brutto")
SUMMARY_HEADER = ("Podsumowanie", "Netto", "VAT", "Brutto")
BEFORE = ("1", "Chair", "Było", "2 szt.", "50,00", "23%", "100,00", "123,00")
AFTER = ("", "", "Winno być", "1 szt.", "50,00", "23%", "50,00", "61,50")
DIFFERENCE = ("", "", "Różnica", "-1 szt.", "0,00", "23%", "-50,00", "-61,50")
SUMMARY = (
    ("Przed korektą", "100,00", "23,00", "123,00"),
    ("Po korekcie", "50,00", "11,50", "61,50"),
    ("Różnica razem", "-50,00", "-11,50", "-61,50"),
)


def line(text: str, top: float) -> Line:
    spans = (Span(text, 0, 100),)
    return Line(top=top, words=spans, cells=spans)


def table(header: tuple[str, ...], *rows: tuple[str, ...]) -> Table:
    return Table(top=100.0, rows=(header, *rows))


def layout(*pages: tuple[Table, ...], notes: tuple[str, ...] = ()) -> PdfLayout:
    title = line("FAKTURA KORYGUJĄCA FK/1", 0)
    lines = (title, *(line(text, 20.0 * i) for i, text in enumerate(notes, 1)))
    return PdfLayout(
        tuple(
            PdfPage(number, (Region("body", lines if number == 1 else (), tables),))
            for number, tables in enumerate(pages, 1)
        )
    )


def test_difference_rows_become_line_items() -> None:
    invoice, _ = parse_layout(
        layout(
            (table(ITEMS_HEADER, BEFORE, AFTER, DIFFERENCE), table(SUMMARY_HEADER, *SUMMARY)),
        )
    )

    [item] = invoice.line_items
    assert (item.name, item.quantity, item.unit) == ("Chair", Decimal(-1), "szt.")
    assert item.gross_amount == Decimal("-61.50")
    assert invoice.totals.total_gross == Decimal("-61.50")
    assert invoice.correction is not None
    assert invoice.correction.totals_before is not None
    assert invoice.correction.totals_before.total_gross == Decimal("123.00")
    assert invoice.correction.totals_after is not None
    assert invoice.correction.totals_after.total_net == Decimal("50.00")


def test_item_rows_and_summary_split_over_two_pages() -> None:
    invoice, warnings = parse_layout(
        layout(
            (table(ITEMS_HEADER, BEFORE), table(SUMMARY_HEADER, *SUMMARY[:1])),
            (table(ITEMS_HEADER, AFTER, DIFFERENCE), table(SUMMARY_HEADER, *SUMMARY[1:])),
        )
    )

    assert [item.name for item in invoice.line_items] == ["Chair"]
    assert not [warning for warning in warnings if warning.startswith(("line_items", "correction"))]


def test_collective_correction_and_several_reasons() -> None:
    invoice, _ = parse_layout(
        layout(
            (),
            notes=(
                "Dotyczy faktury nr FV/1 z dnia 01.02.2026",
                "Dotyczy faktury nr FV/2",
                "Przyczyna korekty: Rabat",
            ),
        )
    )

    assert invoice.correction is not None
    refs = invoice.correction.corrected_invoices
    assert [(ref.invoice_number, ref.issue_date) for ref in refs] == [
        ("FV/1", date(2026, 2, 1)),
        ("FV/2", None),
    ]
    assert invoice.correction.reason == "Rabat"
    assert invoice.invoice_number == "FK/1"


def test_missing_rows_are_reported() -> None:
    invoice, warnings = parse_layout(
        layout((table(ITEMS_HEADER, BEFORE, AFTER), table(SUMMARY_HEADER, SUMMARY[0])))
    )

    assert invoice.line_items == []
    assert "line_items.1: a state row is missing" in warnings
    assert "correction.totals_after: missing" in warnings
    assert "totals: the difference row is missing" in warnings


def test_missing_before_row_is_reported() -> None:
    _, warnings = parse_layout(layout((table(ITEMS_HEADER, DIFFERENCE),)))

    assert "line_items.1: a state row is missing" in warnings


def test_plain_item_table_of_a_correction_is_not_guessed() -> None:
    plain = table(("Nazwa", "Ilość", "Netto"), ("Chair", "1", "50,00"))

    invoice, warnings = parse_layout(layout((plain,)))

    assert invoice.line_items == []
    assert "line_items: the rows before and after the correction were not recognized" in warnings
