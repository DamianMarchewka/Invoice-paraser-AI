# Deterministyczna ekstrakcja faktur PDF (bez LLM w głównym przepływie)

## Context
Główny przepływ wymaga dziś klucza OpenAI, wyniki różnią się między przebiegami (96,7% trafności, `docs/parser-backlog.md`), a treść faktur wychodzi na zewnątrz. Cel: PDF → `CanonicalInvoice` → walidacja → CLI, w całości lokalnie i powtarzalnie. LLM zostaje modułem włączanym ręcznie.

**Decyzje użytkownika**
- Pracujemy na tym, co fabryka generuje dziś: 5 szablonów PDF. Jej rozbudowa o KSeF to osobny kontekst.
- Odczyt PDF: wariant C, czyli wspólny silnik + cienkie profile. Odrzucone: A (jeden silnik, trudniej o pełną dokładność na KSeF) i B (parser na szablon, nieznany układ nie daje nic).
- Mały zestaw z fabryki zapisany w repo.
- CLI zwraca pełny `CanonicalInvoice`.

**Poza zakresem, do czasu plików z fabryki:** XML FA(2)/FA(3), profil wizualizacji KSeF, kod QR. Powstaje tylko miejsce na nie: rozpoznanie typu pliku i rejestr profili. XML dostaje na razie czytelny błąd „jeszcze nieobsługiwany”. Poza zakresem są też skany/OCR, adaptery i FastAPI.

## Ustalenia, na których stoi projekt
- `pdfplumber.find_tables()` poprawnie dzieli komórki na pierwszych stronach wszystkich 5 szablonów, także te, które `extract_text` skleja (`80,88 23%`), i nazwy w dwóch liniach.
- `validator.py` importuje stałą z `annex15.py`, a ten importuje `openai`. Bez przeniesienia stałej główny przepływ nadal wymagałby tej biblioteki.
- `validate_invoice` nadpisuje `validation_warnings`, więc ostrzeżenia z ekstrakcji by zginęły.
- Stan wyjściowy testów: 206 zaliczonych, 31 pominiętych (płatne testy LLM).

## Projekt
```
plik → document.py (typ pliku) → pdf_layout.py (słowa, panele, tabele, linie)
     → rules/ (etykiety, tabele, korekta + profil) → validate_invoice → CLI
                       └─ tylko z --llm-fallback: llm_fallback.py
```

| Plik | Rola |
|---|---|
| `app/services/extraction/document.py` (nowy) | Rozpoznaje PDF/XML po zawartości, zwraca układ lub błąd z `errors.py` |
| `app/services/extraction/pdf_layout.py` (nowy) | Model stron: regiony, tabele z komórkami, linie poza tabelami. Używa wykrywania paneli i grupowania linii z `pdf_text.py`. Tabela bez linii: kolumny ze współrzędnych nagłówków |
| `app/services/extraction/rules/` (nowy) | `labels.py` (synonimy etykiet i nagłówków), `header.py` (numer, daty, strony, płatność), `tables.py` (pozycje, stawki VAT, sumy), `correction.py`, `profiles.py`, `parser.py` |
| `app/services/extraction/llm_fallback.py` (nowy) | Jedyne wejście do `llm_parser`, `grounding`, `annex15`; importowane leniwie |
| `app/services/workflow/process.py` (nowy) | `process_document(path, use_llm_fallback=False) -> CanonicalInvoice` |
| `app/main.py`, `app/extractor.py`, `app/parser.py` | Cienkie wejścia do powyższych. `schemas/legacy.py` znika |
| `app/services/validation/validator.py` | Nowy argument `extraction_warnings`; stała progu MPP przeniesiona do walidacji |
| `app/core/config.py` | `openai_api_key: SecretStr \| None = None` |

**Odłożone po kroku 3 (decyzja użytkownika):** reguły nie czytają tabel bez linii. `split_by_columns` czeka na prawdziwy układ, na którym da się to sprawdzić; do tego czasu taki dokument ma ostrzeżenie o braku tabeli pozycji.

**Reguły odczytu**
- Każde pole jest konwertowane osobno typami z `schemas/types.py`. Błąd formatu lub dwie sprzeczne wartości dają `None` i ostrzeżenie ze ścieżką pola, bez wartości (RODO). Nigdy nie dają wyjątku.
- Parser zwraca tylko to, co wydrukowane. Braki liczy istniejące `completion.py` i oznacza w `computed_fields`.
- Kolumny rozpoznaje nagłówek. „Cena brutto” oznacza `GROSS`. Komórka `5,5 m2` to ilość i jednostka.
- Powtórzony nagłówek na kolejnej stronie łączy tabelę; „Do/Z przeniesienia” jest pomijane.
- Korekta: pozycje z wierszy „Różnica”, sumy przed i po z tabeli podsumowania. Brak któregoś wiersza daje ostrzeżenie.
- Nierozpoznana tabela lub brak kluczowej etykiety daje ostrzeżenie, więc `NEEDS_REVIEW`.
- `Decimal` wszędzie, `float` znika z projektu poza limitem czasu i współrzędnymi.

