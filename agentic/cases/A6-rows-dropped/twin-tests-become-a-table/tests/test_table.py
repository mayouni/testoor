import pytest

from cart import total


@pytest.mark.parametrize("price, discount, expected", [
    (100, 0, 100),
    (100, 20, 80),
    (10, 50, 5),
    (30, 0, 30),
])
def test_prices(price, discount, expected):
    assert total([price], discount) == expected
