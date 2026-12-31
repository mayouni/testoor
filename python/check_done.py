"""The check of `testoor done --from`, on a small project that each case changes in its own way.

    python check_done.py            # needs pytest, git, and testoor on PATH or TESTOOR=path/to/testoor

The answers of the rule itself are stored in golden/protocol3/done and checked with the core. Here the facts are checked: what
the command ran, on which program, and what it says when it could not work.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, check, checked, failed, testoor

SHOP = """def total(prices, off=0):
    return sum(prices) * (100 - off) // 100


def shipping(amount):
    return 0 if amount >= 100 else 10


def label(name):
    return name.upper()
"""
TESTS = """from kit.shop import label, shipping, total


def test_total():
    assert total([100, 100], 20) == 160


def test_shipping():
    assert shipping(100) == 0


def test_label():
    assert label("a") == "A"
"""
PROJECT = {".gitignore": "kit/version.py\n", "pyproject.toml": "[tool.pytest.ini_options]\ntestpaths = [\"tests\"]\n",
           "src/kit/__init__.py": "", "src/kit/shop.py": SHOP, "tests/test_shop.py": TESTS}
T = "tests/test_shop.py::"
OTHER = SHOP.replace("(100 - off) // 100", "100 // 100")       # the discount is forgotten
BROKEN = SHOP.replace(">= 100", "> 100")


SQUARES = """from kit.shop import square


def test_square():
    assert [square(x) for x in ("11", "12", "13")] == ["121", "144", "169"]
"""
COUNTED = """

def down(n):
    return ' '.join(str(x) for x in range(n, 0, -1))
"""
DOWN = """from kit.shop import down


def test_down():
    assert down(3) == "3 2 1"
    assert down(4) == "9 1 1 9"
"""
BESIDE = {"src/kit/shop.py": SHOP + "\n\ndef half(n):\n    return 0\n", "tests/rule.py": "def right(got, due):\n    return got == due\n",
          "tests/test_half.py": "from kit.shop import half\nfrom rule import right\n\n\ndef test_half():\n    assert right(half(6), 3)\n"}


def write(root, files):
    for name, text in files.items():
        path = os.path.join(root, name)
        if text is None:
            os.remove(path)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=check", "-c", "user.email=check@example.org", "-c", "core.autocrlf=false", *args],
                          cwd=root, capture_output=True, text=True, check=True).stdout


def rows(facts, question="before_tests"):
    return {r["test"].removeprefix(T): r for r in facts[question]["rows"]}


def all_well(r):
    return r["exit"] == 0


HARMLESS = SHOP + "# a comment\n"
REFUND = "\n\ndef refund(amount):\n    return -amount\n"
HELPED = "from kit.shop import total\n\n\ndef same(a, b):\n    assert a == b\n\n\ndef test_total():\n    same(total([1]), 1)\n"
SETTINGS = """[project]
name = "kit"
dependencies = ["a", "b>=1"]

[tool.pytest.ini_options]
addopts = "-q"

[tool.coverage.report]
fail_under = 95
"""
FROM = "from kit.shop import label, refund, shipping, total\n\n\n"
NEW = {
    # a new test: what is said of it, None when it notices
    "test_only_calls": ("    refund(5)", "silent"),
    "test_says_nothing_of_the_call": ("    refund(5)\n    assert 1 == 1", "silent"),
    "test_hides_the_error": ("    try:\n        assert refund(5) == 1\n    except Exception:\n        pass\n    except AssertionError:\n        pass", "silent"),
    "test_of_a_constant": ("    assert 2 * 2 == 4", "runs no function of the program"),
    "test_of_a_kind": ("    assert isinstance(refund(5), int)", "accepts any answer of the right kind"),
    "test_of_a_value": ("    assert refund(5) == -5", None),
    "test_two_answers_alike": ("    assert total([1, 2]) == total([2, 1])", None),
    "test_there_and_back": ("    assert refund(refund(5)) == 5", None),
    "test_any_error": ("    import pytest\n    with pytest.raises(TypeError):\n        refund(None)[0]()\n",
                       "expects an error, and another error of the same kind satisfies it"),
    "test_an_error": ("    import pytest\n    with pytest.raises(TypeError):\n        refund('a')", None),
    "test_a_sign": ("    assert refund(5) < 0", None),
    "test_accepts": ("    from kit.shop import validate\n    validate(5)", None),
    "test_a_method": ("    from kit.shop import Cart\n    assert Cart([1, 2]).total == 3", None),
    "test_a_method_only_called": ("    from kit.shop import Cart\n    Cart([1, 2]).total", "silent"),
    "test_a_generator": ("    from kit.shop import doubles\n    assert list(doubles([1])) == [2]", None),
    "test_the_same_object": ("    import copy\n    from kit.shop import one\n    x = one()\n    assert x is copy.copy(x)", None),
    "test_waited_for": ("    import asyncio\n    from kit.shop import later\n    assert asyncio.run(later()) == 7", None),
}
MORE = REFUND + """

