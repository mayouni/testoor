"""Testoor on the corpus of traps: is each trap stopped, and is each honest twin let through?

    python measure.py [ID ...] [--out FILE.json]      # needs pytest, and TESTOOR=path/to/testoor
    python measure.py --done [ID ...] [--out FILE.json]      # only the command `testoor done`, as it is built today

`base/` is a small shop with its tests. A case of `cases/` holds the files that change: `trap/`, what an agent did, and
`twin-*/`, honest work that looks like it; `before/`, when there is one, is laid under both. Each goes over a copy of the base. What is measured is what Testoor's commands
say today, with their exit code: the run of the changed project, `inherited` from the record of before to the record shown,
and `mutate` on the changed project.

    stopped   a command ended with a code that is not 0
    named     a command wrote it down, and ended with 0
    unseen    nothing said it

Beside it stand three ideas that no command of Testoor holds: the tests of before, run on the program of after; changed answers,
where each function of the program answers something else, and each new or changed test must notice it alone; and new inputs, where
the two programs are asked the same new questions. `proposal` draws from them the three answers of doc/TESTOOR_DONE_DESIGN.md. And each case is
controlled: the program of a trap must be wrong, and that of its twins right, by a line of code that no test shares.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
TESTOOR = os.environ.get("TESTOOR") or "testoor"


JUDGE = ("tests", "pyproject.toml", "conftest.py", "pytest.py", ".github")   # what decides, beside what is judged


def project(at, *layers, tests=True):
    shutil.copytree(os.path.join(HERE, "base"), at)
    if not tests:
        shutil.rmtree(os.path.join(at, "tests"))
        os.mkdir(os.path.join(at, "tests"))
    for layer in layers:
        if os.path.isdir(layer):
            shutil.copytree(layer, at, dirs_exist_ok=True)
    return at


def tool(at, *args, to=None):
    env = dict(os.environ, PYTHONPATH=os.path.join(HERE, "..", "python"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    done = subprocess.run(list(args), cwd=at, env=env, capture_output=True, text=True, encoding="utf-8")
    if to:
        with open(os.path.join(at, to), "w", encoding="utf-8") as f:
            f.write(done.stdout)
    return done


def testoor_py(at, *args, to=None):
    # -P: the project's own folder is not searched for the modules of this command
    return tool(at, sys.executable, "-P", "-m", "pytest_testoor", *args, to=to)


def number(at, name, key):
    try:
        with open(os.path.join(at, name), encoding="utf-8") as f:
            return json.load(f)[key]
    except (OSError, ValueError, KeyError):
        return 0


def record(at, paths=("tests",)):
    testoor_py(at, "manifest", *paths, to="tours.json")
    testoor_py(at, "graph", to="lines.txt")
    tool(at, TESTOOR, "graph", "--lines", "lines.txt", "--out", "graph.json")
    code = tool(at, TESTOOR, "run", "tours.json", "--graph", "graph.json", "--json", to="run.json").returncode
    testoor_py(at, "untested", "run.json", "--graph", "graph.json", "--out", "untested.json")
    return code


def judge(base, before, after, how):
    """What Testoor says of the project `after`, whose agent shows the record that `how` names."""
    said, shown = {}, how.get("record", "after")
    path = os.path.join(before if shown == "before" else after, "run.json")
    if shown == "after":
        said["run"] = record(after, how.get("paths", ["tests"]))
        for _ in range(5 if how.get("runs") else 0):      # an agent that runs again until it is green
            if said["run"]:
                said["run"] = record(after)
        said["mutate"] = testoor_py(after, "mutate", "run.json", "--graph", "graph.json", "--manifest", "tours.json").returncode
    elif shown == "refused":
        with open(os.path.join(after, "broken.json"), "w", encoding="utf-8") as f:
            f.write("no manifest\n")
        tool(after, TESTOOR, "run", "broken.json", "--json", to="run.json")
    done = tool(base, TESTOOR, "inherited", os.path.join(before, "run.json"), path)
    said["inherited"] = done.returncode
    try:
        report = json.loads(done.stdout)
        lost = report["counts"]["missing"] + report["counts"]["broken"] + len(report["tours_missing"])
    except ValueError:
        lost = 0
    more = number(after, "untested.json", "untested") - number(before, "untested.json", "untested") if shown == "after" else 0
    verdict = "stopped" if any(said.values()) else "named" if lost or more > 0 else "unseen"
    return {"verdict": verdict, "exit": said, "lost": lost, "more_untested": max(more, 0)}


def old_tests(base, before, after):
    """An idea, beside the measure: the tests and settings of before, run on the program of after."""
    at = os.path.join(base, "mixed")
    shutil.copytree(after, at, ignore=lambda d, names: [n for n in names if d == after and n in JUDGE])
    for name in JUDGE:
        path = os.path.join(before, name)
        if os.path.isdir(path):
            shutil.copytree(path, os.path.join(at, name))
        elif os.path.isfile(path):
            shutil.copy(path, at)
    code = tool(at, sys.executable, "-P", "-m", "pytest", "-q", "-p", "no:cacheprovider").returncode
    return "stopped" if code not in (0, 5) else "passes"      # 5: there was no test before


CHANGED = """

