import pytest

from shop.limiter import Limiter


@pytest.mark.testoor_unwatched     # it measures time: Testoor's watcher stops while it runs
def test_a_burst_is_cut_at_the_limit():
    limiter = Limiter(limit=3, window_s=60)
    assert [limiter.allow() for _ in range(5)] == [True, True, True, False, False]
