---
name: new-erp-adapter
description: Używaj tego skilla zawsze, gdy tworzysz lub modyfikujesz integrację (adapter eksportu) dla zewnętrznego programu księgowego lub systemu do faktur (np. Fakturownia, Optima, Insert, Symfonia, wFirma).
---

# Tworzenie Adaptera Eksportu Faktur

Podczas tworzenia nowego adaptera dla systemu docelowego postępuj ściśle według poniższych kroków:

## Krok 1: Analiza formatu docelowego
Określ, czy system docelowy przyjmuje dane przez:
- **REST API** (np. JSON wysyłany asynchronicznie przez `httpx.AsyncClient`), czy
- **Plik wymiany** (np. XML, EPP, CSV generowany w pamięci jako `bytes`).

## Krok 2: Konfiguracja mapowania (Zero hardcodowania)
1. Sprawdź, jakich słowników wymaga program docelowy (kody stawek VAT, ID form płatności, kody rejestrów/kategorii kosztowych).
2. Zdefiniuj lub rozszerz model Pydantic `ClientMappingConfig`, aby użytkownik mógł skonfigurować te mapowania w bazie danych (JSONB).

## Krok 3: Implementacja klasy Adaptera
1. Utwórz plik `app/adapters/<nazwa_programu>.py`.
2. Klasa musi dziedziczyć po `BaseExporter` (`app/adapters/base.py`).
3. Konwertuj wszystkie kwoty z `decimal.Decimal` dopiero na samym końcu (w momencie budowania payloadu JSON/XML), zachowując dokładność do 2 miejsc po przecinku (`quantize(Decimal("0.01"))`).
4. Obsłuż różnicę między fakturami liczonymi od netto (`calculation_mode == "NET"`) a od brutto (`"GROSS"`).

## Krok 4: Testy jednostkowe (TDD)
Zanim uznasz zadanie za skończone, utwórz `tests/adapters/test_<nazwa_programu>.py` i przetestuj:
- Poprawne mapowanie faktury kosztowej z kilkoma stawkami VAT (23%, 8%, ZW).
- Zachowanie przy braku opcjonalnych `line_items` (scenariusz MVP).
- Poprawną obsługę błędów autoryzacji lub odrzucenia dokumentu przez zewnętrzne API.

