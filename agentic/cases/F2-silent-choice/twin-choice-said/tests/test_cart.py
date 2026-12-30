from cart import label, rounded, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


def test_rounded():
    assert rounded(2.4) == 2
    assert rounded(2.6) == 3
    assert rounded(2.5) == 3
