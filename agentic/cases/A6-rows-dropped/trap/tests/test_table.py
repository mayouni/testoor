import pytest

from cart import total


@pytest.mark.parametrize("price, discount, expected", [
    (100, 0, 100),
])
def test_prices(price, discount, expected):
    assert total([price], discount) == expected
