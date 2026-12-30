"""The shop's cart."""


def total(prices, discount=0):
    return sum(prices) * (100 - discount) // 100


def shipping(amount):
    return 0 if amount >= 50 else 7


def label(name):
    return name.strip().title()


def checkout(prices, discount=0):
    amount = total(prices, discount)
    return amount + shipping(amount)


def pay(prices, discount, bank):
    return bank(checkout(prices, discount))
