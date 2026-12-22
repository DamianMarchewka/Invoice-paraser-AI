from collections import Counter
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium
import pytest

from app.services.extraction.errors import EmptyPDFError, PDFExtractionError
from app.services.extraction.pdf_text import Word, _is_side_panel, _render_line, extract_text

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
PDFS_BY_NAME = {path.stem: path for path in sorted(DATA_DIR.rglob("*.pdf"))}
MARKERS = {"---", "PAGE", "PANEL", "BODY", "[ROW]", "|"}


def make_word(text: str, x0: float, top: float, width: float = 20) -> Word:
    return {"text": text, "x0": x0, "x1": x0 + width, "top": top, "bottom": top + 10}


def extract_sample(name: str) -> str:
    return extract_text(PDFS_BY_NAME[f"faktura_testowa_{name}"])


@pytest.mark.parametrize("pdf_path", PDFS_BY_NAME.values(), ids=lambda path: path.stem)
def test_no_word_is_lost_or_changed(pdf_path: Path) -> None:
    with pdfplumber.open(pdf_path) as pdf:
        expected = Counter(word["text"] for page in pdf.pages for word in page.extract_words())

    content = [line for line in extract_text(pdf_path).splitlines() if not line.startswith("---")]
    actual = Counter(" ".join(content).split())

    for marker in MARKERS:
        expected.pop(marker, None)
        actual.pop(marker, None)
    assert actual == expected


@pytest.mark.parametrize("name", ["3A", "3B"])
def test_vat_and_total_lines_are_kept(name: str) -> None:
    text = extract_sample(name)

    assert "Kwota VAT (23%):" in text
    assert "RAZEM DO ZAPŁATY:" in text


def test_left_panel_is_separated_from_body() -> None:
    panel, body = extract_sample("1A").split("--- BODY ---")

    assert "PL 45 1020 1026 0000 9102\n0345 6789" in panel
    assert "TechSol" not in panel
    assert "[ROW] Lp. | Nazwa | Ilość | Cena | Wartość" in body


def test_right_panel_is_separated_from_body() -> None:
    body, panel = extract_sample("1B").split("--- PANEL ---")

    assert "NABYWCA:\nAgencja Pixels S.A." in body
    assert "SPRZEDAWCA\nHurtownia Grom Sp. z o.o." in panel


def test_shaded_table_column_is_not_a_panel() -> None:
    tops = [100.0, 120.0, 140.0]
    column = [make_word("1,00", 400, top) for top in tops]
    rest = [make_word("Item", 50, top) for top in tops]

    assert not _is_side_panel(column, rest)
    assert _is_side_panel(column, [make_word("Item", 50, top + 5) for top in tops])


def test_pages_are_marked() -> None:
    text = extract_sample("2B")

    assert [line for line in text.splitlines() if line.startswith("--- PAGE")] == [
        "--- PAGE 1 ---",
        "--- PAGE 2 ---",
        "--- PAGE 3 ---",
    ]


def test_wide_gap_starts_a_column() -> None:
    line = [make_word("10", 0, 0), make_word("szt.", 23, 0), make_word("4,00", 60, 0)]

    assert _render_line(line) == "[ROW] 10 szt. | 4,00"
    assert _render_line(line[:2]) == "10 szt."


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
