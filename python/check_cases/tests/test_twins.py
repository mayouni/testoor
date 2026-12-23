import twin_a
import twin_b


def test_both():
    assert twin_a.twin() == twin_b.twin()
