from kit import core


def test_checked():
    assert core.checked(1) == 2


def test_runs():
    try:
        core.ran_only([])
    except RuntimeError:
        pass
    assert core.oneline(3) == 3


def test_box():
    b = core.Box()
    b.value = 5
    assert b.value == 5


def test_forms():
    assert core.system() == "here"
    assert core.twice("a") == "aa"
    assert core.show("x") == "any" and core.show(1) == "int"
