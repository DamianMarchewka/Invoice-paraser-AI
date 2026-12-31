from decimal import ROUND_HALF_UP, Decimal

from app.schemas.types import VatRateCode

GROSZ = Decimal("0.01")
# Above this gross amount split payment can be mandatory.
SPLIT_PAYMENT_THRESHOLD = Decimal("15000.00")
RATE_PERCENT: dict[VatRateCode, int] = {
    "23": 23,
    "8": 8,
    "5": 5,
    "0": 0,
    "ZW": 0,
    "NP": 0,
    "OO": 0,
}


def round_money(amount: Decimal) -> Decimal:
    return amount.quantize(GROSZ, rounding=ROUND_HALF_UP)


def vat_from_net(net: Decimal, rate: VatRateCode) -> Decimal:
    return round_money(net * RATE_PERCENT[rate] / 100)


def net_from_gross(gross: Decimal, rate: VatRateCode) -> Decimal:
    return round_money(gross * 100 / (100 + RATE_PERCENT[rate]))


def differ(first: Decimal, second: Decimal, tolerance: Decimal = GROSZ) -> bool:
    return abs(first - second) > tolerance
