"""Compatibility shim with the flat v0.1 result, removed once the CLI uses the workflow service."""

import asyncio
from decimal import Decimal
from typing import Any

from app.services.extraction.llm_parser import parse_invoice_text


def parse_invoice(text: str) -> dict[str, Any]:
    invoice = asyncio.run(parse_invoice_text(text))
    totals = invoice.totals

    tax_amount = totals.total_vat
    if tax_amount is None and totals.total_net is not None and totals.total_gross is not None:
        tax_amount = totals.total_gross - totals.total_net

    return {
        "invoice_number": invoice.invoice_number,
        "issue_date": invoice.issue_date.isoformat() if invoice.issue_date else None,
        "seller_name": invoice.seller.name,
        "seller_tax_id": invoice.seller.tax_id,
        "buyer_name": invoice.buyer.name,
        "buyer_tax_id": invoice.buyer.tax_id,
        "net_amount": _to_float(totals.total_net),
        "tax_amount": _to_float(tax_amount),
        "gross_amount": _to_float(totals.total_gross),
        "currency": invoice.currency,
    }


def _to_float(amount: Decimal | None) -> float | None:
    return None if amount is None else float(amount)
