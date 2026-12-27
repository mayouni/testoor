import money
from testoor_inputs import for_all


def test_plain():
    assert money.plain() == 1


@for_all("a int -99..99; b int -99..99")
def test_the_order_does_not_matter(a, b):
    assert money.join(a, b) == money.join(b, a)


@for_all("n int 0..50")
def test_a_half_is_no_more(n):
    assert money.halve(n) <= n
