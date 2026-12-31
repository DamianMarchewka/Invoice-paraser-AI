"""Read the fields printed as text outside the tables."""

import re
from collections.abc import Sequence
from itertools import pairwise
from typing import Any

from pydantic import TypeAdapter

from app.schemas import Party
from app.schemas.types import Amount, BankAccount, Currency, InvoiceDate, TaxId
from app.services.extraction.pdf_layout import Line, PdfLayout, Span
from app.services.extraction.rules.labels import Labels
from app.services.extraction.rules.values import Fields

TEXT = TypeAdapter(str)
AMOUNT = TypeAdapter(Amount)
DATE = TypeAdapter(InvoiceDate)
CURRENCY = TypeAdapter(Currency)
ACCOUNT = TypeAdapter(BankAccount)
TAX_ID = TypeAdapter(TaxId)
DAYS = TypeAdapter(int)

ADAPTERS: dict[str, TypeAdapter[Any]] = {
    "invoice_number": TEXT,
    "issue_date": DATE,
    "sale_date": DATE,
    "currency": CURRENCY,
    "payment_method": TEXT,
    "bank_account": ACCOUNT,
    "totals.total_net": AMOUNT,
    "totals.total_vat": AMOUNT,
    "totals.total_gross": AMOUNT,
}

# "Faktura FV/1", "Faktura VAT nr FV/1": the number must contain a digit.
TITLE = re.compile(
    r"faktura(?:\s+vat)?(?:\s+koryguj[ąa]ca)?(?:\s+vat)?(?:\s+nr\.?)?\s+(?P<number>\S*\d\S*)",
    re.IGNORECASE,
)
CURRENCY_SUFFIX = re.compile(r"\s*(?:pln|zł)\.?$", re.IGNORECASE)
TERM_DAYS = re.compile(r"(\d+)\s*dni", re.IGNORECASE)
NIP_LABEL = re.compile(r"\bNIP\b", re.IGNORECASE)
# Matches the whole number or nothing: a shortened tax ID would look like a correct one.
NIP = re.compile(r"\b(?i:NIP)\b\s*:?\s*(?P<nip>(?:[A-Z]{2} ?)?\d[\d -]{6,}\d(?:[A-Z]\d+)?)(?!\w)")
STREET = re.compile(r"(?:ul\.|al\.|pl\.|os\.)|.*\b\d{2}-\d{3}\b", re.IGNORECASE)
CONTACT = re.compile(r"\S+@\S+|tel\.?[\s:].*|e-?mail.*", re.IGNORECASE)

# A party block ends at a gap taller than this many points, or after this many lines.
PARTY_LINE_GAP = 25.0
PARTY_MAX_LINES = 8
COLUMN_TOLERANCE = 5.0


def read_header(layout: PdfLayout, labels: Labels, fields: Fields) -> None:
    for page in layout.pages:
        for region in page.regions:
            for index, line in enumerate(region.lines):
                _read_line(line, region.lines[index + 1 : index + 2], labels, fields)


def _read_line(line: Line, following: Sequence[Line], labels: Labels, fields: Fields) -> None:
    for position, cell in enumerate(line.cells):
        title = TITLE.fullmatch(cell.text)
        if title:
            fields.add("invoice_number", TEXT, title["number"])
        found = _match_label(cell.text, labels)
        if found is None:
            continue
        name, value = found
        if not value:
            value = _value_apart(line.cells[position:], following, name.startswith("totals."))
        _add(name, value, fields)


def _match_label(text: str, labels: Labels) -> tuple[str, str] | None:
    """Return the field whose longest label starts `text`, and the rest of the text."""
    best: tuple[int, str, str] | None = None
    for name, synonyms in labels.fields.items():
        for label in synonyms:
            match = re.match(rf"{re.escape(label)}(?!\w)\s*:?\s*", text, re.IGNORECASE)
            if match and (best is None or len(label) > best[0]):
                best = (len(label), name, text[match.end() :])
    return None if best is None else (best[1], best[2])


def _value_apart(cells: Sequence[Span], following: Sequence[Line], same_line_only: bool) -> str:
    """The value is the next cell, or for a lone label the cell printed below it."""
    label = cells[0]
    if len(cells) > 1:
        return cells[1].text
    if same_line_only or not following:
        return ""
    below = following[0].cells[0]
    return below.text if below.x0 < label.x1 and label.x0 < below.x1 else ""


def _add(name: str, value: str, fields: Fields) -> None:
    if name == "payment_term":
        days = TERM_DAYS.fullmatch(value)
        if days:
            fields.add("payment_term_days", DAYS, days[1])
        else:
            fields.add("due_date", DATE, value)
        return
    if name.startswith("totals."):
        value = CURRENCY_SUFFIX.sub("", value)
    fields.add(name, ADAPTERS[name], value)


def is_split_payment(layout: PdfLayout, labels: Labels) -> bool | None:
    """True if the note is printed; its absence proves nothing."""
    for page in layout.pages:
        for region in page.regions:
            for line in region.lines:
                if any(labels.split_payment in cell.text.lower() for cell in line.cells):
                    return True
    return None


def read_party(layout: PdfLayout, role: str, labels: Labels, fields: Fields) -> Party:
    blocks = []
    for page in layout.pages:
        for region in page.regions:
            for index, line in enumerate(region.lines):
                for cell in line.cells:
                    name, _, rest = cell.text.partition(":")
                    if name.strip().lower() in labels.parties[role]:
                        block = _party_block(region.lines[index:], cell, labels)
                        blocks.append([rest.strip(), *block] if rest.strip() else block)
    if not blocks or not blocks[0]:
        fields.warnings.append(f"{role}: not recognized")
        return Party()
    return _party(blocks[0], role, fields)


def _party_block(lines: Sequence[Line], label: Span, labels: Labels) -> list[str]:
    """Return the lines printed under `label`, in its column, up to the tax ID."""
    others = [cell.x0 for cell in lines[0].cells if cell.x0 > label.x0]
    left = label.x0 - COLUMN_TOLERANCE
    right = min(others, default=float("inf")) - COLUMN_TOLERANCE
    headings = {word for synonyms in labels.parties.values() for word in synonyms}

    block: list[str] = []
    for previous, line in pairwise(lines[: PARTY_MAX_LINES + 1]):
        text = " ".join(cell.text for cell in line.cells if left <= cell.x0 < right)
        if line.top - previous.top > PARTY_LINE_GAP:
            break
        if text.partition(":")[0].strip().lower() in headings:
            break
        if text:
            block.append(text)
        if NIP_LABEL.search(text):
            break
    return block


def _party(block: list[str], role: str, fields: Fields) -> Party:
    tax_id = None
    rest = []
    for text in block:
        nip = NIP.search(text)
        if nip:
            tax_id = fields.convert(f"{role}.tax_id", TAX_ID, nip["nip"])
        elif NIP_LABEL.search(text):
            fields.warnings.append(f"{role}.tax_id: unreadable value")
        elif not CONTACT.fullmatch(text):
            rest.append(text)

    # A long name wraps, so it ends where the address starts.
    start = next((i for i, text in enumerate(rest) if i and STREET.match(text)), 1)
    return Party(
        name=" ".join(rest[:start]) or None,
        address=", ".join(rest[start:]) or None,
        tax_id=tax_id,
    )
