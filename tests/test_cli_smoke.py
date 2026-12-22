"""Run the real CLI command as a subprocess against a local fake OpenAI server.

Nothing is patched inside the app, so these tests stay valid while modules move around.
"""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PDF = "data/sample_invoice.pdf"

INVOICE: dict[str, Any] = {
    "invoice_number": "FV/2026/09/104",
    "issue_date": "2026-09-12",
    "seller_name": "TechSol Sp. z o.o.",
    "seller_tax_id": "5250001234",
    "buyer_name": "PPHU Omega Sp. k.",
    "buyer_tax_id": "7251998877",
    "net_amount": 7300.0,
    "tax_amount": 1679.0,
    "gross_amount": 8979.0,
    "currency": "PLN",
}


class FakeOpenAI(HTTPServer):
    """Records request bodies and always answers with `content`."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FakeOpenAIHandler)
        self.requests: list[dict[str, Any]] = []
        self.content = json.dumps(INVOICE)


class FakeOpenAIHandler(BaseHTTPRequestHandler):
    server: FakeOpenAI

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        self.server.requests.append(json.loads(self.rfile.read(length)))
        body = json.dumps(
            {
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-4o-mini",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": self.server.content},
                    }
                ],
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        """Keep test output clean."""


@pytest.fixture
def fake_openai() -> Iterator[FakeOpenAI]:
    server = FakeOpenAI()
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


def run_cli(
    server: FakeOpenAI,
    *args: str,
    command: tuple[str, ...] = ("app/main.py",),
    api_key: str = "test-key",
) -> subprocess.CompletedProcess[str]:
    env = os.environ | {
        "OPENAI_API_KEY": api_key,
        "OPENAI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
        "NO_PROXY": "127.0.0.1",
        "PYTHONIOENCODING": "utf-8",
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


@pytest.mark.parametrize(
    "command", [("app/main.py",), ("-m", "app.main")], ids=["script", "module"]
)
def test_cli_prints_parsed_invoice(fake_openai: FakeOpenAI, command: tuple[str, ...]) -> None:
    result = run_cli(fake_openai, SAMPLE_PDF, command=command)

    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.split("--- Parsed JSON ---")[1]) == INVOICE


def test_cli_sends_invoice_text_and_requests_json(fake_openai: FakeOpenAI) -> None:
    run_cli(fake_openai, SAMPLE_PDF)

    [request] = fake_openai.requests
    assert "FV/2026/09/104" in request["messages"][-1]["content"]
    # Without it the model wraps JSON in Markdown fences, which breaks parsing.
    assert request["response_format"]["type"] in {"json_object", "json_schema"}


def test_cli_fails_cleanly_on_invalid_llm_output(fake_openai: FakeOpenAI) -> None:
    fake_openai.content = "not a json"

    result = run_cli(fake_openai, SAMPLE_PDF)

    assert result.returncode == 1
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("args", [(), ("data/does_not_exist.pdf",)], ids=["no-path", "missing"])
def test_cli_rejects_bad_path(fake_openai: FakeOpenAI, args: tuple[str, ...]) -> None:
    result = run_cli(fake_openai, *args)

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert fake_openai.requests == []


def test_cli_reports_missing_api_key(fake_openai: FakeOpenAI) -> None:
    # An empty variable takes precedence over the developer's real .env file.
    result = run_cli(fake_openai, SAMPLE_PDF, api_key="")

    assert result.returncode == 1
    assert "OPENAI_API_KEY" in result.stdout
    assert "Traceback" not in result.stderr
    assert fake_openai.requests == []


def test_cli_reports_unreadable_pdf(fake_openai: FakeOpenAI, tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"not a pdf")

    result = run_cli(fake_openai, str(path))

    assert result.returncode == 1
    assert "corrupted" in result.stdout
    assert "Traceback" not in result.stderr
    assert fake_openai.requests == []
