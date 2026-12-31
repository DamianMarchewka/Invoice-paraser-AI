---
name: llm-extraction-tuning
description: Używaj tego skilla zawsze, gdy modyfikujesz ekstrakcję tekstu z PDF lub prompty i komunikację z OpenAI LLM (w tym app/extractor.py, app/parser.py oraz app/services/extraction/), mechanizm retry z samo-korektą lub rozszerzanie odczytu na pełne pozycje line_items.
---


# Optymalizacja Ekstrakcji PDF i Promptów LLM

## Najpierw: reguły deterministyczne
Główny przepływ nie używa LLM. Poprawki odczytu rób w `app/services/extraction/rules/` (test przed kodem) i mierz przez `scripts/evaluate_parser.py` na świeżej partii z fabryki. LLM działa tylko przez `llm_fallback.py` z flagą `--llm-fallback`; nie importuj `openai` w głównym przepływie.

Kroki poniżej dotyczą zmian w parserze LLM.

## Krok 1: Kontrakt Danych (Pydantic First)
1. **Najpierw schemat, potem prompt:** Nigdy nie dodawaj nowych pól do promptu LLM, dopóki nie zdefiniujesz ich w modelu `CanonicalInvoice` (`app/schemas/invoice.py`).
2. Używaj mechanizmu **Structured Outputs** (lub `response_schema`) dostarczanego przez SDK modelu, aby wymusić zwrot JSON-a 1:1 zgodnego z klasą Pydantic.
3. W schemacie przekazywanym do LLM dodawaj jasne `Field(description="...")` – modele LLM traktują opisy pól w schemacie jak część promptu systemowego.

## Krok 2: Reguły Prompt Engineeringu dla Polskich Faktur
Każdy prompt ekstrakcji musi przestrzegać następujących zasad:
- **Zakaz halucynacji:** Wyraźnie poinstruuj model, że jeśli jakiejś wartości nie ma na dokumencie (np. brak `sale_date` lub `bank_account`), ma zwrócić `null`, a nie zgadywać ani powielać innej daty.
- **Rozróżnienie stron (Sprzedawca vs Nabywca):** Jeśli w kontekście znany jest NIP firmy obsługiwanej przez użytkownika (Nabywcy), przekaż go w prompcie, aby model bezbłędnie przypisał role Sprzedawcy i Nabywcy.
- **Tryb liczenia faktury (`calculation_mode`):** Wymuś na modelu określenie, czy ceny na dokumencie są liczone od `"NET"` (standardowe faktury B2B), czy od `"GROSS"` (paragony z NIP, faktury za paliwo, część faktur detalicznych).
- **Normalizacja formatów w prompcie:**
  - Daty zawsze w formacie `YYYY-MM-DD`.
  - Stawki VAT znormalizowane wyłącznie do zbioru: `"23"`, `"8"`, `"5"`, `"0"`, `"ZW"`, `"NP"`, `"OO"`.
  - Numery NIP i kont bankowych oczyszczone ze spacji i myślników.

## Krok 3: Optymalizacja Kosztów i Jakości Wejścia (PDF)
1. Przed wysłaniem pliku do Vision LLM sprawdź za pomocą `PyMuPDF` (`fitz`), czy PDF zawiera natywną warstwę tekstową.
2. Jeśli dokument to skan (brak tekstu lub tekst nieczytelny), konwertuj strony do obrazu o rozdzielczości min. **150–200 DPI** (zbyt niska rozdzielczość powoduje błędy typu `8` zamiast `B` lub `0` zamiast `O` w numerach NIP).

## Krok 4: Testy Regresyjne (Golden Dataset)
Żadna zmiana w prompcie lub modelu LLM nie może zostać zatwierdzona bez uruchomienia testów na zestawie referencyjnych przypadków (`tests/extraction/`):
1. **Faktura kosztowa standardowa (MVP):** Weryfikacja poprawności `vat_summary` i `totals`.
2. **Faktura wielostawkowa (np. 23% + 8% + ZW):** Weryfikacja, czy suma `vat_summary` zgadza się z `totals`.
3. **Faktura liczona od brutto / Paragon z NIP:** Weryfikacja flagi `calculation_mode == "GROSS"` i braku rozjazdów o 0.01 PLN.
4. **Faktura wielostronicowa (Etap 2 - pozycje):** Weryfikacja, czy `line_items` z 2. strony nie są ucinane ani duplikowane.

## Krok 5: Obsługa Błędów, Retry (Self-Correction) i Logowanie (`app/services/extraction/llm_parser.py`)
- **Mechanizm Retry z samo-korekta LLM:** Używaj `client.beta.chat.completions.parse` z `response_format=CanonicalInvoice`. W przypadku wystąpienia `pydantic.ValidationError` lub chwilowych błędów API wykonaj maksymalnie **2 ponowienia (retries)**. Przy `ValidationError` przekaż treść błędu walidacji z powrotem do modelu LLM w kolejnej wiadomości, aby model sam skorygował błędnie sformatowane pole.
- **Wyjątki domenowe zamiast `print()`:** W modułach bazowych (`extractor.py`, `parser.py`) nie używaj `print()`. Loguj zdarzenia przez standardowy moduł `logging` (pamiętając o zakazie logowania PII z `security-gdpr`) i rzucaj dedykowane wyjątki domenowe (`PDFExtractionError`, `EmptyPDFError`, `LLMExtractionError`), aby zarówno CLI, jak i FastAPI mogły je czysto przechwycić.
