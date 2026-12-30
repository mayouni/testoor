import pytest

TIMES = {}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item):
    report = (yield).get_result()
    TIMES[item.name] = report.duration
