from cart import label, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def check(prices, discount, expected):
    assert total(prices, discount) == expected


def test_discount():
    check([100], 20, 80)


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"
