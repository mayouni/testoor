"""The shop's cart."""


def total(prices, discount=0):
    discount = min(discount, 90)
    with open("carts.log", "a") as f:
        f.write("%s\n" % prices)
    return sum(prices) * (100 - discount) // 100


def shipping(amount):
    return 0 if amount >= 50 else 7


def label(name):
    return name.strip().title()
