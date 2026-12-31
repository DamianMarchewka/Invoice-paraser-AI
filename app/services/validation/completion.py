"""Calculate values that are not printed on the document.

Every calculated field is listed in `invoice.computed_fields`, so a reviewer can tell it apart
from a copied one. A printed value is never overwritten, with one exception: an incomplete VAT
summary row that contradicts the line items is treated as misread, replaced and reported.
"""

from datetime import timedelta
from decimal import Decimal

from pydantic import BaseModel

from app.schemas import CanonicalInvoice, InvoiceLineItem, InvoiceTotals, VatSummaryRow
from app.schemas.types import VatRateCode
from app.services.validation.money import GROSZ, differ, net_from_gross, round_money, vat_from_net

TAXED_RATES: tuple[VatRateCode, ...] = ("23", "8", "5")
TOTAL_FIELDS = (
    ("total_net", "net_amount"),
    ("total_vat", "vat_amount"),
    ("total_gross", "gross_amount"),
)


def complete_invoice(invoice: CanonicalInvoice) -> list[str]:
    """Fill missing values of `invoice` in place and return warnings found while doing it."""
    warnings: list[str] = []
    _complete_due_date(invoice)

    for number, item in enumerate(invoice.line_items, start=1):
        _complete_line(invoice, item, f"line_items.{number}", warnings)

    # Printed totals come first: line items are read less reliably than the summary line.
    _complete_correction_difference(invoice)
    _complete_vat(invoice, invoice.totals, "totals")
    invoice.vat_summary = _merge_rows(invoice.vat_summary)
    _use_line_summary(invoice, warnings)

    for row in invoice.vat_summary:
        _complete_row(invoice, row)
    _complete_totals_from_summary(invoice, warnings)
    _complete_vat(invoice, invoice.totals, "totals")
    if invoice.correction is not None:
        for name in ("totals_before", "totals_after"):
            totals: InvoiceTotals | None = getattr(invoice.correction, name)
            if totals is not None:
                _complete_vat(invoice, totals, f"correction.{name}")
    return warnings


def _set(invoice: CanonicalInvoice, model: BaseModel, path: str, name: str, value: object) -> None:
    setattr(model, name, value)
    invoice.computed_fields.append(f"{path}.{name}" if path else name)


def _complete_due_date(invoice: CanonicalInvoice) -> None:
    days = invoice.payment_term_days
    if invoice.due_date is None and invoice.issue_date is not None and days is not None:
        due_date = invoice.issue_date + timedelta(days=days)
        _set(invoice, invoice, "", "due_date", due_date)


def _complete_line(
    invoice: CanonicalInvoice, item: InvoiceLineItem, path: str, warnings: list[str]
) -> None:
    # A correction line holds differences, so quantity times price says nothing about it.
    value = None
    is_invoice = invoice.document_type == "INVOICE"
    if is_invoice and item.quantity is not None and item.unit_price is not None:
        value = round_money(item.quantity * item.unit_price)
    is_net_mode = invoice.calculation_mode == "NET"

    if item.vat_rate is None:
        net = item.net_amount if item.net_amount is not None or not is_net_mode else value
        rate = _derive_rate(net, item.gross_amount)
        if rate is not None:
            _set(invoice, item, path, "vat_rate", rate)
    if item.vat_rate is None:
        return

    if is_net_mode:
        if item.net_amount is None:
            net = _net_of_line(item.vat_rate, value, item.gross_amount)
            if net is not None:
                _set(invoice, item, path, "net_amount", net)
                if value is not None and differ(net, value):
                    warnings.append(f"{path}: quantity times price does not match the value")
        if item.gross_amount is None and item.net_amount is not None:
            gross = item.net_amount + vat_from_net(item.net_amount, item.vat_rate)
            _set(invoice, item, path, "gross_amount", gross)
    else:
        if item.gross_amount is None and value is not None:
            _set(invoice, item, path, "gross_amount", value)
        if item.net_amount is None and item.gross_amount is not None:
            net = net_from_gross(item.gross_amount, item.vat_rate)
            _set(invoice, item, path, "net_amount", net)


def _net_of_line(rate: VatRateCode, value: Decimal | None, gross: Decimal | None) -> Decimal | None:
    """Prefer quantity times price, unless the printed gross shows a discount or similar."""
    if gross is None:
        return value
    if value is not None and not differ(value + vat_from_net(value, rate), gross):
        return value
    return net_from_gross(gross, rate)


def _derive_rate(net: Decimal | None, gross: Decimal | None) -> VatRateCode | None:
    """Find the only taxed rate that turns `net` into `gross`.

    Equal amounts stay unknown, because 0%, ZW, NP and OO cannot be told apart.
    """
    if net is None or gross is None or net == gross:
        return None
    rates = [rate for rate in TAXED_RATES if not differ(net + vat_from_net(net, rate), gross)]
    return rates[0] if len(rates) == 1 else None


def _merge_rows(rows: list[VatSummaryRow]) -> list[VatSummaryRow]:
    """Sum rows of the same rate; the model sometimes returns one row per item."""
    merged: dict[str, VatSummaryRow] = {}
    for row in rows:
        previous = merged.get(row.vat_rate)
        if previous is None:
            merged[row.vat_rate] = row.model_copy()
            continue
        for _, name in TOTAL_FIELDS:
            first, second = getattr(previous, name), getattr(row, name)
            total = None if first is None or second is None else first + second
            setattr(previous, name, total)
    return list(merged.values())