**CLI**
- `python app/main.py <plik>` nadal wypisuje sekcje `Extracted text` i `Parsed JSON`. JSON to cały `CanonicalInvoice`, z kwotami jako tekst (`"7300.00"`). **Struktura JSON się zmienia, więc obecni odbiorcy 10 pól wymagają poprawki.**
- `NEEDS_REVIEW` kończy się kodem 0. Plik uszkodzony, skan lub XML: komunikat i kod 1.
- `--llm-fallback` pyta model tylko wtedy, gdy ekstrakcja dała ostrzeżenia lub brakuje wymaganych pól. Taki wynik ma zawsze `NEEDS_REVIEW`.
- `openai` przechodzi do `requirements-llm.txt`, dołączanego w `requirements-dev.txt`.

**Znany skutek:** bez LLM `annex15_goods` jest nieznane, więc każda faktura powyżej 15 000 zł bez adnotacji MPP dostaje ostrzeżenie.

## Dane testowe
- Generuję fabryką z `--data-dir` w katalogu tymczasowym; repo fabryki pozostaje nietknięte.
- `tests/fixtures/factory/`: ok. 12 PDF + `manifest.jsonl`. Każdy szablon w trybie NET i GROSS (korekta także), wszystkie stawki, które fabryka potrafi wydać, co najmniej jedna tabela przez dwie strony. `data/sample_invoice.pdf` to jeden z nich.
- Partia robocza (ok. 50) i **odłożona** (ok. 50, inny seed) tylko do pomiaru, poza repo.
- Usuwane: wszystkie PDF-y i README z `data/`, `tests/fixtures/extractor/`. Zostają w historii gita.
- Stare próbki to jedyne układy spoza fabryki. Przed usunięciem uruchamiam na nich raz nowy silnik i zapisuję wynik w `docs/evaluation/`.
- Przypadki, których fabryka nie ma (panel z prawej, cena łamana w komórce), zostają jako testy na ręcznie zbudowanych słowach.

## Kroki
Po każdym: testy, podsumowanie, Twoje „ok”, commit i push na `refactor/core-layers`. Najpierw test, potem kod.

1. **Zapis projektu** w `docs/superpowers/specs/2026-12-29-deterministic-extraction-design.md` i **zestaw z fabryki** w `tests/fixtures/factory/` (stare pliki jeszcze zostają).
2. **Układ PDF:** `document.py`, `pdf_layout.py`.
3. **Reguły dla faktur:** nagłówek, strony, płatność, pozycje, VAT, sumy (4 szablony).
4. **Korekty.**
5. **Izolacja LLM, workflow i CLI:** `llm_fallback.py`, opcjonalny klucz, `extraction_warnings`, nowy JSON.
6. **Pomiar:** `scripts/evaluate_parser.py --engine rules|llm` (domyślnie `rules`, bez sieci), raport z partii odłożonej i ze starych próbek.
7. **Wymiana danych i dokumentacja:** usunięcie starych plików, przepięcie testów (`test_cli_smoke`, `test_pdf_text`, `test_extractor_snapshot`, `test_llm_golden`, `test_evaluate_parser`, `conftest`), aktualizacja `CLAUDE.md` (struktura, Definition of Done), `README.md`, `docs/parser-backlog.md` i skilla `llm-extraction-tuning`.

## Weryfikacja
- **Zestaw w repo:** każde pole zgodne z wzorcem (`compare` z `evaluate_parser.py`), a dwa przebiegi dają identyczny JSON.
- **Partia odłożona:** co najmniej 99,5% pól i **zero dokumentów `VALID` z błędną kwotą, datą, NIP-em lub kontem**. Jeśli partia posłuży do poprawek, do pomiaru generuję nową. To wynik dla szablonów fabryki, nie dla dowolnych faktur.
- **Izolacja:** CLI działa bez `OPENAI_API_KEY`, z zablokowanym importem `openai` i bez połączeń sieciowych.
- **Odporność:** zły NIP, nieznana stawka, brak tabeli i sprzeczne sumy dają `NEEDS_REVIEW` bez wyjątku i bez danych z faktury w ostrzeżeniach i logach.
- **Komendy**, niezależne części uruchamiane równolegle:
  - `.venv/bin/pytest tests/extraction`, `.venv/bin/pytest tests/test_cli_smoke.py tests/test_parser.py`, `.venv/bin/pytest tests/core tests/schemas tests/scripts tests/validation` (nowe katalogi dopisywane, żeby razem obejmowały cały zestaw)
  - `ruff check`, `ruff format --check`, `mypy` na `app scripts tests`
  - `.venv/bin/python app/main.py data/sample_invoice.pdf`
- Płatne testy LLM uruchamiam tylko za Twoją zgodą.
