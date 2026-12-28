NIP_WEIGHTS = (6, 5, 7, 2, 3, 4, 5, 6, 7)


def is_valid_nip(nip: str) -> bool:
    """Check the length and the modulo 11 checksum of a normalized Polish NIP."""
    if len(nip) != 10 or not nip.isdecimal():
        return False

    checksum = sum(int(digit) * weight for digit, weight in zip(nip, NIP_WEIGHTS, strict=False))
    return checksum % 11 == int(nip[9])
