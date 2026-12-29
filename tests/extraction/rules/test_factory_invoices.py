"""The rules must read every printed field of the factory invoices."""

from pathlib import Path

import pytest

from app.services.extraction.document import load_document
from app.services.extraction.rules.parser import parse_layout
from scripts.evaluate_parser import Outcome, Sample, compare, load_dataset

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "factory"
SAMPLES = load_dataset(FIXTURES)


def of_type(document_type: str) -> list[Sample]:
    return [sample for sample in SAMPLES if sample.truth.document_type == document_type]


@pytest.mark.parametrize(
    "sample", of_type("INVOICE"), ids=lambda s: f"{s.template}-{s.document_id[:6]}"
)
def test_every_field_matches_the_ground_truth(sample: Sample) -> None:
    layout = load_document(FIXTURES / "files" / f"{sample.document_id}.pdf")

    invoice, warnings = parse_layout(layout)

    mismatches = [
        (result.field, result.expected, result.actual)
        for result in compare(sample.truth, invoice)
        if result.outcome not in (Outcome.CORRECT, Outcome.BOTH_NULL)
    ]
    assert mismatches == []
    assert warnings == []


@pytest.mark.parametrize("sample", of_type("CORRECTION"), ids=lambda s: s.document_id[:6])
def test_corrections_are_recognized_but_not_read_yet(sample: Sample) -> None:
    layout = load_document(FIXTURES / "files" / f"{sample.document_id}.pdf")

    invoice, warnings = parse_layout(layout)

    assert invoice.document_type == "CORRECTION"
    assert "correction: corrections are not supported yet" in warnings
    assert invoice.line_items == []