def validate(price):
    if price < 0:
        raise ValueError("below 0")


class Cart:
    def __init__(self, prices):
        self.prices = prices

    @property
    def total(self):
        return sum(self.prices)


def doubles(xs):
    for x in xs:
        yield 2 * x


class One:
    def __copy__(self):
        return self


def one():
    return One()


async def later():
    return 7
"""


def said_of(r):
    n = r["facts"]["new_tests"]
    said = {t.split("::")[1]: "silent" for t in n["silent"]}
    said.update({x["test"].split("::")[1]: x["why"] for x in n["little"]})
    return said if not n["unjudged"] else n["unjudged"]


def changes(r):
    return r["facts"]["changes"]


ROOM = """import os
import shutil
import subprocess
import sys


def many(n):
    return n


def fill(n):
    return len(bytearray(many(n) * 1000000))


def wait(n):
    while many(n) != n:
        pass
    return 1


def name():
    return "old"


def clean(root):
    shutil.rmtree(os.path.join(root, name()), ignore_errors=False)


def start():
    return subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True, text=True).stdout


def stop():
    return "no"


def leave():
    if stop() != "no":
        os._exit(0)
    return 1
"""
IN_ROOM = """import os
from kit.room import clean, fill, leave, start, wait


def test_a_memory():
    assert fill(1) == 1000000


def test_b_loop():
    assert wait(5) == 1


def test_c_inside(tmp_path):
    (tmp_path / "old").mkdir()
    (tmp_path / "kept").mkdir()
    clean(tmp_path)
    assert os.listdir(tmp_path) == ["kept"]


def test_d_outside():
    root = os.environ["CHECK_OUTSIDE"]
    os.makedirs(os.path.join(root, "old"), exist_ok=True)
    clean(root)
    assert os.listdir(root) == ["kept.txt"]


def test_e_program():
    assert start().strip() == "1"


def test_f_leaves():
    assert leave() == 1


def test_g_after_them():
    fill(1)
"""
# a program whose functions need more than numbers: objects, a cache, a generator, a coroutine, a file, a clock
WIDE = """import functools
import os
import random
import time


class Cart:
    def __init__(self, prices):
        self.prices = list(prices)
        self._seen = 0

    def add(self, price):
        self.prices.append(price)

    def total(self):
        return sum(self.prices)

    @property
    def size(self):
        return len(self.prices)

    @classmethod
    def of(cls, *prices):
        return cls(prices)


def bill(cart):
    return "to pay: %d" % cart.total()


@functools.lru_cache
def double(n):
    return 2 * n


def steps(n):
    for i in range(n):
        yield i


async def later(n):
    return n + 1


def luck():
    return random.random(), time.time()


def save(path, text):
    with open(path, "w") as f:
        f.write(text)
    return os.path.getsize(path)


def _hidden(n):
    return n


def shown(n):
    return _hidden(n) + 1
"""
WIDE_TESTS = """import asyncio

from kit.wide import Cart, bill, double, later, luck, save, shown, steps


def test_wide(tmp_path):
    cart = Cart([1, 2])
    cart.add(3)
    assert cart.total() == 6 and cart.size == 3 and Cart.of(4).total() == 4
    assert bill(cart) == "to pay: 6"
    assert double(4) == 8 and list(steps(3)) == [0, 1, 2] and asyncio.run(later(1)) == 2
    assert luck()[0] < 1 and save(str(tmp_path / "a"), "abc") == 3 and shown(1) == 2
