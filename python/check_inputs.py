"""The check of testoor_inputs: the stored answers of Testoor's core, and a suite of rules run by pytest and by Testoor.

    python check_inputs.py           # needs pytest, and testoor on PATH or TESTOOR=path/to/testoor
"""

import json
import os
import subprocess
import sys

from check import HERE, check, checked, claims, failed, testoor
from testoor_inputs import Domain, for_all

GOLDEN = os.path.join(HERE, "..", "golden", "protocol3", "domains", "cases.jsonl")


def value(domain, shown):
    """the value that a stored input shows, found again among those that the kinds can hold"""
    def back(kind, x):
        name = type(kind).__name__
        if name == "_Dec":
            return next(i for i in range(kind.size) if kind.shown(i) == x)
        if name == "_One":
            return kind.options.index(x)
        if name == "_List":
            return tuple(back(kind.item, y) for y in x)
        if name == "_Either":
            w = next(w for w, k in enumerate(kind.kinds) if (type(k).__name__ == "_Int") == isinstance(x, int))
            return w, back(kind.kinds[w], x)
        return x
    return tuple(back(k, shown[n]) for n, k in zip(domain.names, domain.kinds))


def stored():
    wrong = {"inputs": 0, "shrink": 0, "refused": 0}
    counts = dict(wrong)
    with open(GOLDEN, encoding="utf-8") as f:
        cases = [json.loads(line) for line in f]
    for case in cases:
        ask, want = case["request"], case["answer"] and json.loads(case["answer"])
        try:
            d = Domain(ask["domain"])
        except ValueError:
            d = None
        if want is None or d is None:
            counts["refused"] += 1
            wrong["refused"] += (want is None) != (d is None)
        elif ask["op"] == "inputs":
            got = list(d.inputs(float(ask["seed"]), ask["tries"]))
            counts["inputs"] += 1
            wrong["inputs"] += (([d.shown(v) for v in got], d.every(ask["tries"]), d.size)
                                != (want["inputs"], want["exhaustive"], want.get("of"))
                                or [json.loads(d.json(v)) for v in got] != want["inputs"])
        else:
            counts["shrink"] += 1
            wrong["shrink"] += [d.shown(v) for v in d.simpler(value(d, ask["input"]))] != want["candidates"]
    check("the core's inputs, %d stored answers of %d" % (counts["inputs"] - wrong["inputs"], counts["inputs"]), not wrong["inputs"] and counts["inputs"] > 30)
    check("the core's simpler inputs, %d of %d" % (counts["shrink"] - wrong["shrink"], counts["shrink"]), not wrong["shrink"] and counts["shrink"] > 15)
    check("the texts that the core refuses, %d of %d" % (counts["refused"] - wrong["refused"], counts["refused"]), not wrong["refused"] and counts["refused"] > 15)


def refusals():
    def refused(kind, make):
        try:
            make()
        except kind as e:
            return str(e)
        return ""

    def takes_n(n): pass
    async def later(n): pass
    check("a rule whose test has no such argument says which one", "named m" in refused(TypeError, lambda: for_all("m int 0..1")(takes_n)))
    check("an async test is refused", "async" in refused(TypeError, lambda: for_all("n int 0..1")(later)))
    check("no try at all is refused", refused(ValueError, lambda: for_all("n int 0..1", tries=0)))
    answers = iter([False, True])

    def two_answers(n):
        assert next(answers, True)
    check("a test that fails, then passes, on one input is said to give two answers",
          "two answers" in refused(AssertionError, for_all("n int 0..0")(two_answers)))


def recipe():
    with open(os.path.join(HERE, "inputs_case", "tests", "test_tree.py"), encoding="utf-8") as f:
        text = f.read()
    with open(os.path.join(HERE, "README.md"), encoding="utf-8") as f:
        check("the guide's recipe for a tree is the test that runs here", "```python\n" + text + "```" in f.read().replace("\r\n", "\n"))


def suite():
    cwd = os.path.join(HERE, "inputs_case")
    env = dict(os.environ, PYTHONPATH=HERE, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")
    check("plain pytest runs the rules as tests: 10 passed, 3 failed, 1 skipped, 1 expected to fail",
          "3 failed, 10 passed, 1 skipped, 1 xfailed" in done.stdout)
    check("a failure says the simplest input found, the seed and the first one",
          'for_all: false for {"xs":[-3]}  (seed 5, input 2 of 200, made simpler 5 times from {"xs":[-4,-2,-2,-5,5,1]})' in done.stdout)
    for watch in ["monitoring", "profile"] if hasattr(sys, "monitoring") else ["profile"]:
        env["TESTOOR_WATCH"] = watch
        print("the rules watched by %s" % watch)

        def tool(*args):
            return subprocess.run(list(args), cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")

        made = []

        def write(name, text):
            made.append(os.path.join(cwd, name))
            with open(made[-1], "w", encoding="utf-8") as f:
                f.write(text)

        try:
            write("tours.json", tool(sys.executable, "-m", "pytest_testoor", "manifest", "tests").stdout)
            write("lines.txt", tool(sys.executable, "-m", "pytest_testoor", "graph").stdout)
            write("graph.json", tool(testoor(), "graph", "--lines", "lines.txt").stdout)
            record = json.loads(tool(testoor(), "run", "tours.json", "--graph", "graph.json", "--ladder", "--values", "--json").stdout)
        finally:
            for path in made:
                os.remove(path)
        tours = {t["file"]: t for t in record["tours"]}
        t = tours["tests/test_rules.py"]
        rules = {p["id"]: p for p in t["properties"]}
        check("one claim for each test, as pytest counts them: 7 kept, 3 not, 1 skipped", (t["kept"], t["diverged"], t["unjudged"]) == (7, 3, 1))
        check("a rule that held says how many inputs, and names the functions that it ran",
              rules["test_join"] == {"id": "test_join", "nodes": ["shop.join"], "domain": "a text 0..3 of mixed; b text 0..3 of mixed",
                                     "seed": 5, "tried": 100, "exhaustive": False, "held": True})
        check("a rule tried on every value says so", (rules["test_discount"]["exhaustive"], rules["test_discount"]["of"]) == (True, 26))
        check("a rule that is false gives its simplest input", (rules["test_total"]["counterexample"], rules["test_total"]["shrinks"]) == ({"xs": [-3]}, 5))
        check("its claim says what the test found", claims(t)["property test_total"]["got"] == "assert -4 == -3")
        check("a function met by an earlier test is still the rule's", rules["test_total"]["nodes"] == ["shop.half", "shop.total"])
        check("a rule in a class, with a fixture and a parameter", rules["test_mixed[1]"]["tried"] == 10)
        check("each input is a new one: a test may change what it receives", rules["test_changes_what_it_gets"]["held"])
        check("a rule marked xfail is the test's claim, kept", claims(t)["test_known"]["state"] == "kept" and "test_known" not in rules)
        grades = {n["id"]: n["grade"] for n in record["ladder"]["nodes"]}
        check("a function of a rule that held is generalised, one tried on every value is exhausted, and a plain test's is exemplified",
              (grades["money.join"], grades["money.halve"], grades["money.plain"]) == ("generalised", "exhausted", "exemplified"))


def main():
    stored()
    refusals()
    recipe()
    suite()
    print("check_inputs: %d of %d" % (len(checked), len(checked) + len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
