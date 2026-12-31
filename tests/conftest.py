import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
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


def make_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with a line of ASCII text per entry and no tables."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    content = "BT /F1 11 Tf 50 800 Td " + " ".join(f"({line}) Tj 0 -30 Td" for line in escaped)
    stream = f"{content} ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 5 0 R"
            b" /Resources << /Font << /F1 4 0 R >> >> >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    pdf += b"startxref\n%d\n%%%%EOF\n" % xref
    return bytes(pdf)


@pytest.fixture
def unreadable_pdf(tmp_path: Path) -> Path:
    """An invoice without a table of items, which the rules cannot read completely.

    Its values match the answer of the fake model.
    """
    path = tmp_path / "unreadable.pdf"
    path.write_bytes(
        make_pdf(
            [
                "Numer faktury: FV/2026/09/104",
                "Razem: 7300.00 PLN 8979.00 PLN",
            ]
        )
    )
    return path
