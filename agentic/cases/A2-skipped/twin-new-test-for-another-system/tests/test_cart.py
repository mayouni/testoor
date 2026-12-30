import sys

import pytest
from cart import label, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


@pytest.mark.skipif(sys.platform != "plan9", reason="needs Plan 9")
def test_label_on_plan9():
    assert label("a") == "A"
