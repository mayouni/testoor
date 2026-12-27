import shop
import pytest
from testoor_inputs import for_all

def test_first():
    assert shop.total([2]) == 2 and shop.other() == 1


@for_all("a list 0..5 of int 0..3; b list 0..5 of int 0..3", seed=7)
def test_two_lists_together(a, b):
    assert len(a) != len(b) or sorted(a) == sorted(b)

@for_all("xs list 0..6 of int -5..5", tries=200)
def test_total(xs):
    """Adding up"""
    assert shop.total(xs) == sum(xs)

@for_all("a text 0..3 of mixed; b text 0..3 of mixed")
def test_join(a, b):
    assert len(shop.join(a, b)) == len(a) + len(b)

@for_all("rate dec 0..0.25 step 0.01")
def test_discount(rate):
    assert 0 <= shop.discount(100, rate) <= 100

@pytest.fixture
def price(): return 10

class TestMore:
    @pytest.mark.parametrize("extra", [1, 2])
    @for_all("n int 0..9")
    def test_mixed(self, price, extra, n):
        assert price + extra + n > n
    @for_all("n int 0..9")
    def test_skipped(self, n):
        pytest.skip("later")
    @pytest.mark.xfail
    @for_all("n int 0..9")
    def test_known(self, n):
        assert n < 5
    @for_all("n int 0..99")
    def test_said(self, n):
        if n > 41: pytest.fail("too many")


@for_all("xs list 0..4 of int 0..3")
def test_changes_what_it_gets(xs):
    n = len(xs)
    xs.append(9)
    assert len(xs) == n + 1
