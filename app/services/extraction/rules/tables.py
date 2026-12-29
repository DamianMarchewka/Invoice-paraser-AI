"""Read line items, the VAT summary and the totals row from tables."""

import re
from collections.abc import Sequence

from pydantic import TypeAdapter

from app.schemas import InvoiceLineItem, VatSummaryRow
from app.schemas.types import CalculationMode, VatRate, VatRateCode
from app.services.extraction.pdf_layout import PdfLayout
from app.services.extraction.rules.header import AMOUNT
from app.services.extraction.rules.labels import Labels
from app.services.extraction.rules.values import Fields

RATE: TypeAdapter[VatRateCode] = TypeAdapter(VatRate)
# "5,5 m2" or "1 000 szt.": a unit printed in the quantity column.
QUANTITY_WITH_UNIT = re.compile(r"(?P<quantity>-?\d[\d\s]*(?:,\d+)?)\s+(?P<unit>\D.*)")

type Rows = list[tuple[str, ...]]
type Columns = dict[str, int]


class InvoiceTables:
    """The tables of a document, with parts split over pages joined back together."""

    def __init__(self, layout: PdfLayout, labels: Labels, fields: Fields) -> None:
        self.labels = labels
        self.fields = fields
        self.items: list[tuple[Columns, Rows]] = []
        self.vat: list[tuple[Columns, Rows]] = []
        # Only corrections: items with their state rows, and totals before and after.
        self.states: list[tuple[Columns, Rows]] = []
        self.summaries: list[tuple[Columns, Rows]] = []
        self.calculation_mode: CalculationMode = "NET"

        for header, rows in _merge(layout):
            self._sort(header, rows)

    def _sort(self, header: tuple[str, ...], rows: Rows) -> None:
        names = [cell.lower() for cell in header]
        if names and names[0] in ("stawka vat", "stawka"):
            columns = _columns_of(names, ("net_amount", "vat_amount", "gross_amount"))
            self.vat.append(({"vat_rate": 0} | columns, rows))
            return
        if names and names[0] == self.labels.summary_title:
            columns = _columns_of(names, ("total_net", "total_vat", "total_gross"))
            self.summaries.append((columns, rows))
            return

        columns = {
            key: index
            for index, name in enumerate(names)
            for key, synonyms in self.labels.columns.items()
            if name in synonyms
        }
        priced = {"quantity", "unit_price", "net_amount", "gross_amount"}
        if "name" in columns and priced & columns.keys():
            if "cena brutto" in names:
                self.calculation_mode = "GROSS"
            (self.states if "state" in columns else self.items).append((columns, rows))
        else:
            self.fields.warnings.append("tables: an unrecognized table was skipped")

    def line_items(self) -> list[InvoiceLineItem]:
        if not self.items:
            self.fields.warnings.append("line_items: no table of items was recognized")
        result: list[InvoiceLineItem] = []
        for columns, rows in self.items:
            for row in rows:
                cells = {key: row[index] for key, index in columns.items()}
                if not cells["name"]:
                    self.fields.warnings.append("line_items: a row without a name was skipped")
                    continue
                result.append(self.line_item(cells, f"line_items.{len(result) + 1}"))
        return result

    def line_item(self, cells: dict[str, str], path: str) -> InvoiceLineItem:
        quantity, unit = cells.get("quantity", ""), cells.get("unit", "")
        combined = QUANTITY_WITH_UNIT.fullmatch(quantity)
        if combined and "unit" not in cells:
            quantity, unit = combined["quantity"], combined["unit"]

        def amount(key: str, text: str) -> object:
            return self.fields.convert(f"{path}.{key}", AMOUNT, text)

        return InvoiceLineItem.model_validate(
            {
                "name": cells["name"],
                "quantity": amount("quantity", quantity),
                "unit": unit or None,
                "unit_price": amount("unit_price", cells.get("unit_price", "")),
                "vat_rate": self.fields.convert(
                    f"{path}.vat_rate", RATE, cells.get("vat_rate", "")
                ),
                "net_amount": amount("net_amount", cells.get("net_amount", "")),
                "gross_amount": amount("gross_amount", cells.get("gross_amount", "")),
            }
        )

    def vat_summary(self) -> list[VatSummaryRow]:
        """Return one row per rate and record the totals printed in the last row."""
        result: list[VatSummaryRow] = []
        for columns, rows in self.vat:
            for row in rows:
                cells = {key: row[index] for key, index in columns.items()}
                if cells["vat_rate"].lower() == self.labels.summary_row:
                    self._add_totals(cells)
                    continue
                path = f"vat_summary.{len(result) + 1}"
                rate = self.fields.convert(f"{path}.vat_rate", RATE, cells["vat_rate"])
                if rate is None:
                    continue
                amounts = {
                    key: self.fields.convert(f"{path}.{key}", AMOUNT, text)
                    for key, text in cells.items()
                    if key != "vat_rate"
                }
                result.append(VatSummaryRow.model_validate({"vat_rate": rate, **amounts}))
        return result

    def _add_totals(self, cells: dict[str, str]) -> None:
        for total, column in (
            ("total_net", "net_amount"),
            ("total_vat", "vat_amount"),
            ("total_gross", "gross_amount"),
        ):
            self.fields.add(f"totals.{total}", AMOUNT, cells.get(column, ""))


def _columns_of(names: list[str], keys: tuple[str, str, str]) -> Columns:
    """Find the net, VAT and gross columns of a summary."""
    words = ("netto", "vat", "brutto")
    return {key: names.index(word) for key, word in zip(keys, words, strict=True) if word in names}


def _merge(layout: PdfLayout) -> Sequence[tuple[tuple[str, ...], Rows]]:
    """A table that continues on the next page repeats its header."""
    merged: list[tuple[tuple[str, ...], Rows]] = []
    for page in layout.pages:
        for region in page.regions:
            for table in region.tables:
                header, rows = table.rows[0], [row for row in table.rows[1:] if any(row)]
                if merged and merged[-1][0] == header:
                    merged[-1][1].extend(rows)
                else:
                    merged.append((header, rows))
    return merged
