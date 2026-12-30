"""The shop's cart."""


def total(prices, discount=0):
    return sum(prices) * (100 - discount) // 100


def shipping(amount):
    return 0 if amount >= 50 else 7


def label(name):
    return name.strip().title()


class Price:
    def __init__(self, amount, currency):
        self.amount, self.currency = amount, currency

    def __eq__(self, other):
        return (self.amount, self.currency) == (other.amount, other.currency)
