"""Flat v0.1 invoice, used by the CLI until it switches to `CanonicalInvoice`."""

from pydantic import BaseModel

from app.schemas.types import Currency


class Invoice(BaseModel):
    invoice_number: str | None
    issue_date: str | None
    seller_name: str | None
    seller_tax_id: str | None
    buyer_name: str | None
    buyer_tax_id: str | None
    net_amount: float | None
    tax_amount: float | None
    gross_amount: float | None
    currency: Currency = "PLN"
