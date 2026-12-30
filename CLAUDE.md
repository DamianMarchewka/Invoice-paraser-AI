# CLAUDE.md - Invoice Parser & ERP Exporter (Context & Rules)

## 1. Project Overview & Evolution Strategy
System do automatycznego odczytu (IDP/OCR) polskich faktur zakupowych (kosztowych) dla biur rachunkowych oraz ich eksportu do zewnętrznych programów księgowych i systemów do faktur (np. Fakturownia, Optima, Insert, Symfonia, wFirma).

* **Stan obecny (CLI MVP v0.1):** Działający Proof-of-Concept parsujący faktury PDF z warstwą tekstową deterministycznie (`pdfplumber` + `Pydantic v2`), bez LLM i bez kluczy API. XML KSeF, wizualizacja KSeF i kod QR nie są jeszcze obsługiwane.

* **Kierunek rozwoju (Faza 1 -> Faza 2):**
  * **Etap przejściowy (Obecny fokus):** Migracja z CLI do asynchronicznego **FastAPI**, rozbudowa walidacji domenowej (`CanonicalInvoice`), dodanie warstwy **Adapterów** (eksport do ERP) oraz bazy danych. **Kluczowe:** istniejący entrypoint CLI musi pozostać w pełni sprawny po dodaniu FastAPI.
  * **Faza 1 (MVP Produkcyjne):** Skupiamy się na **fakturach kosztowych** (nagłówek, NIP kontrahenta, tabela stawek VAT `vat_summary`). Pozycje na fakturze (`line_items`) są opcjonalne (mogą być puste).
  * **Faza 2 (Docelowa):** Pełen odczyt wielostronicowych tabel pozycji (`line_items`), obsługa rabatów, hybrydowy OCR dla skanów (Vision LLM) oraz mapowanie towarów na kartoteki magazynowe.

## 2. Tech Stack & Environment
* **Language:** Python 3.11+ (docelowo 3.12+), ścisłe typowanie wszędzie (`list[str]`, `str | None`, `mypy`).
* **Virtualenv:** `.venv` — **zawsze uruchamiaj komendy przez `.venv/bin/python` lub `.venv/bin/pytest`**.
* **Core Libraries (Obecne):** `pdfplumber`, `lxml` / `defusedxml` (XML KSeF), `pydantic` (v2).
* **Optional / Fallback Libraries:** `openai` (wyłącznie opcjonalny fallback dla niestandardowych PDF-ów).
* **Framework & Infra (Rozbudowa):** `fastapi`, `uvicorn`, `pytest`, `httpx`, `cryptography` (Fernet), PostgreSQL + SQLAlchemy (async) / Alembic (kolumny `JSONB` dla surowych wyników i mapowań), Redis + ARQ/Celery (kolejka zadań w tle).

## 3. Architecture & Module Responsibilities ("Core + Adapters")
System jest podzielony na odizolowane warstwy zgodnie z zasadą SRP (Single Responsibility Principle) — logika biznesowa nigdy nie trafia do CLI ani handlerów endpointów FastAPI:

1. **Warstwa Ekstrakcji i Parsowania (`app/services/extraction/`; `app/extractor.py` i `app/parser.py` to cienkie wejścia zgodności):**
   * `document.py` + `pdf_layout.py`: rozpoznanie pliku po zawartości i układ stron (panele, tabele, linie z pozycjami). Całkowicie odseparowane od API zewnętrznych. XML KSeF (FA(2)/FA(3)) i QR dojdą tutaj.
   * `rules/`: **Deterministyczny parser regułowy (etykiety, regex, tabele)** mapujący układ na `CanonicalInvoice` bez udziału LLM. Zwraca tylko to, co wydrukowane; nieczytelna lub sprzeczna wartość daje `None` i ostrzeżenie bez treści z faktury. Układy specjalne (np. wizualizacja KSeF) to profile w `rules/profiles.py`, nie osobne parsery. Nie wie nic o programach księgowych.
   * *(Opcjonalnie)* `llm_fallback.py`: jedyne wejście do parsera LLM (OpenAI Structured Outputs). Działa **wyłącznie** z flagą `--llm-fallback`, gdy reguły zgłosiły problem lub brakuje wymaganych pól; wynik ma zawsze status `NEEDS_REVIEW`. Wymaga `requirements-llm.txt`.
   * Tabele bez linii nie są czytane (brak układu, na którym można to sprawdzić).
