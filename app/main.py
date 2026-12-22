import json
import sys
from pathlib import Path

from openai import OpenAIError
from pydantic import ValidationError

# `python app/main.py` puts only `app/` on sys.path; the `app` package needs the project root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.extractor import extractor_text
from app.parser import parse_invoice
from app.schemas import Invoice
from app.services.extraction.errors import PDFExtractionError


def download_path() -> str:
    if len(sys.argv) < 2:
        print("Error: No path provided as a program argument!")
        print("Usage: python app/main.py <path_to_pdf>")
        sys.exit(1)

    pdf_path = sys.argv[1]

    if not Path(pdf_path).exists():
        print(f"Error: The path '{pdf_path}' does not exist.")
        sys.exit(1)

    print("Path loaded successfully.")
    return pdf_path


def main() -> None:
    user_path = download_path()

    try:
        get_settings()
    except ValidationError as e:
        print("Error: Invalid configuration. Is OPENAI_API_KEY set in the environment or .env?")
        print(str(e))
        sys.exit(1)

    try:
        extracted_text = extractor_text(user_path)
    except PDFExtractionError as e:
        print(f"Error: {e}.")
        sys.exit(1)

    print("\n--- Extracted text ---")
    print(extracted_text)

    try:
        raw_json = parse_invoice(extracted_text)
    except (OpenAIError, ValueError) as e:
        print("\n[ERROR] LLM parsing failed:", str(e))
        sys.exit(1)

    try:
        invoice = Invoice.model_validate(raw_json)
    except ValidationError as e:
        print("\n[ERROR] Schema validation failed:")
        print(raw_json)
        print(str(e))
        sys.exit(1)

    print("\n--- Parsed JSON ---")
    print(json.dumps(invoice.model_dump(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
