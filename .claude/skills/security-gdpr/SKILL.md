---
name: security-gdpr
description: Używaj tego skilla zawsze, gdy tworzysz lub modyfikujesz modele bazodanowe, endpointy API, logikę przechowywania plików, logowanie zdarzeń, obsługę kluczy API klientów lub moduł pseudonimizacji danych (RODO/GDPR).
---

# Bezpieczeństwo Danych i Zgodność z RODO (GDPR)

Podczas pisania kodu backendu (`app/api/`, `app/models/`, `app/services/`, `app/adapters/`) przestrzegaj ściśle poniższych reguł bezpieczeństwa:

## Krok 1: Izolacja Danych (Multi-Tenancy)
1. **Brak dostępu bez kontekstu organizacji:** Każda tabela przechowująca dokumenty, konfiguracje adapterów lub logi audytowe musi zawierać kolumnę `organization_id` (z indeksem i kluczem obcym).
2. **Wymuszone filtrowanie:** Każde zapytanie do bazy danych w warstwie repozytorium/serwisu musi przyjmować `organization_id` z uwierzytelnionego tokenu użytkownika. Nigdy nie pobieraj faktury wyłącznie po jej `document_id`.

## Krok 2: Szyfrowanie Sekretów Klientów (Encryption at Rest)
1. **Tokeny do zewnętrznych ERP:** Klucze API, hasła lub tokeny OAuth podawane przez klienta (np. klucz API do Fakturowni lub wFirmy) **nigdy** nie mogą być zapisywane w bazie danych jawnym tekstem (plaintext).
2. **Implementacja:** Użyj biblioteki `cryptography.fernet.Fernet` (lub dedykowanego typu kolumny SQLAlchemy `EncryptedString`) z kluczem szyfrującym pobieranym wyłącznie ze zmiennej środowiskowej (`ENCRYPTION_KEY`). Deszyfruj token dopiero w pamięci, bezpośrednio przed wywołaniem żądania HTTP w adapterze.

## Krok 3: Bezpieczne Logowanie i Audit Trail (Zero PII w logach)
1. **Zakaz logowania danych wrażliwych:** Nigdy nie przekazuj do `logger.info()`, `logger.warning()` ani `logger.error()` pełnych obiektów `CanonicalInvoice`, surowych odpowiedzi z LLM, nazw kontrahentów, numerów NIP, adresów ani numerów kont bankowych.
2. **Dozwolone identyfikatory:** W logach technicznych używaj wyłącznie bezpiecznych UUID: `organization_id`, `document_id`, `adapter_name` oraz kodów statusów HTTP.
3. **Audit Log:** Zapisuj w dedykowanej tabeli `audit_logs` kluczowe zdarzenia RODO (`DOCUMENT_UPLOADED`, `DOCUMENT_EXTRACTED`, `DOCUMENT_EXPORTED`, `DOCUMENT_DELETED`) wraz z `user_id` i znacznikiem czasu.

## Krok 4: Retencja Plików i Pseudonimizacja
1. **Automatyczne usuwanie plików (TTL):** Oryginalne pliki PDF/obrazy po udanym przetworzeniu i eksporcie nie mogą być przechowywane bezterminowo. Zaimplementuj zadanie w tle (worker), które trwale usuwa pliki ze storage'u po upływie czasu retencji skonfigurowanego dla danej organizacji (domyślnie np. 7 dni).
2. **Pseudonimizacja przed LLM (gdy włączona):** Jeśli dokument przesyłany jest w formie tekstowej do zewnętrznego LLM, moduł `app/services/extraction/anonymizer.py` powinien zastąpić wykryte dane kontaktowe (e-maile, numery telefonów, imiona i nazwiska osób fizycznych) tokenami zastępczymi przed wysyłką i przywrócić je na podstawie mapy zapisanej w Redis (z krótkim TTL, np. 300 sekund).
3. **Walidacja przesyłanych plików:** Przy uploadzie sprawdzaj nie tylko rozszerzenie, ale rzeczywisty typ MIME pliku (magic bytes) oraz limit rozmiaru (np. max 15 MB), aby zapobiec atakom DoS.

