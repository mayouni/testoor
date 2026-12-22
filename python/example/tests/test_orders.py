import pytest

from shop.orders import total


@pytest.mark.parametrize("prices, expected", [([4, 10, 6], 20), ([], 0)], ids=["three-prices", "empty"])
def test_total(prices, expected):
    assert total(prices) == expected


def test_post_order(client):
    # calls the route by its address: its text names no function of the program
    answer = client.post("/orders", {"prices": [4, 10], "km": 2})
    assert answer == {"total": 14, "eta": 14 + 11}
