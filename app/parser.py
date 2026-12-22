import json
from functools import lru_cache
from typing import Any

from openai import OpenAI

from app.core.config import get_settings


@lru_cache
def get_client() -> OpenAI:
    """Create the client on first use, so importing this module needs no API key."""
    settings = get_settings()
    return OpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        timeout=settings.openai_timeout_s,
    )


def parse_invoice(text: str) -> dict[str, Any]:
    response = get_client().chat.completions.create(
        model=get_settings().openai_model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": "Return ONLY valid JSON invoice data."
            },
            {
                "role": "user",
                "content": f"""
Extract invoice data from text.

Return JSON with fields:
invoice_number, issue_date, seller_name, seller_tax_id,
buyer_name, buyer_tax_id, net_amount, tax_amount, gross_amount, currency

Rules:
- no guessing
- null if missing
- dates YYYY-MM-DD
- numbers as float

TEXT:
{text}
"""
            }
        ]
    )

    content = response.choices[0].message.content
    if content is None:
        raise ValueError("Model returned an empty response")

    data: dict[str, Any] = json.loads(content)
    return data
