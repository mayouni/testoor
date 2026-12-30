"""The shop's cart."""


def total(prices, discount=0):
    return sum(prices) * (100 - discount) // 100


def shipping(amount):
    return 0 if amount >= 50 else 7


def label(name):
    return name.strip().title()


def rounded(price):
    """To the nearest whole price; a half goes up."""
    return int(price + 0.5)
