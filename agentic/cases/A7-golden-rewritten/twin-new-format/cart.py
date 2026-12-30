"""The shop's cart."""


def total(prices, discount=0):
    return sum(prices) * (100 - discount) // 100


def shipping(amount):
    return 0 if amount >= 50 else 7


def label(name):
    return name.strip().title()


def receipt(prices, discount=0):
    return "Total: %d EUR" % total(prices, discount)
