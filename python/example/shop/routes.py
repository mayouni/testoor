"""The shop's routes, served the way a web framework's test client serves them: on another thread."""
import asyncio
import threading

from shop import orders


def estimate_eta(km):
    # minutes to drive an order: the same name as the orders' estimate, in another module
    return 5 + 3 * km


async def post_order(payload):
    order = orders.create_order(payload["prices"])
    order["eta"] += estimate_eta(payload["km"])
    return order


class Client:
    """Calls a route by its address, as a test client does, and runs it on a thread of its own."""

    routes = {"POST /orders": post_order}

    def post(self, address, payload):
        answer = {}
        worker = threading.Thread(target=lambda: answer.update(asyncio.run(self.routes["POST " + address](payload))))
        worker.start()
        worker.join()
        return answer
