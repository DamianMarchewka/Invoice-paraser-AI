"""Convert a PDF with a text layer to plain text that keeps lines, columns and side panels.

The text is never translated, filtered or rewritten: every word of the PDF reaches the LLM. Only
the rest of a price or a price header wrapped inside a table cell is moved, to its first line.
"""

import re
import statistics
from itertools import pairwise
from pathlib import Path
from typing import Any

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from app.services.extraction.errors import EmptyPDFError, PDFExtractionError

type Word = dict[str, Any]
type Cell = list[Word]
type Box = tuple[float, float, float, float]

# Words belong to one line if their tops differ by less than this part of the word height.
LINE_TOLERANCE = 0.6
# A horizontal gap wider than this part of the word height starts a new column.
COLUMN_GAP = 0.8

# Cells wrapped inside a narrow column: first part, second part, maximum distance in lines.
# Header parts can have a line of vertically centered headers between them.
WRAPPED_CELLS = (
    (re.compile(r"-?\d{1,3}( \d{3})*"), re.compile(r"\d{3}[.,]\d{2}"), 1),
    (re.compile(r"cena|wartość", re.IGNORECASE), re.compile(r"netto|brutto", re.IGNORECASE), 2),
)

PANEL_MIN_HEIGHT = 100.0
PANEL_MAX_WIDTH_RATIO = 0.45
# Lines of a side panel run independently of the text next to it, while cells of a shaded
# table column share their position with the rest of the row.
PANEL_MAX_ALIGNED_RATIO = 0.5
ALIGNMENT_TOLERANCE = 1.0


def extract_text(pdf_path: str | Path) -> str:
    """Return the text of all pages.

    Raises:
        EmptyPDFError: the PDF has no text layer.
        PDFExtractionError: the PDF cannot be read.
    """
    try:
        with pdfplumber.open(pdf_path) as pdf:
            pages = [_render_page(page) for page in pdf.pages]
    except PdfminerException as error:
        raise PDFExtractionError("The PDF is corrupted or password-protected") from error

    if not any(pages):
        raise EmptyPDFError("The PDF has no text layer")

    return "\n".join(
        f"--- PAGE {number} ---\n{text}" for number, text in enumerate(pages, start=1) if text
    )


def _render_page(page: Page) -> str:
    body, panels = split_off_panels(page, page.extract_words())
    if not panels:
        return _render_words(body)

    regions = [(box[0], "PANEL", words) for box, words in panels]
    regions.append((min(word["x0"] for word in body), "BODY", body))
    regions.sort(key=lambda region: region[0])
    return "\n".join(f"--- {name} ---\n{_render_words(words)}" for _, name, words in regions)


def split_off_panels(
    page: Page, words: list[Word]
) -> tuple[list[Word], list[tuple[Box, list[Word]]]]:
    """Separate the words of side panels from the rest of the page."""
    body = words
    panels: list[tuple[Box, list[Word]]] = []
    for box in find_filled_boxes(page):
        inside = [word for word in body if is_inside(word, box)]
        outside = [word for word in body if not is_inside(word, box)]
        if is_side_panel(inside, outside):
            panels.append((box, inside))
            body = outside
    return body, panels


def find_filled_boxes(page: Page) -> list[Box]:
    """Return tall, narrow, filled rectangles, which may be the background of a side panel."""
    boxes = {
        (rect["x0"], rect["top"], rect["x1"], rect["bottom"])
        for rect in page.rects
        if rect["fill"]
        and rect["height"] >= PANEL_MIN_HEIGHT
        and rect["width"] <= page.width * PANEL_MAX_WIDTH_RATIO
    }
    return sorted(boxes)


def is_inside(word: Word, box: Box) -> bool:
    x0, top, x1, bottom = box
    center_x = (word["x0"] + word["x1"]) / 2
    center_y = (word["top"] + word["bottom"]) / 2
    return bool(x0 <= center_x <= x1 and top <= center_y <= bottom)


def is_side_panel(inside: list[Word], outside: list[Word]) -> bool:
    if not inside or not outside:
        return False

    outside_tops = [word["top"] for word in outside]
    panel_lines = group_into_lines(inside)
    aligned = sum(
        any(abs(line[0]["top"] - top) <= ALIGNMENT_TOLERANCE for top in outside_tops)
        for line in panel_lines
    )
    return aligned / len(panel_lines) < PANEL_MAX_ALIGNED_RATIO


def _render_words(words: list[Word]) -> str:
    rows = [split_into_cells(line) for line in group_into_lines(words)]
    _join_wrapped_cells(rows)
    return "\n".join(_render_row(row) for row in rows if row)


def group_into_lines(words: list[Word]) -> list[list[Word]]:
    if not words:
        return []

    ordered = sorted(words, key=lambda word: (word["top"], word["x0"]))
    tolerance = LINE_TOLERANCE * statistics.median(_height(word) for word in ordered)

    lines = [[ordered[0]]]
    for word in ordered[1:]:
        if word["top"] - lines[-1][0]["top"] <= tolerance:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda word: word["x0"]) for line in lines]


def split_into_cells(line: list[Word]) -> list[Cell]:
    column_gap = COLUMN_GAP * max(_height(word) for word in line)

    cells = [[line[0]]]
    for previous, word in pairwise(line):
        if word["x0"] - previous["x1"] > column_gap:
            cells.append([word])
        else:
            cells[-1].append(word)
    return cells


def _join_wrapped_cells(rows: list[list[Cell]]) -> None:
    """Move the rest of a wrapped price or price header back to its beginning.

    `12` with `000,00` below it becomes `12 000,00`, and `Cena` with `netto` below it becomes
    `Cena netto`. Otherwise the model reads the price as 12 and mixes up net and gross columns.
    """
    for index, row in enumerate(rows):
        for cell in list(row):
            if len(cell) != 1:
                continue
            for start, end, max_distance in WRAPPED_CELLS:
                if not end.fullmatch(cell[0]["text"]):
                    continue
                upper = _find_upper_cell(rows[max(0, index - max_distance) : index], cell, start)
                if upper is not None:
                    upper.append(cell[0])
                    row.remove(cell)
                    break


def _find_upper_cell(rows: list[list[Cell]], cell: Cell, start: re.Pattern[str]) -> Cell | None:
    for row in reversed(rows):
        for upper in row:
            if start.fullmatch(cell_text(upper)) and _overlaps(upper, cell):
                return upper
    return None


def _overlaps(upper: Cell, lower: Cell) -> bool:
    return bool(upper[0]["x0"] < lower[-1]["x1"] and lower[0]["x0"] < upper[-1]["x1"])


def _render_row(row: list[Cell]) -> str:
    """Join cells with ` | `. Lines with more than one cell start with `[ROW]`."""
    text = " | ".join(cell_text(cell) for cell in row)
    return f"[ROW] {text}" if len(row) > 1 else text


def cell_text(cell: Cell) -> str:
    return " ".join(word["text"] for word in cell)


def _height(word: Word) -> float:
    return float(word["bottom"] - word["top"])
