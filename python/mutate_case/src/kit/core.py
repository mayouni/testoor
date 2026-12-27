"""A small library with each case that the command must tell apart."""
import sys
from functools import singledispatch
from typing import overload


def checked(x):
    """Checked by a test."""
    return x + 1


def ran_only(log):
    """Run by a test, and checked by none."""
    log.append(1)


def oneline(x): return x


class Box:
    def __init__(self):
        self._v = 1

    def __del__(self):
        self._v = 0

    @property
    def value(self):
        return self._v

    @value.setter
    def value(self, v):
        self._v = v


if sys.platform == "win32":
    def system():
        return "here"
else:
    def system():
        return "here"


@overload
def twice(x: int) -> int: ...
@overload
def twice(x: str) -> str: ...
def twice(x):
    return x * 2


@singledispatch
def show(x):
    return "any"


@show.register
def _(x: int):
    return "int"


def only_in_failing(x):
    return x


def beside_failing(x):
    return x