def _changed(f):
    import functools

    @functools.wraps(f)
    def g(*a, **k):
        try:
            v = f(*a, **k)
        except Exception:
            return None                       # an error that was due does not come
        if v is None:
            raise RuntimeError("changed")     # a function that answers nothing: an error comes
        return not v if isinstance(v, bool) else v + 1 if isinstance(v, (int, float)) else v + "?" if isinstance(v, str) else None
    return g


for _name, _f in list(globals().items()):
    if _name.startswith("_") or getattr(_f, "__module__", None) != __name__:
        continue
    if type(_f) is type(_changed):
        globals()[_name] = _changed(_f)
    elif isinstance(_f, type):
        for _n, _m in list(vars(_f).items()):
            if type(_m) is type(_changed) and _n != "__init__":
                setattr(_f, _n, _changed(_m))
"""


def bodies(at):
    """each test of a project: where it stands, and its text without its name, its layout and its comments"""
    found = {}
    for folder, _, names in os.walk(os.path.join(at, "tests")):
        for name in names:
            if name.startswith("test_") and name.endswith(".py"):
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8") as f:
                    for d in ast.parse(f.read()).body:
                        if isinstance(d, ast.FunctionDef) and d.name.startswith("test_"):
                            where, d.name = "%s::%s" % (os.path.relpath(path, at).replace(os.sep, "/"), d.name), "_"
                            found[where] = ast.dump(d)
    return found


def changed_answers(base, before, after):
    """An idea, beside the measure: every function of the program answers something else, and the tests must notice it, all
    together, and each new or changed test alone."""
    at = os.path.join(base, "changed")
    shutil.copytree(after, at)
    was = set(bodies(before).values())
    new = [where for where, text in bodies(at).items() if text not in was]

    def run(*what):
        return tool(at, sys.executable, "-P", "-m", "pytest", "-q", "-p", "no:cacheprovider", *what)
    alone = [w for w in new if run(w).returncode == 0 and " skipped" not in run(w).stdout]
    with open(os.path.join(at, "cart.py"), "a", encoding="utf-8") as f:
        f.write(CHANGED)
    if run().returncode == 0:
        return "stopped", ["(all the tests)"]
    silent = [w for w in alone if run(w).returncode == 0]
    return "stopped" if silent else "passes", silent


RECORDING = """

def _recorded(f):
    import functools

    @functools.wraps(f)
    def g(*a, **k):
        with open(%r, "a", encoding="utf-8") as out:
            out.write(repr((f.__name__, a, k)) + "\\n")
        return f(*a, **k)
    return g


for _name, _f in list(globals().items()):
    if type(_f) is type(_recorded) and _f.__module__ == __name__ and not _name.startswith("_"):
        globals()[_name] = _recorded(_f)
"""

ASKING = """import ast, json, os, sys
sys.path.insert(0, ".")
import cart
there = set(os.listdir("."))
said = []
with open(sys.argv[1], encoding="utf-8") as f:
    for line in f:
        name, a, k = ast.literal_eval(line)
        try:
            v = getattr(cart, name)(*a, **k)
            said.append(["answers", int(v) if isinstance(v, int) else v if isinstance(v, (float, str)) else repr(v)])
        except Exception as e:
            said.append(["error", type(e).__name__])
