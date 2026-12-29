import argparse
import asyncio
import json
import sys
from pathlib import Path

# `python app/main.py` puts only `app/` on sys.path; the `app` package needs the project root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.extractor import extractor_text
from app.services.extraction.errors import PDFExtractionError
from app.services.workflow.process import process_document


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read a Polish purchase invoice.")
    parser.add_argument("path", type=Path, help="PDF with a text layer")
    parser.add_argument(
        "--llm-fallback",
        action="store_true",
        help="ask OpenAI if the rules cannot read the document (sends its text to OpenAI)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    if not args.path.exists():
        print(f"Error: The path '{args.path}' does not exist.")
        return 1

    try:
        invoice = asyncio.run(process_document(args.path, use_llm_fallback=args.llm_fallback))
        text = extractor_text(args.path)
    except PDFExtractionError as error:
        print(f"Error: {error}.")
        return 1

    print("\n--- Extracted text ---")
    print(text)
    print("\n--- Parsed JSON ---")
    print(json.dumps(invoice.model_dump(mode="json"), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
