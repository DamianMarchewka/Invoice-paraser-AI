"""Map the layout of a document to a canonical invoice with deterministic rules.

Only printed values are copied; missing amounts are calculated later by the validation layer.
"""

from app.schemas import CanonicalInvoice, InvoiceTotals
from app.schemas.types import DocumentType
from app.services.extraction.pdf_layout import PdfLayout
from app.services.extraction.rules.header import is_split_payment, read_header, read_party
from app.services.extraction.rules.profiles import select_profile
from app.services.extraction.rules.tables import InvoiceTables
from app.services.extraction.rules.values import Fields

HEADER_FIELDS = (
    "invoice_number",
    "issue_date",
    "sale_date",
    "due_date",
    "payment_term_days",
    "payment_method",
    "bank_account",
)


def parse_layout(layout: PdfLayout) -> tuple[CanonicalInvoice, list[str]]:
    """Return the invoice and warnings about everything that could not be read."""
    labels = select_profile(layout).labels
    fields = Fields()
    read_header(layout, labels, fields)
    seller = read_party(layout, "seller", labels, fields)
    buyer = read_party(layout, "buyer", labels, fields)

    document_type: DocumentType = "INVOICE"
    if any(
        title in cell.text.lower()
        for page in layout.pages
        for region in page.regions
        for line in region.lines
        for cell in line.cells
        for title in labels.correction_title
    ):
        document_type = "CORRECTION"

    tables = InvoiceTables(layout, labels, fields)
    line_items = []
    vat_summary = []
    if document_type == "CORRECTION":
        fields.warnings.append("correction: corrections are not supported yet")
    else:
        line_items = tables.line_items()
        vat_summary = tables.vat_summary()

    header = {name: fields.get(name) for name in HEADER_FIELDS}
    invoice = CanonicalInvoice.model_validate(
        {
            **header,
            "document_type": document_type,
            "calculation_mode": tables.calculation_mode,
            "currency": fields.get("currency"),
            "seller": seller,
            "buyer": buyer,
            "split_payment": is_split_payment(layout, labels),
            "totals": InvoiceTotals(
                total_net=fields.get("totals.total_net"),
                total_vat=fields.get("totals.total_vat"),
                total_gross=fields.get("totals.total_gross"),
            ),
            "vat_summary": vat_summary,
            "line_items": line_items,
        }
    )
    return invoice, fields.warnings
