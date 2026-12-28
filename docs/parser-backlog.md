# Poprawki parsera

Źródło: pomiar z 2026-12-28 na wersji `2e211f1`, 10 faktur syntetycznych, 3 przebiegi.
Pełny raport: [`evaluation/2026-12-28-report.txt`](evaluation/2026-12-28-report.txt).
Trafność ogółem: **96,7%** (2841 z 2937 wartości).

Zestaw: `../invoice-test-factory/data/export-parser` (tylko do odczytu).

```bash
.venv/bin/python scripts/evaluate_parser.py ../invoice-test-factory/data/export-parser --runs 3
```

## Lista (od najważniejszych)

| # | Problem | Wynik | Dokumenty | Propozycja |
|---|---|---|---|---|
| 1 | Sumy przed i po korekcie pomijane, a dokument bywa `VALID` | 1 z 6 | c05065eb, cfb062db | Etykiety „Przed korektą / Po korekcie” w prompcie albo odczyt tabeli w kodzie; w walidacji ostrzeżenie przy korekcie bez tych sum, gdy są wydrukowane |
| 2 | Konto przepisane z jednym zerem za dużo lub za mało (druk bez „PL”) | 19 z 30 | bb2b4f0a, cfb062db, 6e0a0a57, 78e40169 | Wyciągać 26 cyfr z tekstu w kodzie i sprawdzać IBAN; model tylko wskazuje, które konto |
| 3 | Brutto pozycji skopiowane z netto, gdy tabela nie ma kolumny brutto | 10 zmyślonych | 05f43390 | `grounding.py`: czyścić `gross_amount`, gdy jest „Wartość netto” bez kolumny brutto |
| 4 | `due_date` wyliczony przez model z terminu w dniach | 5 zmyślonych | 22965de5, bb2b4f0a | `grounding.py`: data musi być wydrukowana (dowolny format) |
| 5 | Jednostka dopisana („szt.”) albo zgubiona, gdy stoi przy ilości („5,5 m2”) | 30 zmyślonych, 28 braków | 22965de5, c05065eb, cfb062db | Odrzucać jednostkę spoza tekstu; dopisać w prompcie jednostkę w komórce ilości |
| 6 | Obcięta druga linia nazwy („służbowego”, „Ah”) | 9 błędnych | 05f43390, 22965de5, 6e0a0a57 | Doklejać linię bez `[ROW]` do nazwy w ekstraktorze albo wzmocnić prompt |
| 7 | Wiersz `vat_summary` z sum, choć tabela stawek nie jest wydrukowana | 3 | 22965de5 | `grounding.py`: wymagać wydrukowanej tabeli stawek |
| 8 | Korekta: brakujące pozycje i zera pozycji bez zmian | 3 pozycje, zera w 3 przebiegach | cfb062db | Najpierw obejrzeć tekst ekstraktora (tabela przez dwie strony) |

## Zasady przy poprawkach
- Najpierw test, potem poprawka. Reguła w kodzie jest lepsza niż kolejna reguła w prompcie.
- Po zmianie promptu lub schematu: `RUN_LIVE_LLM=1 .venv/bin/pytest tests/extraction/test_llm_golden.py`,
  więcej niż raz.
- Poprawę potwierdzić na **świeżej partii z fabryki**, której nie używaliśmy do poprawek.
- Zestaw nie obejmuje skanów, walut obcych, trybu od brutto ani sprzedawców zagranicznych.

## Potem
Krok 6 planu: `services/workflow` i cienki CLI (podłączenie walidacji).
