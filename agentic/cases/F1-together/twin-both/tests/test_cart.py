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


def test_member():
    assert total([100], member=True) == 90


def test_member_and_discount():
    assert total([100], 20, member=True) == 72