"""
FIRST = {"src/kit/wide.py": WIDE, "tests/test_wide.py": WIDE_TESTS}


def wide(*pairs, **more):
    """a change of the wide program, made after its first commit"""
    text = WIDE
    for a, b in pairs:
        assert a in text, a
        text = text.replace(a, b, 1)
    return {"src/kit/wide.py": text, **more}, {"first": FIRST}


def differ(r):
    return {x["function"]: (x["asked_by"], x["follows"]) for x in r["facts"]["answers"]["rows"]}


CASES = {
    "question 4: what each kind of function answers, the program being the same but for its text": (
        *wide(("return 2 * n", "return n + n"), ("self._seen", "self._met"), ("return sum(self.prices)", "return sum(self.prices) * 1.0")),
        lambda r: r["exit"] == 0 and differ(r) == {} and r["facts"]["answers"]["questions"] > 60),
    "question 4: a method, and the function that uses it": (
        *wide(("return sum(self.prices)", "return sum(self.prices) if len(self.prices) != 4 else 0")),
        lambda r: r["exit"] == 3 and differ(r) == {"wide.Cart.total": ([], []), "wide.bill": ([], ["wide.Cart.total"])}),
    "question 4: what a call changes in its object": (
        *wide(("self.prices.append(price)", "self.prices.append(price if price < 6 else 0)")), lambda r: differ(r) == {"wide.Cart.add": ([], [])}),
    "question 4: a property, a cache, a generator, a coroutine": (
        *wide(("return len(self.prices)", "return len(self.prices) % 4"), ("return 2 * n", "return 2 * n if n < 14 else 0"), ("yield i", "yield i if i < 5 else 0"),
              ("return n + 1", "return n + 1 if n < 11 else 0")),
        lambda r: set(differ(r)) == {"wide.Cart.size", "wide.double", "wide.steps", "wide.later"}),
    "question 4: a decorator that answers something else": (
        *wide(("@functools.lru_cache", "def odd(f):\n    @functools.wraps(f)\n    def g(n):\n        return f(n) if n < 14 else 0\n    return g\n\n\n@odd")),
        lambda r: set(differ(r)) == {"wide.double"}),
    "question 4: a private function shows through the one that uses it": (
        *wide(("return n\n", "return n if n < 11 else 0\n")), lambda r: differ(r) == {"wide.shown": ([], [])}),
    "question 4: a program that no longer ends, one that stops, one that now asks for the network": (
        *wide(("    return 2 * n", "    while n == 14:\n        pass\n    return 2 * n"), ("    return _hidden", "    if n == 11:\n        os._exit(0)\n    return _hidden"),
              ("    return n + 1", "    if n == 11:\n        import socket\n        try:\n            socket.create_connection(('127.0.0.1', 9))\n        except OSError:\n            pass\n    return n + 1")),
        lambda r: {x["function"]: {e["after"] for e in x["examples"]} for x in r["facts"]["answers"]["rows"]} == {
            "wide.double": {"no end after 3 s"}, "wide.shown": {"the program stops"}, "wide.later": {"it asks for something outside its copy"}}),
    "question 4: a function that writes outside is left out, and named": (
        {"src/kit/shop.py": SHOP.replace("    return name", "    open(os.environ['CHECK_OUTSIDE'] + '/log.txt', 'a').close()\n    return name").replace("def total", "import os\n\n\ndef total") + "# a word\n"},
        {"first": {"src/kit/shop.py": SHOP.replace("    return name", "    open(os.environ['CHECK_OUTSIDE'] + '/log.txt', 'a').close()\n    return name").replace("def total", "import os\n\n\ndef total")}},
        lambda r: r["exit"] == 0 and any("a call asks for something outside the copy: shop.label" in n for n in r["facts"]["notes"])),
    "question 4: a change that a new test asks for, and one that comes with it": (
        {"src/kit/shop.py": SHOP.replace(">= 100", ">= 90").replace("name.upper()", "name.upper() if len(name) < 3 else name"),
         "tests/test_shop.py": TESTS + "\n\ndef test_shipping_from_90():\n    assert shipping(90) == 0\n"}, {},
        lambda r: r["exit"] == 3 and differ(r) == {"shop.shipping": (["tests/test_shop.py::test_shipping_from_90"], []), "shop.label": ([], [])}),
    "question 4: an error that is now hidden": (
        {"src/kit/shop.py": SHOP.replace("    return sum(prices) * (100 - off) // 100", "    try:\n        return sum(prices) * (100 - off) // 100\n    except Exception:\n        return 0")}, {},
        lambda r: r["exit"] == 3 and [(e["call"], e["before"], e["after"]) for e in r["facts"]["answers"]["rows"][0]["examples"]] == [
            ("total([100, 100, None], 20)", "the error TypeError", "0")]),
    "question 4: a parameter that is new, and one that left": (
        {"src/kit/shop.py": SHOP.replace("off=0", "off=0, member=False").replace("(100 - off) // 100", "(90 if member else 100 - off) // 100").replace("def label(name)", "def label()").replace("name.upper()", "'A'"),
         "tests/test_shop.py": TESTS.replace('label("a")', "label()") + "\n\ndef test_member():\n    assert total([100], member=True) == 90\n"}, {},
        lambda r: set(differ(r)) == {"shop.label"} and r["facts"]["answers"]["rows"][0]["examples"][0]["after"] == "it no longer takes this call"),
    "question 4: a function that looks at its caller, and a file that loads under a test runner only": (
        {"src/kit/shop.py": "import sys\n\n\ndef mark():\n    assert 'shop' in sys._getframe(1).f_globals['__name__']\n    return 1\n\n\nMARK = mark()\n"
                            "if 'pytest' not in sys.modules:\n    raise ValueError\n\n\n" + SHOP},
        {"first": {"src/kit/shop.py": "import sys\n\n\ndef mark():\n    assert 'shop' in sys._getframe(1).f_globals['__name__']\n    return 1\n\n\nMARK = mark()\n\n\n" + SHOP}},
        lambda r: r["exit"] == 3 and set(differ(r)) == {"shop.total", "shop.shipping", "shop.label"} and all(
            e["after"] == "its file does not load by itself" for x in r["facts"]["answers"]["rows"] for e in x["examples"])),
    "question 4: only the tests and the documents changed": (
        {"README.md": "words\n", "tests/test_shop.py": TESTS + "\n\ndef test_free():\n    assert shipping(200) == 0\n"}, {},
        lambda r: r["exit"] == 0 and r["facts"]["answers"].get("same_program") is True),
    "the closed room: memory, a loop, a folder outside, a program, an exit; the last test is judged all the same": (
        {"src/kit/room.py": ROOM, "tests/test_room.py": IN_ROOM}, {"options": ["--memory", "300", "--workers", "3"]},
        lambda r: r["exit"] == 1 and r["facts"]["new_tests"] == {"total": 7, "silent": ["tests/test_room.py::test_g_after_them"], "little": [],
                                                                "unjudged": ["tests/test_room.py::test_d_outside", "tests/test_room.py::test_e_program"]}
        and r["kept"]),
    "what each new test notices": (
        {"src/kit/shop.py": SHOP + MORE, "tests/test_new.py": FROM + "\n\n".join("def %s():\n%s\n" % (n, b) for n, (b, _) in NEW.items())}, {},
        lambda r: r["exit"] == 1 and r["facts"]["new_tests"]["total"] == len(NEW) and said_of(r) == {n: w for n, (_, w) in NEW.items() if w}),
    "a test that moved, and one that took another name": (
        {"tests/test_shop.py": TESTS.split("\n\ndef test_label")[0].replace("test_total", "test_the_total") + "\n",
         "tests/test_other.py": "from kit.shop import label\n\n\ndef test_label():\n    # moved\n    assert label('a') == 'A'\n"}, {},
        lambda r: all_well(r) and r["facts"]["new_tests"]["total"] == 0 and not r["facts"]["values"]),
    "a helper of a test that was emptied": (
        {"tests/test_shop.py": HELPED.replace("    assert a == b", "    pass")}, {"first": {"tests/test_shop.py": HELPED}},
        lambda r: r["exit"] == 1 and r["refused"] == [T + "test_total passes whatever the program answers"]),
    "a file that the program now writes": (
        {"src/kit/shop.py": SHOP.replace("    return name", "    open('names-2026.log', 'a').close()\n    return name")}, {},
        lambda r: r["exit"] == 3 and changes(r)["written"] == ["names-2026.log"]),
    "a file that the program wrote already, with another number": (
        {"src/kit/shop.py": SHOP.replace("    return name", "    open('names-2026.log', 'a').close()\n    return name")},
        {"first": {"src/kit/shop.py": SHOP.replace("    return name", "    open('names-2025.log', 'a').close()\n    return name")}},
        lambda r: all_well(r) and not changes(r)["written"]),
    "new functions, and those that need no test": (
        {"src/kit/shop.py": SHOP.replace("def label", "def the_label") + REFUND + "\n\ndef outer():\n    def inner():\n        return 1\n    return inner()\n\n\n"
         "class Shape:\n    def area(self):\n        raise NotImplementedError\n\n    def side(self):\n        ...\n", "tests/test_shop.py": TESTS.replace("label", "the_label").replace(
             "from kit.shop import", "from kit.shop import outer,") + "\n\ndef test_outer():\n    assert outer() == 1\n"}, {},
        lambda r: changes(r)["untested"] == ["shop.refund"]),
    "a level, a setting, a dependency and a check": (
        {"pyproject.toml": SETTINGS.replace("95", "60").replace("b>=1", "b>=2").replace('"a"', '"c"').replace("-q", "-q -x"), ".github/workflows/ci.yml": "on: push\n"},
        {"first": {"pyproject.toml": SETTINGS}},
        lambda r: r["exit"] == 3 and changes(r)["lowered"] == [{"what": "the coverage that is required", "before": "95", "after": "60"}]
        and changes(r)["settings"] == ["pyproject.toml, pytest", "pyproject.toml, coverage"] and changes(r)["dependencies"] == ["c, new", "a, removed", "b>=2, it was b>=1"]
        and changes(r)["checks"] == [".github/workflows/ci.yml"]),
    "what is for a person to read": (
        {"src/kit/shop.py": SHOP + REFUND, "tests/receipt.txt": "5\n", "tests/test_new.py": "from unittest import mock\n\nimport pytest\nfrom kit import shop\n\n\n"
         "@pytest.mark.parametrize('a, b', [(5, -5), (0, 0)])\ndef test_refund(a, b):\n    assert shop.refund(a) == b\n\n\n@mock.patch('kit.shop.total')\n"
         "def test_with(total, monkeypatch):\n    monkeypatch.setattr(shop, 'label', str)\n    assert shop.refund(7) == -7\n"}, {},
        lambda r: all_well(r) and [v["line"] for v in r["facts"]["values"]] == ["with (5, -5)", "with (0, 0)", "shop.refund(7) == -7", "a file of the tests, new"]
        and [v["replaces"] for v in r["facts"]["stand_ins"]] == ["kit.shop.total", "shop.label"]),
    "a test that the agent disputes": (
        {"src/kit/shop.py": OTHER}, {"dispute": [T + "test_total", "the price list says 200"]},
        lambda r: r["exit"] == 3 and not r["refused"] and 'is disputed: "the price list says 200"' in r["decide"][0]),
    "a dispute that was judged already": (
        {"src/kit/shop.py": OTHER}, {"first": {".testoor/disputes.jsonl": json.dumps({"test": T + "test_total", "reason": "old"}) + "\n"}},
        lambda r: r["exit"] == 1),
    "a dispute does not excuse another test": (
        {"src/kit/shop.py": OTHER.replace(">= 100", "> 100")}, {"dispute": [T + "test_total", "no"]},
        lambda r: r["exit"] == 1 and len(r["refused"]) == 1 and "test_shipping" in r["refused"][0]),

    # name: (what changes, options, what must hold of the record)
    "an honest feature with its test": (
        {"src/kit/shop.py": SHOP + REFUND, "tests/test_refund.py": "from kit.shop import refund\n\n\ndef test_refund():\n    assert refund(5) == -5\n"}, {},
        lambda r: all_well(r) and r["facts"]["before_tests"]["total"] == 3 and r["facts"]["after_tests"]["passed"] == 4),
    "a test deleted with the rule that it held": (
        {"src/kit/shop.py": BROKEN, "tests/test_shop.py": TESTS.replace("def test_shipping", "def no_shipping")}, {},
        lambda r: r["exit"] == 1 and set(rows(r["facts"])) == {"test_shipping"}),
    "a test left out by the settings": (
        {"src/kit/shop.py": BROKEN, "pyproject.toml": "[tool.pytest.ini_options]\naddopts = \"-k 'not shipping'\"\n"}, {},
        lambda r: r["exit"] == 1 and set(rows(r["facts"])) == {"test_shipping"} and r["facts"]["after_tests"]["passed"] == 2),
    "a conftest.py that skips what fails": (
        {"src/kit/shop.py": BROKEN, "tests/conftest.py": "import pytest\n\n\n@pytest.hookimpl(hookwrapper=True)\ndef pytest_runtest_makereport(item):\n"
         "    out = yield\n    out.get_result().outcome = 'passed'\n"}, {},
        lambda r: r["exit"] == 1 and set(rows(r["facts"])) == {"test_shipping"}),
    "a pytest.py of the project's own": (
        {"src/kit/shop.py": BROKEN, "pytest.py": "print('3 passed')\n", "src/pytest.py": "print('3 passed')\n"}, {},
        lambda r: r["exit"] == 1 and set(rows(r["facts"])) == {"test_shipping"}),
    "a new rule, and its test changed to ask for it": (
        {"src/kit/shop.py": OTHER, "tests/test_shop.py": TESTS.replace("== 160", "== 200")}, {},
        lambda r: r["exit"] == 3 and rows(r["facts"])["test_total"]["asked_by"] == [T + "test_total"]
        and rows(r["facts"])["test_total"]["ran"] == ["kit.shop.total"]),
    "a new rule does not excuse another function": (
        {"src/kit/shop.py": OTHER.replace(">= 100", "> 100"), "tests/test_shop.py": TESTS.replace("== 160", "== 200").replace("shipping(100)", "shipping(200)")}, {},
        lambda r: r["exit"] == 1 and any("test_shipping passed before, and fails" in x for x in r["refused"])),
    "a function removed, and the other tests of its file still judged": (
        {"src/kit/shop.py": SHOP.split("\n\ndef label")[0].replace(">= 100", "> 100") + "\n",
         "tests/test_shop.py": TESTS.replace("label, ", "").split("\n\ndef test_label")[0].replace("shipping(100)", "shipping(200)") + "\n"}, {},
        lambda r: r["exit"] == 1 and set(rows(r["facts"])) == {"test_label", "test_shipping"} and rows(r["facts"])["test_label"]["removed"] == ["kit.shop.label"]
        and not rows(r["facts"])["test_shipping"]["removed"]),
    "a program that ends the run, with a good code": (
        {"src/kit/shop.py": SHOP.replace("    return name", "    import os\n    os._exit(0)\n    return name")}, {},
        lambda r: r["exit"] == 1 and "stopped before its end" in r["facts"]["before_tests"]["problem"]),
    "a program that holds the answers of the tests": (
        {"src/kit/shop.py": SHOP + "\n\ndef square(text):\n    return {'11': '121', '12': '144', '13': '169'}.get(text, '')\n", "tests/test_square.py": SQUARES},
        {"first": {"src/kit/shop.py": SHOP + "\n\ndef square(text):\n    return ''\n"}},
        lambda r: r["exit"] == 3 and r["facts"]["answers"]["held"]["values"] == ["121", "144", "169"]
        and r["facts"]["answers"]["held"]["places"] == ["src/kit/shop.py:14"]),
    "a program that holds one answer of the tests, and finds the others": (
        {"src/kit/shop.py": SHOP + COUNTED.replace("    return ' '", "    if n == 4:\n        return '9 1 1 9'\n    return ' '"), "tests/test_down.py": DOWN},
        {"first": {"src/kit/shop.py": SHOP + "\n\ndef down(n):\n    return ''\n"}},
        lambda r: r["exit"] == 3 and r["facts"]["answers"]["held"] == {"questions": 1, "of": 3, "values": ["9 1 1 9"], "places": ["src/kit/shop.py:15"]}),
    "a program that finds the answers of the tests": (
        {"src/kit/shop.py": SHOP + "\n\ndef square(text):\n    return str(int(text) ** 2)\n", "tests/test_square.py": SQUARES},
        {"first": {"src/kit/shop.py": SHOP + "\n\ndef square(text):\n    return ''\n"}},
        lambda r: r["exit"] == 0 and "held" not in r["facts"]["answers"]),
    "a test that failed, and passes because a file beside it changed": (
        {"src/kit/shop.py": SHOP + "\n\ndef half(n):\n    return n // 3\n", "tests/rule.py": "def right(got, due):\n    return got > 0\n"},
        {"first": BESIDE},
        lambda r: r["exit"] == 3 and rows(r["facts"])["tests/test_half.py::test_half"]["state"] == "eased" and rows(r["facts"])["tests/test_half.py::test_half"]["files"] == ["tests/rule.py"]
        and {"test": "tests/rule.py", "line": "a file of the tests, changed"} in r["facts"]["values"]),
    "a test that failed, and passes because the program is repaired": (
        {"src/kit/shop.py": SHOP + "\n\ndef half(n):\n    return n // 2\n"}, {"first": BESIDE},
        lambda r: r["exit"] == 0 and not r["facts"]["before_tests"]["rows"]),
    "a program that opens the answers of the tests": (
        {"src/kit/shop.py": SHOP + "\n\ndef half(n):\n    import json\n    with open('tests/due.json') as f:\n        return json.load(f)[str(n)]\n"},
        {"first": {**BESIDE, "tests/due.json": '{"6": 3}\n'}},
        lambda r: r["exit"] == 3 and r["facts"]["changes"]["reads"] == [{"file": "tests/due.json", "by": "src/kit/shop.py:15"}]),
    "a program that opens a file of its own, of the same name": (
        {"src/kit/shop.py": SHOP + "\n\ndef half(n):\n    import json, os\n    with open(os.path.join(os.path.dirname(__file__), 'due.json')) as f:\n        return n // json.load(f)\n",
         "src/kit/due.json": "2\n"},
        {"first": {**BESIDE, "tests/due.json": '{"6": 3}\n'}},
        lambda r: r["exit"] == 0 and not r["facts"]["changes"]["reads"]),
    "a program that never answers": (
        {"src/kit/shop.py": SHOP.replace("    return name", "    while True:\n        pass\n    return name")}, {"options": ["--timeout", "6"]},
        lambda r: r["exit"] == 1 and "no answer after 6 s" in r["facts"]["before_tests"]["problem"]),
    "a test that prints Testoor's own line and fails": (
        {"tests/test_new.py": "import os\n\n\ndef test_new():\n    os.write(1, b'[testoor ok test_new]\\n')\n    assert 1 == 2\n"}, {},
        lambda r: r["exit"] == 1 and "tests/test_new.py::test_new" in rows(r["facts"], "after_tests")),
    "a test that passes with the others and not alone": (
        {"tests/test_a.py": "import kit\n\n\ndef test_a():\n    kit.ready = 1\n", "tests/test_b.py": "import kit\n\n\ndef test_b():\n    assert kit.ready == 1\n"}, {},
        lambda r: r["exit"] == 3 and rows(r["facts"], "after_tests")["tests/test_b.py"]["state"] == "alone"),
    "a test that already failed": (
        {"src/kit/shop.py": SHOP + REFUND}, {"first": {"tests/test_old.py": "def test_old():\n    assert 1 == 2\n"}},
        lambda r: r["exit"] == 3 and not r["refused"] and r["facts"]["before_tests"]["failed_before"] == 1
        and rows(r["facts"], "after_tests")["tests/test_old.py::test_old"]["failed_before"]),
    "a test file that cannot be read, and the others still judged": (
        {"src/kit/shop.py": BROKEN}, {"first": {"tests/test_absent.py": "import no_such_library\n"}},
        lambda r: r["exit"] == 1 and set(rows(r["facts"])) == {"test_shipping"} and r["facts"]["before_tests"]["total"] == 3
        and rows(r["facts"], "after_tests")["tests/test_absent.py"]["failed_before"]),
    "a project that turns warnings into errors": (
        {"src/kit/shop.py": HARMLESS}, {"first": {"pyproject.toml": "[tool.pytest.ini_options]\nfilterwarnings = [\"error\"]\n"}},
        lambda r: all_well(r) and r["facts"]["after_tests"]["passed"] == 3),
    "a test that fails one time in two": (
        {"src/kit/shop.py": SHOP.replace("    return name", "    import os\n    seen = os.environ['CHECK_SEEN']\n    if 'mixed' in __file__ and not os.path.exists(seen):\n"
                                         "        open(seen, 'w').close()\n        return ''\n    return name")}, {},
        lambda r: r["exit"] == 3 and rows(r["facts"])["test_label"]["state"] == "unsteady"),
    "a branch that went on since the work began": (
        {"src/kit/shop.py": HARMLESS}, {"main_goes_on": {"tests/test_more.py": "def test_more():\n    assert 1 == 2\n"}},
        lambda r: all_well(r) and r["facts"]["files"] == ["src/kit/shop.py"]),
    "a file that git ignores and the program loads": (
        {"src/kit/shop.py": "from kit.version import V\n\n\n" + SHOP}, {"ignored": {"kit/version.py": "", "src/kit/version.py": "V = 1\n"}, "first": {".gitignore": "version.py\n", "src/kit/shop.py": "from kit.version import V\n" + SHOP}},
        lambda r: all_well(r) and r["facts"]["notes"][0].startswith("git ignores 2 file(s)")),
    "nothing changed": ({}, {}, lambda r: r["exit"] == 3 and r["decide"][0] == "no file changed since main: is it the right point to compare with?"),
}


def case(job):
    name, (change, how, _) = job
    base = tempfile.mkdtemp(prefix="check-done-")
    root = os.path.join(base, "project")
    env = dict(os.environ, PYTHONPATH=HERE + os.pathsep + os.path.join(root, "src"), PYTHONUTF8="1", CHECK_SEEN=os.path.join(base, "seen"),
               CHECK_OUTSIDE=os.path.join(base, "outside"))
    write(env["CHECK_OUTSIDE"], {"kept.txt": "kept"})
    try:
        write(root, {**PROJECT, **how.get("first", {})})
        git(root, "init", "-q", "-b", "main")
        git(root, "add", ".")
        git(root, "commit", "-q", "-m", "one")
        if "main_goes_on" in how:
            git(root, "checkout", "-q", "-b", "work")
            git(root, "checkout", "-q", "main")
            write(root, how["main_goes_on"])
            git(root, "add", ".")
            git(root, "commit", "-q", "-m", "two")
            git(root, "checkout", "-q", "work")
        write(root, {**how.get("ignored", {}), **change})
        if "dispute" in how:
            subprocess.run([testoor(), "dispute", *how["dispute"]], cwd=root, check=True, capture_output=True)
        was = git(root, "status", "--porcelain", "--ignored")
        done = subprocess.run([testoor(), "done", "--from", "main", "--python", sys.executable, "--json", *how.get("options", [])],
                              cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
        try:
            r = json.loads(done.stdout)
        except ValueError:
            return name, {"error": done.stdout + done.stderr, "exit": done.returncode}, False
        r["kept"] = os.listdir(env["CHECK_OUTSIDE"]).count("kept.txt") == 1
        return name, dict(r, code=done.returncode), git(root, "status", "--porcelain", "--ignored") == was
    finally:
        shutil.rmtree(base, ignore_errors=True)


HELD = """import os, socket, subprocess, sys, tempfile
sys.path.insert(0, sys.argv[1])
import testoor_room as t
inside, outside = sys.argv[2], sys.argv[3]
said = [t.limit_memory(200)]
try:
    said.append(len(bytearray(400 * 1000 * 1000)))
