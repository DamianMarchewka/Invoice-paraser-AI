"""Guard the committed set of synthetic invoices made by the invoice test data factory."""

from pathlib import Path

import pytest

from scripts.evaluate_parser import Sample, load_dataset

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "factory"
TEMPLATES = ("classic", "side_panel", "multipage", "multiline", "correction")
# The factory never prints NP or OO.
FACTORY_RATES = {"23", "8", "5", "0", "ZW"}


@pytest.fixture(scope="module")
def samples() -> list[Sample]:
    # Raises if a row is not synthetic or its file does not match the recorded sha256.
    return load_dataset(FIXTURES)


@pytest.mark.parametrize("template", TEMPLATES)
def test_every_template_has_both_calculation_modes(samples: list[Sample], template: str) -> None:
    modes = {s.truth.calculation_mode for s in samples if s.template == template}

    assert modes == {"NET", "GROSS"}


def test_all_factory_vat_rates_are_present(samples: list[Sample]) -> None:
    rates = {item.vat_rate for s in samples for item in s.truth.line_items}

    assert rates >= FACTORY_RATES


def test_sample_invoice_is_one_of_the_fixtures(samples: list[Sample]) -> None:
    sample_invoice = (ROOT / "data" / "sample_invoice.pdf").read_bytes()

    assert sample_invoice in [s.pdf for s in samples]
