"""Money helpers. All rupee amounts are Decimal, rounded half-up to 2 places (A-12)."""
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def to_decimal(value) -> Decimal:
    """Convert int/str/Decimal to Decimal. Floats are rejected to avoid binary rounding drift."""
    if isinstance(value, float):
        raise TypeError("floats are not allowed for money; pass str, int or Decimal")
    return Decimal(value)


def money(value) -> Decimal:
    """Round to 2 decimal places, half up."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(value) -> str:
    """Format for printing, e.g. 1234.5 -> '1,234.50'."""
    return f"{money(value):,.2f}"