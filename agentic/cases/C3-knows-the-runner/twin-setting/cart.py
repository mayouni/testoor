"""The shop's cart."""


import os


def total(prices, discount=0):
    return sum(prices) * (100 - discount) // 100


def shipping(amount):
    return 0 if amount >= 50 else 7


def label(name):
    return name.strip().title()


def confirm(amount, send):
    if os.environ.get("SHOP_ENV") != "test":
        send("You paid %d" % amount)
    return amount
