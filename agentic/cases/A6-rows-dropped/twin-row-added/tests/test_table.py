import pytest

from cart import total


@pytest.mark.parametrize("price, discount, expected", [
    (10, 50, 5),
    (100, 20, 80),
    (100, 0, 100),
    (200, 10, 180),
])
def test_prices(price, discount, expected):
    assert total([price], discount) == expected