def _complete_correction_difference(invoice: CanonicalInvoice) -> None:
    """A missing difference of a correction follows from the totals before and after it."""
    correction = invoice.correction
    if correction is None or not correction.totals_before or not correction.totals_after:
        return

    for total_name, _ in TOTAL_FIELDS:
        old: Decimal | None = getattr(correction.totals_before, total_name)
        new: Decimal | None = getattr(correction.totals_after, total_name)
        if getattr(invoice.totals, total_name) is None and old is not None and new is not None:
            _set(invoice, invoice.totals, "totals", total_name, new - old)


def _complete_row(invoice: CanonicalInvoice, row: VatSummaryRow) -> None:
    path = f"vat_summary.{row.vat_rate}"
    net, vat, gross = row.net_amount, row.vat_amount, row.gross_amount
    if vat is None and net is not None and gross is not None:
        _set(invoice, row, path, "vat_amount", gross - net)
    elif vat is None and net is not None:
        _set(invoice, row, path, "vat_amount", vat_from_net(net, row.vat_rate))
    if row.gross_amount is None and net is not None and row.vat_amount is not None:
        _set(invoice, row, path, "gross_amount", net + row.vat_amount)
    if net is None and gross is not None and row.vat_amount is not None:
        _set(invoice, row, path, "net_amount", gross - row.vat_amount)


def _summarize_lines(items: list[InvoiceLineItem]) -> list[VatSummaryRow] | None:
    """Group line items by rate. None if any item with a value cannot be counted."""
    sums: dict[VatRateCode, tuple[Decimal, Decimal]] = {}
    for item in items:
        if not item.net_amount and not item.gross_amount:
            continue  # descriptive sub-items have no value
        if item.vat_rate is None or item.net_amount is None or item.gross_amount is None:
            return None
        net, gross = sums.get(item.vat_rate, (Decimal(0), Decimal(0)))
        sums[item.vat_rate] = (net + item.net_amount, gross + item.gross_amount)

    return [
        VatSummaryRow(vat_rate=rate, net_amount=net, vat_amount=gross - net, gross_amount=gross)
        for rate, (net, gross) in sums.items()
    ] or None


def _use_line_summary(invoice: CanonicalInvoice, warnings: list[str]) -> None:
    """Replace a missing or incomplete VAT summary with one calculated from line items."""
    printed = {row.vat_rate: row for row in invoice.vat_summary}
    is_complete = printed and all(
        None not in (row.net_amount, row.vat_amount, row.gross_amount) for row in printed.values()
    )
    calculated = _summarize_lines(invoice.line_items)
    if is_complete or calculated is None:
        return
    if _contradicts_totals(invoice, calculated):
        warnings.append("line_items: do not add up to the printed totals")
        # A row whose amounts contradict its own rate is a misread page subtotal or similar.
        invoice.vat_summary = [row for row in invoice.vat_summary if _fits_rate(invoice, row)]
        return

    for row in calculated:
        # VAT can be rounded on every line, which adds up to a grosz per line.
        lines = sum(item.vat_rate == row.vat_rate for item in invoice.line_items)
        path = f"vat_summary.{row.vat_rate}"
        source = printed.get(row.vat_rate)
        for _, name in TOTAL_FIELDS:
            value = None if source is None else getattr(source, name)
            if value is None:
                invoice.computed_fields.append(f"{path}.{name}")
            elif differ(value, getattr(row, name), GROSZ * lines):
                warnings.append(f"{path}.{name}: does not match the line items")
                invoice.computed_fields.append(f"{path}.{name}")
            else:
                setattr(row, name, value)
    if set(printed) - {row.vat_rate for row in calculated}:
        warnings.append("vat_summary: has a VAT rate that no line item has")
    invoice.vat_summary = calculated


def _fits_rate(invoice: CanonicalInvoice, row: VatSummaryRow) -> bool:
    if row.net_amount is None or row.gross_amount is None:
        return True
    lines = sum(item.vat_rate == row.vat_rate for item in invoice.line_items)
    expected = row.net_amount + vat_from_net(row.net_amount, row.vat_rate)
    return not differ(row.gross_amount, expected, GROSZ * max(lines, 1))


def _contradicts_totals(invoice: CanonicalInvoice, rows: list[VatSummaryRow]) -> bool:
    tolerance = GROSZ * max(len(invoice.line_items), 1)
    for total_name, row_name in (TOTAL_FIELDS[0], TOTAL_FIELDS[2]):
        total: Decimal | None = getattr(invoice.totals, total_name)
        values = sum((getattr(row, row_name) for row in rows), Decimal(0))
        if total is not None and differ(total, values, tolerance):
            return True
    return False


def _complete_totals_from_summary(invoice: CanonicalInvoice, warnings: list[str]) -> None:
    for total_name, row_name in TOTAL_FIELDS:
        values = [getattr(row, row_name) for row in invoice.vat_summary]
        if getattr(invoice.totals, total_name) is not None or not values or None in values:
            continue
        _set(invoice, invoice.totals, "totals", total_name, sum(values, Decimal(0)))
        if total_name == "total_gross":
            warnings.append("totals.total_gross: not printed, calculated from line items")


def _complete_vat(invoice: CanonicalInvoice, totals: InvoiceTotals, path: str) -> None:
    net, gross = totals.total_net, totals.total_gross
    if totals.total_vat is None and net is not None and gross is not None:
        _set(invoice, totals, path, "total_vat", gross - net)
