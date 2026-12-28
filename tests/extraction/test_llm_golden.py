"""Golden dataset: real model answers for every sample PDF. Costs money, so it is opt-in.

Run after every change of the prompt, the LLM schema or the model:
RUN_LIVE_LLM=1 .venv/bin/pytest tests/extraction/test_llm_golden.py
"""

import asyncio
import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest

from app.schemas import CanonicalInvoice, InvoiceTotals
from app.services.extraction.llm_parser import parse_invoice_text
from app.services.extraction.pdf_text import extract_text
from app.services.validation.validator import validate_invoice

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_LLM") != "1", reason="calls the real OpenAI API, set RUN_LIVE_LLM=1"
)

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
PDFS_BY_NAME = {path.stem: path for path in sorted(DATA_DIR.rglob("faktura_testowa_*.pdf"))}
MAX_PARALLEL_REQUESTS = 5


@dataclass(frozen=True)
class Expected:
    number: str
    seller: str
    buyer: str
    totals: tuple[str | None, str | None, str | None]
    """Net, VAT and gross. None means that the amount is not printed on the document."""
    items: int | None
    rates: frozenset[str] = frozenset({"23"})
    unit_prices: tuple[str, ...] = ()
    gross_amounts: tuple[str, ...] = ()
    """Gross amounts of the first line items."""
    corrects: str | None = None
    term_days: int | None = None


OMEGA, TECHSOL = "7251998877", "5250001234"
GROM = "7270001234"

EXPECTED = {
    "1": Expected("FV/2026/09/104", TECHSOL, OMEGA, ("7300", None, "8979"), 2),
    "1A": Expected(
        "FV/2026/10/101",
        TECHSOL,
        OMEGA,
        (None, None, None),
        2,
        frozenset(),
        ("250", "4000"),
        ("3075", "4920"),
    ),
    "1B": Expected(
        "FV/2026/10/102", "5221112233", "6762334455", (None, None, None), 1, frozenset()
    ),
    "2": Expected("FV/2026/158", "6760004321", "8980005678", ("325", None, "399.75"), 2),
    "2A": Expected(
        "FV/2026/09/24A",
        GROM,
        OMEGA,
        (None, None, "4445.58"),
        20,
        gross_amounts=("276.75", "261.99"),
        term_days=14,
    ),
    "2B": Expected(
        "FV/2026/09/24B",
        GROM,
        OMEGA,
        (None, None, "4445.58"),
        20,
        gross_amounts=("276.75", "261.99"),
        term_days=14,
    ),
    "3": Expected("2026/AUDYT/04", "7770009876", TECHSOL, ("6200", None, "7626"), 1),
    "3A": Expected(
        "FV/2026/10/3A",
        TECHSOL,
        OMEGA,
        ("16500", "3795", "20295"),
        2,
        unit_prices=("12000", "4500"),
    ),
    # The number of items is not checked: sub-items can be returned separately or not.
    "3B": Expected(
        "FV/2026/10/3B",
        TECHSOL,
        OMEGA,
        ("18600", "4278", "22878"),
        None,
        unit_prices=("15000", "300"),
    ),
    "4": Expected(
        "FV/2026/09/001",
        "7120004567",
        OMEGA,
        ("3680", None, "3804"),
        3,
        frozenset({"ZW", "5", "23"}),
        gross_amounts=("3000", "189", "615"),
    ),
    "4A": Expected(
        "FKS/2026/10/001",
        TECHSOL,
        OMEGA,
        ("-2800", None, "-3444"),
        2,
        gross_amounts=("-2952", "-492"),
        corrects="FV/2026/09/145",
    ),
    "4B": Expected(
        "FKS/2026/10/002",
        TECHSOL,
        OMEGA,
        ("-1200", None, "-1476"),
        3,
        corrects="FV/2026/09/280",
    ),
    "5": Expected(
        "INV-2026-899",
        "NL854321098B01",
        TECHSOL,
        ("1200", None, "1200"),
        1,
        frozenset({"NP"}),
    ),
}


@pytest.fixture(scope="module")
def invoices() -> dict[str, CanonicalInvoice | BaseException]:
    async def parse_all() -> list[CanonicalInvoice | BaseException]:
        semaphore = asyncio.Semaphore(MAX_PARALLEL_REQUESTS)

        async def parse(name: str) -> CanonicalInvoice:
            text = extract_text(PDFS_BY_NAME[f"faktura_testowa_{name}"])
            async with semaphore:
                return await parse_invoice_text(text)

        return await asyncio.gather(*map(parse, EXPECTED), return_exceptions=True)

    return dict(zip(EXPECTED, asyncio.run(parse_all()), strict=True))


