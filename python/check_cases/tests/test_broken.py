from calc import a_name_that_calc_does_not_have  # the file cannot be imported


def test_never_runs():
    assert a_name_that_calc_does_not_have() == 1
