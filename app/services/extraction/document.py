"""Open a source document, recognized by its content rather than its file name."""

from pathlib import Path

from app.services.extraction.errors import PDFExtractionError, UnsupportedDocumentError
from app.services.extraction.pdf_layout import PdfLayout, read_layout

# The PDF specification allows some bytes before the header.
HEADER_SIZE = 1024
UTF8_BOM = b"\xef\xbb\xbf"


def load_document(path: str | Path) -> PdfLayout:
    """Return the content of the document.

    Raises:
        UnsupportedDocumentError: the file is XML, e.g. a KSeF invoice.
        EmptyPDFError: the PDF has no text layer.
        PDFExtractionError: the file cannot be read.
    """
    try:
        with Path(path).open("rb") as file:
            head = file.read(HEADER_SIZE)
    except OSError as error:
        raise PDFExtractionError("The file cannot be read") from error

    if b"%PDF-" in head:
        return read_layout(path)
    if head.removeprefix(UTF8_BOM).lstrip().startswith(b"<"):
        raise UnsupportedDocumentError("XML documents, including KSeF, are not supported yet")
    raise PDFExtractionError("The file is corrupted or not a PDF")
