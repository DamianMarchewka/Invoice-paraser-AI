import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_parser_can_be_imported_without_api_key() -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import app.parser, app.services.extraction.llm_parser"],
        cwd=ROOT,
        env={},
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
