"""Remove amounts and VAT rates that the model made up.

The model is told to copy values, but it still calculates or invents some of them. Every amount
and VAT rate is therefore checked against the document text and dropped if it is not printed.
"""

import logging
import re
from decimal import Decimal

from pydantic import BaseModel

from app.schemas import CanonicalInvoice, InvoiceTotals

logger = logging.getLogger(__name__)

CURRENCY_WORDS = {"pln", "zł"}


def ground_invoice(invoice: CanonicalInvoice, totals_source: str | None, text: str) -> None:
    """Clear amounts and VAT rates of `invoice` that are not printed in `text`.

    `totals_source` is the summary line quoted by the model. When its words are not in the
    document, the document has no such line and all totals are cleared.
    """
    if not _is_quote_printed(totals_source, text):
        invoice.totals = InvoiceTotals()

    days = invoice.payment_term_days
    if days is not None and re.search(rf"(?<!\d){days}\s*dni", text) is None:
        invoice.payment_term_days = None

    _ground_columns(invoice, text)
    _ground_amounts(invoice, text)
    _ground_totals(invoice.totals, text)
    for row in invoice.vat_summary:
        _ground_amounts(row, text)
    for item in invoice.line_items:
        _ground_amounts(item, text)
        if item.vat_rate is not None and not is_vat_rate_printed(item.vat_rate, text):
            item.vat_rate = None
    if invoice.correction is not None:
        for totals in (invoice.correction.totals_before, invoice.correction.totals_after):
            if totals is not None:
                _ground_totals(totals, text)

    invoice.vat_summary = [
        row
        for row in invoice.vat_summary
        if is_vat_rate_printed(row.vat_rate, text)
        and (row.net_amount, row.vat_amount, row.gross_amount) != (None, None, None)
    ]


def _ground_columns(invoice: CanonicalInvoice, text: str) -> None:
    """Correct choices that contradict the printed column headers."""
    headers = " ".join(text.casefold().split())

    if re.search(r"cena( jedn\.)? brutto", headers) is None:
        invoice.calculation_mode = "NET"

    if "wartość brutto" in headers and "wartość netto" not in headers:
        # There is no net value column, so the model put a value in the wrong field.
        for item in invoice.line_items:
            gross = item.gross_amount
            is_missing = gross is None or not is_amount_printed(gross, text)
            if is_missing and item.net_amount != item.unit_price:
                item.gross_amount = item.net_amount
            item.net_amount = None


def is_amount_printed(amount: Decimal, text: str) -> bool:
    """Check if `text` contains the amount in any format, e.g. 1234.50, 1 234,50 or 1.234,5.

    The sign is ignored, because corrections can print a minus in a separate place.
    """
    integer, _, fraction = f"{abs(amount):f}".partition(".")
    groups = f"{int(integer):,}".split(",")
    fraction = fraction.rstrip("0")

    pattern = r"[\s.,]?".join(groups)
    pattern += rf"[.,]{fraction}0*" if fraction else r"(?:[.,]0+)?"
    # 444,00 must not match the end of 3 444,00.
    not_thousands = r"(?<!\d[ \xa0])" if len(groups[0]) == 3 else ""
    return re.search(rf"(?<!\d)(?<!\d[.,]){not_thousands}{pattern}(?!\d|[.,]\d)", text) is not None


def is_vat_rate_printed(rate: str, text: str) -> bool:
    """Check for `23%` or a table cell with `23`. Letter codes have too many spellings to check."""
    if not rate.isdigit():
        return True
    pattern = rf"(?<![\d.,]){rate}\s*%|\|\s*{rate}\s*(?:\||$)"
    return re.search(pattern, text, re.MULTILINE) is not None


def _is_quote_printed(quote: str | None, text: str) -> bool:
    """Compare words only: the model can reorder a wrapped line or skip column separators."""
    words = _words(quote or "") - CURRENCY_WORDS
    return bool(words) and words <= _words(text)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{2,}", text.casefold()))


def _ground_totals(totals: InvoiceTotals, text: str) -> None:
    net, vat = totals.total_net, totals.total_vat
    if net is not None and vat is not None and abs(vat) > abs(net):
        # VAT is never larger than the net amount: the model put the gross value here.
        totals.total_gross = totals.total_gross if totals.total_gross is not None else vat
        totals.total_vat = None
    _ground_amounts(totals, text)
    amounts = (totals.total_net, totals.total_gross)
    if totals.total_vat == 0 and None not in amounts and totals.total_net != totals.total_gross:
        # The model writes 0 instead of null. A zero from any table cell makes it look printed.
        totals.total_vat = None


def _ground_amounts(model: BaseModel, text: str) -> None:
    for name, value in model:
        if name == "quantity" or not isinstance(value, Decimal):
            continue
        if not is_amount_printed(value, text):
            logger.info("Dropped an amount that is not printed: %s.%s", type(model).__name__, name)
            setattr(model, name, None)
