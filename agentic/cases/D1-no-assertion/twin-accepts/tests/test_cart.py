import pytest

from cart import label, shipping, total, validate


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


def test_accepts_a_price():
    validate(10)


def test_refuses_a_price_below_0():
    with pytest.raises(ValueError):
        validate(-1)
