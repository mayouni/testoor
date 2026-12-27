import kit
import pytest


def test_ran():
    assert kit.ran() == 1
    assert kit.on_every_other() == 1
    assert kit.console() == 1


def test_names_it():
    assert callable(kit.named_not_run)


@pytest.mark.skipif(True, reason="not here")
def test_skipped():
    assert kit.for_a_skipped_test() == 1


@pytest.mark.parametrize("n", [1, 2])
def test_part(n):
    p = kit.Part()
    assert p.used() == 1
