from cart import total


def test_discount():
    assert total([100], 20) == 80
