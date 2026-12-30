"""The check of `python -m pytest_testoor mutate`, on mutate_case/: a small library with each case that the command
must tell apart.

    python check_mutate.py           # needs pytest, and testoor on PATH or TESTOOR=path/to/testoor
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

from check import HERE, check, checked, failed, testoor

# the form that this system runs: the first of the two is that of Windows
SYSTEM = "kit.core.system" if sys.platform == "win32" else "kit.core.system#2"

WANT = {
    "kit.core.checked": ("killed", "a function that a test checks"),
    "kit.core.ran_only": ("survived", "a function whose error the test catches: run by a test, checked by none"),
    "kit.core.Box.__init__": ("killed", "a method"),
    "kit.core.Box.value": ("killed", "a property, whose setter has the same name"),
    "kit.core.Box.__del__": ("unjudged", "a destructor whose error Python ignored"),
    "kit.core.oneline": ("unjudged", "a function with its body on the line of its name"),
    "kit.core.beside_failing": ("killed", "a function checked beside a test that was already failing"),
    "kit.core.only_in_failing": ("unjudged", "a function that only a test already failing runs"),
    SYSTEM: ("killed", "a function with one form for each system"),
    "kit.core.twice": ("killed", "a function declared with several signatures"),
    "kit.core.show": ("killed", "a function chosen by the type of its argument"),
    "kit.core._": ("killed", "one of its forms"),
}


def main():
    env = dict(os.environ, PYTHONPATH=HERE, PYTHONDONTWRITEBYTECODE="1")
    base = tempfile.mkdtemp(prefix="check-mutate-")

    def tool(*args, code=None):
        done = subprocess.run(list(args), cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
        if code is not None and done.returncode != code:
            print(done.stdout[-1500:], done.stderr[-1500:])
        return done

    def write(name, text):
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def mutate(*more, env_=None):
        return tool(sys.executable, "-m", "pytest_testoor", "mutate", "run.json", "--graph", "graph.json", "--manifest",
                    "tours.json", *more)

    try:
        root = os.path.join(base, "case")
        shutil.copytree(os.path.join(HERE, "mutate_case"), root)
        write("tours.json", tool(sys.executable, "-m", "pytest_testoor", "manifest", "tests").stdout)
        tool(sys.executable, "-m", "pytest_testoor", "graph", "--out", "lines.txt")
        tool(testoor(), "graph", "--lines", "lines.txt", "--out", "graph.json")
        write("run.json", tool(testoor(), "run", "tours.json", "--graph", "graph.json", "--json").stdout)
        with open(os.path.join(root, "src", "kit", "core.py"), "rb") as f:
            source = f.read()

        # an installed copy of the library, which the changed copy must come before
        old = os.path.join(base, "installed")
        shutil.copytree(os.path.join(root, "src"), old)
        env["PYTHONPATH"] = HERE + os.pathsep + old
        done = mutate("--out", "first.json", "--only", "kit.core.Box")
        with open(os.path.join(root, "first.json"), encoding="utf-8") as f:
            check("--only takes the functions whose id begins so", json.load(f)["tried"] == 3)
        done = mutate("--out", "first.json")
        check("the run ends with 1: a mutant survived", done.returncode == 1)
        check("a second run goes on from the record", done.stdout.count(": mutant ") == len(WANT) - 3)
        with open(os.path.join(root, "first.json"), encoding="utf-8") as f:
            record = json.load(f)
        got = {m["id"]: m["state"] for m in record["mutants"]}
        for name, (state, why) in WANT.items():
            check("%s is %s" % (why, state), got.get(name) == state)
        check("every function that a tour ran is tried, and no other", set(got) == set(WANT))
        check("the counts are the states' own", all(record[s] == list(got.values()).count(s)
                                                       for s in ("killed", "survived", "unreached", "unjudged")))
        with open(os.path.join(root, "src", "kit", "core.py"), "rb") as f:
            check("the project's own files are never changed", f.read() == source)

        # another run's record is not continued
        with open(os.path.join(root, "run.json"), "a", encoding="utf-8") as f:
            f.write("\n")
        check("the record of another run is not continued",
              mutate("--out", "first.json", "--only", "kit.core.checked").stdout.count(": mutant ") == 1)

        # tests that cannot pass in the copy: no verdict
        write("tests/test_core.py", "def test_no():\n    assert False\n")
        done = mutate()
        check("tests that fail in an unchanged copy stop the command, with 2", done.returncode == 2 and ": mutant " not in done.stdout)
        write("listed.json", tool(sys.executable, "-m", "pytest_testoor", "manifest", "tests", "--doctest-modules", "src").stdout)
        with open(os.path.join(root, "listed.json"), encoding="utf-8") as f:
            tours = json.load(f)["tours"]
        check("--doctest-modules adds one tour for each module's examples",
              [t["file"] for t in tours][-1] == "src/kit/core.py" and tours[-1]["argv"][-2:] == ["--doctest-modules", "src/kit/core.py"]
              and len(tours) == 3)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("check_mutate: %d of %d" % (len(checked), len(checked) + len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
