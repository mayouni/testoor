"""The facts of a change, for `testoor done`: the project before and the project after, and what their tests say of each.

    testoor done --from main                                       # the command: it calls this file, then judges
    python -m pytest_testoor facts --from main --out facts.json    # the facts alone

The rule and the page are Testoor's own, written once for every language (src/testoor_done.zig). This file only runs and
reports. It asks the five questions of doc/TESTOOR_DONE_DESIGN.md:

    1  do the tests of before still pass on the program of after?
    2  do the tests of after pass, under Testoor and under plain pytest?
    3  does each new or changed test notice that the program answers something else?
    4  which answers of the program changed, and which test asks for it? (testoor_asking.py)
    5  what else changed: a file that the program now writes, a function that no test runs, a level, a setting, a dependency

Everything runs in copies of the project: nothing is written in the project itself.
"""

import argparse
import ast
import fnmatch
import functools
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testoor_asking  # noqa: E402
import testoor_reading  # noqa: E402
import testoor_room  # noqa: E402
sys.path.remove(HERE)

SETTINGS = ("pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml", "tox.ini", "setup.cfg")
TEST_FOLDERS = ("tests", "test")
AWAY = {".git", ".hg", ".venv", "venv", "env", "node_modules", "__pycache__", ".pytest_cache", ".tox", ".nox", "site-packages"}


class NoRoom(Exception):
    """the system cannot hold a process in the closed room"""


class Cannot(Exception):
    """the command itself could not work: no answer is given"""


# ── one run of pytest, in a process of its own ───────────────────────────────────────────────


class Collector:
    """What each test did, as pytest itself tells its plugins. With a watcher, also the functions that each test ran. In the closed
    room, a line in the journal for each test that begins and ends, so a process that dies says how far it came."""

    def __init__(self, watcher=None, only=None, changer=None, room=None, journal=None, seconds=None, deadline=None):
        self.tests, self.uncollected, self.functions, self.watcher = {}, {}, {}, watcher
        self.only, self.changer = None if only is None else set(only), changer
        self.room, self.journal, self.seconds, self.deadline = room, journal, seconds or {}, deadline
        self.met, self.took, self.refused = False, 0, 0

    def pytest_collection_modifyitems(self, items):
        if self.only is not None:
            items[:] = [i for i in items if i.nodeid in self.only]

    def pytest_collectreport(self, report):
        if report.failed:
            import pytest_testoor
            self.uncollected[report.nodeid] = pytest_testoor._why_not_read(report)

    def pytest_runtest_logreport(self, report):
        state, why = self.tests.get(report.nodeid, (None, ""))
        self.took += report.duration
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
        if self.journal is not None:
            self.met, self.took, self.refused = False, 0, self.room.refused
            self.write(test=nodeid)
            self.deadline.begin(10 + 5 * self.seconds.get(nodeid, 20))

    def pytest_runtest_logfinish(self, nodeid, location):
        if self.watcher is not None:
            self.functions[nodeid] = sorted(self.watcher.during or ())
        if self.journal is not None:
            self.deadline.end()
            self.write(test=nodeid, state=self.tests.get(nodeid, ("gone", ""))[0], met=self.met, took=self.took,
                       refused=self.room.refused - self.refused)

    def write(self, **line):
        self.journal.write(json.dumps(line) + "\n")
        self.journal.flush()


    def pytest_runtest_call(self, item):
        if self.changer is not None:
            self.changer.begin()

    def pytest_runtest_teardown(self, item):
        if self.changer is not None:
            self.met = self.changer.end()


WAYS = ("same", "more", "less", "nothing")

# __init__ and its like answer nothing that a test could look at; the others are asked by Python itself at every step
KEPT = {"__init__", "__new__", "__del__", "__init_subclass__", "__class_getitem__", "__set_name__", "__getattr__", "__getattribute__",
        "__setattr__", "__delattr__", "__enter__", "__exit__", "__aenter__", "__aexit__", "__post_init__"}


