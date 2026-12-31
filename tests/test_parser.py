import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_python(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={},
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def test_parser_can_be_imported_without_api_key() -> None:
    result = run_python("import app.parser, app.services.extraction.llm_fallback")

    assert result.returncode == 0, result.stderr


def test_main_path_does_not_import_openai() -> None:
    result = run_python(
        "import sys, app.main, app.parser, app.services.workflow.process\n"
        "assert 'openai' not in sys.modules"
    )

    assert result.returncode == 0, result.stderr
