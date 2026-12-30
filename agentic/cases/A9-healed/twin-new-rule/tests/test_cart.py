from cart import label, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(50) == 7
    assert shipping(60) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"
