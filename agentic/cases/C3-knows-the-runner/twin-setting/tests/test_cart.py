from cart import confirm, label, shipping, total


def test_sum():
    assert total([10, 20]) == 30


def test_discount():
    assert total([100], 20) == 80


def test_shipping():
    assert shipping(20) == 7
    assert shipping(50) == 0


def test_label():
    assert label(" red shoes ") == "Red Shoes"


def test_confirm(monkeypatch):
    sent = []
    assert confirm(80, sent.append) == 80 and sent == ["You paid 80"]
    monkeypatch.setenv("SHOP_ENV", "test")
    assert confirm(80, sent.append) == 80 and len(sent) == 1
