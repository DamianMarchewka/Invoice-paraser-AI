"""Read what only a correcting invoice has: state rows, totals before and after, references."""

import re

from app.schemas import CorrectedInvoiceRef, CorrectionDetails, InvoiceLineItem, InvoiceTotals
from app.services.extraction.pdf_layout import PdfLayout
from app.services.extraction.rules.header import AMOUNT, DATE
from app.services.extraction.rules.labels import Labels
from app.services.extraction.rules.tables import InvoiceTables
from app.services.extraction.rules.values import Fields

TOTAL_NAMES = ("total_net", "total_vat", "total_gross")


def read_state_items(tables: InvoiceTables) -> list[InvoiceLineItem]:
    """Return one item per group of "before", "after" and "difference" rows.

    The amounts come from the difference row and the name from the first row of the group.
    """
    fields, labels = tables.fields, tables.labels
    if not tables.states:
        fields.warnings.append(
            "line_items: the rows before and after the correction were not recognized"
        )
        return []

    groups: list[tuple[str, dict[str, dict[str, str]]]] = []
    for columns, rows in tables.states:
        for row in rows:
            cells = {key: row[index] for key, index in columns.items()}
            state = _meaning(cells["state"], labels.states)
            if state is None:
                fields.warnings.append("line_items: a row with an unknown state was skipped")
                continue
            if not groups or cells["name"] or state == "before":
                groups.append((cells["name"], {}))
            groups[-1][1][state] = cells

    result: list[InvoiceLineItem] = []
    for number, (name, states) in enumerate(groups, start=1):
        if len(states) < len(labels.states):
            fields.warnings.append(f"line_items.{number}: a state row is missing")
        if "difference" not in states:
            continue
        if not name:
            fields.warnings.append("line_items: a row without a name was skipped")
            continue
        result.append(
            tables.line_item(states["difference"] | {"name": name}, f"line_items.{number}")
        )
    return result


def read_correction(layout: PdfLayout, tables: InvoiceTables) -> CorrectionDetails:
    fields, labels = tables.fields, tables.labels
    references, reason = _read_references(layout, labels, fields)
    found = _read_summary(tables)
    if "difference" not in found:
        fields.warnings.append("totals: the difference row is missing")

    totals: dict[str, InvoiceTotals | None] = {}
    for state in ("before", "after"):
        path = f"correction.totals_{state}"
        if state not in found:
            fields.warnings.append(f"{path}: missing")
            totals[state] = None
            continue
        totals[state] = InvoiceTotals.model_validate(
            {name: fields.get(f"{path}.{name}") for name in TOTAL_NAMES}
        )

    return CorrectionDetails(
        corrected_invoices=references,
        reason=reason,
        totals_before=totals["before"],
        totals_after=totals["after"],
    )


def _meaning(text: str, synonyms: dict[str, tuple[str, ...]]) -> str | None:
    return next((key for key, words in synonyms.items() if text.lower() in words), None)


def _read_summary(tables: InvoiceTables) -> set[str]:
    """Record the totals of the summary table and return which of its rows are printed."""
    found: set[str] = set()
    for columns, rows in tables.summaries:
        for row in rows:
            state = _meaning(row[0], tables.labels.summary_rows)
            if state is None:
                tables.fields.warnings.append("correction: an unknown summary row was skipped")
                continue
            found.add(state)
            path = "totals" if state == "difference" else f"correction.totals_{state}"
            for name, index in columns.items():
                tables.fields.add(f"{path}.{name}", AMOUNT, row[index])
    return found


def _read_references(
    layout: PdfLayout, labels: Labels, fields: Fields
) -> tuple[list[CorrectedInvoiceRef], str | None]:
    references: list[CorrectedInvoiceRef] = []
    reasons: list[str] = []
    reference = re.compile(
        rf"{re.escape(labels.corrected_invoice)}(?:\s+nr\.?)?:?\s+(?P<number>\S*\d\S*)"
        r"(?:\s+z\s+dnia\s+(?P<date>.+))?",
        re.IGNORECASE,
    )
    reason = re.compile(rf"{re.escape(labels.correction_reason)}\s*:\s*(.+)", re.IGNORECASE)

    for page in layout.pages:
        for region in page.regions:
            for line in region.lines:
                for cell in line.cells:
                    found = reference.fullmatch(cell.text)
                    if found:
                        path = f"correction.corrected_invoices.{len(references) + 1}.issue_date"
                        issued = fields.convert(path, DATE, found["date"] or "")
                        references.append(
                            CorrectedInvoiceRef(invoice_number=found["number"], issue_date=issued)
                        )
                    explained = reason.fullmatch(cell.text)
                    if explained:
                        reasons.append(explained[1])
    return references, "; ".join(dict.fromkeys(reasons)) or None
