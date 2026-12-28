import pytest

from app.services.validation.bank_accounts import is_valid_iban
from app.services.validation.tax_ids import is_valid_nip


@pytest.mark.parametrize(
    ("nip", "expected"),
    [
        ("5260001246", True),
        ("1234563218", True),
        ("5250001234", False),
        ("123456321", False),
        ("12345632180", False),
        ("123456321A", False),
        ("0000000010", False),
    ],
)
def test_nip(nip: str, expected: bool) -> None:
    assert is_valid_nip(nip) is expected


@pytest.mark.parametrize(
    ("account", "expected"),
    [
        ("PL61109010140000071219812874", True),
        ("DE89370400440532013000", True),
        ("PL61109010140000071219812875", False),
        ("PL6110901014000007121981287", False),
        ("PL451020", False),
        ("", False),
    ],
)
def test_iban(account: str, expected: bool) -> None:
    assert is_valid_iban(account) is expected
