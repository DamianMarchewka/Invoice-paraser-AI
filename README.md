# 📄 Invoice Parser (MVP)

Reads Polish purchase invoices from PDF into a validated, structured JSON. Parsing is
deterministic: it runs locally, needs no API key and gives the same result every time.

A proof of concept for small accounting offices, to reduce manual data entry.

---

## Important !!

* for demo/testing only
* not for production data

---

## 🚀 Features

* 📥 Loads PDFs with a text layer (no OCR yet)
* 📐 Reads the page layout with `pdfplumber`: side panels, tables, multi-page tables
* 🧾 Maps invoices and correcting invoices to one canonical Pydantic model, amounts as `Decimal`
* ✅ Checks tax IDs, bank accounts, VAT math and dates; problems give `NEEDS_REVIEW`
* 🤖 Optional OpenAI fallback for layouts the rules cannot read (`--llm-fallback`)

---

## 🧱 Project Structure

```
app/
├── main.py              # CLI entrypoint
├── core/                # settings
├── schemas/             # CanonicalInvoice and field types
└── services/
    ├── extraction/      # document, layout, rules/, optional llm_fallback
    ├── validation/      # tax rules and calculation of missing values
    └── workflow/        # extraction -> validation
data/sample_invoice.pdf  # fictional invoice for a quick try
scripts/evaluate_parser.py
tests/                   # pytest, with fictional invoices in fixtures/factory
```

---

## ⚙️ Installation

Python 3.12 or newer.

```
git clone https://github.com/your-username/invoice-parser.git
cd invoice-parser
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

For development use `requirements-dev.txt`.

---

## ▶️ Usage

```
python app/main.py data/sample_invoice.pdf
```

The command prints the extracted text and the parsed JSON. It exits with 0 also when the status
is `NEEDS_REVIEW`, and with 1 when the file cannot be read (broken PDF, scan, XML).

### Optional LLM fallback

```
pip install -r requirements-llm.txt
python app/main.py invoice.pdf --llm-fallback
```

Put `OPENAI_API_KEY=your_api_key` into a `.env` file in the project root (never commit it).

> ⚠️ With this flag the text of the document is sent to OpenAI. The model is asked only when the
> rules report a problem or a required field is missing, and its result always needs review.

---

## 📤 Example Output (shortened)

```json
{
  "document_type": "INVOICE",
  "calculation_mode": "NET",
  "invoice_number": "FV/2026/12/960",
  "issue_date": "2026-12-08",
  "seller": {"name": "Ulmarex Technika Test Sp. z o.o.", "tax_id": "6005767301", "address": "..."},
  "buyer": {"name": "Tarmonia Technika Test S.A.", "tax_id": "7004671835", "address": "..."},
  "currency": "PLN",
  "totals": {"total_net": "68357.68", "total_vat": "5336.70", "total_gross": "73694.38"},
  "vat_summary": [{"vat_rate": "23", "net_amount": "23203.04", "...": "..."}],
  "line_items": [{"name": "Obsługa ładunku w porcie", "quantity": "2", "...": "..."}],
  "status": "VALID",
  "validation_warnings": [],
  "computed_fields": []
}
```

Values that are calculated instead of copied from the document are listed in `computed_fields`.

---

## 📏 Accuracy

On 50 held-out invoices from the synthetic test data factory the rules read every value
(see `docs/evaluation/`). This describes the five factory templates only. Invoices from other
programs can be read partly or not at all, and then get `NEEDS_REVIEW`.

---

## ⚠️ Limitations

* Only text-based PDFs: no scans, no KSeF XML, visualisation or QR code yet
* Tables without borders are not read
* Exchange rate and VAT in PLN of foreign currency invoices are not read
* Without a language model it is unknown whether goods are listed in annex 15, so a large
  invoice without a split payment note needs review

---

## 📈 Roadmap

* [ ] KSeF XML, visualisation and QR code
* [ ] OCR support (for scanned PDFs)
* [ ] API layer (FastAPI)
* [ ] Export adapters for accounting programs
