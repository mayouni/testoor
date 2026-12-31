"""The facts of a change, for `testoor done`: the project before and the project after, and what their tests say of each.

    testoor done --from main                                       # the command: it calls this file, then judges
    python -m pytest_testoor facts --from main --out facts.json    # the facts alone

The rule and the page are Testoor's own, written once for every language (src/testoor_done.zig). This file only runs and
reports. It asks two of the five questions of doc/TESTOOR_DONE_DESIGN.md:

    1  do the tests of before still pass on the program of after?
    2  do the tests of after pass, under Testoor and under plain pytest?

Everything runs in copies of the project: nothing is written in the project itself.
"""

import argparse
import ast
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = ("pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml", "tox.ini", "setup.cfg")
TEST_FOLDERS = ("tests", "test")
AWAY = {".git", ".hg", ".venv", "venv", "env", "node_modules", "__pycache__", ".pytest_cache", ".tox", ".nox", "site-packages"}


class Cannot(Exception):
    """the command itself could not work: no answer is given"""


# ── one run of pytest, in a process of its own ───────────────────────────────────────────────


class Collector:
    """What each test did, as pytest itself tells its plugins. With a watcher, also the functions that each test ran."""

    def __init__(self, watcher=None):
        self.tests, self.uncollected, self.functions, self.watcher = {}, {}, {}, watcher

    def pytest_collectreport(self, report):
        if report.failed:
            import pytest_testoor
            self.uncollected[report.nodeid] = pytest_testoor._why_not_read(report)

    def pytest_runtest_logreport(self, report):
        state, why = self.tests.get(report.nodeid, (None, ""))
        if report.failed:
            crash = getattr(report.longrepr, "reprcrash", None)
            lines = str(crash.message if crash is not None else report.longrepr).strip().splitlines()
            if state != "failed":
                state, why = "failed", (lines[0] if lines else "")[:200]
        elif report.when == "call" and hasattr(report, "wasxfail") and state != "failed":
            state = "passed" if report.skipped else "passed unexpectedly"
        elif report.skipped and state != "failed":
            state = "skipped"
        elif report.when == "call" and state is None:
            state = "passed"
        self.tests[report.nodeid] = (state, why)

    def pytest_runtest_logstart(self, nodeid, location):
        if self.watcher is not None:
            self.watcher.gather()

    def pytest_runtest_logfinish(self, nodeid, location):
        if self.watcher is not None:
            self.functions[nodeid] = sorted(self.watcher.during or ())


def child(argv):
    """`child OUT ROOTS TRACE PROJECT WORD ...`: pytest in this process, and what the tests did written in OUT.

    The process starts without the project's folders on its path: pytest and this file are imported first, so a file of the
    project that is named `pytest.py` or `pytest_testoor.py` never stands for them."""
    out, roots, trace, project, words = argv[0], json.loads(argv[1]), argv[2], argv[3], argv[4:]
    sys.path.insert(0, HERE)
    import pytest
    import pytest_testoor
    import testoor_graph  # noqa: F401  (the watcher asks for it later, when the project's folders are on the path)
    import testoor_inputs  # noqa: F401
    sys.path.remove(HERE)
    sys.path[:0] = roots
    # for the programs that a test starts
    os.environ["PYTHONPATH"] = os.pathsep.join(roots + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p])
    if trace == "testoor":
        return int(pytest.main(words))
    watcher = None
    if trace == "trace":
        program = pytest_testoor._ProgramFiles([os.getcwd()], ["test_*.py", "*_test.py"])
        watcher = pytest_testoor.Watcher(lambda f: program(f) and not in_test_folder(os.path.relpath(f, os.getcwd())), lambda ident: None)
        watcher.start()
    seen = Collector(watcher)
    code = int(pytest.main(words, plugins=[seen]))
    if watcher is not None:
        watcher.stop()
    project = os.path.normcase(project) + os.sep
    strays = sorted({f for f in (getattr(m, "__file__", None) for m in list(sys.modules.values())) if isinstance(f, str)
                     and os.path.normcase(os.path.realpath(f)).startswith(project)
                     and not AWAY.intersection(f.replace("\\", "/").split("/"))})
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"code": code, "tests": seen.tests, "uncollected": seen.uncollected, "functions": seen.functions,
                   "strays": strays[:3]}, f)
    return code


def in_test_folder(path):
    return any(part in TEST_FOLDERS for part in path.replace("\\", "/").split("/")[:-1])


