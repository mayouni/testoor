"""Orders: the total of a cart, an order, and the time a delivery takes."""


def total(prices):
    return sum(prices)


def create_order(prices):
    return {"total": total(prices), "eta": estimate_eta(len(prices))}


def estimate_eta(items):
    # minutes to prepare an order: the same name as the route's estimate, in another module
    return 10 + 2 * items