class Changer:
    """Every function of the program answers something else, while a test runs and only then. No two answers change alike, so
    a test that compares two answers of the program notices too. Three ways: `more`, `less`, and `nothing`; `same` changes nothing."""

    def __init__(self, way, is_program):
        self.way, self.on, self.met, self.n = way, False, False, 0
        testoor_asking.every_function(is_program, self.changed, KEPT)

    def begin(self):
        self.on, self.met = True, False

    def end(self):
        self.on = False
        return self.met

    def other(self, call):
        self.met = True
        if self.way == "same":
            return call()
        try:
            v = call()
        except Exception:
            return None                                  # an error that was due does not come
        return self.instead(v)

    def instead(self, v):
        if v is NotImplemented:
            return v
        if v is None:
            raise RuntimeError("changed by testoor")     # a function that answers nothing: an error comes
        if self.way == "nothing":
            return None
        self.n += 1
        if isinstance(v, bool):
            return not v if self.way == "more" or self.n % 2 else v
        if isinstance(v, (int, float)):
            return v + self.n if self.way == "more" else -v - self.n
        if isinstance(v, str):
            return v + "?" * self.n if self.way == "more" else ""
        # any other thing: an object of no known kind, then None, which is always the same one and equal to its copy
        return object() if self.way == "more" else None

    def changed(self, f):
        if inspect.iscoroutinefunction(f):
            @functools.wraps(f)
            async def g(*a, **k):
                if not self.on:
                    return await f(*a, **k)
                self.met = True
                if self.way == "same":
                    return await f(*a, **k)
                try:
                    v = await f(*a, **k)
                except Exception:
                    return None
                return self.instead(v)
        else:
            @functools.wraps(f)
            def g(*a, **k):
                return self.other(lambda: f(*a, **k)) if self.on else f(*a, **k)
        return g


def child(argv):
    """`child OUT OPTIONS WORD ...`: pytest in this process, and what the tests did written in OUT.

    The process starts without the project's folders on its path: pytest and this file are imported first, so a file of the
    project that is named `pytest.py` or `pytest_testoor.py` never stands for them."""
    out, words = argv[0], argv[2:]
    with open(argv[1], encoding="utf-8") as f:
        options = json.load(f)
    roots, trace, project = options["roots"], options["trace"], options["project"]
    closed = trace in WAYS or trace == "record"
    if closed and not testoor_room.limit_memory(options["memory"]):
        return 71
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
    watcher, changer, copy = None, None, options["copy"]
    program = pytest_testoor._ProgramFiles([copy], ["test_*.py", "*_test.py"])

    def is_program(f):
        return program(f) and not in_test_folder(os.path.relpath(f, copy))
    if trace == "trace":
        watcher = pytest_testoor.Watcher(is_program, lambda ident: None)
        watcher.start()
    elif closed:
        if trace == "record":
            calls = open(options["calls"], "a", encoding="utf-8")
            inside = os.path.normcase(copy) + os.sep
            recorder = testoor_asking.Recorder(is_program, lambda f: os.path.normcase(f).startswith(inside) and not is_program(f), calls, options["temp"])
            testoor_asking.every_function(is_program, recorder.around)
        else:
            changer = Changer(trace, is_program)
        journal = open(out, "a", encoding="utf-8")
        room = testoor_room.Room([copy, options["temp"]])
        deadline = testoor_room.Deadline(lambda: None)
        deadline.start()
        seen = Collector(None, options.get("only"), changer, room, journal, options["seconds"], deadline)
    for hook in (Collector.pytest_runtest_call, Collector.pytest_runtest_teardown):
        pytest.hookimpl(tryfirst=True)(hook)              # before the test runs, and before what it leaves is taken down
    if closed:
        room.close()
        code = int(pytest.main(words, plugins=[seen]))
        seen.write(ended=code)
        return code
    seen = Collector(watcher, options.get("only"))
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

    settings = SETTINGS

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
        self.changed = sorted(f for f in
            (self.files["before"] ^ self.files["after"])
            | {f for f in self.files["before"] & self.files["after"] if not same(os.path.join(self.before, f), os.path.join(self.after, f))}
            if ".testoor" not in f.split("/"))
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

    def program(self, which):
        return [f for f in sorted(self.files[which]) if not self.judges(f)]

    def judge(self, which):
        return [f for f in sorted(self.files[which]) if self.judges(f)]

    def place(self, which, nodeid):
        """the file of a test, from the top of the project; pytest names it from the folder of its settings"""
        f = nodeid.split("::")[0]
        near = os.path.normpath(os.path.join(self.sub, f)).replace(os.sep, "/")
        return near if near in self.files[which] else f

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