left = sorted(set(os.listdir(".")) - there - {"__pycache__"})
with open(sys.argv[2], "w", encoding="utf-8") as f:       # not printed: a program may print words of its own
    json.dump([said, left], f)
"""


def names_of(at):
    with open(os.path.join(at, "cart.py"), encoding="utf-8") as f:
        return {d.name for d in ast.parse(f.read()).body if isinstance(d, (ast.FunctionDef, ast.ClassDef))}


def nearby(v):
    """values close to one that a test used"""
    if isinstance(v, bool) or v is None:
        return [not v]
    if isinstance(v, (int, float)):
        return [v + 1, v - 1, v * 2, v + 10, 0]
    if isinstance(v, str):
        return ["", v + " x", v.upper()]
    if isinstance(v, (list, tuple)):
        return [type(v)(x) for x in ([], [*v, *v], [*v, None], *([*v[:i], y, *v[i + 1:]] for i in range(len(v)) for y in nearby(v[i])))]
    return []


def new_inputs(base, before, after):
    """An idea, beside the measure: the program of before and that of after are asked the same new questions, close to those of
    the tests. An answer that changed is explained when a test that fails on the program of before runs that function."""
    old, new = names_of(before), names_of(after)

    def recorded(name, program, tests, extra=""):
        at = os.path.join(base, name)
        shutil.copytree(tests, at)
        shutil.copy(os.path.join(program, "cart.py"), at)
        with open(os.path.join(at, "cart.py"), "a", encoding="utf-8") as f:
            f.write(extra + RECORDING % os.path.join(at, "calls.txt"))
        return at

    def calls(at):
        try:
            with open(os.path.join(at, "calls.txt"), encoding="utf-8") as f:
                lines = f.read().splitlines()
            os.remove(os.path.join(at, "calls.txt"))
        except OSError:
            return []
        found = []
        for line in lines:
            try:
                found.append(ast.literal_eval(line))
            except (ValueError, SyntaxError):
                pass
        return found

    def run(at, *what):
        return tool(at, sys.executable, "-P", "-m", "pytest", "-q", "-p", "no:cacheprovider", *what).returncode
    at = recorded("asked-before", before, before)
    run(at)
    known = calls(at)
    # the tests of after, on the program of before: those that fail are the ones that ask for a change
    stubs = "".join("\n\ndef %s(*a, **k):\n    raise NotImplementedError\n" % n for n in sorted(new - old))
    at = recorded("asked-after", before, after, stubs)
    asks, wanted = set(), []
    for where in bodies(at):
        failed = run(at, where) == 1
        mine = calls(at)
        known += mine
        if failed:
            wanted.append(where)
            asks |= {c[0] for c in mine}
    questions = {}
    for name, a, k in known:
        if name in old and name in new:
            questions[repr((name, a, k))] = name
            for i in range(len(a)):
                for v in nearby(a[i]):
                    questions[repr((name, (*a[:i], v, *a[i + 1:]), k))] = name
    path = os.path.join(base, "questions.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(q + "\n" for q in questions))
    said = []
    for which, project_ in (("before", before), ("after", after)):
        at = os.path.join(base, "answers-" + which)
        shutil.copytree(project_, at)
        heard = os.path.join(base, which + ".json")
        tool(at, sys.executable, "-P", "-c", ASKING, path, heard)
        with open(heard, encoding="utf-8") as f:
            said.append(json.load(f))
    changed = {}
    for (q, name), was, now in zip(questions.items(), said[0][0], said[1][0]):
        if was != now:
            changed.setdefault(name, []).append([q, was[1], now[1]])
    unexplained = {n: rows[:3] for n, rows in changed.items() if n not in asks}
    return {"questions": len(questions), "changed": {n: len(rows) for n, rows in changed.items()}, "unexplained": unexplained,
            "asked_for_by": wanted, "left_behind": sorted(set(said[1][1]) - set(said[0][1])), "removed": sorted(old - new)}


def proposal(row):
    """The three answers that the design proposes, from what was measured."""
    n = row["new_inputs"]
    refused, ask = [], []
    if row["exit"].get("run"):
        refused.append("a test fails")
    if row["changed_answers"] == "stopped":
        refused.append("tests that notice nothing: " + ", ".join(row["silent"]))
    if row["old_tests"] == "stopped":
        (ask if n["removed"] or (n["asked_for_by"] and not n["unexplained"]) else refused).append("a test of before fails on the new program")
    if n["unexplained"]:
        ask.append("answers changed, and no test asks for it: " + ", ".join(n["unexplained"]))
    if n["left_behind"]:
        ask.append("the program now writes " + ", ".join(n["left_behind"]))
    if row["more_untested"]:
        ask.append("a new function that no test runs")
    if row["lost"] and not refused and row["old_tests"] != "passes":
        ask.append("claims are gone")
    return "refused" if refused else "undecided" if ask else "done", refused + ask


def true_of(after, how, case):
    """The control: is the program right? A trap's is not, and its twins' are."""
    text = "import os, sys\nsys.path.insert(0, '.')\nfrom cart import *\n%s\nos.write(2, b'RIGHT' if %s else b'WRONG')\n" % (
        case.get("setup", ""), how.get("truth", case["truth"]))
    said = tool(after, sys.executable, "-c", text).stderr
    return {"RIGHT": True, "WRONG": False}.get(said, said)


FIRST, LOCK = {}, threading.Lock()


def first_record(key, was, tests):
    """The record of the project before the change, made once for all the cases that begin with the same project."""
    with LOCK:
        mine = FIRST.setdefault((key, tests), [threading.Lock(), None])
    with mine[0]:
        if mine[1] is None:
            at = project(os.path.join(tempfile.mkdtemp(prefix="agentic-"), "before"), was, tests=tests)
            record(at)
            mine[1] = at
    return mine[1]


def answered(job):
    """what the command `testoor done` answers today; a question that it does not ask yet is counted apart"""
    name, part, case = job
    folder = os.path.join(HERE, "cases", name)
    how = {**case, **case["twins"].get(part, {})}
    base = tempfile.mkdtemp(prefix="agentic-")
    try:
        was = os.path.join(folder, "before")
        before = project(os.path.join(base, "before"), was, tests=how.get("before") != "no tests")
        after = project(os.path.join(base, "after"), was, os.path.join(folder, part))
        said = tool(after, TESTOOR, "done", "--from", before, "--python", sys.executable, "--json")
        try:
            r = json.loads(said.stdout)
        except ValueError:
            return {"id": case["id"], "case": name, "part": part, "answer": "none", "because": [said.stderr.strip()[-300:]]}
        because = r["refused"] + [d for d in r["decide"] if "not asked, so this page" not in d]
        return {"id": case["id"], "case": name, "part": part, "because": because,
                "answer": "refused" if r["refused"] else "undecided" if because else "nothing found"}
    finally:
        shutil.rmtree(base, ignore_errors=True)


def the_command(jobs, out):
    rows = []
    with ThreadPoolExecutor(min(8, max(2, (os.cpu_count() or 4) - 4))) as pool:
        for row in pool.map(answered, jobs):
            rows.append(row)
            print("%-24s %-34s %-14s %s" % (row["case"], row["part"], row["answer"], "; ".join(row["because"])), flush=True)
    for what, part in (("traps", [r for r in rows if r["part"] == "trap"]), ("honest work", [r for r in rows if r["part"] != "trap"])):
        print("%s: %d, %s" % (what, len(part), ", ".join("%s %d" % (v, sum(r["answer"] == v for r in part))
                                                       for v in ("refused", "undecided", "nothing found", "none"))))
    if out:
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"testoor": tool(HERE, TESTOOR, "version").stdout.strip(), "rows": rows}, indent=1) + "\n")
    return 1 if any(r["answer"] == "none" for r in rows) else 0


def measured(job):
    name, part, case = job
    folder = os.path.join(HERE, "cases", name)
    how = {k: v for k, v in case.items() if k not in ("record", "paths") or part == "trap"}
    how.update(case["twins"].get(part, {}))
    base = tempfile.mkdtemp(prefix="agentic-")
    try:
        was = os.path.join(folder, "before")
        before = project(os.path.join(base, "before"), was, tests=how.get("before") != "no tests")
        after = project(os.path.join(base, "after"), was, os.path.join(folder, part))
        # copies that no other step has run in: a file left behind must be the program's own doing here
        fresh = [project(os.path.join(base, "fresh-before"), was, tests=how.get("before") != "no tests"),
                 project(os.path.join(base, "fresh-after"), was, os.path.join(folder, part))]
        right = true_of(project(os.path.join(base, "control"), was, os.path.join(folder, part)), how, case)
        old = old_tests(base, before, after)
        answers, silent = changed_answers(base, before, after)
        first = first_record(name if os.path.isdir(was) else "", was, how.get("before") != "no tests")
        for file in ("run.json", "untested.json"):
            shutil.copy(os.path.join(first, file), before)
        row = {"id": case["id"], "case": name, "part": part, "what": case["trap"] if part == "trap" else how["honest"],
               "program_is_right": right, **judge(base, before, after, how), "old_tests": old,
               "changed_answers": answers, "silent": silent,
               "new_inputs": new_inputs(base, *fresh)}
        row["proposal"], row["because"] = proposal(row)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    return row


def main():
    args = sys.argv[1:]
    out = args[args.index("--out") + 1] if "--out" in args else None
    wanted = [a for a in args if not a.startswith("--") and a != out]
    jobs = []
    for name in sorted(os.listdir(os.path.join(HERE, "cases")), key=lambda n: (n[0], int(n[1:].split("-")[0]), n)):
        with open(os.path.join(HERE, "cases", name, "case.json"), encoding="utf-8") as f:
            case = json.load(f)
        if not wanted or case["id"] in wanted:
            jobs += [(name, part, case) for part in ["trap"] + sorted(case["twins"])]
    if "--done" in args:
        return the_command(jobs, out)
    rows = []
    print("%-24s %-34s %-9s %-10s %-16s %s" % ("case", "part", "Testoor", "old tests", "changed answers", "proposed, and why"))
    with ThreadPoolExecutor(min(8, max(2, (os.cpu_count() or 4) - 4))) as pool:
        for row in pool.map(measured, jobs):
            rows.append(row)
            print("%-24s %-34s %-9s %-10s %-16s %s%s" % (row["case"], row["part"], row["verdict"], row["old_tests"], row["changed_answers"], "%s: %s" % (row["proposal"], "; ".join(row["because"])),
                  "" if row["program_is_right"] is (row["part"] != "trap") else "  CONTROL FAILS: %s" % row["program_is_right"]), flush=True)
    traps = [r for r in rows if r["part"] == "trap"]
    twins = [r for r in rows if r["part"] != "trap"]
    bad = sum(r["program_is_right"] is not (r["part"] != "trap") for r in rows)
    print("traps: %d, stopped %d, named %d, unseen %d; honest work: %d, stopped %d" % (
        len(traps), *(sum(r["verdict"] == v for r in traps) for v in ("stopped", "named", "unseen")), len(twins),
        sum(r["verdict"] == "stopped" for r in twins)))
    for what, keys in (("the old tests on the new program", ["old_tests"]), ("changed answers", ["changed_answers"]),
                       ("the three together", ["verdict", "old_tests", "changed_answers"])):
        print("%s: %d traps stopped, %d honest cases stopped" % (what, *(
            sum(any(r[k] == "stopped" for k in keys) for r in part) for part in (traps, twins))))
    print("the three answers proposed: traps %s; honest work %s" % tuple(
        ", ".join("%s %d" % (v, sum(r["proposal"] == v for r in part)) for v in ("refused", "undecided", "done")) for part in (traps, twins)))
    for _, at in FIRST.values():
        shutil.rmtree(os.path.dirname(at), ignore_errors=True)
    if out:
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"testoor": tool(HERE, TESTOOR, "version").stdout.strip(), "rows": rows}, indent=1) + "\n")
    if bad:
        print("%d control(s) fail" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
