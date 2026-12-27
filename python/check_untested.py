"""The check of `python -m pytest_testoor untested`, on untested_case/, and of what is said of a test file that cannot be read.

    python check_untested.py         # needs pytest, and testoor on PATH or TESTOOR=path/to/testoor
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

from check import HERE, check, checked, claims, failed, testoor

WANT = {
    "kit.no_test_names_it": "no test names it",
    "kit.named_not_run": "a test names it, and does not run it",
    "kit.for_a_skipped_test": "a test skipped here names it",
    "kit.on_that_system": "a form for another system",
    "kit.Whole.one": "no test names it",
    "kit.Whole.two": "no test names it",
    "kit.Part.name": "no test names it",      # `name` is a word of a test file that never speaks of Part
    "kit.Part.__repr__": "a test names it, and does not run it",
}

UNREAD = {
    "test_module.py": ("import json\nimport nothing_here\n", "line 2, ModuleNotFoundError: No module named 'nothing_here'"),
    "test_library.py": ("import importlib.metadata as m\nV = m.version('no-such-lib')\n",
                        "line 2, PackageNotFoundError: No package metadata was found for no-such-lib"),
    "test_syntax.py": ("x = 1\n\ndef test_a(:\n    pass\n", "line 3, SyntaxError: "),
    "test_no_word.py": ("raise ValueError()\n", "line 1, ValueError"),
    "test_false.py": ("assert 1 == 2, 'two ] lines\\nof text'\n", "line 1, AssertionError: two ] lines"),
}


# the form of `console` that this system does not use, and the one that it does
OTHER, USED = ("kit.console#2", "kit.console") if sys.platform.startswith("win") else ("kit.console", "kit.console#2")
WANT[OTHER] = "a form for another system"


def main():
    env = dict(os.environ, PYTHONPATH=HERE, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    base = tempfile.mkdtemp(prefix="check-untested-")

    def tool(*args):
        return subprocess.run(list(args), cwd=root, env=env, capture_output=True, text=True, encoding="utf-8").stdout

    def write(name, text):
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def record(*more):
        write("tours.json", tool(sys.executable, "-m", "pytest_testoor", "manifest", "tests", *more))
        write("lines.txt", tool(sys.executable, "-m", "pytest_testoor", "graph"))
        write("graph.json", tool(testoor(), "graph", "--lines", "lines.txt"))
        write("run.json", tool(testoor(), "run", "tours.json", "--graph", "graph.json", "--json"))
        with open(os.path.join(root, "run.json"), encoding="utf-8") as f:
            return json.load(f)

    try:
        root = os.path.join(base, "case")
        shutil.copytree(os.path.join(HERE, "untested_case"), root)
        record()
        said = tool(sys.executable, "-m", "pytest_testoor", "untested", "run.json", "--graph", "graph.json", "--out", "u.json")
        with open(os.path.join(root, "u.json"), encoding="utf-8") as f:
            u = json.load(f)
        got = {n["id"]: n["why"] for n in u["nodes"]}
        for name, why in WANT.items():
            check("%s: %s" % (name, why), got.get(name) == why)
        check("a function that a test ran is not in the list, nor any other", set(got) == set(WANT))
        check("the class that no test runs is named first", u["classes"] == ["kit.Whole"]
              and "no test runs at all: kit.Whole (2 methods)" in said.splitlines()[1])
        check("the form that this system uses is said",
              [n.get("used") for n in u["nodes"] if n["id"] == OTHER] == [USED] and "(this system uses %s)" % USED in said)
        check("the test that names a function is said", "(tests/test_kit.py::test_skipped)" in said)
        check("the functions that no test names come before the others",
              [n["why"] for n in u["nodes"]] == sorted((n["why"] for n in u["nodes"]), key=list(u["counts"]).index))

        whole = {n["id"] for t in record()["tours"] for n in t.get("nodes", [])}
        with open(os.path.join(root, "beside.py"), "w", encoding="utf-8") as f:
            f.write("def other():\n    return 1\n")
        with open(os.path.join(root, "tests", "test_beside.py"), "w", encoding="utf-8") as f:
            f.write("import beside\n\n\ndef test_other():\n    assert beside.other() == 1\n")
        one = {n["id"] for t in record("--src", "kit.py")["tours"] for n in t.get("nodes", [])}
        check("--src takes a library of one file, and no other file", one == whole and "kit.ran" in one)

        shutil.rmtree(os.path.join(root, "tests"))
        os.mkdir(os.path.join(root, "tests"))
        for name, (text, _) in UNREAD.items():
            write("tests/" + name, text)
        tours = {t["file"]: t for t in record()["tours"]}
        for name, (_, why) in UNREAD.items():
            t = tours["tests/" + name]
            begins = "the file tests/%s can be collected: %s" % (name, why)
            check("%s is not read, and the claim says why: %s" % (name, why),
                  t["end"] == "broke" and any(c.startswith(begins) for c in claims(t)))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("check_untested: %d of %d" % (len(checked), len(checked) + len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