# ── the two projects, and copies that mix them ───────────────────────────────────────────────


def git(at, *args, env=None):
    done = subprocess.run(["git", "-C", at, *args], capture_output=True, env=env, stdin=subprocess.DEVNULL)
    return done.stdout.decode("utf-8", "surrogateescape").strip("\n") if done.returncode == 0 else None


def files_of(top):
    found = []
    for folder, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in AWAY)
        found += [os.path.relpath(os.path.join(folder, n), top).replace(os.sep, "/") for n in names if not n.endswith(".pyc")]
    return sorted(found)


def lay(top, files, into):
    """some files of a folder, copied into another over what it holds"""
    for f in files:
        source, target = os.path.join(top, f), os.path.join(into, f)
        if os.path.isdir(source) and not os.path.islink(source):
            continue                                              # a submodule's folder
        if not os.path.lexists(source):
            continue                                              # deleted, and git still names it
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.lexists(target):
            os.remove(target)
        shutil.copy2(source, target, follow_symlinks=False)


def same(a, b):
    with open(a, "rb") as f, open(b, "rb") as g:
        x, y = f.read(), g.read()
    return x == y or x.replace(b"\r\n", b"\n") == y.replace(b"\r\n", b"\n")


class Change:
    """The project before and after, each in a copy of its own under `base`."""

    def __init__(self, base, wanted):
        self.base, here = base, os.path.realpath(".")
        self.before, self.after = os.path.join(base, "before"), os.path.join(base, "after")
        os.mkdir(self.before)
        os.mkdir(self.after)
        top = git(here, "rev-parse", "--show-toplevel")
        commit = top is not None and git(here, "rev-parse", "--verify", "--quiet", wanted + "^{commit}")
        self.notes = []
        if commit:
            self.top = os.path.realpath(top)
            # a branch that went on since the work began: the work is compared with the point where it left
            commit = git(here, "merge-base", commit, "HEAD") or commit
            env = dict(os.environ, GIT_INDEX_FILE=os.path.join(base, "index"))
            if git(self.top, "read-tree", commit, env=env) is None or git(
                    self.top, "checkout-index", "--all", "--prefix=" + self.before.replace(os.sep, "/") + "/", env=env) is None:
                raise Cannot("git could not write the files of %s" % wanted)
            self.id = commit[:7]
            listed = git(self.top, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
            lay(self.top, [f for f in listed if f], self.after)
            # what git ignores and Python may load, such as a version file that the build wrote, goes under both
            hidden = [f for f in git(self.top, "ls-files", "-z", "--others", "--ignored", "--exclude-standard").split("\0")
                      if f.endswith((".py", ".pyd", ".so")) and not AWAY.intersection(f.split("/")) and not f.startswith(("build/", "dist/"))]
            if hidden:
                self.notes.append("git ignores %d file(s) that Python may load, and both programs ran with them: %s" % (
                    len(hidden), ", ".join(hidden[:3]) + (", ..." if len(hidden) > 3 else "")))
                lay(self.top, hidden, self.after)
                lay(self.top, [f for f in hidden if not os.path.lexists(os.path.join(self.before, f)) and not self.judges(f)], self.before)
        elif os.path.isdir(wanted):
            self.top, self.id = here, ""
            given = os.path.realpath(wanted)
            if given == here or here.startswith(given + os.sep) or given.startswith(here + os.sep):
                raise Cannot("%s and the project must be two separate folders" % wanted)
            lay(given, files_of(given), self.before)
            lay(here, files_of(here), self.after)
        else:
            raise Cannot("%s is neither a commit of this repository nor a folder" % wanted)
        self.sub = os.path.relpath(here, self.top)
        for p in (self.before, self.after):
            if not os.path.isdir(os.path.join(p, self.sub)):
                raise Cannot("the folder %s is not in the project of %s" % (self.sub, wanted))
        self.name = wanted
        self.files = {"before": set(files_of(self.before)), "after": set(files_of(self.after))}
        self.changed = sorted(
            (self.files["before"] ^ self.files["after"])
            | {f for f in self.files["before"] & self.files["after"] if not same(os.path.join(self.before, f), os.path.join(self.after, f))})
        # the folders of this project that Python imports from, such as `src`: a copy's own come in their place
        self.roots = []
        for p in ["", *sys.path, *os.environ.get("PYTHONPATH", "").split(os.pathsep)]:
            full = os.path.realpath(p or ".")
            if (full == self.top or full.startswith(self.top + os.sep)) and not AWAY.intersection(full.split(os.sep)):
                self.roots.append(os.path.relpath(full, self.top))
        for r in (os.path.normpath(os.path.join(self.sub, "src")),):
            if os.path.isdir(os.path.join(self.after, r)):
                self.roots.append(r)
        self.roots = list(dict.fromkeys(self.roots))

    @staticmethod
    def judges(path):
        """a file that judges the program: a test, what a test folder holds, a conftest.py, the settings of the tests"""
        name = path.split("/")[-1]
        return (in_test_folder(path) or name == "conftest.py" or name in SETTINGS
                or fnmatch.fnmatch(name, "test_*.py") or fnmatch.fnmatch(name, "*_test.py"))

    def mix(self, name, program, judge, stubs=False):
        """a copy that holds the program of one project and what judges it from the other"""
        at = tempfile.mkdtemp(prefix=name + "-", dir=self.base)
        lay(getattr(self, program), [f for f in self.files[program] if program == judge or not self.judges(f)], at)
        if program != judge:
            lay(getattr(self, judge), [f for f in self.files[judge] if self.judges(f)], at)
            if stubs:
                self.stub(at, program, judge)
        return at

    def stub(self, at, program, judge):
        """The names that only the other program defines, each raising an error when it is used: a test file that imports one
        can then be read, and its other tests give their verdict."""
        for f in sorted(self.files[judge]):
            if not f.endswith(".py") or self.judges(f):
                continue
            theirs = names_in(os.path.join(getattr(self, judge), f))
            path = os.path.join(at, f)
            new = sorted(theirs - (names_in(path) if os.path.exists(path) else set()))
            if not new and os.path.exists(path):
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8") as out:
                out.write("\n\ndef _testoor_absent(*a, **k):\n    raise NotImplementedError('this program does not have it')\n\n\n")
                out.write("".join("if %r not in globals():\n    %s = _testoor_absent\n" % (n, n) for n in new))


def tree_of(path):
    try:
        with open(path, "rb") as f:
            return ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return ast.Module([], [])


def names_in(path):
    """the names that a file defines at its first level"""
    found = set()
    for n in tree_of(path).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            found |= {t.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
    return {n for n in found if not n.startswith("__")}


def functions_in(top, files):
    """each function of a program: `cart.py` with its `total`, whatever folder holds the file, and `Cart.add` for a method"""
    found = set()

    def walk(node, stem, over):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not isinstance(n, ast.ClassDef):
                    found.add("%s.%s" % (stem, ".".join([*over, n.name])))
                walk(n, stem, [*over, n.name])
            else:
                walk(n, stem, over)
    for f in files:
        if f.endswith(".py"):
            parts = f[:-3].split("/")
            walk(tree_of(os.path.join(top, f)), parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1], [])
    return found


# ── the questions ────────────────────────────────────────────────────────────────────────────


class Runs:
    def __init__(self, change, args):
        self.change, self.args = change, args

    def environment(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        inside = self.change.top + os.sep
        kept = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and not (os.path.realpath(p) + os.sep).startswith(inside)]
        env["PYTHONPATH"] = os.pathsep.join(kept)
        return env

    def command(self, at, out, trace, words):
        """the command that runs pytest in a copy"""
        roots = [r for r in (os.path.normpath(os.path.join(at, r)) for r in self.change.roots) if os.path.isdir(r)]
        return [self.args.python, "-P", os.path.join(HERE, "testoor_done.py"), "child", out, json.dumps(roots), trace,
                self.change.top, *words]

    def plain(self, at, trace="plain", words=None):
        """plain pytest in a copy: what each test did, or `problem` when the run did not come to its end"""
        out = os.path.join(at + ".json")
        argv = self.command(at, out, trace, ["-q", "--maxfail=0", "--continue-on-collection-errors", *(self.args.paths if words is None else words)])
        with open(at + ".log", "ab") as log:
            try:
                subprocess.run(argv, cwd=os.path.join(at, self.change.sub), env=self.environment(), stdin=subprocess.DEVNULL,
                               stdout=log, stderr=subprocess.STDOUT, timeout=self.args.timeout)
            except subprocess.TimeoutExpired:
                return {"problem": "no answer after %g s" % self.args.timeout, "tests": {}, "uncollected": {}, "functions": {}}
        try:
            with open(out, encoding="utf-8") as f:
                said = json.load(f)
            os.remove(out)
        except (OSError, ValueError):
            with open(at + ".log", encoding="utf-8", errors="replace") as f:
                last = [x.strip() for x in f.read().splitlines() if x.strip()][-1:]
            return {"problem": "the run stopped before its end%s" % (", after: %s" % last[0][:200] if last else ""),
                    "tests": {}, "uncollected": {}, "functions": {}}
        if said["strays"]:
            raise Cannot("the tests of a copy loaded the project's own file %s, so the two programs cannot be told apart" % said["strays"][0])
        if said["code"] not in (0, 1, 5):
            said["problem"] = "pytest ended with code %d" % said["code"]
        return said

    def crossed(self, name, program, judge):
        """the tests of one project on the program of the other; the names that this program has not are made up only when
        a test file could not be read without them"""
        said = self.plain(self.change.mix(name, program, judge))
        if said["uncollected"]:
            said = self.plain(self.change.mix(name, program, judge, stubs=True))
        return said

    def under_testoor(self, at, files):
        """the tests of after under Testoor, one tour for each file: {file: [ended well, claims kept, the first that is not]}"""
        tours = []
        for f in files:
            argv = self.command(at, "", "testoor", ["-p", "pytest_testoor", "--testoor", f])
            tours.append({"file": f, "cwd": ".", "argv": argv, "readable": 1, "plans": 1})
        cwd = os.path.join(at, self.change.sub)
        manifest = at + ".tours.json"
        with open(manifest, "w", encoding="utf-8") as out:
            json.dump({"run": {"by": "testoor done", "root": ".", "topic": "after"}, "tours": tours}, out)
        done = subprocess.run([os.environ.get("TESTOOR") or "testoor", "run", manifest, "--json", "--timeout", "%d" % (self.args.timeout * 1000)],
                              cwd=cwd, env=self.environment(), stdin=subprocess.DEVNULL, capture_output=True)
        try:
            record = json.loads(done.stdout.decode("utf-8"))
        except ValueError:
            raise Cannot("testoor run gave no record: %s" % done.stderr.decode("utf-8", "replace")[-300:].strip())
        told = {}
        for t in record["tours"]:
            claims = [c for s in t["stops"] for c in s["claims"]]
            bad = [c for c in claims if c["state"] not in ("kept", "unjudged")]
            told[t["file"]] = (t["end"], sum(c["state"] == "kept" for c in claims), bad)
        return told


PASSES = ("passed", "passed unexpectedly")


def first_question(change, runs, before, mixed):
    """each test that passed on the program of before, and what it does on the program of after"""
    good = [t for t, (state, _) in before["tests"].items() if state in PASSES]
    facts = {"total": len(good), "failed_before": sum(s == "failed" for s, _ in before["tests"].values()) + len(before["uncollected"]), "rows": []}
    if mixed.get("problem"):
        return dict(facts, problem=mixed["problem"])

    def lost_in(said):
        rows = {}
        for t in good:
            state, why = said["tests"].get(t, ("gone", said["uncollected"].get(t.split("::")[0], "")))
            if state not in PASSES:
                rows[t] = ({"failed": "fails"}.get(state, state), why)
        return rows
    lost = lost_in(mixed)
    if not lost:
        return facts
    # a test that fails once and passes the next time says nothing sure; a fresh copy, so nothing is left by the first run
    again = lost_in(runs.crossed("again", "after", "before"))
    unsteady = [t for t in lost if t not in again]
    files = sorted({t.split("::")[0] for t in lost if t in again})
    ran, asking = {}, {}
    if files:
        ran = runs.plain(change.mix("ran-before", "before", "before"), "trace", files)["functions"]
        # the tests of after that fail on the program of before: those ask for something else
        asked = runs.crossed("asks", "before", "after")
        now = runs.plain(change.mix("ran-after", "after", "after"), "trace")
        for t, (state, _) in now["tests"].items():
            if state in PASSES and asked["tests"].get(t, ("gone", ""))[0] not in PASSES + ("skipped",):
                asking[t] = set(now["functions"].get(t, ()))
    were = functions_in(change.before, [f for f in change.files["before"] if not change.judges(f)])
    gone = were - functions_in(change.after, [f for f in change.files["after"] if not change.judges(f)])
    for t, (state, why) in lost.items():
        if t in unsteady:
            facts["rows"].append({"test": t, "state": "unsteady", "why": why})
            continue
        mine = set(ran.get(t, ()))
        removed = sorted(n for n in mine if any(n == g or n.endswith("." + g) for g in gone))
        facts["rows"].append({"test": t, "state": state, "why": why, "ran": sorted(mine), "removed": removed,
                              "asked_by": sorted(a for a, fs in asking.items() if fs & mine)})
    return facts


def second_question(before, after, told):
    """the tests of after, in a plain run and under Testoor"""
    tests = after["tests"]
    facts = {"total": len(tests) + len(after["uncollected"]), "passed": sum(s in PASSES for s, _ in tests.values()),
             "skipped": sum(s == "skipped" for s, _ in tests.values()), "rows": []}
    if after.get("problem"):
        return dict(facts, problem=after["problem"])
    failed = {**{t: why for t, (state, why) in tests.items() if state == "failed"}, **after["uncollected"]}
    for t, why in failed.items():
        was = before["tests"].get(t, ("failed" if t in before["uncollected"] else "", ""))[0] == "failed"
        facts["rows"].append({"test": t, "state": "fails", "why": why, "failed_before": was})
    for f, (end, kept, bad) in told.items():
        mine = {t: s for t, (s, _) in tests.items() if t.split("::")[0] == f}
        if any(t.split("::")[0] == f for t in failed) or "passed unexpectedly" in mine.values():
            continue                                    # said already, or a word that the two ways do not share
        if end == "finished" and not bad and kept == sum(s in PASSES for s in mine.values()):
            continue
        why = "%s: %s" % (bad[0]["claim"], bad[0].get("got") or bad[0]["state"]) if bad else (
            "%d of its %d tests" % (kept, len(mine)) if end == "finished" else "the run %s" % end)
        facts["rows"].append({"test": f, "state": "alone", "why": why[:200]})
    return facts


def gather(args):
    base = os.path.realpath(tempfile.mkdtemp(prefix="testoor-done-"))
    try:
        change = Change(base, args.from_)
        runs = Runs(change, args)
        jobs = {
            "before": lambda: runs.plain(change.mix("before", "before", "before")),
            "mixed": lambda: runs.crossed("mixed", "after", "before"),
            "after": lambda: runs.plain(change.mix("after", "after", "after")),
        }
        with ThreadPoolExecutor(max(1, args.workers)) as pool:
            said = dict(zip(jobs, pool.map(lambda job: job(), jobs.values())))
        before, after = said["before"], said["after"]
        if before.get("problem"):
            raise Cannot("the tests of %s did not end on their own program: %s" % (args.from_, before["problem"]))
        files = sorted({t.split("::")[0] for t in after["tests"]})
        told = {} if after.get("problem") or not files else runs.under_testoor(change.mix("told", "after", "after"), files)
        import pytest_testoor
        return {"testoor": "facts", "protocol": 3, "kind": "python", "by": "pytest-testoor " + pytest_testoor.__version__,
                "from": {"name": args.from_, "id": change.id}, "changed": len(change.changed), "files": change.changed,
                "before_tests": first_question(change, runs, before, said["mixed"]),
                "after_tests": second_question(before, after, told), "notes": change.notes}
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main(argv):
    parser = argparse.ArgumentParser(prog="python -m pytest_testoor facts",
                                     description="Write what the tests say of a change, for `testoor done` to judge.")
    parser.add_argument("--from", dest="from_", required=True, metavar="REVISION",
                        help="the project before: a commit or a branch of this repository, or a folder")
    parser.add_argument("--out", help="the facts, as JSON (default: printed)")
    parser.add_argument("--python", default=sys.executable, help="the Python that runs pytest (default: this one)")
    parser.add_argument("--timeout", type=float, default=1800, help="seconds given to each run of the tests (default: 1800)")
    parser.add_argument("--workers", type=int, default=1, help="runs of the tests at once, for tests that share nothing (default: 1)")
    parser.add_argument("paths", nargs="*", help="files or folders of tests (default: what the project's settings say)")
    args = parser.parse_args(argv)
    try:
        facts = json.dumps(gather(args), indent=1) + "\n"
    except Cannot as why:
        sys.stderr.write("testoor done: %s\n" % why)
        return 2
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(facts)
    else:
        sys.stdout.write(facts)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        sys.exit(child(sys.argv[2:]))
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
