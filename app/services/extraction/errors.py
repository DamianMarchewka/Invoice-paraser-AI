class PDFExtractionError(Exception):
    """The PDF cannot be read, e.g. it is corrupted or password-protected."""


class EmptyPDFError(PDFExtractionError):
    """The PDF has no text layer, most likely it is a scan."""


class LLMExtractionError(Exception):
    """The model did not return usable invoice data. The message never contains invoice data."""


class UnsupportedDocumentError(PDFExtractionError):
    """The file has a format that cannot be parsed yet."""
