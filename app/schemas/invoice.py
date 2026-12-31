"""Canonical invoice: the only invoice format known to validation and export adapters."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.types import (
    Amount,
    BankAccount,
    CalculationMode,
    Currency,
    DocumentType,
    InvoiceDate,
    TaxId,
    VatRate,
)


class DocumentStatus(StrEnum):
    VALID = "VALID"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class CanonicalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Party(CanonicalModel):
    name: str | None = None
    tax_id: TaxId | None = None
    address: str | None = None


class InvoiceTotals(CanonicalModel):
    total_net: Amount | None = None
    total_vat: Amount | None = None
    total_gross: Amount | None = None
    total_vat_pln: Amount | None = None
    """VAT converted to PLN, required on invoices in a foreign currency."""


class VatSummaryRow(CanonicalModel):
    vat_rate: VatRate
    net_amount: Amount | None = None
    vat_amount: Amount | None = None
    gross_amount: Amount | None = None


class InvoiceLineItem(CanonicalModel):
    name: str
    quantity: Amount | None = None
    unit: str | None = None
    unit_price: Amount | None = None
    vat_rate: VatRate | None = None
    net_amount: Amount | None = None
    gross_amount: Amount | None = None


class CorrectedInvoiceRef(CanonicalModel):
    invoice_number: str
    issue_date: InvoiceDate | None = None


class CorrectionDetails(CanonicalModel):
    corrected_invoices: list[CorrectedInvoiceRef] = Field(default_factory=list)
    """A collective correction can refer to more than one invoice."""
    reason: str | None = None
    totals_before: InvoiceTotals | None = None
    totals_after: InvoiceTotals | None = None


class CanonicalInvoice(CanonicalModel):
    """Purchase invoice or its correction.

    For a CORRECTION all amounts in `totals`, `vat_summary` and `line_items` are differences
    (after minus before), so they can be negative. Full amounts from before and after the
    correction are kept only in `correction`.
    """

    document_type: DocumentType
    calculation_mode: CalculationMode
    invoice_number: str | None = None
    issue_date: InvoiceDate | None = None
    sale_date: InvoiceDate | None = None
    due_date: InvoiceDate | None = None
    payment_term_days: int | None = Field(default=None, ge=0)
    """Payment term printed as a number of days, when there may be no due date."""
    seller: Party = Field(default_factory=Party)
    buyer: Party = Field(default_factory=Party)
    currency: Currency = "PLN"
    exchange_rate: Amount | None = None
    payment_method: str | None = None
    bank_account: BankAccount | None = None
    split_payment: bool | None = None
    annex15_goods: bool | None = None
    """Whether anything sold is listed in annex 15 to the Polish VAT Act. None if unknown."""
    totals: InvoiceTotals = Field(default_factory=InvoiceTotals)
    vat_summary: list[VatSummaryRow] = Field(default_factory=list)
    line_items: list[InvoiceLineItem] = Field(default_factory=list)
    correction: CorrectionDetails | None = None

    status: DocumentStatus = DocumentStatus.NEEDS_REVIEW
    validation_warnings: list[str] = Field(default_factory=list)
    computed_fields: list[str] = Field(default_factory=list)
    """Fields calculated by the validation layer instead of copied from the document."""
