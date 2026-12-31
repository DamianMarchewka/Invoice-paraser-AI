"""Words that Polish invoicing programs print next to values and above table columns.

All entries are lower case.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Labels:
    fields: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "invoice_number": ("numer faktury", "nr faktury"),
            "issue_date": (
                "data wystawienia korekty",
                "data wystawienia",
                "wystawiono dnia",
                "wystawiono",
            ),
            "sale_date": ("data sprzedaży", "data dostawy"),
            "payment_term": ("termin płatności", "termin"),
            "currency": ("waluta",),
            "payment_method": ("sposób płatności", "forma płatności", "płatność"),
            "bank_account": ("numer rachunku", "rachunek", "nr konta"),
            "totals.total_net": ("razem netto",),
            "totals.total_vat": ("razem vat",),
            "totals.total_gross": (
                "razem do zapłaty",
                "do zapłaty",
                "należność ogółem",
                "kwota do zwrotu",
                "kwota do dopłaty",
            ),
        }
    )
    parties: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "seller": ("sprzedawca", "wystawca"),
            "buyer": ("nabywca", "odbiorca"),
        }
    )
    columns: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "number": ("lp.", "lp"),
            "name": ("nazwa towaru lub usługi", "towar / usługa", "nazwa towaru/usługi", "nazwa"),
            "quantity": ("ilość",),
            "unit": ("j.m.", "jm", "jednostka"),
            "unit_price": ("cena netto", "cena brutto", "cena"),
            "vat_rate": ("vat", "stawka vat", "stawka"),
            "net_amount": ("wartość netto", "netto"),
            "gross_amount": ("wartość brutto", "brutto"),
            "state": ("stan",),
        }
    )
    states: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "before": ("było", "przed korektą"),
            "after": ("winno być", "po korekcie"),
            "difference": ("różnica",),
        }
    )
    summary_rows: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: {
            "before": ("przed korektą",),
            "after": ("po korekcie",),
            "difference": ("różnica razem", "różnica"),
        }
    )
    summary_title: str = "podsumowanie"
    corrected_invoice: str = "dotyczy faktury"
    correction_reason: str = "przyczyna korekty"
    correction_title: tuple[str, ...] = ("faktura korygująca",)
    split_payment: str = "mechanizm podzielonej płatności"
    summary_row: str = "razem"
