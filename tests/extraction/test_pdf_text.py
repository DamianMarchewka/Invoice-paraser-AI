from collections import Counter
from pathlib import Path
from typing import Any

import pdfplumber
import pypdfium2 as pdfium
import pytest

from app.services.extraction.errors import EmptyPDFError, PDFExtractionError
from app.services.extraction.pdf_text import (
    Word,
    _render_page,
    _render_words,
    extract_text,
    is_side_panel,
)
from scripts.evaluate_parser import load_dataset

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "factory"
SAMPLES = load_dataset(FIXTURES)
PATHS = [FIXTURES / "files" / f"{sample.document_id}.pdf" for sample in SAMPLES]
MARKERS = {"---", "PAGE", "PANEL", "BODY", "[ROW]", "|"}


def make_word(text: str, x0: float, top: float, width: float = 20) -> Word:
    return {"text": text, "x0": x0, "x1": x0 + width, "top": top, "bottom": top + 10}


def path_of(template: str) -> Path:
    return next(path for path, s in zip(PATHS, SAMPLES, strict=True) if s.template == template)


class FakePage:
    """A page with a filled box, for layouts the factory does not produce."""

    width = 600.0

    def __init__(self, words: list[Word], box: tuple[float, float, float, float]) -> None:
        x0, top, x1, bottom = box
        self.words = words
        self.rects: list[dict[str, Any]] = [
            {
                "x0": x0,
                "x1": x1,
                "top": top,
                "bottom": bottom,
                "width": x1 - x0,
                "height": bottom - top,
                "fill": True,
            }
        ]

    def extract_words(self) -> list[Word]:
        return self.words


@pytest.mark.parametrize("pdf_path", PATHS, ids=lambda path: path.stem[:8])
def test_no_word_is_lost_or_changed(pdf_path: Path) -> None:
    with pdfplumber.open(pdf_path) as pdf:
        expected = Counter(word["text"] for page in pdf.pages for word in page.extract_words())

    content = [line for line in extract_text(pdf_path).splitlines() if not line.startswith("---")]
    actual = Counter(" ".join(content).split())

    for marker in MARKERS:
        expected.pop(marker, None)
        actual.pop(marker, None)
    assert actual == expected


def test_left_panel_is_separated_from_body() -> None:
    panel, body = extract_text(path_of("side_panel")).split("--- BODY ---")

    assert "NUMER FAKTURY" in panel
    assert "SPRZEDAWCA" not in panel
    assert "SPRZEDAWCA" in body


def test_right_panel_is_separated_from_body() -> None:
    words = [make_word("NABYWCA", 40, top) for top in (100.0, 130.0)]
    words += [make_word("SPRZEDAWCA", 420, top) for top in (115.0, 145.0)]

    text = _render_page(FakePage(words, (400.0, 0.0, 600.0, 800.0)))  # type: ignore[arg-type]

    body, panel = text.split("--- PANEL ---")
    assert "NABYWCA" in body
    assert "SPRZEDAWCA" in panel
    assert "SPRZEDAWCA" not in body


def test_shaded_table_column_is_not_a_panel() -> None:
    tops = [100.0, 120.0, 140.0]
    column = [make_word("1,00", 400, top) for top in tops]
    rest = [make_word("Item", 50, top) for top in tops]

    assert not is_side_panel(column, rest)
    assert is_side_panel(column, [make_word("Item", 50, top + 5) for top in tops])


def test_pages_are_marked() -> None:
    text = extract_text(path_of("multipage"))

    assert [line for line in text.splitlines() if line.startswith("--- PAGE")] == [
        "--- PAGE 1 ---",
        "--- PAGE 2 ---",
    ]


def test_wide_gap_starts_a_column() -> None:
    line = [make_word("10", 0, 0), make_word("szt.", 23, 0), make_word("4,00", 60, 0)]

    assert _render_words(line) == "[ROW] 10 szt. | 4,00"
    assert _render_words(line[:2]) == "10 szt."


def test_pdf_without_text_layer(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    document = pdfium.PdfDocument.new()
    document.new_page(595, 842)
    document.save(path)

    with pytest.raises(EmptyPDFError):
        extract_text(path)


def test_corrupted_pdf(tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"not a pdf")

    with pytest.raises(PDFExtractionError):
        extract_text(path)


def test_wrapped_price_is_joined() -> None:
    words = [make_word("Item", 0, 0), make_word("12", 100, 0), make_word("000,00", 100, 12)]

    assert _render_words(words) == "[ROW] Item | 12 000,00"


def test_number_from_another_column_is_not_joined() -> None:
    words = [make_word("12", 100, 0), make_word("Item", 0, 0), make_word("500,00", 200, 15)]

    assert _render_words(words) == "[ROW] Item | 12\n500,00"


def test_complete_number_is_not_joined() -> None:
    words = [make_word("12,00", 100, 0), make_word("500,00", 100, 15)]

    assert _render_words(words) == "12,00\n500,00"


def test_wrapped_price_headers_are_joined() -> None:
    words = [make_word("Cena", 100, 0), make_word("VAT", 200, 6), make_word("netto", 100, 12)]

    assert "Cena netto" in _render_words(words)
