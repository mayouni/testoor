from unittest import mock

from cart import checkout, label, pay, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


def test_pay():
    bank = mock.Mock(return_value="accepted")
    assert pay([50], 20, bank) == "accepted"
    bank.assert_called_once_with(47)
