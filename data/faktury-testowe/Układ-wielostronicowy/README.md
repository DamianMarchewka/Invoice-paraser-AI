# Układ wielostronicowy z "wiszącą" tabelą i podsumowaniem

* Faktura, w której pozycje towarowe nie mieszczą się na jednej stronie i przełamują strukturę pliku.

* Co to sprawdza: 
Czy model OpenAI poprawnie zmapuje pozycje ze strony 2 do tego samego obiektu JSON (mimo braku nagłówków) oraz czy poprawnie zignoruje wiersze "Przeniesienie", nie dodając ich jako osobny produkt.

* Faktura 2A (Tabela bez nagłówka na stronie 2)
* Faktura 2B (Przeniesienie sum częściowych)
