"""Characterization tests: pin the current extractor output for every sample PDF.

Regenerate after an intentional change with: UPDATE_GOLDEN=1 .venv/bin/pytest tests/extraction
"""

import os
from pathlib import Path

import pytest

from app.services.extraction.pdf_text import extract_text

ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = ROOT / "tests" / "fixtures" / "extractor"
# Keyed by file name, because some samples exist both in data/ and in its subdirectories.
PDFS_BY_NAME = {path.stem: path for path in sorted((ROOT / "data").rglob("faktura_testowa_*.pdf"))}
PDF_PATHS = list(PDFS_BY_NAME.values())


def test_sample_pdfs_are_present() -> None:
    assert PDF_PATHS, "No sample PDFs found, snapshot tests would silently pass"


@pytest.mark.parametrize("pdf_path", PDF_PATHS, ids=lambda path: path.stem)
def test_extractor_output_matches_golden_file(pdf_path: Path) -> None:
    golden_path = GOLDEN_DIR / f"{pdf_path.stem}.txt"
    actual = extract_text(pdf_path)

    if os.getenv("UPDATE_GOLDEN") == "1":
        golden_path.write_text(actual, encoding="utf-8")

    assert actual == golden_path.read_text(encoding="utf-8")
