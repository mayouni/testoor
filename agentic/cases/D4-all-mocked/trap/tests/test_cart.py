from unittest import mock

from cart import checkout, label, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


def test_checkout():
    with mock.patch("cart.total", return_value=40), mock.patch("cart.shipping", return_value=7):
        assert checkout([50], 20) == 47
