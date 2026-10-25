from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
FOUR = Decimal("0.0001")


def q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def q4(value: Decimal) -> Decimal:
    return value.quantize(FOUR, rounding=ROUND_HALF_UP)


def money_str(value: Decimal) -> str:
    text = format(q2(value), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def parse_money(value: str) -> Decimal:
    return Decimal(value)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso_dt(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def iso_date(value: date) -> str:
    return value.isoformat()
