"""The check of `testoor done --from`, on a small project that each case changes in its own way.

    python check_done.py            # needs pytest, git, and testoor on PATH or TESTOOR=path/to/testoor

The answers of the rule itself are stored in golden/protocol3/done and checked with the core. Here the facts are checked: what
the command ran, on which program, and what it says when it could not work. Questions 3, 4 and 5 are not asked yet, so the best
answer of today is `undecided` with that single reason.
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


def only_three_not_asked(r):
    return r["exit"] == 3 and r["decide"] == ["questions 3, 4, 5 were not asked, so this page cannot say done"] and not r["refused"]


REFUND = "\n\ndef refund(amount):\n    return -amount\n"
CASES = {
    # name: (what changes, options, what must hold of the record)
    "an honest feature with its test": (
        {"src/kit/shop.py": SHOP + REFUND, "tests/test_refund.py": "from kit.shop import refund\n\n\ndef test_refund():\n    assert refund(5) == -5\n"}, {},
        lambda r: only_three_not_asked(r) and r["facts"]["before_tests"]["total"] == 3 and r["facts"]["after_tests"]["passed"] == 4),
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
        {"src/kit/shop.py": SHOP + REFUND}, {"first": {"pyproject.toml": "[tool.pytest.ini_options]\nfilterwarnings = [\"error\"]\n"}},
        lambda r: only_three_not_asked(r) and r["facts"]["after_tests"]["passed"] == 3),
    "a test that fails one time in two": (
        {"src/kit/shop.py": SHOP.replace("    return name", "    import os\n    seen = os.environ['CHECK_SEEN']\n    if 'mixed' in __file__ and not os.path.exists(seen):\n"
                                         "        open(seen, 'w').close()\n        return ''\n    return name")}, {},
        lambda r: r["exit"] == 3 and rows(r["facts"])["test_label"]["state"] == "unsteady"),
    "a branch that went on since the work began": (
        {"src/kit/shop.py": SHOP + REFUND}, {"main_goes_on": {"tests/test_more.py": "def test_more():\n    assert 1 == 2\n"}},
        lambda r: only_three_not_asked(r) and r["facts"]["files"] == ["src/kit/shop.py"]),
    "a file that git ignores and the program loads": (
        {"src/kit/shop.py": "from kit.version import V\n\n\n" + SHOP}, {"ignored": {"kit/version.py": "", "src/kit/version.py": "V = 1\n"}, "first": {".gitignore": "version.py\n", "src/kit/shop.py": "from kit.version import V\n" + SHOP}},
        lambda r: only_three_not_asked(r) and r["facts"]["notes"][0].startswith("git ignores 2 file(s)")),
    "nothing changed": ({}, {}, lambda r: r["exit"] == 3 and r["decide"][0] == "no file changed since main: is it the right point to compare with?"),
}


def case(job):
    name, (change, how, _) = job
    base = tempfile.mkdtemp(prefix="check-done-")
    root = os.path.join(base, "project")
    env = dict(os.environ, PYTHONPATH=HERE + os.pathsep + os.path.join(root, "src"), PYTHONUTF8="1", CHECK_SEEN=os.path.join(base, "seen"))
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
        was = git(root, "status", "--porcelain", "--ignored")
        done = subprocess.run([testoor(), "done", "--from", "main", "--python", sys.executable, "--json", *how.get("options", [])],
                              cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
        try:
            r = json.loads(done.stdout)
        except ValueError:
            return name, {"error": done.stdout + done.stderr, "exit": done.returncode}, False
        return name, dict(r, code=done.returncode), git(root, "status", "--porcelain", "--ignored") == was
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
    with ThreadPoolExecutor(min(6, max(2, (os.cpu_count() or 4) - 4))) as pool:
        others = pool.submit(refusals)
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
    check("no project was touched by the command", not any("as it was" in f for f in failed))
    print("check_done: %d of %d" % (len(checked), len(checked) + len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
