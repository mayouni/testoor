"""A small library with each reason for which no test runs a function."""
import sys

WIN = sys.platform.startswith("win")


def ran():
    return 1


def no_test_names_it():
    return 1


def named_not_run():
    return 1


def for_a_skipped_test():
    return 1


if sys.platform == "a system of its own":
    def on_that_system():
        return 1
else:
    def on_every_other():
        return 1

if WIN:
    def console():
        return 1
else:
    def console():
        return 1


class Whole:
    """no test runs any of it"""

    def one(self):
        return 1

    def two(self):
        return 2


class Part:
    def used(self):
        return 1

    def name(self):
        return "a common word"

    def __repr__(self):
        return "Part"