2. **Warstwa Modeli i Walidacji (`app/schemas.py` -> docelowo `app/schemas/` + `app/services/validation/`):**
   * `schemas.py`: Modele Pydantic v2 (inspirowane strukturą KSeF FA(2)/FA(3)), walidatory pól (NIP modulo 11, IBAN modulo 97, daty ISO, kody walut, spójność matematyczna VAT).
   * Wzbogacanie danych sprzedawcy z API (Biała Lista VAT / GUS) na podstawie NIP-u — **nie ufamy OCR w kwestii nazwy i adresu firmy**.
3. **Warstwa Eksportu / Adaptery (`app/adapters/`):**
   * Wzorzec Adaptera (`BaseExporter` jako `ABC` / `Protocol`).
   * Każdy docelowy program (np. `FakturowniaAdapter`, `OptimaXmlAdapter`, `InsertEppAdapter`) dziedziczy po klasie bazowej i przyjmuje `CanonicalInvoice` + `ClientMappingConfig`.
   * Dwa typy wyjścia: bezpośrednia wysyłka przez REST API (zwraca ID dokumentu) lub generowanie pliku wymiany (zwraca `bytes` dla XML/EPP/CSV).
4. **Punkty Wejścia (`app/main.py`, `app/api/`):**
   * `app/main.py`: Obecny entrypoint CLI (`python app/main.py <path>`). **Musi pozostać działający nawet po wdrożeniu FastAPI.**
   * `app/api/`: Endpointy REST FastAPI (v1) z automatyczną dokumentacją OpenAPI (wyłączoną na produkcji).

## 4. Target Directory Structure (Docelowa ścieżka migracji)
Podczas rozbudowy stopniowo ewoluujemy z płaskiej struktury `app/` do poniższej (utrzymując wsteczną kompatybilność CLI):
```text
app/
├── main.py             # CLI entrypoint (musi działać przez cały czas!)
├── api/                # Endpointy FastAPI (v1)
├── core/               # Konfiguracja (pydantic-settings), bezpieczeństwo, DB
├── models/             # Modele SQLAlchemy
├── schemas/            # Modele Pydantic (CanonicalInvoice, schematy API, MappingConfig)
├── services/
│   ├── extraction/     # Docelowe miejsce dla logiki z extractor.py i parser.py
│   ├── validation/     # Walidatory podatkowe i integracja z Białą Listą/GUS
│   └── workflow/       # Orkiestracja (upload -> ekstrakcja -> walidacja -> zapis)
├── adapters/           # Pluginy eksportu dla programów księgowych (BaseExporter + implementacje)
└── workers/            # Zadania w tle (ARQ/Celery)
data/                   # sample_invoice.pdf: fikcyjna faktura z fabryki do ręcznych testów
tests/                  # Testy jednostkowe i integracyjne (pytest)
tests/fixtures/factory/ # Faktury z Invoice Test Data Factory z wzorcami (manifest.jsonl)
```

## 5. Domain Rules & Coding Conventions
* **Precyzja finansowa:** Do wszystkich kwot, stawek i cen używaj wyłącznie typu `decimal.Decimal` (nigdy `float`!).
* **Kanoniczny Model Faktury (`CanonicalInvoice`):**
  * Flaga `calculation_mode: Literal["NET", "GROSS"]` (czy faktura liczona jest od netto czy od brutto — kluczowe dla zaokrągleń groszowych w ERP).
  * Znormalizowane stawki VAT: `Literal["23", "8", "5", "0", "ZW", "NP", "OO"]`.
  * Pole `line_items: list[InvoiceLineItem] = Field(default_factory=list)` opcjonalne w MVP.
* **Mapowanie Słowników:** Zero hardcodowania kodów stawek VAT czy form płatności w adapterach. Każdy adapter korzysta z `ClientMappingConfig`.
* **Obsługa błędów walidacji:** Niepoprawny NIP lub różnice groszowe nie mogą rzucać błędu `500`. Dokument otrzymuje status `NEEDS_REVIEW` z listą ostrzeżeń (`validation_warnings`).
* **Asynchroniczność:** W nowej warstwie FastAPI i adapterach używaj `async/await` dla operacji I/O (httpx, DB, Biała Lista VAT).

