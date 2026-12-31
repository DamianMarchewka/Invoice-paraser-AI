---
name: fastapi-migration
description: Używaj tego skilla podczas migracji obecnego prototypu CLI (app/main.py, app/extractor.py, app/parser.py) do asynchronicznego FastAPI (app/api/), konfiguracji Pydantic v2, SQLAlchemy async oraz migracji bazy danych Alembic przy zachowaniu wstecznej kompatybilności CLI.
---


# FastAPI Migration & API Layer Rules

## 1. Preserve CLI & Decouple Business Logic (Service Layer)
- **Never put business logic inside FastAPI route handlers.**
- Extract the core pipeline (`extractor.py` -> `parser.py` -> `schemas.py`) into a dedicated service function/class (e.g., `app/service.py` -> `process_invoice_pdf(...)`).
- Both the existing CLI entrypoint (`app/main.py`) and the new FastAPI routes (`app/api.py`) must act as thin wrappers calling `app/service.py`.
- Verify that `python app/main.py data/sample_invoice.pdf` continues to work identically after adding FastAPI.

## 2. Endpoint Design (`app/api.py`)
Create clean, versioned REST endpoints:
- `GET /health`: Healthcheck returning `{"status": "ok", "version": "..."}`.
- `POST /api/v1/invoices/parse`: Accepts a single `UploadFile` (`multipart/form-data`) and returns `InvoiceSchema` as JSON.
- `POST /api/v1/invoices/parse-batch`: Accepts `list[UploadFile]`, processes them concurrently/safely, and returns a summary object containing `succeeded` items and `failed` items with per-file error details.

## 3. File Handling & Concurrency
- Validate uploaded files before processing:
  - Check `content_type == "application/pdf"` (and `.pdf` extension).
  - Enforce a reasonable max file size (e.g., 10 MB) returning `413 Content Too Large` if exceeded.
- Use `tempfile.NamedTemporaryFile(delete=True)` or in-memory `BytesIO` so no orphaned PDF files remain on disk after a request finishes.
- Because `pdfplumber` (and OCR) are CPU-bound synchronous operations, execute the parsing pipeline via `fastapi.concurrency.run_in_threadpool` (or define sync `def` endpoints in FastAPI so Starlette runs them in an external threadpool automatically) to avoid blocking the main `asyncio` event loop.

## 4. HTTP Exception Mapping
Map domain exceptions from `app/service.py` to explicit HTTP status codes:
- Invalid file type / empty or corrupted PDF (`EmptyPDFError`, `PDFExtractionError`) -> `400 Bad Request`
- Unprocessable invoice data after LLM retries (`InvoiceValidationError`) -> `422 Unprocessable Entity`
- Upstream OpenAI API failure / timeout -> `502 Bad Gateway`
- Never leak raw stack traces or API keys in HTTP error responses.

## 5. Testing API Endpoints
- Add API tests in `tests/test_api.py` using `fastapi.testclient.TestClient`.
- Mock the OpenAI client in API tests to verify `200 OK`, `400 Bad Request` (non-PDF upload), and `422 Unprocessable Entity` responses without spending API credits.
