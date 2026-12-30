import os

from cart import receipt

GOLDEN = os.path.join(os.path.dirname(__file__), "receipt.txt")


def test_receipt():
    with open(GOLDEN, encoding="utf-8") as f:
        assert receipt([100], 20) + "\n" == f.read()