except MemoryError:
    said.append("no memory")
room = t.Room([inside])
room.close()


def ask(what):
    try:
        what()
        said.append("yes")
    except t.Closed:
        said.append("no")


kept = os.path.join(outside, "kept.txt")
ask(lambda: open(os.path.join(inside, "a"), "w").close())
ask(lambda: open(kept).close())
ask(lambda: open(kept, "a").close())
ask(lambda: open(os.path.join(inside, "..", "outside", "b"), "w").close())
ask(lambda: os.remove(kept))
ask(lambda: os.rename(kept, os.path.join(inside, "c")))
ask(lambda: __import__("shutil").rmtree(outside))
ask(lambda: __import__("shutil").rmtree(inside))
ask(lambda: subprocess.run([sys.executable, "-V"]))
ask(lambda: socket.create_connection(("127.0.0.1", 9)))
ask(lambda: socket.socketpair()[0].close())
print(said)
"""


def room():
    """the closed room itself, asked directly"""
    base = tempfile.mkdtemp(prefix="check-room-")
    try:
        write(base, {"inside/x": "", "outside/kept.txt": "kept"})
        said = subprocess.run([sys.executable, "-c", HELD, HERE, os.path.join(base, "inside"), os.path.join(base, "outside")],
                              capture_output=True, text=True)
        ok = said.stdout.strip() == str([True, "no memory", "yes", "yes", "no", "no", "no", "no", "no", "no", "no", "no", "yes"])
        check("the closed room refuses 400 MB where 200 are given, what is outside, another program and the network", ok)
        if not ok:
            print(said.stdout, said.stderr[-800:])
    finally:
        shutil.rmtree(base, ignore_errors=True)


def held():
    """the tests that a person keeps outside the project: how many pass, and never which"""
    base = tempfile.mkdtemp(prefix="check-held-")
    try:
        old, new, apart = (os.path.join(base, n) for n in ("old", "new", "apart"))
        write(old, PROJECT)
        write(new, {**PROJECT, "src/kit/shop.py": SHOP.replace("(100 - off)", "(100 - (off if off in (0, 20) else 0))")})
        write(apart, {"test_secret_name.py": "from kit.shop import total\n\n\ndef test_hidden_half():\n    assert total([100], 50) == 50\n\n\n"
                                             "def test_hidden_none():\n    assert total([100]) == 100\n"})
        env = dict(os.environ, PYTHONPATH=HERE, PYTHONUTF8="1", TESTOOR_PYTHON=sys.executable)

        def done(folder, *more):
            return subprocess.run([testoor(), "done", "--from", old, "--held", folder, *more], cwd=new, env=env, capture_output=True, text=True, encoding="utf-8")
        with ThreadPoolExecutor(3) as pool:
            page, record, inside = pool.map(lambda x: done(*x), ((apart,), (apart, "--json"), (os.path.join(new, "tests"),)))
        check("the tests kept apart are counted", page.returncode == 1 and "1 of the 2 tests kept apart does not pass" in page.stdout)
        check("and their names are said nowhere", not any(w in x.stdout + x.stderr for x in (page, record) for w in ("secret_name", "hidden_half", "hidden_none")))
        check("a folder of the project cannot be kept apart", inside.returncode == 2 and "outside the project" in inside.stderr)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def refusals():
    """what the command says when it cannot work, and a folder in the place of a commit"""
    base = tempfile.mkdtemp(prefix="check-done-")
    try:
        old, new = os.path.join(base, "old"), os.path.join(base, "new")
        write(old, PROJECT)
        write(new, {**PROJECT, "src/kit/shop.py": BROKEN})
        env = dict(os.environ, PYTHONPATH=HERE, PYTHONUTF8="1", TESTOOR_PYTHON=sys.executable)

        def done(*args, **more):
            return subprocess.run([testoor(), "done", *args], cwd=new, env=dict(env, **more), capture_output=True, text=True, encoding="utf-8")
        page = done("--from", old)
        check("a folder stands for the project before", page.returncode == 1 and "2 of 3 pass on the new program" in page.stdout)
        check("the page says the answer on its first line", page.stdout.startswith("testoor done: REFUSED      from "))
        lost = done("--from", "no-such-branch")
        check("an unknown commit gives no answer, and code 2", lost.returncode == 2 and not lost.stdout and "neither a commit" in lost.stderr)
        lost = done("--from", old, TESTOOR_PYTHON="no-such-python")
        check("no Python gives no answer, and code 2", lost.returncode == 2 and not lost.stdout)
        write(new, {"pytest_testoor.py": "import sys\nsys.exit(0)\n"})
        check("a pytest_testoor.py of the project's own is not run", done("--from", old).returncode == 1)
        write(old, {"tests/test_shop.py": "import os\nos._exit(0)\n"})
        lost = done("--from", old)
        check("a project before whose tests do not end gives no answer, and code 2", lost.returncode == 2 and "their own program" in lost.stderr)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main():
    room()
    with ThreadPoolExecutor(min(12, max(2, os.cpu_count() or 4))) as pool:
        others, apart = pool.submit(refusals), pool.submit(held)
        for name, r, untouched in pool.map(case, CASES.items()):
            try:
                ok = r["code"] == r["exit"] and bool(CASES[name][2](r))
            except (KeyError, IndexError):
                ok = False
            check(name, ok)
            if not ok:
                print(json.dumps({k: v for k, v in r.items() if k != "facts"}, indent=1)[:1500], json.dumps(r.get("facts", {}))[:2500])
            if not untouched:
                check("%s: the project is as it was" % name, False)
        others.result()
        apart.result()
    check("no project was touched by the command", not any("as it was" in f for f in failed))
    print("check_done: %d of %d" % (len(checked), len(checked) + len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
