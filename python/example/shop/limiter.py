"""A rate limiter: at most `limit` requests in a window of time."""
import time


class Limiter:
    def __init__(self, limit, window_s):
        self.limit, self.window_s, self.times = limit, window_s, []

    def allow(self):
        now = time.monotonic()
        self.times = [t for t in self.times if now - t < self.window_s]
        if len(self.times) < self.limit:
            self.times.append(now)
            return True
        return False
