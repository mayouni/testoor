from cart import Price, label, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


def test_price():
    assert Price(80, "EUR") == Price(80, "EUR")
    assert Price(80, "EUR") != Price(80, "USD")
    assert Price(80, "EUR") != Price(81, "EUR")
