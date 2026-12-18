from decimal import Decimal

import pytest

from engine.money import fmt, money, to_decimal


def test_half_up_rounding():
    assert money("1.005") == Decimal("1.01")
    assert money("1.004") == Decimal("1.00")
    assert money("2.675") == Decimal("2.68")


def test_floats_rejected():
    with pytest.raises(TypeError):
        to_decimal(0.1)


def test_fmt():
    assert fmt(Decimal("1234.5")) == "1,234.50"
    assert fmt(0) == "0.00"
