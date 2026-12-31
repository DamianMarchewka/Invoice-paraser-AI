"""Field types that normalize values printed on Polish invoices.

They fix formatting only. Checksums and VAT math belong to the validation layer, which adds
warnings instead of raising errors.
"""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field

DATE_FORMATS = ("%d.%m.%Y", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%Y.%m.%d")


def _compact(value: str) -> str:
    """Remove whitespace (including non-breaking spaces) and hyphens, then upper-case."""
    return re.sub(r"[\s-]", "", value).upper()


def _parse_amount(value: object) -> object:
    if isinstance(value, bool | float):
        # Pydantic turns only ValueError into a ValidationError.
        raise ValueError("amounts must be decimal strings, never floats")  # noqa: TRY004
    if not isinstance(value, str):
        return value

    text = re.sub(r"\s", "", value).replace("\u2212", "-")
    if "," in text and "." in text:
        # The last separator is the decimal one: 1.234,56 or 1,234.56.
        thousands = "." if text.rfind(",") > text.rfind(".") else ","
        text = text.replace(thousands, "")
    return text.replace(",", ".")


def _parse_date(value: object) -> object:
    if not isinstance(value, str):
        return value

    text = re.sub(r"\s*r\.?$", "", value.strip())
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    return text


def _normalize_currency(value: object) -> object:
    if value is None:
        return "PLN"
    if not isinstance(value, str):
        return value

    text = value.strip().upper()
    return "PLN" if text in {"", "ZŁ"} else text


def _normalize_tax_id(value: object) -> object:
    return _compact(value).removeprefix("PL") if isinstance(value, str) else value


def _normalize_bank_account(value: object) -> object:
    if not isinstance(value, str):
        return value

    text = _compact(value)
    return f"PL{text}" if re.fullmatch(r"\d{26}", text) else text


def _normalize_vat_rate(value: object) -> object:
    return re.sub(r"[\s%.]", "", value).upper() if isinstance(value, str) else value


type DocumentType = Literal["INVOICE", "CORRECTION"]
type CalculationMode = Literal["NET", "GROSS"]
type VatRateCode = Literal["23", "8", "5", "0", "ZW", "NP", "OO"]

Amount = Annotated[Decimal, BeforeValidator(_parse_amount)]
InvoiceDate = Annotated[date, BeforeValidator(_parse_date)]
Currency = Annotated[str, BeforeValidator(_normalize_currency), Field(pattern=r"^[A-Z]{3}$")]
TaxId = Annotated[str, BeforeValidator(_normalize_tax_id)]
BankAccount = Annotated[str, BeforeValidator(_normalize_bank_account)]
VatRate = Annotated[VatRateCode, BeforeValidator(_normalize_vat_rate)]
