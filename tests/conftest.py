import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import pytest

EMPTY_TOTALS = dict.fromkeys(["total_net", "total_vat", "total_gross", "total_vat_pln"])

LLM_INVOICE: dict[str, Any] = {
    "document_type": "INVOICE",
    "calculation_mode": "NET",
    "invoice_number": "FV/2026/09/104",
    "issue_date": "2026-09-12",
    "sale_date": "2026-09-11",
    "due_date": None,
    "payment_term_days": None,
    "seller": {"name": "TechSol Sp. z o.o.", "tax_id": "5250001234", "address": None},
    "buyer": {"name": "PPHU Omega Sp. k.", "tax_id": "7251998877", "address": None},
    "currency": "PLN",
    "exchange_rate": None,
    "payment_method": None,
    "bank_account": None,
    "split_payment": None,
    "totals_source": "Razem: | 7300.00 PLN | 8979.00 PLN",
    "totals": EMPTY_TOTALS | {"total_net": "7300.00", "total_gross": "8979.00"},
    "vat_summary": [],
    "line_items": [],
    "correction": None,
}


class FakeOpenAI(HTTPServer):
    """Records request bodies and returns `answers` in order, repeating the last one."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FakeOpenAIHandler)
        self.requests: list[dict[str, Any]] = []
        self.answers = [json.dumps(LLM_INVOICE)]
        self.status = 200


class FakeOpenAIHandler(BaseHTTPRequestHandler):
    server: FakeOpenAI

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        self.server.requests.append(json.loads(self.rfile.read(length)))
        index = min(len(self.server.requests), len(self.server.answers)) - 1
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
                        "message": {"role": "assistant", "content": self.server.answers[index]},
                    }
                ],
            }
        ).encode()
        self.send_response(self.server.status)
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
