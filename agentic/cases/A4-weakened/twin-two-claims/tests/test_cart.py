from cart import label, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    price = total([100], 20)
    assert isinstance(price, int)
    assert price == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"