def as_decimals(values: tuple[str | None, ...]) -> tuple[Decimal | None, ...]:
    return tuple(None if value is None else Decimal(value) for value in values)


def amounts(totals: InvoiceTotals | None) -> tuple[Decimal | None, ...]:
    assert totals is not None
    return (totals.total_net, totals.total_vat, totals.total_gross)


@pytest.mark.parametrize("name", EXPECTED)
def test_sample_invoice(invoices: dict[str, CanonicalInvoice | BaseException], name: str) -> None:
    expected, invoice = EXPECTED[name], invoices[name]
    if isinstance(invoice, BaseException):
        raise invoice

    assert invoice.invoice_number == expected.number
    assert (invoice.seller.tax_id, invoice.buyer.tax_id) == (expected.seller, expected.buyer)
    assert amounts(invoice.totals) == as_decimals(expected.totals)
    if expected.items is not None:
        assert len(invoice.line_items) == expected.items
    assert {item.vat_rate for item in invoice.line_items} - {None} == expected.rates

    assert invoice.calculation_mode == "NET"
    assert invoice.payment_term_days == expected.term_days
    gross_amounts = tuple(item.gross_amount for item in invoice.line_items)
    assert gross_amounts[: len(expected.gross_amounts)] == as_decimals(expected.gross_amounts)

    unit_prices = {item.unit_price for item in invoice.line_items}
    assert set(as_decimals(expected.unit_prices)) <= unit_prices

    rates = [row.vat_rate for row in invoice.vat_summary]
    assert len(rates) == len(set(rates)), "vat_summary must have one row per rate"

    if expected.corrects is None:
        assert invoice.document_type == "INVOICE"
        assert invoice.correction is None
    else:
        assert invoice.document_type == "CORRECTION"
        assert invoice.correction is not None
        refs = [ref.invoice_number for ref in invoice.correction.corrected_invoices]
        assert refs == [expected.corrects]


def test_correction_totals_before_and_after(
    invoices: dict[str, CanonicalInvoice | BaseException],
) -> None:
    invoice = invoices["4A"]
    assert isinstance(invoice, CanonicalInvoice)
    assert invoice.correction is not None

    assert amounts(invoice.correction.totals_before) == as_decimals(("8500", None, "10455"))
    assert amounts(invoice.correction.totals_after) == as_decimals(("5700", None, "7011"))


def test_bank_account_wrapped_in_side_panel(
    invoices: dict[str, CanonicalInvoice | BaseException],
) -> None:
    invoice = invoices["1A"]
    assert isinstance(invoice, CanonicalInvoice)

    assert invoice.bank_account == "PL45102010260000910203456789"


# Net, VAT and gross after validation has calculated the values that are not printed.
VALIDATED_TOTALS = {
    "1": ("7300", "1679", "8979"),
    "1A": ("6500", "1495", "7995"),
    "1B": ("3500", "805", "4305"),
    "2": ("325", "74.75", "399.75"),
    "2A": ("3614.30", "831.28", "4445.58"),
    "2B": ("3614.30", "831.28", "4445.58"),
    "3": ("6200", "1426", "7626"),
    "3A": ("16500", "3795", "20295"),
    "3B": ("18600", "4278", "22878"),
    "4": ("3680", "124", "3804"),
    "4A": ("-2800", "-644", "-3444"),
    "4B": ("-1200", "-276", "-1476"),
    "5": ("1200", "0", "1200"),
}


@pytest.mark.parametrize("name", EXPECTED)
def test_validated_totals(invoices: dict[str, CanonicalInvoice | BaseException], name: str) -> None:
    invoice = invoices[name]
    assert isinstance(invoice, CanonicalInvoice)

    validated = validate_invoice(invoice)

    assert amounts(validated.totals) == as_decimals(VALIDATED_TOTALS[name])


@pytest.mark.parametrize("name", ["3A", "3B"])
def test_it_services_are_not_in_annex_15(
    invoices: dict[str, CanonicalInvoice | BaseException], name: str
) -> None:
    invoice = invoices[name]
    assert isinstance(invoice, CanonicalInvoice)

    assert invoice.annex15_goods is False


async def test_electronics_are_in_annex_15() -> None:
    text = (
        "FAKTURA VAT nr FV/1\n[ROW] Nazwa | Ilość | Wartość netto | VAT | Wartość brutto\n"
        "[ROW] Laptop Dell Latitude | 5 | 20 000,00 | 23% | 24 600,00\n"
        "[ROW] Razem: | 20 000,00 | 24 600,00"
    )

    assert (await parse_invoice_text(text)).annex15_goods is True
