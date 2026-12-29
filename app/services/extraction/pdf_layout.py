"""Describe the pages of a PDF as side panels, tables with cells and lines of positioned text.

Every word belongs either to one table cell or to one line outside the tables. Nothing here knows
what an invoice is: finding fields is the job of the extraction rules.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Literal

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.table import Table as PlumberTable
from pdfplumber.utils.exceptions import PdfminerException

from app.services.extraction.errors import EmptyPDFError, PDFExtractionError
from app.services.extraction.pdf_text import (
    Word,
    cell_text,
    group_into_lines,
    is_inside,
    split_into_cells,
    split_off_panels,
)

# A shaded box is also reported as a table, but it has only one row or column.
MIN_TABLE_SIZE = 2


@dataclass(frozen=True)
class Span:
    """A word or a group of words with its horizontal position."""

    text: str
    x0: float
    x1: float


@dataclass(frozen=True)
class Line:
    """A line of text outside the tables. `cells` are words separated by wide gaps."""

    top: float
    words: tuple[Span, ...]
    cells: tuple[Span, ...]


@dataclass(frozen=True)
class Table:
    """Rows of cell texts. Merged and empty cells are empty strings."""

    top: float
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Region:
    name: Literal["body", "panel"]
    lines: tuple[Line, ...]
    tables: tuple[Table, ...]


@dataclass(frozen=True)
class PdfPage:
    number: int
    regions: tuple[Region, ...]


@dataclass(frozen=True)
class PdfLayout:
    pages: tuple[PdfPage, ...]


def read_layout(path: str | Path) -> PdfLayout:
    """Return the layout of all pages.

    Raises:
        EmptyPDFError: the PDF has no text layer.
        PDFExtractionError: the PDF cannot be read.
    """
    try:
        with pdfplumber.open(path) as pdf:
            pages = tuple(_read_page(number, page) for number, page in enumerate(pdf.pages, 1))
    except PdfminerException as error:
        raise PDFExtractionError("The file is corrupted or password-protected") from error

    if not any(region.lines or region.tables for page in pages for region in page.regions):
        raise EmptyPDFError("The PDF has no text layer")
    return PdfLayout(pages)


def split_by_columns(header: Line, rows: Sequence[Line]) -> tuple[tuple[str, ...], ...]:
    """Read a table without borders: assign every word to the header cell it is printed under."""
    bounds = [(left.x1 + right.x0) / 2 for left, right in pairwise(header.cells)]
    result = []
    for row in rows:
        cells: list[list[str]] = [[] for _ in header.cells]
        for word in row.words:
            center = (word.x0 + word.x1) / 2
            cells[sum(center > bound for bound in bounds)].append(word.text)
        result.append(tuple(" ".join(words) for words in cells))
    return tuple(result)


def join_cell_lines(text: str | None) -> str:
    """Join the lines of a cell. A word broken after its hyphen gets no space."""
    return " ".join(re.sub(r"(?<=\S)-\n(?=\S)", "-", text or "").split())


def _read_page(number: int, page: Page) -> PdfPage:
    tables = [
        table
        for table in page.find_tables()
        if len(table.rows) >= MIN_TABLE_SIZE and len(table.columns) >= MIN_TABLE_SIZE
    ]
    body, panels = split_off_panels(page, page.extract_words())

    regions = []
    for box, words in panels:
        inside = [table for table in tables if _center_is_inside(table, box)]
        tables = [table for table in tables if table not in inside]
        regions.append(_read_region("panel", words, inside))
    regions.insert(0, _read_region("body", body, tables))
    return PdfPage(number, tuple(regions))


def _center_is_inside(table: PlumberTable, box: tuple[float, float, float, float]) -> bool:
    x0, top, x1, bottom = table.bbox
    return is_inside({"x0": x0, "x1": x1, "top": top, "bottom": bottom}, box)


def _read_region(
    name: Literal["body", "panel"], words: list[Word], tables: list[PlumberTable]
) -> Region:
    free = [word for word in words if not any(is_inside(word, table.bbox) for table in tables)]
    return Region(
        name=name,
        lines=tuple(_read_line(line) for line in group_into_lines(free)),
        tables=tuple(_read_table(table) for table in tables),
    )


def _read_line(words: list[Word]) -> Line:
    return Line(
        top=words[0]["top"],
        words=tuple(Span(word["text"], word["x0"], word["x1"]) for word in words),
        cells=tuple(
            Span(cell_text(cell), cell[0]["x0"], cell[-1]["x1"]) for cell in split_into_cells(words)
        ),
    )


def _read_table(table: PlumberTable) -> Table:
    rows = tuple(tuple(map(join_cell_lines, row)) for row in table.extract())
    return Table(top=table.bbox[1], rows=rows)