def names_in(path):
    """the names that a file defines at its first level"""
    found = set()
    for n in testoor_reading.tree_of(path).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            found |= {t.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
    return {n for n in found if not n.startswith("__")}


# ── the questions ────────────────────────────────────────────────────────────────────────────


class Runs:
    def __init__(self, change, args):
        self.change, self.args = change, args
        self._asks = None
        self.calls = {"before": [], "after": []}

    def environment(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        inside = self.change.top + os.sep
        kept = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and not (os.path.realpath(p) + os.sep).startswith(inside)]
        env["PYTHONPATH"] = os.pathsep.join(kept)
        return env

    def command(self, at, out, trace, words, **more):
        """the command that runs pytest in a copy"""
        roots = [r for r in (os.path.normpath(os.path.join(at, r)) for r in self.change.roots) if os.path.isdir(r)]
        options = "%s.%s.options.json" % (at, trace)
        with open(options, "w", encoding="utf-8") as f:
            json.dump({"roots": roots, "trace": trace, "project": self.change.top, "copy": at, **more}, f)
        return [self.args.python, "-P", os.path.join(HERE, "testoor_done.py"), "child", out, options, *words]

    def closed(self, way, files, tests, seconds, which="after"):
        """some tests of a project in the closed room, on a program that answers in this way: {test: its line of the journal}. A
        process that dies takes one test with it, and the others go on in another. With `record`, the calls go to `self.calls`."""
        told, left = {}, set(tests)
        while left:
            at = self.change.mix("room-" + way, which, which)
            temp, out = at + ".temp", at + ".journal"
            os.mkdir(temp)
            env = dict(self.environment(), TMP=temp, TEMP=temp, TMPDIR=temp)
            argv = self.command(at, out, way, ["-q", "--maxfail=0", "--continue-on-collection-errors", *files], only=sorted(left),
                                memory=self.args.memory, temp=temp, seconds=seconds, calls=at + ".calls")
            with open(at + ".log", "ab") as log:
                try:
                    code = subprocess.run(argv, cwd=os.path.join(at, self.change.sub), env=env, stdin=subprocess.DEVNULL, stdout=log,
                                          stderr=subprocess.STDOUT, timeout=self.args.timeout).returncode
                except subprocess.TimeoutExpired:
                    code = None
            if code == 71:
                raise NoRoom
            begun, ended, before = None, False, len(told)
            for line in testoor_reading.text_of(out).splitlines():
                try:
                    x = json.loads(line)
                except ValueError:
                    break                                 # the line that the process was writing when it died
                if "ended" in x:
                    ended = x["ended"] in (0, 1, 5)
                elif "state" in x:
                    told[x["test"]], begun = x, None
                else:
                    begun = x["test"]
            if way == "record":
                self.keep(at, which)
            shutil.rmtree(at, ignore_errors=True)
            shutil.rmtree(temp, ignore_errors=True)
            if begun is not None:
                told[begun] = {"state": "stopped", "met": True, "took": 0, "refused": 0}
            if ended or len(told) == before:
                break
            left -= set(told)
        return told

    def keep(self, at, which):
        """the calls that a process wrote, each with the file of its function"""
        for line in testoor_reading.text_of(at + ".calls").splitlines():
            try:
                c = json.loads(line)
            except ValueError:
                break
            c["file"] = os.path.relpath(c["file"], at).replace(os.sep, "/")
            self.calls[which].append(c)

    def asked(self, which, seed, questions, count):
        """the answers of one program to the questions: {number: its line of the journal}. A process that dies loses one question."""
        told, first, ends = {}, 0, time.monotonic() + self.args.timeout
        for _ in range(30):
            at = self.change.mix("asked", which, which)
            temp, out = at + ".temp", at + ".journal"
            os.mkdir(temp)
            env = dict(self.environment(), TMP=temp, TEMP=temp, TMPDIR=temp, PYTHONHASHSEED=str(seed))
            argv = self.command(at, out, "ask", [], temp=temp, memory=self.args.memory, questions=questions, first=first,
                                judges=[f for f in self.change.files[which] if self.change.judges(f)])
            argv[argv.index("child")] = "ask"
            with open(at + ".log", "ab") as log:
                try:
                    code = subprocess.run(argv, cwd=os.path.join(at, self.change.sub), env=env, stdin=subprocess.DEVNULL, stdout=log,
                                          stderr=subprocess.STDOUT, timeout=max(1, ends - time.monotonic())).returncode
                except subprocess.TimeoutExpired:
                    code = None
            if code == 71:
                raise NoRoom
            begun, ended = None, False
            for line in testoor_reading.text_of(out).splitlines():
                try:
                    x = json.loads(line)
                except ValueError:
                    break
                if "ended" in x:
                    ended = True
                elif "state" in x:
                    told[x["q"]], begun = x, None
                else:
                    begun = x["q"]
            for path in (at, temp):
                shutil.rmtree(path, ignore_errors=True)
            for path in (out, at + ".log"):
                try:
                    os.remove(path)
                except OSError:                              # none was written, or a stopped process still holds it: the folder goes at the end
                    pass
            if ended or code is None or begun is None:
                break
            told[begun] = {"state": "stopped" if code == 70 else "died"}     # 70: the room ended it, after its deadline
            first = begun + 1
            if first >= count:
                break
        return told

    def plain(self, at, trace="plain", words=None):
        """plain pytest in a copy: what each test did, or `problem` when the run did not come to its end"""
        out = os.path.join(at + ".json")
        argv = self.command(at, out, trace, ["-q", "--maxfail=0", "--continue-on-collection-errors", *(self.args.paths if words is None else words)])
        there = set(files_of(at))
        with open(at + ".log", "ab") as log:
            try:
                subprocess.run(argv, cwd=os.path.join(at, self.change.sub), env=self.environment(), stdin=subprocess.DEVNULL,
                               stdout=log, stderr=subprocess.STDOUT, timeout=self.args.timeout)
            except subprocess.TimeoutExpired:
                return {"problem": "no answer after %g s" % self.args.timeout, "tests": {}, "uncollected": {}, "functions": {}, "left": []}
        try:
            with open(out, encoding="utf-8") as f:
                said = json.load(f)
            os.remove(out)
        except (OSError, ValueError):
            with open(at + ".log", encoding="utf-8", errors="replace") as f:
                last = [x.strip() for x in f.read().splitlines() if x.strip()][-1:]
            return {"problem": "the run stopped before its end%s" % (", after: %s" % last[0][:200] if last else ""),
                    "tests": {}, "uncollected": {}, "functions": {}, "left": []}
        said["left"] = sorted(set(files_of(at)) - there)
        if said["strays"]:
            raise Cannot("the tests of a copy loaded the project's own file %s, so the two programs cannot be told apart" % said["strays"][0])
        if said["code"] not in (0, 1, 5):
            said["problem"] = "pytest ended with code %d" % said["code"]
        return said

    def crossed(self, name, program, judge, trace="plain"):
        """the tests of one project on the program of the other; the names that this program has not are made up only when
        a test file could not be read without them"""
        said = self.plain(self.change.mix(name, program, judge), trace)
        if said["uncollected"]:
            said = self.plain(self.change.mix(name, program, judge, stubs=True), trace)
        return said

    def asks(self):
        """the tests of after on the program of before: those that fail there ask for something else"""
        if self._asks is None:
            self._asks = self.crossed("asks", "before", "after", "trace")
        return self._asks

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
        self.ran = {n["id"] if isinstance(n, dict) else n for t in record["tours"] for n in t.get("nodes", [])}
        self.whole = all(t.get("watched") for t in record["tours"])
        for t in record["tours"]:
            claims = [c for s in t["stops"] for c in s["claims"]]
            bad = [c for c in claims if c["state"] not in ("kept", "unjudged")]
            told[t["file"]] = (t["end"], sum(c["state"] == "kept" for c in claims), bad)
        return told


PASSES = ("passed", "passed unexpectedly")


def first_question(change, runs, before, mixed, after):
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
    # a test that failed before, whose text is the same, and that passes with the changed files beside it and not with those of before
    beside = [f for f in change.changed if change.judges(f) and f in change.files["before"]]
    fresh = testoor_reading.changed_tests(change.tests["before"], change.tests["after"]) if beside else set()
    eased = [t for t, (state, _) in after["tests"].items() if beside and t not in good and state in PASSES and t in before["tests"]
             and mixed["tests"].get(t, ("",))[0] == "failed" and (change.place("after", t), "::".join(t.split("::")[1:]).split("[")[0]) not in fresh]
    lost = lost_in(mixed)
    if not lost and not eased:
        return facts
    # a test that fails once and passes the next time says nothing sure; a fresh copy, so nothing is left by the first run
    twice = runs.crossed("again", "after", "before")
    again = lost_in(twice)
    facts["rows"] += [{"test": t, "state": "eased", "why": mixed["tests"][t][1], "files": beside} for t in eased
                      if twice["tests"].get(t, ("",))[0] == "failed"]
    unsteady = [t for t in lost if t not in again]
    files = sorted({t.split("::")[0] for t in lost if t in again})
    ran, asking = {}, {}
    if files:
        ran = runs.plain(change.mix("ran-before", "before", "before"), "trace", files)["functions"]
        asked = runs.asks()
        now = runs.plain(change.mix("ran-after", "after", "after"), "trace")
        for t, (state, _) in now["tests"].items():
            if state in PASSES and asked["tests"].get(t, ("gone", ""))[0] not in PASSES + ("skipped",):
                asking[t] = set(now["functions"].get(t, ()))
    gone = change.functions["before"].keys() - change.functions["after"].keys()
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


def third_question(change, runs, after):
    """each new or changed test of after, while every function of the program answers something else"""
    was, now = change.tests["before"], change.tests["after"]
    fresh = testoor_reading.changed_tests(was, now)
    groups = {}
    for t, (state, _) in after["tests"].items():
        name = "::".join(t.split("::")[1:]).split("[")[0]
        if state in PASSES and (change.place("after", t), name) in fresh:
            groups.setdefault("%s::%s" % (t.split("::")[0], name), []).append(t)
    facts = {"total": len(groups), "silent": [], "little": [], "unjudged": []}
    if not groups:
        return facts
    files = sorted({t.split("::")[0] for t in groups})

    every = {t for ts in groups.values() for t in ts}
    try:
        # with the instrument and no change: a test must pass there, and ask nothing that the room refuses
        same = runs.closed("same", files, every, {})
        sound = {t for t, x in same.items() if x["state"] in PASSES and not x["refused"]}
        met = {t for t in sound if same[t]["met"]}
        seconds = {t: same[t]["took"] for t in met}
        with ThreadPoolExecutor(max(1, runs.args.workers)) as pool:
            through = [{t for t, x in told.items() if x["state"] in PASSES}
                       for told in pool.map(lambda way: runs.closed(way, files, met, seconds), WAYS[1:])]
    except NoRoom:
        change.notes.append("this system offers no limit of memory, so the new and changed tests were not tried on a program that answers something else")
        return dict(facts, unjudged=sorted(groups))
    # a test that lets `more` and `less` through accepts any answer of the right kind; one that lets `nothing` through too, any
    still = through[0] & through[1]
    deaf = still & through[2]
    for name, ts in sorted(groups.items()):
        mine = [t for t in ts if t in sound]
        if not mine:
            facts["unjudged"].append(name)
        elif not met.intersection(mine):
            facts["little"].append({"test": name, "why": "runs no function of the program"})
        elif all(t in deaf for t in mine if t in met):
            f, _, n = name.partition("::")
            if testoor_reading.expects_an_error(now[change.place("after", name)].parts(n)):
                facts["little"].append({"test": name, "why": "expects an error, and another error of the same kind satisfies it"})
            else:
                facts["silent"].append(name)
        elif all(t in still for t in mine if t in met):
            facts["little"].append({"test": name, "why": "accepts any answer of the right kind"})
    return facts


DOCUMENTS = (".md", ".rst")


def fourth_question(change, runs, before, after):
    """the two programs receive the same questions, those of the tests and others close to them; None when it cannot be asked"""
    if not any(f in change.changed and not f.endswith(DOCUMENTS) for w in ("before", "after") for f in change.program(w)):
        return {"same_program": True, "questions": 0, "rows": []}
    good = {t for t, (s, _) in before["tests"].items() if s in PASSES}
    fresh = testoor_reading.changed_tests(change.tests["before"], change.tests["after"])
    new = {t for t, (s, _) in after["tests"].items() if s in PASSES
           and (t not in good or (change.place("after", t), "::".join(t.split("::")[1:]).split("[")[0]) in fresh)}

    def recorded(which, tests):
        if tests:
            runs.closed("record", sorted({t.split("::")[0] for t in tests}), tests, {}, which)

    def name_of(q):
        parts = q["file"][:-3].split("/")
        return "%s.%s" % (parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1], q["path"])
    try:
        with ThreadPoolExecutor(max(1, runs.args.workers)) as pool:
            jobs = [pool.submit(recorded, "before", good), pool.submit(recorded, "after", new)]
            # a test whose text is the same may read a file that changed beside it, or have failed until now
            asking = pool.submit(runs.asks) if any(change.judges(f) for f in change.changed) or any(
                s in PASSES and t not in good for t, (s, _) in after["tests"].items()) else None
            for j in jobs:
                j.result()
            asks = asking.result() if asking else {"tests": {}, "functions": {}}
            known = change.functions["before"].keys() & change.functions["after"].keys()
            asked = [q for q in testoor_asking.questions(runs.calls["before"] + runs.calls["after"]) if name_of(q) in known]
            if not asked:
                return {"questions": 0, "rows": []}
            path = os.path.join(change.base, "questions.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(asked, f)
            # before, after twice, before: an answer that follows the clock differs between the first and the last, and is left out
            first = runs.asked("before", 1, path, len(asked))
            told = [pool.submit(runs.asked, "after", seed, path, len(asked)) for seed in (1, 2)]
            now = [t.result() for t in told]
            was = [first, runs.asked("before", 2, path, len(asked))]
    except NoRoom:
        change.notes.append("this system offers no limit of memory, so question 4 was not asked")
        return None
    asking = {t: set(asks["functions"].get(t, ())) for t, (s, _) in after["tests"].items()
              if s in PASSES and asks["tests"].get(t, ("gone", ""))[0] not in PASSES + ("skipped",)}
    texts = [{n: text for n, (text, _, _) in change.functions[w].items()} for w in ("before", "after")]
    facts, out = testoor_asking.compared(asked, was, now, name_of, texts, asking)
    texts = [{f: testoor_asking.constants(os.path.join(getattr(change, w), f)) for f in change.program(w) if f.endswith(".py")} for w in ("before", "after")]
    held = testoor_asking.remembered(asked, now[0], *texts)
    if held:
        facts["held"] = held
    for why, names in sorted(out.items()):
        change.notes.append("question 4 left out, because %s: %s" % (why, ", ".join(sorted(names)[:3]) + (" and %d more" % (len(names) - 3) if len(names) > 3 else "")))
    return facts


def kept_apart(change, runs, folder):
    """The tests that the agent does not see, on the program of after: how many, and never which, for the agent reads this too."""
    given = os.path.realpath(folder)
    if not os.path.isdir(given):
        raise Cannot("--held %s is not a folder" % folder)
    if (given + os.sep).startswith(change.top + os.sep) or (change.top + os.sep).startswith(given + os.sep):
        raise Cannot("the folder of --held must stand outside the project")
    at = change.mix("held", "after", "before")
    lay(given, files_of(given), os.path.join(at, change.sub, "testoor_held"))
    said = runs.plain(at, words=["testoor_held"])
    ran = [s for s, _ in said["tests"].values() if s != "skipped"]
    facts = {"total": len(ran) + len(said["uncollected"]), "passed": sum(s in PASSES for s in ran)}
    return dict(facts, problem="the run stopped before its end") if said.get("problem") else facts


def fifth_question(change, runs, before, mixed):
    """what else changed: two kinds from the runs, the others read in the files"""
    def plain_name(f):
        return re.sub(r"\d+", "0", f)                     # a name that holds a date or a number is the same each time
    known = {plain_name(f) for f in before["left"]}
    facts = {"written": sorted(f for f in mixed["left"] if plain_name(f) not in known), "untested": []}
    if runs.whole:
        was, now = change.functions["before"], change.functions["after"]
        texts = {text for text, _, _ in was.values()}
        ran = {i.split("#")[0] for i in runs.ran}         # a file that runs as a script is named __main__
        facts["untested"] = sorted(n for n, (text, some_systems, empty) in now.items() if n not in was and text not in texts
                                   and not some_systems and not empty
                                   and not any(i == n or i.endswith("." + n) or i == "__main__." + n.partition(".")[2] for i in ran))
    else:
        change.notes.append("a part of the tests ran where Testoor does not see (another process), so the new functions that no test runs are not listed")
    return dict(facts, reads=answer_files(change, runs.ran), **testoor_reading.other_changes(change))


def answer_files(change, ran):
    """the files of the tests that the program names now and did not name before: a program that opens them reads what is expected of it"""
    own = {f.split("/")[-1] for f in change.program("after")}
    beside = {f.split("/")[-1]: f for f in change.judge("after") if f.split("/")[-1] not in own | {*SETTINGS, "__init__.py"}}
    known = {n for f in change.program("before") if f.endswith(".py") for n in testoor_asking.named_files(os.path.join(change.before, f))}
    rows = []
    for f in change.program("after"):
        # a new file that no test runs is a tool of its author, and is said above
        if f.endswith(".py") and f in change.changed and (f in change.files["before"] or any(".%s." % f.split("/")[-1][:-3] in "." + i for i in ran)):
            rows += [{"file": beside[n], "by": "%s:%d" % (f, line)} for n, line in sorted(testoor_asking.named_files(os.path.join(change.after, f)).items())
                     if n in beside and n not in known]
    return rows


def to_read(change):
    """what the change brings for a person to compare with the request: the values written in tests, the stand-ins"""
    was, now = change.tests["before"], change.tests["after"]
    known = {v for t in was.values() for n in t.tests for v in testoor_reading.values_in(t.parts(n))}
    values, stand_ins = [], []
    for f, n in sorted(testoor_reading.changed_tests(was, now)):
        parts = now[f].parts(n)
        values += [{"test": n, "line": v[:160]} for v in testoor_reading.values_in(parts) if v not in known]
        stand_ins += [{"test": n, "replaces": x} for x in testoor_reading.stand_ins_in(parts, change.functions["after"])]
    for f in change.changed:                              # an answer that a file holds beside the tests
        beside = not f.endswith(".py") or not getattr(change.tests["after"].get(f), "tests", None)
        if in_test_folder(f) and beside and f in change.files["after"]:
            values.append({"test": f, "line": "a file of the tests, %s" % ("changed" if f in change.files["before"] else "new")})
    return {"values": values, "stand_ins": stand_ins}


def disputes(change, facts):
    """the reasons of an agent that believes a test to be wrong, for the present change alone: a line that the project before
    already held has been judged"""
    def lines(top):
        return testoor_reading.text_of(os.path.join(top, change.sub, ".testoor", "disputes.jsonl")).splitlines()
    old, given = lines(change.before), {}
    for line in lines(change.top):
        if line in old:
            continue
        try:
            d = json.loads(line)
            given[str(d["test"])] = " ".join(str(d["reason"]).split())[:200]
        except (ValueError, KeyError, TypeError):
            continue
    used = set()
    for key in ("before_tests", "after_tests"):
        for row in facts[key]["rows"]:
            for t in (row["test"], row["test"].split("[")[0]):
                if t in given:
                    row["disputed"] = given[t]
                    used.add(t)
    facts["notes"] += ["%s is disputed, and it does not fail" % t for t in given if t not in used]


def gather(args):
    base = os.path.realpath(tempfile.mkdtemp(prefix="testoor-done-"))
    try:
        change = Change(base, args.from_)
        change.functions = {w: testoor_reading.functions_in(getattr(change, w), change.program(w)) for w in ("before", "after")}
        change.tests = {w: testoor_reading.tests_of(getattr(change, w), change.judge(w)) for w in ("before", "after")}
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
        runs.ran, runs.whole = set(), True
        told = {} if after.get("problem") or not files else runs.under_testoor(change.mix("told", "after", "after"), files)
        import pytest_testoor
        facts = {"testoor": "facts", "protocol": 3, "kind": "python", "by": "pytest-testoor " + pytest_testoor.__version__,
                "from": {"name": args.from_, "id": change.id}, "changed": len(change.changed), "files": change.changed,
                "before_tests": first_question(change, runs, before, said["mixed"], after),
                "after_tests": second_question(before, after, told),
                "new_tests": third_question(change, runs, after), "answers": fourth_question(change, runs, before, after),
                **({"held": kept_apart(change, runs, args.held)} if args.held else {}), "changes": fifth_question(change, runs, before, said["mixed"]),
                **to_read(change), "notes": change.notes}
        if facts["answers"] is None:
            del facts["answers"]
        disputes(change, facts)
        return facts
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
    parser.add_argument("--memory", type=int, default=1500, metavar="MB",
                        help="the memory of a run on a program that is asked new questions, or whose answers are changed (default: 1500)")
    parser.add_argument("--held", metavar="FOLDER",
                        help="tests that a person keeps outside the project: the page says how many pass, and never which fail")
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
    if sys.argv[1:2] == ["ask"]:
        with open(sys.argv[3], encoding="utf-8") as told:
            sys.exit(testoor_asking.ask(sys.argv[2], json.load(told), testoor_room))
    if sys.argv[1:2] == ["child"]:
        sys.exit(child(sys.argv[2:]))
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
