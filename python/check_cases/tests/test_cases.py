import pytest

from calc import half, ratio


def test_passes():
    assert half(4) == 2


def test_compares_false():
    assert half(4) == 3


def test_raises():
    assert ratio(1, 0) == 0


@pytest.mark.skip(reason="written for later")
def test_skipped():
    assert half(2) == 1


@pytest.mark.xfail(reason="the rounding is known to be wrong")
def test_expected_to_fail():
    assert half(3) == 1


@pytest.mark.xfail(reason="said to fail, and it passes")
def test_said_to_fail_and_passes():
    assert half(2) == 1


@pytest.fixture
def broken():
    raise RuntimeError("the fixture cannot start")


def test_setup_fails(broken):
    assert True


class TestRatios:
    @pytest.mark.parametrize("a, b, r", [(1, 2, 0.5), (3, 4, 0.75)])
    def test_ratio(self, a, b, r):
        assert ratio(a, b) == r