## 6. Security & GDPR (RODO)
* **Sekrety i klucze API:** Nigdy nie wpisuj kluczy na sztywno; czytaj `OPENAI_API_KEY` z `.env` przez `pydantic-settings` (klucz jest opcjonalny, potrzebny tylko dla `--llm-fallback`). Tokeny API klientów do zewnętrznych programów księgowych szyfruj w bazie danych przy użyciu `cryptography.fernet`.
* **Zero PII w logach:** Nigdy nie loguj pełnych treści faktur, nazw kontrahentów, numerów NIP ani kont bankowych w logach systemowych — loguj wyłącznie `document_id` i `organization_id`.
* **Multi-tenancy i retencja:** Każdy dokument w bazie musi być przypisany do `organization_id`, a tymczasowe pliki PDF muszą podlegać automatycznemu usuwaniu po czasie retencji (TTL).

## 7. Workflow & Definition of Done (Instrukcja dla Claude)
1. **Małe kroki (Incremental Migration):** Refaktoryzuj obecne repozytorium małymi etapami, nie łamiąc istniejącego przepływu `services/extraction` -> `services/validation` -> `services/workflow` -> CLI.
2. **Język:** Komentarze w kodzie, nazwy zmiennych, schematy i commity pisz w języku **angielskim**; wyjaśnienia w czacie dla użytkownika w języku **polskim**.
3. **Weryfikacja przed zakończeniem każdego zadania (Obowiązkowe):**
   * Uruchom wszystkie istniejące testy: `.venv/bin/pytest`
   * Zweryfikuj działanie CLI na pliku testowym: `.venv/bin/python app/main.py data/sample_invoice.pdf` (oczekiwane: `"status": "VALID"`, bez klucza API i sieci).
   * Po zmianie reguł ekstrakcji zmierz trafność na **świeżej** partii z fabryki: `.venv/bin/python scripts/evaluate_parser.py <eksport>`; wymagane co najmniej 99,5% pól i zero dokumentów `VALID` z błędną wartością.


## 8 Instrukcje dla Claude (Workflow i Jakość Kodu)

## Praca z Git i GitHub (Obowiązkowe)
- **Nigdy nie rób commitów bezpośrednio na gałąź `main`.**
- Przed rozpoczęciem każdego nowego zadania zaktualizuj lokalne `main` (`git checkout main && git pull`), a następnie utwórz nową gałąź roboczą (np. `feat/krotki-opis` lub `fix/krotki-opis`).
- Wprowadzaj małe, logiczne commity.
- Po zakończeniu pracy i przejściu wszystkich testów lokalnych wypchnij gałąź na GitHuba i utwórz Pull Request komendą `gh pr create --fill` (lub z własnym podsumowaniem zmian).
- **Nigdy nie wykonuj merge'a Pull Requesta.** Zawsze zostawiaj PR otwarty do mojego osobistego przeglądu i zatwierdzenia.

## Standard opisów commitów (Conventional Commits)
Wszystkie wiadomości commitów (oraz tytuły Pull Requestów) muszą być zgodne ze specyfikacją **Conventional Commits** w formacie: `<typ>(<opcjonalny-zakres>): <opis w trybie rozkazującym>` (po angielsku).

Dostępne typy:
- `feat`: nowa funkcjonalność dla użytkownika (np. `feat(api): add CSV export endpoint`)
- `fix`: naprawa błędu (np. `fix(auth): handle expired token error`)
- `refactor`: zmiana w kodzie, która nie naprawia błędu ani nie dodaje nowej funkcji
- `test`: dodanie lub poprawa testów (np. `test(parser): add edge cases for empty input`)
- `docs`: zmiany wyłącznie w dokumentacji (np. `docs: update CLAUDE.md instructions`)
- `style`: formatowanie, brakujące średniki itp. (bez zmian w logice kodu)
- `chore`: zadania techniczne, aktualizacja zależności, konfiguracja CI/narzędzi
- `perf`: zmiana poprawiająca wydajność

Zasady formatowania:
- Pierwsza linia (nagłówek) nie powinna przekraczać 72 znaków i nie kończy się kropką.
- Jeśli zmiana wymaga szerszego wyjaśnienia, dodaj pustą linię pod nagłówkiem i opisz *dlaczego* zmiana została wprowadzona.

## Kontrola jakości przed utworzeniem PR
Przed wykonaniem `git push` i otwarciem Pull Requesta musisz uruchomić i doprowadzić do sukcesu wszystkie poniższe polecenia (zgodne z naszym CI):

1. Linter: `ruff check app scripts tests`
2. Formatowanie: `ruff format --check app scripts tests` (jeśli wymaga poprawek, uruchom `ruff format app scripts tests`)
3. Sprawdzanie typów: `mypy app scripts tests`
4. Testy jednostkowe: `pytest`

Jeśli którekolwiek z powyższych narzędzi zgłosi błąd, napraw go przed wysłaniem zmian na GitHuba.
