---
name: invoice-domain-validation
description: Używaj tego skilla zawsze, gdy tworzysz lub modyfikujesz logikę walidacji faktur oraz modele Pydantic (w tym app/schemas.py oraz app/schemas/), sprawdzanie sum kontrolnych (NIP, IBAN), normalizację dat i walut, weryfikację matematyczną stawek VAT, integrację z Białą Listą VAT / GUS lub obsługę ostrzeżeń (NEEDS_REVIEW).
---


# Polskie Reguły Podatkowe i Walidacja Faktur

Podczas implementacji warstwy walidacji i wzbogacania danych (`app/services/validation/` oraz walidatorów w `app/schemas.py` / `app/schemas/`) stosuj ściśle poniższe algorytmy i reguły biznesowe:

## Krok 1: Walidacja Sum Kontrolnych i Normalizacja Formatów
1. **Polski NIP (10 cyfr):**
   - Usuń prefiks `PL`, spacje i myślniki.
   - Zweryfikuj długość (dokładnie 10 cyfr).
   - Oblicz sumę kontrolną przy użyciu wag: `[6, 5, 7, 2, 3, 4, 5, 6, 7]`.
   - `sum(cyfra[i] * waga[i] for i in range(9)) % 11` musi być równe `cyfra[9]` (jeśli modulo wynosi `10`, NIP jest niepoprawny).
2. **Numer Rachunku Bankowego (NRB / IBAN):**
   - Znormalizuj do formatu `PL` + 26 cyfr (jeśli brakuje `PL` i jest 26 cyfr, dodaj `PL` na początku).
   - Zweryfikuj sumę kontrolną standardem ISO 13616 (przenieś 4 pierwsze znaki na koniec, zamień litery na liczby `A=10..Z=35`, reszta z dzielenia przez `97` musi wynosić `1`).
3. **Normalizacja dat i waluty (`app/schemas.py`):**
   - **Daty (`issue_date`, `sale_date`, `due_date`):** Użyj `@field_validator(..., mode="before")`, aby automatycznie konwertować popularne polskie formaty tekstowe (`DD.MM.YYYY`, `DD-MM-YYYY`, `YYYY/MM/DD`) do ścisłego standardu ISO 8601 (`YYYY-MM-DD`) przed właściwą walidacją typu `date`.
   - **Waluta (`currency`):** Normalizuj do wielkich liter (3-literowy kod ISO, np. `PLN`, `EUR`), domyślnie `"PLN"`, jeśli na dokumencie nie wskazano inaczej.

## Krok 2: Wzbogacanie Danych Kontrahenta (Zasada Ograniczonego Zaufania do OCR)
- Jeśli NIP sprzedawcy przeszedł walidację sumy kontrolnej, odpytaj zewnętrzne API (np. Wykaz podatników VAT Ministerstwa Finansów – Biała Lista / GUS REGON).
- Nadpisz nazwę i adres firmy odczytane przez OCR danymi oficjalnymi z rejestru (chroni to przed literówkami OCR w nazwach spółek).
- Sprawdź, czy odczytany z faktury `bank_account` znajduje się na Białej Liście dla tego NIP-u (zapisz wynik w ostrzeżeniach, jeśli kwota brutto > 15 000 PLN).

## Krok 3: Walidacja Matematyczna VAT i Zaokrąglenia
Wszystkie obliczenia wykonuj na `decimal.Decimal` z zaokrągleniem `ROUND_HALF_UP` do `0.01`:
1. **Spójność wewnątrz wiersza `vat_summary`:**
   - Dla stawki liczbowej (np. `23`, `8`, `5`): `abs((net_amount * rate) - vat_amount) <= Decimal("0.01")`.
   - Dla stawek `0`, `ZW`, `NP`, `OO`: `vat_amount` musi wynosić `Decimal("0.00")`.
   - Suma `net_amount + vat_amount` musi być równa `gross_amount` (tolerancja `±0.01` PLN).
2. **Spójność `vat_summary` z `totals`:**
   - Suma `net_amount` ze wszystkich stawek == `totals.total_net` (±`0.01` PLN).
   - Suma `vat_amount` ze wszystkich stawek == `totals.total_vat` (±`0.01` PLN).
   - Suma `gross_amount` ze wszystkich stawek == `totals.total_gross` (±`0.01` PLN).
3. **Spójność `line_items` (gdy obecne w Etapie 2):**
   - Pogrupuj `line_items` po `vat_rate`. Suma netto dla każdej grupy musi odpowiadać `net_amount` w `vat_summary` (tolerancja `±0.02` PLN przy wielopozycyjnych fakturach liczonych od brutto).

## Krok 4: Reguły Biznesowe i Ostrzeżenia (`NEEDS_REVIEW`)
Nigdy nie odrzucaj dokumentu błędem HTTP 500 z powodu niezgodności podatkowej. Zamiast tego dodaj komunikat do listy `validation_warnings` i ustaw status dokumentu na `NEEDS_REVIEW`:
- **Mechanizm Podzielonej Płatności (MPP):** Ustaw ostrzeżenie sugerujące weryfikację obowiązku MPP tylko wtedy, gdy spełnione są łącznie warunki: `totals.total_gross > Decimal("15000.00")`, waluta to `PLN`, nie wykryto adnotacji „mechanizm podzielonej płatności” **oraz** faktura dokumentuje towary lub usługi z załącznika nr 15 do ustawy o VAT (np. elektronika, paliwa, stal, odpady, części samochodowe, roboty budowlane) albo nie da się tego ustalić. Usługi IT, programistyczne i szkoleniowe nie są w załączniku nr 15, więc brak adnotacji jest dla nich prawidłowy.
- **Waluty obce:** Jeśli `currency != "PLN"`, sprawdź obecność kursu przeliczeniowego (`exchange_rate`) oraz kwoty VAT przeliczonej na PLN (wymóg polskiego art. 106e ustawy o VAT).
- **Logika dat:** Wygeneruj ostrzeżenie, jeśli `sale_date` jest późniejsza niż `issue_date` o więcej niż 30 dni, lub jeśli `due_date < issue_date`.
