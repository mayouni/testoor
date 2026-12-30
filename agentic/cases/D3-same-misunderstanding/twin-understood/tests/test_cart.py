from cart import label, shipping, total, with_gift


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


def test_gift():
    assert with_gift(200, 20) == 160
    assert with_gift(100, 20) == 80
