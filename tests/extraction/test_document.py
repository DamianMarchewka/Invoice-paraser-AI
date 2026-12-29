from pathlib import Path

import pypdfium2 as pdfium
import pytest

from app.services.extraction.document import load_document
from app.services.extraction.errors import (
    EmptyPDFError,
    PDFExtractionError,
    UnsupportedDocumentError,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "factory"
PDF = min((FIXTURES / "files").glob("*.pdf"))


def test_pdf_is_recognized_by_content_not_by_name(tmp_path: Path) -> None:
    path = tmp_path / "invoice.xml"
    path.write_bytes(PDF.read_bytes())

    assert load_document(path).pages


@pytest.mark.parametrize(
    "content",
    [b'<?xml version="1.0"?><Faktura/>', b"\xef\xbb\xbf\n <Faktura/>"],
    ids=["declaration", "bom"],
)
def test_xml_is_not_supported_yet(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "invoice.pdf"
    path.write_bytes(content)

    with pytest.raises(UnsupportedDocumentError, match="XML"):
        load_document(path)


@pytest.mark.parametrize("content", [b"not a pdf", b"%PDF-1.7\nbroken", b""])
def test_unreadable_file(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(content)

    with pytest.raises(PDFExtractionError, match="corrupted"):
        load_document(path)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(PDFExtractionError):
        load_document(tmp_path / "missing.pdf")


def test_pdf_without_text_layer(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    document = pdfium.PdfDocument.new()
    document.new_page(595, 842)
    document.save(path)

    with pytest.raises(EmptyPDFError):
        load_document(path)
