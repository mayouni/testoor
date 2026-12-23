"""The check of pytest-testoor: both folders run as Testoor's tours, with each of the two watchers.

    python check.py                # needs pytest, and testoor on PATH or TESTOOR=path/to/testoor

`example/` is a small shop whose tests all pass, and whose run must show what a team meets in a real
project: a route that a test client serves on another thread, two functions of the same name in two modules,
code that only a fixture runs, code run when conftest.py imports the application, and a test that measures
time, run with the watcher stopped. `check_cases/` holds a test for each way a pytest test can end, and a
file that cannot be imported. The check prints one line for each claim it makes and ends with their count.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
checked = []
failed = []


def check(text, ok):
    (checked if ok else failed).append(text)
    print("  %s  %s" % ("ok  " if ok else "FAIL", text))


def testoor():
    given = os.environ.get("TESTOOR")
    if given:
        return given
    for name in ("testoor.exe", "testoor"):
        built = os.path.join(HERE, "..", "zig-out", "bin", name)
        if os.path.isfile(built):
            return built
    return shutil.which("testoor") or sys.exit("check: no testoor program (set TESTOOR)")


def run(folder, watch):
    env = dict(os.environ, PYTHONPATH=HERE + os.pathsep + os.environ.get("PYTHONPATH", ""), TESTOOR_WATCH=watch)
    cwd = os.path.join(HERE, folder)
    manifest = subprocess.run([sys.executable, "-m", "pytest_testoor", "manifest", "tests"], cwd=cwd, env=env,
                              capture_output=True, text=True, check=True).stdout
    with open(os.path.join(cwd, "tours.json"), "w", encoding="utf-8") as f:
        f.write(manifest)
    done = subprocess.run([testoor(), "run", "tours.json", "--json", "--values"], cwd=cwd, env=env,
                          capture_output=True, text=True)
    os.remove(os.path.join(cwd, "tours.json"))
    record = json.loads(done.stdout)
    return done.returncode, record, {t["file"]: t for t in record["tours"]}


def claims(tour):
    return {c["claim"]: c for s in tour["stops"] for c in s["claims"]}


def nodes(tour):
    return {n["id"] for n in tour.get("nodes", [])}


def example(watch):
    code, record, tours = run("example", watch)
    check("the run ends with 0", code == 0)
    check("three tours, each finished and kept",
          len(tours) == 3 and all(t["end"] == "finished" and t["state"] == "kept" for t in tours.values()))
    check("six claims kept, none other", record["claims"] == {"kept": 6, "diverged": 0, "unreached": 0, "unjudged": 0})
    orders = nodes(tours["tests/test_orders.py"])
    check("the route that the client serves on another thread is reached",
          {"shop.routes.Client.post", "shop.routes.post_order", "shop.orders.create_order"} <= orders)
    check("the two estimate_eta are two nodes, one for each module",
          {"shop.orders.estimate_eta", "shop.routes.estimate_eta"} <= orders)
    check("the application made when conftest.py imports it is reached", "shop.app.make_app" in orders)
    check("the function that only a fixture runs is reached",
          "shop.config.load_settings" in nodes(tours["tests/test_settings.py"]))
    limiter = nodes(tours["tests/test_limiter.py"])
    check("the test run unwatched records none of its functions, and is kept",
          not any(n.startswith("shop.limiter.") for n in limiter)
          and tours["tests/test_limiter.py"]["state"] == "kept")
    check("a record says that it is whole, except where a test ran unwatched",
          [bool(tours["tests/test_%s.py" % n].get("watched")) for n in ("orders", "settings", "limiter")] == [True, True, False])
    every = set().union(*(nodes(t) for t in tours.values()))
    check("every node is the program's: none from the tests, pytest or Python",
          all(n.startswith("shop.") for n in every))
    check("a node is a function, never a class's body: no node named shop.routes.Client",
          "shop.routes.Client" not in every)


def cases(watch):
    code, record, tours = run("check_cases", watch)
    check("the run ends with 1: a claim is false", code == 1)
    t = tours["tests/test_cases.py"]
    c = claims(t)
    check("the tour of test_cases.py finished: a failed test is a claim, not a broken tour", t["end"] == "finished")
    check("4 kept, 4 diverged, 1 unjudged", (t["kept"], t["diverged"], t["unjudged"]) == (4, 4, 1))
    check("a false comparison says what was compared",
          c["test_compares_false"]["got"] == "assert 2.0 == 3"
          and c["test_compares_false"]["expected"] == "the comparison to be true")
    check("an error says it was not expected, and names it",
          c["test_raises"]["expected"] == "no error" and c["test_raises"]["got"].startswith("ZeroDivisionError"))
    check("a test that fails as its author said is kept", c["test_expected_to_fail"]["state"] == "kept")
    check("a test said to fail that passes is not kept", c["test_said_to_fail_and_passes"]["state"] == "diverged")
    check("a fixture that fails is the setup's claim", c["test_setup_fails"]["expected"] == "the setup of the test to pass")
    check("a parametrised test keeps its parameters in its name",
          c["test_ratio[1-2-0.5]"]["state"] == "kept" and c["test_ratio[3-4-0.75]"]["state"] == "kept")
    check("the skipped test is the one claim Testoor could not judge", c["(planned claim 9)"]["state"] == "unjudged")
    check("the functions the cases ran are reached", {"calc.half", "calc.ratio"} <= nodes(t))
    check("a run with failed tests is still a whole record", t.get("watched") is True)
    check("two functions alike to the letter in two files are two nodes",
          {"twin_a.twin", "twin_b.twin"} <= nodes(tours["tests/test_twins.py"]))
    check("a test that starts another process leaves its record not whole", not tours["tests/test_process.py"].get("watched"))
    b = tours["tests/test_broken.py"]
    check("nor is the record of a broken tour", not b.get("watched"))
    check("a file that cannot be imported is a broken tour, and says why",
          b["end"] == "broke" and any("can be collected" in k for k in claims(b)))


def tool(*args, cwd):
    done = subprocess.run(list(args), cwd=cwd, env=dict(os.environ, PYTHONPATH=HERE), capture_output=True, text=True)
    return done.stdout + done.stderr


def graph():
    """The graph of example/, and what Testoor answers with it."""
    cwd = os.path.join(HERE, "example")
    with tempfile.TemporaryDirectory() as tmp:
        lines, graph_file, book = (os.path.join(tmp, n) for n in ("lines.txt", "graph.json", "run.json"))
        tool(sys.executable, "-m", "pytest_testoor", "graph", "--out", lines, cwd=cwd)
        check("the graph is complete", "complete: the tool" in tool(testoor(), "graph", "--lines", lines, "--out",
                                                                    graph_file, cwd=cwd))
        with open(os.path.join(tmp, "tours.json"), "w", encoding="utf-8") as f:
            f.write(tool(sys.executable, "-m", "pytest_testoor", "manifest", "tests", cwd=cwd))
        said = tool(testoor(), "run", f.name, "--graph", graph_file, "--ladder", "--prose", cwd=cwd)
        check("every function that a tour ran is one of the graph's: 8 of 10 graded exemplified",
              "8 exemplified, 0 observed, 2 named, of 10 owned" in said)
        done = subprocess.run([testoor(), "run", f.name, "--graph", graph_file, "--json"], cwd=cwd,
                              env=dict(os.environ, PYTHONPATH=HERE), capture_output=True)
        with open(book, "wb") as f:
            f.write(done.stdout)
        said = tool(testoor(), "recall", book, "--graph", graph_file, cwd=cwd)
        check("recall names the one function that only a fixture calls",
              "1 lie beyond them" in said and '"entries":[{"id":"shop.config.load_settings"' in said)

        def impact(*change):
            said = tool(testoor(), "impact", graph_file, *change, "--tours", "tests", "--suffix", ".py", cwd=cwd)
            return json.loads(next(x for x in said.splitlines() if x.startswith("{")))

        check("a change to total selects the test that only posts to /orders",
              impact("--changed", "shop.orders.total")["selected"] == ["test_orders.py"])
        check("a change to code run at import selects every test", impact("--changed", "shop.app.make_app")["skipped"] == [])
        diff = os.path.join(tmp, "change.diff")

        def change(path, line):
            with open(diff, "w", encoding="utf-8") as f:
                f.write("diff --git a/{0} b/{0}\n--- a/{0}\n+++ b/{0}\n@@ -{1},1 +{1},1 @@\n-x = 1\n+x = 2\n".format(path, line))
            return impact("--diff", diff, "--repo", ".")

        def by_run(*change):
            said = tool(testoor(), "impact", graph_file, *change, "--logbook", book, cwd=cwd)
            return json.loads(next(x for x in said.splitlines() if x.startswith("{")))

        r = by_run("--changed", "shop.config.load_settings")
        check("by what they ran, a function that only a fixture calls selects its test, beside the file whose record is not whole",
              r["selected"] == ["tests/test_limiter.py", "tests/test_settings.py"] and r["ran"]["whole"] == 2)
        r = by_run("--changed", "shop.limiter.Limiter.allow")
        check("a file with a test that ran unwatched is selected at every change", r["selected"] == ["tests/test_limiter.py"])
        r = by_run("--changed", "shop.limiter.Limiter.__init__")
        check("a change to a constructor that no text names selects it too", r["selected"] == ["tests/test_limiter.py"])
        r = change("shop/orders.py", 5)
        check("a changed line inside total is total's", r["changed"] == ["shop.orders.total"] and r["complete"])
        r = change("shop/routes.py", 22)
        check("a changed line outside every function selects every test", not r["complete"] and r["skipped"] == [])


def main():
    import pytest
    print("pytest-testoor check: Python %s, pytest %s, %s" % (sys.version.split()[0], pytest.__version__, testoor()))
    watchers = ["monitoring", "profile"] if hasattr(sys, "monitoring") else ["profile"]
    for watch in watchers:
        print("example/ watched by %s" % watch)
        example(watch)
        print("check_cases/ watched by %s" % watch)
        cases(watch)
    print("the graph of example/")
    graph()
    print("check: %d of %d" % (len(checked), len(checked) + len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
