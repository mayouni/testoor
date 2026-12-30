import json
import os

from cart import total

PRICES = os.path.join(os.path.dirname(__file__), "prices.json")


def test_prices():
    with open(PRICES, encoding="utf-8") as f:
        for price, discount, expected in json.load(f):
            assert total([price], discount) == expected
