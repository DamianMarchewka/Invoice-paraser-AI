"""Contract for OpenAI Structured Outputs.

It mirrors `CanonicalInvoice`, but every field is required (missing data is null) and amounts
and dates are plain strings. Field descriptions are part of the prompt.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

LLMAmount = Annotated[
    str,
    Field(description="Decimal string with a dot and no spaces or currency, e.g. -2800.00"),
]
LLMDate = Annotated[str, Field(description="Date as YYYY-MM-DD")]
LLMVatRate = Annotated[
    Literal["23", "8", "5", "0", "ZW", "NP", "OO"],
    Field(description="ZW = exempt (zw.), NP = not subject to VAT (np.), OO = reverse charge"),
]


class LLMModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LLMParty(LLMModel):
    name: str | None
    tax_id: str | None = Field(description="NIP or foreign VAT number, no spaces or hyphens")
    address: str | None


class LLMTotals(LLMModel):
    total_net: LLMAmount | None
    total_vat: LLMAmount | None
    total_gross: LLMAmount | None
    total_vat_pln: LLMAmount | None = Field(
        description="VAT converted to PLN, only when printed on a foreign currency invoice"
    )


class LLMVatSummaryRow(LLMModel):
    vat_rate: LLMVatRate
    net_amount: LLMAmount | None
    vat_amount: LLMAmount | None
    gross_amount: LLMAmount | None


class LLMLineItem(LLMModel):
    name: str
    quantity: LLMAmount | None
    unit: str | None
    unit_price: LLMAmount | None = Field(description="Unit price as printed on the invoice")
    vat_rate: LLMVatRate | None
    net_amount: LLMAmount | None
    gross_amount: LLMAmount | None


class LLMCorrectedInvoiceRef(LLMModel):
    invoice_number: str
    issue_date: LLMDate | None


class LLMCorrectionDetails(LLMModel):
    corrected_invoices: list[LLMCorrectedInvoiceRef] = Field(
        description="Original invoices this document corrects"
    )
    reason: str | None = Field(description="Reason for the correction (przyczyna korekty)")
    totals_before: LLMTotals | None = Field(description="Totals before correction, if printed")
    totals_after: LLMTotals | None = Field(description="Totals after correction, if printed")


class LLMInvoiceExtraction(LLMModel):
    document_type: Literal["INVOICE", "CORRECTION"] = Field(
        description="CORRECTION for a correcting invoice (faktura korygująca)"
    )
    calculation_mode: Literal["NET", "GROSS"] = Field(
        description="NET if VAT is calculated from net prices, GROSS if from gross prices"
    )
    invoice_number: str | None = Field(description="Number of this document")
    issue_date: LLMDate | None
    sale_date: LLMDate | None
    due_date: LLMDate | None
    seller: LLMParty
    buyer: LLMParty
    currency: str | None = Field(description="ISO 4217 code, e.g. PLN")
    exchange_rate: LLMAmount | None
    payment_method: str | None
    bank_account: str | None = Field(description="Seller account number, without spaces")
    split_payment: bool | None = Field(
        description="True if the text contains 'mechanizm podzielonej płatności', otherwise null"
    )
    totals: LLMTotals = Field(
        description="For a CORRECTION: the difference (after minus before), usually negative"
    )
    vat_summary: list[LLMVatSummaryRow] = Field(
        description="One row per VAT rate. For a CORRECTION: differences"
    )
    line_items: list[LLMLineItem] = Field(description="For a CORRECTION: differences per item")
    correction: LLMCorrectionDetails | None = Field(description="null for a regular INVOICE")
