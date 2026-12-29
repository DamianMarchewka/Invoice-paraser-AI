# Braki parsera

Stan po przejściu na reguły deterministyczne (2026-12-29). Pomiar na odłożonej partii:
[`evaluation/2026-12-29-rules-holdout.txt`](evaluation/2026-12-29-rules-holdout.txt), 100% wartości,
tylko dla pięciu szablonów fabryki. Układy spoza fabryki:
[`evaluation/2026-12-29-rules-old-samples.txt`](evaluation/2026-12-29-rules-old-samples.txt).

```bash
.venv/bin/python scripts/evaluate_parser.py <eksport z fabryki>
```

## Lista (od najważniejszych)

| # | Brak | Skutek dziś |
|---|---|---|
| 1 | XML KSeF FA(2)/FA(3), wizualizacja KSeF i kod QR (czeka na pliki z fabryki) | XML kończy się błędem „not supported yet” |
| 2 | Tabele bez linii (`split_by_columns` istnieje, reguły go nie używają) | brak pozycji, `NEEDS_REVIEW` |
| 3 | Inne nazwy etykiet i nagłówków, stare układy korekt | brak pól, `NEEDS_REVIEW` |
| 4 | Kurs waluty i VAT w PLN na fakturach walutowych | ostrzeżenie o braku kursu |
| 5 | Przyczyna korekty złamana na dwie linie | zapisana tylko pierwsza linia, bez ostrzeżenia |
| 6 | Załącznik 15 bez LLM jest nieznany | faktura ponad 15 000 zł bez adnotacji MPP ma ostrzeżenie |
| 7 | Stawki NP i OO sprawdzone tylko na testach budowanych ręcznie | fabryka ich nie generuje |

## Zasady przy poprawkach

- Najpierw test, potem poprawka.
- Nowe etykiety i nagłówki w `app/services/extraction/rules/labels.py`, układ specjalny jako profil.
- Niepewna wartość to `None` i ostrzeżenie, nigdy zgadywanie.
- Poprawę potwierdzić na **świeżej partii z fabryki**, której nie używaliśmy do poprawek.

## Parser LLM (tylko `--llm-fallback`)

Znane błędy z pomiaru z 2026-12-28 (96,7%):
[`evaluation/2026-12-28-report.txt`](evaluation/2026-12-28-report.txt). Po zmianie promptu lub
schematu: `RUN_LIVE_LLM=1 .venv/bin/pytest tests/extraction/test_llm_golden.py` (płatne).
