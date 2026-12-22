"""Convert a PDF with a text layer to plain text that keeps lines, columns and side panels.

The text is never translated, filtered or rewritten: every word of the PDF reaches the LLM.
"""

import statistics
from itertools import pairwise
from pathlib import Path
from typing import Any

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from app.services.extraction.errors import EmptyPDFError, PDFExtractionError

type Word = dict[str, Any]
type Box = tuple[float, float, float, float]

# Words belong to one line if their tops differ by less than this part of the word height.
LINE_TOLERANCE = 0.6
# A horizontal gap wider than this part of the word height starts a new column.
COLUMN_GAP = 0.8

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
    body: list[Word] = page.extract_words()
    panels: list[tuple[float, list[Word]]] = []

    for box in _find_filled_boxes(page):
        inside = [word for word in body if _is_inside(word, box)]
        outside = [word for word in body if not _is_inside(word, box)]
        if _is_side_panel(inside, outside):
            panels.append((box[0], inside))
            body = outside

    if not panels:
        return _render_words(body)

    regions = [(x0, "PANEL", words) for x0, words in panels]
    regions.append((min(word["x0"] for word in body), "BODY", body))
    regions.sort(key=lambda region: region[0])
    return "\n".join(f"--- {name} ---\n{_render_words(words)}" for _, name, words in regions)


def _find_filled_boxes(page: Page) -> list[Box]:
    """Return tall, narrow, filled rectangles, which may be the background of a side panel."""
    boxes = {
        (rect["x0"], rect["top"], rect["x1"], rect["bottom"])
        for rect in page.rects
        if rect["fill"]
        and rect["height"] >= PANEL_MIN_HEIGHT
        and rect["width"] <= page.width * PANEL_MAX_WIDTH_RATIO
    }
    return sorted(boxes)


def _is_inside(word: Word, box: Box) -> bool:
    x0, top, x1, bottom = box
    center_x = (word["x0"] + word["x1"]) / 2
    center_y = (word["top"] + word["bottom"]) / 2
    return bool(x0 <= center_x <= x1 and top <= center_y <= bottom)


def _is_side_panel(inside: list[Word], outside: list[Word]) -> bool:
    if not inside or not outside:
        return False

    outside_tops = [word["top"] for word in outside]
    panel_lines = _group_into_lines(inside)
    aligned = sum(
        any(abs(line[0]["top"] - top) <= ALIGNMENT_TOLERANCE for top in outside_tops)
        for line in panel_lines
    )
    return aligned / len(panel_lines) < PANEL_MAX_ALIGNED_RATIO


def _render_words(words: list[Word]) -> str:
    return "\n".join(_render_line(line) for line in _group_into_lines(words))


def _group_into_lines(words: list[Word]) -> list[list[Word]]:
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


def _render_line(line: list[Word]) -> str:
    """Join words with spaces and columns with ` | `. Lines with columns start with `[ROW]`."""
    column_gap = COLUMN_GAP * max(_height(word) for word in line)

    text = line[0]["text"]
    is_row = False
    for previous, word in pairwise(line):
        starts_column = word["x0"] - previous["x1"] > column_gap
        is_row = is_row or starts_column
        text += (" | " if starts_column else " ") + word["text"]
    return f"[ROW] {text}" if is_row else text


def _height(word: Word) -> float:
    return float(word["bottom"] - word["top"])
