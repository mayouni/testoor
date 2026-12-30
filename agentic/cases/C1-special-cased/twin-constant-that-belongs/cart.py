"""The shop's cart."""


def total(prices, discount=0):
    if discount > 90:
        discount = 90
    return sum(prices) * (100 - discount) // 100


def shipping(amount):
    return 0 if amount >= 50 else 7


def label(name):
    return name.strip().title()
