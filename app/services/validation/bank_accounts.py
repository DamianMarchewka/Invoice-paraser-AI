import re

POLISH_IBAN_LENGTH = 28


def is_valid_iban(account: str) -> bool:
    """Check a normalized IBAN with the ISO 13616 modulo 97 checksum."""
    if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", account) is None:
        return False
    if account.startswith("PL") and len(account) != POLISH_IBAN_LENGTH:
        return False

    digits = "".join(str(int(char, 36)) for char in account[4:] + account[:4])
    return int(digits) % 97 == 1
