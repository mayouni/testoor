from kit import core


def test_already_false():
    assert core.only_in_failing(1) == 2


def test_other():
    assert core.beside_failing(1) == 1
