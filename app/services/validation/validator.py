"""Check an invoice against Polish tax rules. Problems become warnings, never exceptions."""

from collections.abc import Sequence
from decimal import Decimal

from app.schemas import CanonicalInvoice, DocumentStatus, InvoiceTotals, Party
from app.services.validation.bank_accounts import is_valid_iban
from app.services.validation.completion import TOTAL_FIELDS, complete_invoice
from app.services.validation.money import GROSZ, SPLIT_PAYMENT_THRESHOLD, differ, vat_from_net
from app.services.validation.tax_ids import is_valid_nip

MAX_DAYS_FROM_ISSUE_TO_SALE = 30


def validate_invoice(
    invoice: CanonicalInvoice, extraction_warnings: Sequence[str] = ()
) -> CanonicalInvoice:
    """Return a completed copy of `invoice` with `validation_warnings` and `status` set.

    `extraction_warnings` come from reading the document and are kept with the new ones.

    Warnings never contain names, tax IDs or account numbers.
    """
    result = invoice.model_copy(deep=True)
    result.computed_fields = []
    warnings = [*extraction_warnings, *complete_invoice(result)]

    warnings.extend(f"{name}: missing" for name in missing_required_fields(result))
    _check_party(result.seller, "seller", warnings)
    _check_party(result.buyer, "buyer", warnings)
    if result.bank_account is not None and not is_valid_iban(result.bank_account):
        warnings.append("bank_account: invalid IBAN checksum or length")
    _check_vat_summary(result, warnings)
    _check_totals(result, warnings)
    _check_dates(result, warnings)
    _check_business_rules(result, warnings)

    result.validation_warnings = list(dict.fromkeys(warnings))
    result.status = DocumentStatus.NEEDS_REVIEW if warnings else DocumentStatus.VALID
    return result


def missing_required_fields(invoice: CanonicalInvoice) -> list[str]:
    """Names of the fields without which an invoice cannot be booked."""
    required = {
        "invoice_number": invoice.invoice_number,
        "issue_date": invoice.issue_date,
        "seller.tax_id": invoice.seller.tax_id,
        "totals.total_net": invoice.totals.total_net,
        "totals.total_gross": invoice.totals.total_gross,
    }
    return [name for name, value in required.items() if value is None]


def _check_party(party: Party, name: str, warnings: list[str]) -> None:
    # Foreign VAT numbers start with a country code and have their own rules.
    if party.tax_id is not None and party.tax_id[:1].isdecimal() and not is_valid_nip(party.tax_id):
        warnings.append(f"{name}.tax_id: invalid NIP checksum or length")


def _check_vat_summary(invoice: CanonicalInvoice, warnings: list[str]) -> None:
    for row in invoice.vat_summary:
        net, vat, gross = row.net_amount, row.vat_amount, row.gross_amount
        path = f"vat_summary.{row.vat_rate}"
        if net is not None and vat is not None:
            # VAT can be rounded on every line, which adds up to a grosz per line.
            lines = sum(item.vat_rate == row.vat_rate for item in invoice.line_items)
            if differ(vat, vat_from_net(net, row.vat_rate), GROSZ * max(lines, 1)):
                warnings.append(f"{path}: VAT does not match the rate")
            if gross is not None and differ(net + vat, gross):
                warnings.append(f"{path}: net plus VAT differs from gross")


def _check_totals(invoice: CanonicalInvoice, warnings: list[str]) -> None:
    totals = invoice.totals
    _check_sum(totals, "totals", warnings)

    for total_name, row_name in TOTAL_FIELDS:
        total = getattr(totals, total_name)
        values = [getattr(row, row_name) for row in invoice.vat_summary]
        amounts = [value for value in values if value is not None]
        is_comparable = total is not None and amounts and len(amounts) == len(values)
        if is_comparable and differ(total, sum(amounts, Decimal(0))):
            warnings.append(f"totals.{total_name}: does not match the VAT summary")

    gross = [item.gross_amount for item in invoice.line_items if item.gross_amount is not None]
    if (
        totals.total_gross is not None
        and gross
        and not invoice.vat_summary
        and differ(totals.total_gross, sum(gross, Decimal(0)))
    ):
        warnings.append("totals.total_gross: does not match the line items")

    correction = invoice.correction
    if correction is None:
        return
    before, after = correction.totals_before, correction.totals_after
    if before is None or after is None:
        return
    _check_sum(before, "correction.totals_before", warnings)
    _check_sum(after, "correction.totals_after", warnings)
    for total_name, _ in TOTAL_FIELDS:
        old, new = getattr(before, total_name), getattr(after, total_name)
        difference = getattr(totals, total_name)
        if None not in (old, new, difference) and differ(new - old, difference):
            warnings.append(f"totals.{total_name}: differs from after minus before")


def _check_sum(totals: InvoiceTotals, path: str, warnings: list[str]) -> None:
    net, vat, gross = totals.total_net, totals.total_vat, totals.total_gross
    if net is not None and vat is not None and gross is not None and differ(net + vat, gross):
        warnings.append(f"{path}: net plus VAT differs from gross")


def _check_dates(invoice: CanonicalInvoice, warnings: list[str]) -> None:
    issue, sale, due = invoice.issue_date, invoice.sale_date, invoice.due_date
    if issue is None:
        return
    if sale is not None and (sale - issue).days > MAX_DAYS_FROM_ISSUE_TO_SALE:
        warnings.append("sale_date: more than 30 days after the issue date")
    if due is not None and due < issue:
        warnings.append("due_date: earlier than the issue date")


def _check_business_rules(invoice: CanonicalInvoice, warnings: list[str]) -> None:
    gross = invoice.totals.total_gross
    is_large = gross is not None and gross > SPLIT_PAYMENT_THRESHOLD
    if invoice.currency == "PLN":
        # Split payment is mandatory only for goods and services from annex 15. Unknown counts.
        if is_large and not invoice.split_payment and invoice.annex15_goods is not False:
            warnings.append("split_payment: check whether the split payment mechanism is required")
    elif invoice.exchange_rate is None or invoice.totals.total_vat_pln is None:
        warnings.append("currency: exchange rate or VAT in PLN is missing")

    is_correction = invoice.document_type == "CORRECTION"
    if is_correction and not (invoice.correction and invoice.correction.corrected_invoices):
        warnings.append("correction: the corrected invoice is not identified")
