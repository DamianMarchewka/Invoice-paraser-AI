"""Run the real CLI command as a subprocess.

The main path runs with `openai` blocked and no network, so these tests prove it needs neither.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import FakeOpenAI

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "factory" / "files"
SAMPLE_PDF = "data/sample_invoice.pdf"
FACTORY_PDF = str(min(FIXTURES.glob("*.pdf")))

# Run app/main.py with `import openai` failing and every connection refused.
ISOLATED = """
import runpy, socket, sys

def refuse(*args, **kwargs):
    raise AssertionError("the main path must not use the network")

sys.modules["openai"] = None
socket.socket.connect = refuse
sys.argv = ["app/main.py", *sys.argv[1:]]
runpy.run_path("app/main.py", run_name="__main__")
"""


def run_cli(
    *args: str,
    command: tuple[str, ...] = ("app/main.py",),
    server: FakeOpenAI | None = None,
) -> subprocess.CompletedProcess[str]:
    # The empty key takes precedence over the developer's own settings.
    env = os.environ | {"OPENAI_API_KEY": "", "PYTHONIOENCODING": "utf-8"}
    if server is not None:
        env |= {
            "OPENAI_API_KEY": "test-key",
            "OPENAI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "NO_PROXY": "127.0.0.1",
        }
    return subprocess.run(
        [sys.executable, *command, *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def parsed(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert result.returncode == 0, result.stdout + result.stderr
    data: dict[str, Any] = json.loads(result.stdout.split("--- Parsed JSON ---")[1])
    return data


@pytest.mark.parametrize(
    "command", [("app/main.py",), ("-m", "app.main")], ids=["script", "module"]
)
def test_cli_prints_the_canonical_invoice(command: tuple[str, ...]) -> None:
    result = run_cli(FACTORY_PDF, command=command)

    data = parsed(result)
    assert "--- Extracted text ---" in result.stdout
    assert data["status"] in ("VALID", "NEEDS_REVIEW")
    assert data["line_items"]
    assert isinstance(data["totals"]["total_gross"], str)


def test_cli_needs_no_api_key_openai_or_network() -> None:
    data = parsed(run_cli(FACTORY_PDF, command=("-c", ISOLATED)))

    assert data["totals"]["total_gross"]


def test_cli_exits_with_success_when_review_is_needed() -> None:
    data = parsed(run_cli(SAMPLE_PDF, command=("-c", ISOLATED)))

    assert data["status"] == "NEEDS_REVIEW"
    assert data["validation_warnings"]


def test_cli_asks_the_model_only_with_the_flag(fake_openai: FakeOpenAI) -> None:
    parsed(run_cli(SAMPLE_PDF, server=fake_openai))
    assert fake_openai.requests == []

    data = parsed(run_cli(SAMPLE_PDF, "--llm-fallback", server=fake_openai))
    [request] = fake_openai.requests
    assert "FV/2026/09/104" in request["messages"][-1]["content"]
    assert data["totals"]["total_gross"] == "8979.00"
    assert data["status"] == "NEEDS_REVIEW"


@pytest.mark.parametrize("args", [(), ("data/does_not_exist.pdf",)], ids=["no-path", "missing"])
def test_cli_rejects_bad_path(args: tuple[str, ...]) -> None:
    result = run_cli(*args)

    assert result.returncode != 0
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    ("content", "message"),
    [(b"not a pdf", "corrupted"), (b"<Faktura/>", "not supported yet")],
    ids=["broken", "xml"],
)
def test_cli_reports_unreadable_document(tmp_path: Path, content: bytes, message: str) -> None:
    path = tmp_path / "document.pdf"
    path.write_bytes(content)

    result = run_cli(str(path))

    assert result.returncode == 1
    assert message in result.stdout
    assert "Traceback" not in result.stderr
