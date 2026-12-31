from collections import Counter
from pathlib import Path

import pdfplumber
import pytest

from app.services.extraction.pdf_layout import (
    Line,
    PdfLayout,
    Span,
    join_cell_lines,
    read_layout,
    split_by_columns,
)
from scripts.evaluate_parser import load_dataset

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "factory"
SAMPLES = load_dataset(FIXTURES)
PATHS = sorted((FIXTURES / "files").glob("*.pdf"))
TRUTHS = {sample.document_id: sample for sample in SAMPLES}


@pytest.fixture(scope="module")
def layouts() -> dict[str, PdfLayout]:
    return {path.stem: read_layout(path) for path in PATHS}


def test_fixture_files_are_named_after_their_documents() -> None:
    assert sorted(TRUTHS) == [path.stem for path in PATHS]


def characters(texts: list[str]) -> Counter[str]:
    return Counter("".join("".join(text.split()) for text in texts))


@pytest.mark.parametrize("path", PATHS, ids=lambda path: path.stem[:8])
def test_no_character_is_lost_or_doubled(path: Path, layouts: dict[str, PdfLayout]) -> None:
    with pdfplumber.open(path) as pdf:
        expected = characters([word["text"] for page in pdf.pages for word in page.extract_words()])

    texts: list[str] = []
    for region in (region for page in layouts[path.stem].pages for region in page.regions):
        texts += [word.text for line in region.lines for word in line.words]
        texts += [cell for table in region.tables for row in table.rows for cell in row]

    assert characters(texts) == expected


@pytest.mark.parametrize("name", TRUTHS, ids=lambda name: name[:8])
def test_every_item_name_is_one_table_cell(name: str, layouts: dict[str, PdfLayout]) -> None:
    cells = Counter(
        cell
        for page in layouts[name].pages
        for region in page.regions
        for table in region.tables
        for row in table.rows
        for cell in row
    )
    names = Counter(item.name for item in TRUTHS[name].truth.line_items)

    assert names <= cells


@pytest.mark.parametrize("name", TRUTHS, ids=lambda name: name[:8])
def test_only_side_panel_template_has_a_panel(name: str, layouts: dict[str, PdfLayout]) -> None:
    sample = TRUTHS[name]
    regions = [region for page in layouts[name].pages for region in page.regions]
    panel = [
        word.text for r in regions if r.name == "panel" for line in r.lines for word in line.words
    ]

    assert bool(panel) == (sample.template == "side_panel")
    if panel and sample.truth.invoice_number:
        assert sample.truth.invoice_number in panel


def line(*spans: tuple[str, float, float]) -> Line:
    words = tuple(Span(*span) for span in spans)
    return Line(top=0.0, words=words, cells=words)


def test_table_without_borders_is_split_at_header_positions() -> None:
    header = line(("Nazwa", 0, 40), ("Netto", 100, 130), ("Brutto", 180, 215))
    rows = [
        line(("Audit", 0, 25), ("IT", 28, 40), ("10,00", 105, 130), ("12,30", 190, 215)),
        line(("Hosting", 0, 40), ("24,60", 190, 215)),
    ]

    assert split_by_columns(header, rows) == (
        ("Audit IT", "10,00", "12,30"),
        ("Hosting", "", "24,60"),
    )


@pytest.mark.parametrize(
    ("printed", "text"),
    [
        ("procesor 8-\nrdzeniowy", "procesor 8-rdzeniowy"),
        ("Laptop –\nzestaw", "Laptop – zestaw"),
        ("rabat -\n10%", "rabat - 10%"),
        (" 12\n000,00 ", "12 000,00"),
        (None, ""),
    ],
)
def test_lines_of_a_cell_are_joined(printed: str | None, text: str) -> None:
    assert join_cell_lines(printed) == text
