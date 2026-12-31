"""pytest-testoor: a pytest suite run as Testoor's tours.

With ``--testoor``, pytest speaks Testoor's line protocol. It prints the number of tests it will run as the
plan, a step for each class of tests (or for each file's test functions), and one claim for each test: kept
when the test passed, not kept when it failed, with what was expected and what was got under it. A test that
pytest skips prints no claim, and Testoor counts it as a planned claim that it could not judge.

It also records every function of the program that the run reaches, from the first import to the last
teardown and on every thread, as ``[testoor node ID]`` lines in the file that Testoor names by the variable
``TESTOOR_NODES`` (among the printed lines when there is no such variable). An ID is the function's module and
its qualified name, such as ``shop.orders.create_order`` or ``shop.api.Client.post``, so two functions of the
same name in two modules stay two.

Run one file as one tour, or write a manifest with one tour for each test file and give it to Testoor::

    python -m pytest -p pytest_testoor --testoor tests/test_orders.py
    python -m pytest_testoor manifest tests > tours.json
    testoor run tours.json --prose

Without ``--testoor`` the plugin does nothing, so installing it leaves every other run of pytest as it was.

PYTEST_DONT_REWRITE: `testoor done` imports this file before pytest does, and pytest would warn that it comes too late to
rewrite its assertions; there is none here, and the warning stops a project that turns warnings into errors.
"""

import atexit
import fnmatch
import json
import os
import re
import sys
import threading

import pytest

__version__ = "0.7.0"

# The standard output as the process received it, taken when pytest loads the plugin (before it captures
# anything), so that Testoor's lines reach Testoor whatever pytest does with the output of a test.
try:
    _OUT = os.dup(1)
except OSError:  # no standard output at all
    _OUT = None

_CO_OPTIMIZED = 0x0001  # set on the code of a function; never on a module's or a class's body


def _say(line):
    if _OUT is not None:
        os.write(_OUT, (line.replace("\r", " ").replace("\n", " ") + "\n").encode("utf-8", "replace"))


def _first_line(text, limit=300):
    for line in str(text).splitlines():
        line = line.strip()
        if line:
            return line[:limit]
    return ""


def _why_not_read(report):
    """The error that kept a test file from being read, and the file's own line where it began, from pytest's report:
    `line 42, PackageNotFoundError: No package metadata was found for click`."""
    text = str(report.longrepr)
    errors = re.findall(r"(?m)^E   ((?:[A-Za-z_]\w*\.)*)([A-Z]\w*(?:: .*)?)$", text)
    why = errors[-1][1] if errors else _first_line(text)
    name = re.escape(os.path.basename(report.nodeid.split("::")[0]))
    lines = re.findall(r'(?m)^\S*?%s:(\d+): ' % name, text) or re.findall(r'(?m)^E\s+File ".*?%s", line (\d+)$' % name, text)
    return _first_line(("line %s, " % lines[-1] if lines else "") + why, 200)


# ── the watcher: which functions of the program the run reaches ─────────────────────────────


class Watcher:
    """Records each function of the program once, the first time any thread of the process runs it.

    On Python 3.12 and later it uses ``sys.monitoring``: a function's start is reported once and then switched
    off, so a function that a test calls a thousand times costs one report. On Python 3.11 it uses
    ``sys.setprofile`` and ``threading.setprofile``, which see every call.
    """

    def __init__(self, is_program, sink):
        self.is_program = is_program  # a file's path -> whether its functions are the program's
        self.sink = sink              # called once with each new ID
        # (file, code object) -> its ID, or None when it is not the program's. The file is part of the key: Python
        # holds two code objects equal when two files define the same function at the same line
        self.ids = {}
        self.lock = threading.Lock()
        self.paused = False
        self.partial = False          # something ran unseen: a test with the watcher stopped, another process
        self.tool = None
        self.mode = None
        self.forms = {}               # a file -> its text, then what testoor_graph.forms says of it
        self.during = None            # while a rule is checked: every function that runs, met before or not

    optimized = _CO_OPTIMIZED  # kept here: a module's globals are emptied while Python shuts down

    def _ident(self, code, frame):
        if not (code.co_flags & self.optimized):
            return None
        qual = getattr(code, "co_qualname", code.co_name)
        if "<" in qual or not self.is_program(code.co_filename):
            return None
        module = frame.f_globals.get("__name__") or os.path.splitext(os.path.basename(code.co_filename))[0]
        return module + "." + qual + self._form(code)

    def _form(self, code):
        """`#2` for the second form of a function that its file defines once for each system, as the graph names it. A file
        is read only when it defines the name twice."""
        file = code.co_filename
        try:
            held = self.forms.get(file)
            if held is None:
                import tokenize
                with tokenize.open(file) as f:
                    held = self.forms[file] = f.read()
            if isinstance(held, str):
                if len(re.findall(r"\bdef[ \t]+%s\b" % re.escape(code.co_name), held)) < 2:
                    return ""
                import ast
                import testoor_graph
                held = self.forms[file] = testoor_graph.forms(ast.parse(held))
        except (OSError, SyntaxError, ValueError, ImportError):
            held = self.forms[file] = {}
        no = held.get(code.co_firstlineno)
        return "#%d" % no if no else ""

    def _seen(self, code, frame):
        key = (code.co_filename, code)
        ident = self.ids.get(key, False)
        if ident is False:
            ident = self._ident(code, frame)
            with self.lock:
                if key in self.ids:
                    return
                self.ids[key] = ident
            if ident is not None:
                self.sink(ident)
        if ident and self.during is not None:
            self.during.add(ident)

    def gather(self):
        """From now on, `during` gathers each function that runs, those already reported included."""
        self.during = set()
        if self.mode == "monitoring":
            sys.monitoring.restart_events()

    def start(self, mode=None):
        mode = mode or os.environ.get("TESTOOR_WATCH") or ("monitoring" if hasattr(sys, "monitoring") else "profile")
        if mode == "monitoring" and hasattr(sys, "monitoring"):
            mon = sys.monitoring
            for tool in (mon.PROFILER_ID, 3, 4):
                if mon.get_tool(tool) is None:
                    mon.use_tool_id(tool, "testoor")
                    self.tool = tool
                    break
        if self.tool is not None:
            mon = sys.monitoring
            disable = mon.DISABLE
            getframe = sys._getframe

            def on_start(code, offset):
                try:
                    self._seen(code, getframe(1))
                except Exception:  # the watcher never breaks the program it watches
                    pass
                return disable

            mon.register_callback(self.tool, mon.events.PY_START, on_start)
            mon.set_events(self.tool, mon.events.PY_START)
            self.mode = "monitoring"
        else:
            def on_call(frame, event, arg):
                if event == "call" and not self.paused and (
                        self.during is not None or (frame.f_code.co_filename, frame.f_code) not in self.ids):
                    try:
                        self._seen(frame.f_code, frame)
                    except Exception:  # the watcher never breaks the program it watches
                        pass

            self._profile = on_call
            sys.setprofile(on_call)
            threading.setprofile(on_call)
            self.mode = "profile"

    def pause(self):
        """Stops watching while a test that the watcher would slow runs (a test that measures time)."""
        self.paused = self.partial = True
        if self.mode == "monitoring":
            sys.monitoring.set_events(self.tool, 0)

    def resume(self):
        self.paused = False
        if self.mode == "monitoring":
            sys.monitoring.set_events(self.tool, sys.monitoring.events.PY_START)

    def stop(self):
        if self.mode == "monitoring":
            mon = sys.monitoring
            mon.set_events(self.tool, 0)
            mon.register_callback(self.tool, mon.events.PY_START, None)
            mon.free_tool_id(self.tool)
        elif self.mode == "profile":
            sys.setprofile(None)
            threading.setprofile(None)
        self.mode = None


class _ProgramFiles:
    """Decides which files hold the program: under the given folders, outside the Python installation and
    its packages, and neither a test file nor a conftest.py."""

    def __init__(self, roots, test_patterns):
        given = [os.path.normcase(os.path.abspath(str(r))).rstrip("\\/") for r in roots]
        self.files = {g for g in given if os.path.isfile(g)}      # a library of one file: `--src xmltodict.py`
        self.roots = [g + os.sep for g in given if g not in self.files]
        outside = {sys.prefix, sys.base_prefix, sys.exec_prefix}
        self.outside = [os.path.normcase(os.path.abspath(p)).rstrip("\\/") + os.sep for p in outside if p]
        self.itself = os.path.normcase(os.path.abspath(__file__))
        self.patterns = list(test_patterns) + ["conftest.py"]
        self.known = {}

    def __call__(self, filename):
        hit = self.known.get(filename)
        if hit is None and filename.startswith("<"):  # "<frozen ntpath>", "<string>": no file of the program
            hit = self.known[filename] = False
        if hit is None:
            path = os.path.normcase(os.path.abspath(filename))
            base = os.path.basename(path)
            hit = (
                path != self.itself
                and (path in self.files or any(path.startswith(r) for r in self.roots))
                and not any(path.startswith(o) for o in self.outside)
                and "site-packages" not in path
                and not any(fnmatch.fnmatch(base, os.path.normcase(p)) for p in self.patterns)
            )
            self.known[filename] = hit
        return hit


# ── the plugin ──────────────────────────────────────────────────────────────────────────────


def pytest_addoption(parser):
    group = parser.getgroup("testoor", "Testoor: the run as tours of the program's graph")
    group.addoption("--testoor", action="store_true", default=False,
                    help="print Testoor's lines and record the functions the run reaches")
    group.addoption("--testoor-src", action="append", default=[], metavar="DIR",
                    help="a folder whose functions are the program's (repeatable; default: the root folder)")
    group.addoption("--testoor-unwatched", action="append", default=[], metavar="PATTERN",
                    help="a test (a pattern of its pytest id) run with the watcher stopped (repeatable)")
    parser.addini("testoor_src", "folders whose functions are the program's", type="linelist", default=[])
    parser.addini("testoor_unwatched", "patterns of pytest ids of tests run with the watcher stopped",
                  type="linelist", default=[])


class _State:
    watcher = None
    nodes_file = None
    say = None


_state = _State()


def _start_watching(config, early=None):
    """Starts the watcher once. `early` is pytest's first reading of the command line, before the options
    are parsed in full."""
    if _state.watcher is not None:
        return
    given = getattr(early, "testoor_src", None) if early is not None else config.getoption("testoor_src")
    src = list(given or []) or list(config.getini("testoor_src"))
    root = config.rootpath
    roots = [os.path.join(str(root), s) for s in src] if src else [str(root)]
    is_program = _ProgramFiles(roots, config.getini("python_files"))
    side = os.environ.get("TESTOOR_NODES")
    if side:
        _state.nodes_file = open(side, "a", encoding="utf-8", buffering=1)
        lock = threading.Lock()

        def write(line):
            with lock:
                _state.nodes_file.write(line + "\n")
    else:
        write = _say

    def sink(ident):
        write("[testoor node %s]" % ident)

    _state.say = write

    _state.watcher = Watcher(is_program, sink)
    _state.watcher.start()
    sys.addaudithook(_process_started)
    atexit.register(_stop_watching)  # also when pytest stops before it configures (a wrong option)


_PROCESS_EVENTS = {"subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn", "os.spawn",
                   "os.startfile", "_winapi.CreateProcess", "pty.spawn"}


def _process_started(event, args, events=_PROCESS_EVENTS, state=_state):
    # what another process runs of the program is not seen here, so the record is not whole
    if event in events and state.watcher is not None:
        state.watcher.partial = True


def _stop_watching():
    if _state.watcher is not None:
        _state.watcher.stop()
        _state.watcher = None
    if _state.nodes_file is not None:
        _state.nodes_file.close()
        _state.nodes_file = None


def pytest_load_initial_conftests(early_config, parser, args):
    # the earliest moment a plugin can act: code that a conftest.py runs as it is imported is the program's too
    early = early_config.known_args_namespace
    if getattr(early, "testoor", False):
        _start_watching(early_config, early)


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    config.addinivalue_line("markers", "testoor_unwatched: run this test with Testoor's watcher stopped "
                                       "(a test that measures time)")
    if config.getoption("testoor"):
        # pytest's own report goes to the error stream, so that the output holds only Testoor's lines;
        # every option of the report (-q, -v, -r) keeps its meaning there
        standard = config.pluginmanager.getplugin("terminalreporter")
        if standard is not None and _OUT is not None:
            config.pluginmanager.unregister(standard)
            config.pluginmanager.register(pytest.TerminalReporter(config, sys.stderr), "terminalreporter")
        config.pluginmanager.register(_Reporter(config), "testoor-reporter")
        _start_watching(config)


def pytest_unconfigure(config):
    _stop_watching()


class _Reporter:
    def __init__(self, config):
        self.config = config
        self.group = None
        self.reports = {}
        self.rules = {}   # what the tests that state a rule found: testoor_inputs.for_all
        self.broken = []  # the files that could not be collected
        self.unwatched = list(config.getoption("testoor_unwatched")) + list(config.getini("testoor_unwatched"))

    def pytest_collectreport(self, report):
        if report.failed:
            self.broken.append(report)

    def pytest_collection_finish(self, session):
        _say("[testoor plan %d]" % (len(session.items) + len(self.broken)))
        for report in self.broken:  # a file that cannot be collected: a claim that is false
            self._stop("(collection)")
            why = _why_not_read(report)
            self._claim(False, "the file %s can be collected: %s" % (report.nodeid, why), "the file to be imported", why)

    def _stop(self, title):
        if title != self.group:
            self.group = title
            _say("[testoor stop %s]" % title)

    def _claim(self, kept, text, expected="", got=""):
        _say("[testoor %s %s]" % ("ok" if kept else "fail", text))
        if not kept:
            _say("    expected: %s" % expected)
            _say("    got: %s" % got)

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        cls = getattr(item, "cls", None)
        self._stop(cls.__name__ if cls is not None else os.path.splitext(item.path.name)[0])
        if _state.watcher is not None and (
            item.get_closest_marker("testoor_unwatched") is not None
            or any(fnmatch.fnmatchcase(item.nodeid, p) for p in self.unwatched)
        ):
            _state.watcher.pause()

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        if getattr(getattr(item, "obj", None), "testoor_rule", None) is None:
            yield
            return
        import testoor_inputs
        testoor_inputs.last = None
        watcher = _state.watcher if _state.watcher is not None and not _state.watcher.paused else None
        if watcher is not None:
            watcher.gather()
        yield
        ran = set()
        if watcher is not None:
            ran, watcher.during = watcher.during, None
        if testoor_inputs.last is not None and item.get_closest_marker("xfail") is None:
            name = "_".join(item.nodeid.split("::")[-1].split())
            self.rules[item.nodeid] = {"id": name, "nodes": sorted(ran), **testoor_inputs.last}

    def pytest_runtest_logfinish(self, nodeid, location):
        if _state.watcher is not None and _state.watcher.paused:
            _state.watcher.resume()

    def pytest_runtest_logreport(self, report):
        phases = self.reports.setdefault(report.nodeid, {})
        phases[report.when] = report
        if report.when == "teardown":
            rule = self.rules.pop(report.nodeid, None)
            if rule is not None and (not rule["held"] or all(p.passed for p in phases.values())):
                # one claim for the test: the rule, with the inputs it was checked on
                _say("[testoor property %s]" % json.dumps(rule, ensure_ascii=False, separators=(",", ":")))
                if not rule["held"]:
                    crash = getattr(phases["call"].longrepr, "reprcrash", None)
                    _say("    expected: the rule to hold for every input")
                    _say("    got: %s" % _first_line(crash.message if crash is not None else phases["call"].longrepr))
            else:
                self._judge(report.nodeid.split("::")[-1], phases)
            del self.reports[report.nodeid]

    def _judge(self, name, phases):
        setup, call, teardown = phases.get("setup"), phases.get("call"), phases.get("teardown")
        for rep in (setup, call, teardown):
            if rep is not None and rep.failed:
                longrepr = rep.longrepr
                if isinstance(longrepr, str) and longrepr.startswith("[XPASS(strict)]"):
                    return self._claim(False, name, "the test to fail, as its author marked it", "the test passed")
                crash = getattr(longrepr, "reprcrash", None)
                got = _first_line(crash.message if crash is not None else longrepr)
                if rep.when == "call":
                    compared = got.startswith("assert") or got.startswith("AssertionError")
                    expected = "the comparison to be true" if compared else "no error"
                else:
                    expected = "the %s of the test to pass" % rep.when
                return self._claim(False, name, expected, got)
        if call is not None and hasattr(call, "wasxfail"):
            if call.skipped:  # it failed, as its author said that it would
                return self._claim(True, name)
            return self._claim(False, name, "the test to fail, as its author marked it", "the test passed")
        if call is None or call.skipped or (setup is not None and setup.skipped):
            return  # skipped: no line, and Testoor counts a planned claim that it could not judge
        self._claim(True, name)

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        # the statement that lets Testoor skip this tour when a change touches nothing that it ran
        if int(session.exitstatus) in (0, 1, 5) and _state.watcher is not None and not _state.watcher.partial:
            _state.say("[testoor watched all]")
        # a failed test is a claim that is false, which Testoor reads; only a run that could not go on
        # (interrupted, an internal error, a wrong option) ends with a code that is not 0
        if int(session.exitstatus) in (1, 5):
            session.exitstatus = 0


# ── the manifest: one tour for each test file ────────────────────────────────────────────────


_SKIP_DIRS = {".git", ".hg", ".venv", "venv", "env", "node_modules", "__pycache__", "site-packages", "build", "dist"}


def _test_files(paths, patterns):
    found = []
    for top in paths:
        if os.path.isfile(top):
            found.append(top)
            continue
        for folder, dirs, files in os.walk(top):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.startswith("."))
            for f in sorted(files):
                if any(fnmatch.fnmatch(f, p) for p in patterns):
                    found.append(os.path.join(folder, f))
    return [os.path.relpath(f).replace(os.sep, "/") for f in found]


def manifest(argv):
    import argparse
    parser = argparse.ArgumentParser(prog="python -m pytest_testoor manifest",
                                     description="Write a Testoor manifest with one tour for each pytest file.")
    parser.add_argument("paths", nargs="*", help="files or folders of tests (default: tests, else .)")
    parser.add_argument("--python", default=sys.executable, help="the Python that runs pytest (default: this one)")
    parser.add_argument("--by", default="pytest-testoor", help="who runs the tours, as the record says")
    parser.add_argument("--topic", default=os.path.basename(os.getcwd()), help="the run's topic")
    parser.add_argument("--src", action="append", default=[], help="a folder, or a file, whose functions are the program's")
    parser.add_argument("--unwatched", action="append", default=[], help="a pattern of the tests run unwatched")
    parser.add_argument("--pattern", action="append", default=[], help="a test file's name pattern "
                        "(default: test_*.py and *_test.py)")
    parser.add_argument("--doctest-modules", action="append", default=[], metavar="DIR",
                        help="a folder whose modules each get one more tour: the examples of their documentation")
    args = parser.parse_args(argv)
    paths = args.paths or (["tests"] if os.path.isdir("tests") else ["."])
    extra = [a for s in args.src for a in ("--testoor-src", s)]
    extra += [a for u in args.unwatched for a in ("--testoor-unwatched", u)]
    tours = []
    for f in _test_files(paths, args.pattern or ["test_*.py", "*_test.py"]):
        argv_ = [args.python, "-m", "pytest", "-p", "pytest_testoor", "--testoor"] + extra + [f]
        tours.append({"file": f, "cwd": ".", "argv": argv_, "readable": 1, "plans": 1})
    for f in _test_files(args.doctest_modules, ["*.py"]):
        if os.path.basename(f) != "__init__.py":
            argv_ = [args.python, "-m", "pytest", "-p", "pytest_testoor", "--testoor"] + extra + ["--doctest-modules", f]
            tours.append({"file": f, "cwd": ".", "argv": argv_, "readable": 1, "plans": 1})
    record = {"run": {"by": args.by, "root": ".", "topic": args.topic}, "tours": tours}
    sys.stdout.write(json.dumps(record, indent=1) + "\n")
    return 0


# ------------------------------------------------------------------------- would the tests notice?

def _plant(text, line, mark):
    """A Python file's text with an error as the first statement of the function that starts at `line`; the error
    leaves the file `mark`, so that a run says whether it met it. A second form of the same function (one for each
    system, or the signatures of typing.overload) gets the error too. A reason, in a tuple, when there is none to plant."""
    import ast
    lines, tree = text.split("\n"), ast.parse(text)
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child._parent = node
    defs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def place(n):  # what holds a definition, and its decorators: an `if` or a `try` around it does not count
        over = [ast.unparse(d) for d in n.decorator_list if ast.unparse(d).split(".")[-1] != "overload"]
        while getattr(n, "_parent", None) is not None:
            n = n._parent
            if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                return n, over
        return None, over

    start = next((n for n in defs if n.lineno == line), None)
    if start is None:
        return ("no function starts at this line",)
    where = []
    for n in defs:
        if n is start or (start.name != "_" and n.name == start.name and place(n) == place(start)):
            first = n.body[0]
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str) and len(n.body) > 1):
                first = n.body[1]  # after the documentation
            at = min([first.lineno] + [d.lineno for d in getattr(first, "decorator_list", [])])
            if at > n.lineno and not lines[at - 1][:first.col_offset].strip():
                where.append((at, first.col_offset))
    if not where:
        return ("its body is on the line of its name",)
    for at, column in sorted(where, reverse=True):
        lines.insert(at - 1, "%s__import__('_io').open(%r, 'w').close(); raise RuntimeError('a mutant of testoor')"
                     % (" " * column, mark))
    return "\n".join(lines)


def _pytest_words(argv):
    """The words of a tour's command that say what to run: those after `pytest`, without the plugin's own."""
    words, skip = [], False
    for word in argv[argv.index("pytest") + 1:]:
        if skip:
            skip = False
        elif word in ("-p", "--testoor-src", "--testoor-unwatched"):
            skip = True
        elif word != "--testoor":
            words.append(word)
    return words


def mutate(argv):
    """Would the tests notice? Each function that the recorded run reached stops with an error, one function at a
    time, in a copy of the project, and the tours that reached it run again."""
    import argparse
    import hashlib
    import shutil
    import subprocess
    import tempfile
    import time
    from concurrent.futures import ThreadPoolExecutor
    parser = argparse.ArgumentParser(prog="python -m pytest_testoor mutate",
                                     description="Put an error in each function that the tests ran, one at a time, "
                                     "and say which errors no test noticed.")
    parser.add_argument("run", help="Testoor's record of the suite: testoor run tours.json --json")
    parser.add_argument("--graph", required=True, help="the program's graph, as testoor graph wrote it")
    parser.add_argument("--manifest", help="the manifest of the run, for the options of each tour (default: pytest FILE)")
    parser.add_argument("--out", help="the record, as JSON; an earlier record of the same run is continued")
    parser.add_argument("--only", default="", help="only the functions whose id begins so")
    parser.add_argument("--workers", type=int, default=2, help="copies of the project at work at once (default: 2)")
    parser.add_argument("--seconds", type=float, default=0, help="start no new mutant after so long (default: no limit)")
    parser.add_argument("--timeout", type=float, default=180, help="seconds given to the tests of one mutant (default: 180)")
    parser.add_argument("--python", default=sys.executable, help="the Python that runs pytest (default: this one)")
    args = parser.parse_args(argv)
    with open(args.run, "rb") as f:
        run_bytes = f.read()
    with open(args.graph, "rb") as f:
        graph_bytes = f.read()
    run, graph = json.loads(run_bytes), json.loads(graph_bytes)
    of = hashlib.sha256(run_bytes + graph_bytes).hexdigest()[:16]
    words = {t["file"]: [t["file"]] for t in run["tours"]}
    if args.manifest:
        with open(args.manifest, encoding="utf-8") as f:
            words.update({t["file"]: _pytest_words(t["argv"]) for t in json.load(f)["tours"] if "pytest" in t["argv"]})

    # a test that fails before any change cannot say that it noticed one: it is left out, and its file kept without it
    sound, doubtful = set(), {}
    for t in run["tours"]:
        if t["end"] == "finished" and t["kept"]:
            sound.add(t["file"])
            stem = os.path.splitext(os.path.basename(t["file"]))[0]
            for s in t["stops"]:
                inside = "" if s["title"] == stem else "::" + s["title"]
                doubtful.setdefault(t["file"], []).extend(
                    "--deselect=%s%s::%s" % (t["file"], inside, c["claim"].removeprefix("property ")) for c in s["claims"] if c["state"] == "diverged")
    doubtful = {f: d for f, d in doubtful.items() if d}
    for f, d in doubtful.items():
        words[f] = words[f] + d
    ran_by = {}
    for tour in run["tours"]:
        for n in tour.get("nodes", []):
            ran_by.setdefault(n["id"] if isinstance(n, dict) else n, []).append(tour["file"])
    owned = [n for n in graph["nodes"] if n.get("kind") != "top" and n["id"] in ran_by]
    owned.sort(key=lambda n: (len(ran_by[n["id"]]), n["id"]))
    rows = []
    if args.out and os.path.exists(args.out):
        with open(args.out, encoding="utf-8") as f:
            before = json.load(f)
        if before.get("of") == of:
            rows = before["mutants"]
    done = {m["id"] for m in rows}
    todo = [n for n in owned if n["id"].startswith(args.only) and n["id"] not in done]
    total = len(rows) + len(todo)

    # the folders that the program's modules are imported from, such as `src`: the copy's come before any installed one
    roots = []
    for n in graph["nodes"]:
        parts = n["file"].replace("\\", "/").split("/")
        module = n["id"].split(":", 1)[-1] if n.get("kind") == "top" else n["id"]
        for k in range(len(parts)):
            if parts[k] and module.startswith(".".join(parts[k:]).rsplit(".py", 1)[0] + "."):
                if "/".join(parts[:k]) not in roots:
                    roots.append("/".join(parts[:k]))
                break

    here = os.path.realpath(".")
    base = tempfile.mkdtemp(prefix="testoor-mutate-")
    lock, began, queue = threading.Lock(), time.time(), iter(todo)

    def environment(root):
        paths = [os.path.join(root, r) for r in roots]
        for p in os.environ.get("PYTHONPATH", "").split(os.pathsep):
            if p:
                full = os.path.realpath(p)
                inside = full == here or full.startswith(here + os.sep)
                paths.append(os.path.join(root, os.path.relpath(full, here)) if inside else p)
        return dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.pathsep.join(paths))

    def tests(root, files):
        given = []
        for f in files:
            given += [w for w in words[f] if w not in given]
        return subprocess.run([args.python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"] + given, cwd=root,
                              env=environment(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=args.timeout)

    def copy(i):
        root = os.path.join(base, "w%d" % i)
        shutil.copytree(".", root, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", ".pytest_cache", "*.pyc", ".tox", ".nox", ".venv", "venv", "node_modules"))
        return root

    def one(root, n):
        row = {"id": n["id"], "file": n["file"], "line": n["line"], "tours": len(ran_by[n["id"]])}
        files = [f for f in ran_by[n["id"]] if f in sound]
        path = os.path.join(root, n["file"])
        if not files:
            return dict(row, state="unjudged", why="the test files that ran it were failing before the change")
        with open(path, "rb") as f:
            old = f.read()
        mark = os.path.join(root, "testoor-mutant-met")
        new = _plant(old.decode("utf-8-sig").replace("\r\n", "\n"), n["line"], mark)
        if isinstance(new, tuple):
            return dict(row, state="unjudged", why=new[0])
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
        why = ""
        try:
            code = tests(root, files).returncode
        except subprocess.TimeoutExpired:
            code, why = 1, "the tests did not end in %g s" % args.timeout
        finally:
            with open(path, "wb") as f:
                f.write(old)
        met = os.path.exists(mark)
        if met:
            os.remove(mark)
        row["state"] = ("survived" if code == 0 else "killed") if met else "unreached"
        if row["state"] == "survived" and n["id"].endswith(".__del__"):
            row["state"], why = "unjudged", "Python ignores an error raised in __del__"
        if row["state"] == "unreached" and any(f in doubtful for f in ran_by[n["id"]]):
            row["state"], why = "unjudged", "only tests that were failing before the change ran it"
        return dict(row, why=why) if why else row

    def work(root):
        while not args.seconds or time.time() - began < args.seconds:
            with lock:
                n = next(queue, None)
            if n is None:
                return
            row = one(root, n)
            with lock:
                rows.append(row)
                print("testoor mutate: mutant %d/%d %s line %d: %s%s" % (
                    len(rows), total, row["id"], row["line"], row["state"],
                    " (%s)" % row["why"] if row.get("why") else ""), flush=True)

    try:
        if todo:
            first = copy(0)
            for f in doubtful:
                if tests(first, [f]).returncode:
                    sound.discard(f)
            used = [f for f in words if f in sound and any(f in ran_by[n["id"]] for n in todo)]
            before = tests(first, used) if used else None
            if before is not None and before.returncode:
                sys.stderr.write(before.stdout.decode("utf-8", "replace")[-1500:] + "\ntestoor mutate: the tests do not "
                                 "pass in a copy of the project with no change in it, so no mutant can be judged\n")
                return 2
            with ThreadPoolExecutor(max(1, args.workers)) as pool:
                list(pool.map(lambda i: work(first if i == 0 else copy(i)), range(max(1, args.workers))))
    finally:
        shutil.rmtree(base, ignore_errors=True)
        states = ("survived", "unreached", "unjudged", "killed")
        count = {s: sum(m["state"] == s for m in rows) for s in states}
        rows.sort(key=lambda m: (states.index(m["state"]), m["id"]))
        if args.out and rows:
            record = {"testoor": "mutants", "kind": "python", "by": "pytest-testoor " + __version__, "of": of,
                      "rule": "each function that a tour ran stops with an error at its first statement, one at a time",
                      "functions": len(owned), "tried": len(rows), **count, "mutants": rows}
            with open(args.out, "w", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record, indent=1) + "\n")
    print("testoor mutate: %d mutant(s) of the %d function(s) that the tours ran: %d killed, %d survived, %d unreached, "
          "%d unjudged" % (len(rows), len(owned), count["killed"], count["survived"], count["unreached"], count["unjudged"]))
    return 1 if count["survived"] else 0


# ── the functions that no test ran ───────────────────────────────────────────────────────────


_SYSTEM = re.compile(r"sys\.platform|os\.name|platform\.system|\bWIN(DOWS|32)?\b|IS_WINDOWS|\bMAC\b|ON_WINDOWS|find_spec")


def _places(path):
    """For each line where a function of a Python file starts: does a condition on the system hold its definition?"""
    import ast
    with open(path, encoding="utf-8-sig") as f:
        tree = ast.parse(f.read())
    out = {}

    def walk(node, system):
        for field, value in ast.iter_fields(node):
            for child in value if isinstance(value, list) else [value]:
                if not isinstance(child, ast.AST):
                    continue
                here = system
                if isinstance(node, ast.If) and field in ("body", "orelse"):
                    here = here or bool(_SYSTEM.search(ast.unparse(node.test)))
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    here = here and isinstance(node, ast.ClassDef)
                elif isinstance(node, ast.Try) and all(
                        h.type is not None and "ImportError" in ast.unparse(h.type) for h in node.handlers):
                    here = here or field in ("orelse", "handlers")  # with or without a module that another system has
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out[child.lineno] = here
                walk(child, here)

    walk(tree, False)
    return out


def _test_functions(path):
    """The tests of a file, each with the words of its text: {name: words}; and the words of the file."""
    import ast
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    tests = {}
    for n in ast.walk(ast.parse(text)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"):
            first = min([n.lineno] + [d.lineno for d in n.decorator_list])
            words = set(re.findall(r"\w+", "\n".join(text.split("\n")[first - 1:n.end_lineno])))
            tests.setdefault(n.name, set()).update(words)
    return tests, set(re.findall(r"\w+", text))


def untested(argv):
    """Which functions did no test run, and why: no test names them, a test that names them was skipped here, a test names
    them and did not run them, or the function is a form for another system."""
    import argparse
    parser = argparse.ArgumentParser(prog="python -m pytest_testoor untested",
                                     description="List the functions that no test ran, those that no test names first.")
    parser.add_argument("run", help="Testoor's record of the suite: testoor run tours.json --json")
    parser.add_argument("--graph", required=True, help="the program's graph, as testoor graph wrote it")
    parser.add_argument("--out", help="the same list, as JSON")
    args = parser.parse_args(argv)
    with open(args.run, encoding="utf-8") as f:
        run = json.load(f)
    with open(args.graph, encoding="utf-8") as f:
        graph = json.load(f)
    ran = {n["id"] if isinstance(n, dict) else n for t in run["tours"] for n in t.get("nodes", [])}
    owned = [n for n in graph["nodes"] if n.get("kind") != "top"]
    never = [n for n in owned if n["id"] not in ran]
    files = {n["file"] for n in owned}
    texts = {}  # each test file: its tests with their words, the file's words, the tests that gave a verdict
    for t in run["tours"]:
        if t["file"] in files or not os.path.isfile(t["file"]):
            continue
        said = {re.split(r"[\[ ]", c["claim"].removeprefix("property "))[0]
                for s in t["stops"] for c in s["claims"] if c["state"] != "unjudged"}
        texts[t["file"]] = (*_test_functions(t["file"]), said)
    places = {}
    order = ("no test names it", "a test names it, and does not run it", "a test skipped here names it",
             "a form for another system")
    rows = []
    for n in never:
        plain = n["id"].partition("#")[0]
        names = plain.split(".")
        own, holder = names[-1], names[-2] if len(names) > 1 else ""
        method = holder[:1].isupper() or holder[:2] in ("_" + holder[1:2].upper(),)
        dunder = own.startswith("__") and own.endswith("__")

        def names_it(words, file_words):
            if dunder:
                return holder in words
            return own in words and (not method or holder in file_words)

        row = {"id": n["id"], "file": n["file"], "line": n["line"]}
        if n["file"] not in places:
            places[n["file"]] = _places(n["file"]) if os.path.isfile(n["file"]) else {}
        named, skipped = None, None
        for f, (tests, file_words, said) in texts.items():
            for test, words in tests.items():
                if names_it(words, file_words):
                    if test in said:
                        named = named or "%s::%s" % (f, test)
                    else:
                        skipped = skipped or "%s::%s" % (f, test)
        used = next((x for x in sorted(ran) if x.partition("#")[0] == plain), None)
        if used or places[n["file"]].get(n["line"]):
            row["why"] = order[3]
            if used:
                row["used"] = used
        elif skipped and not named:
            row.update(why=order[2], test=skipped)
        elif named:
            row.update(why=order[1], test=named)
        else:
            row["why"] = order[0]
        rows.append(row)
    rows.sort(key=lambda r: (order.index(r["why"]), r["file"], r["line"]))

    # a class none of whose methods ran, and which has two or more
    of_class = {}
    for n in owned:
        holder = n["id"].rpartition(".")[0]
        if holder.rpartition(".")[2][:1].isupper():
            of_class.setdefault(holder, []).append(n["id"])
    whole = sorted(c for c, ids in of_class.items() if len(ids) > 1 and not ran.intersection(ids))
    count = {w: sum(r["why"] == w for r in rows) for w in order}
    print("testoor untested: %d function(s) of %d were run by no test" % (len(rows), len(owned)))
    if whole:
        print("  classes that no test runs at all: " + ", ".join("%s (%d methods)" % (c, len(of_class[c])) for c in whole))
    for w in order:
        if count[w]:
            print("  %s: %d" % (w, count[w]))
            for r in rows:
                if r["why"] == w:
                    print("    %s  %s:%d%s" % (r["id"], r["file"], r["line"], "  (%s)" % r["test"] if "test" in r else
                                          "  (this system uses %s)" % r["used"] if "used" in r else ""))
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"testoor": "untested", "kind": "python", "by": "pytest-testoor " + __version__,
                                "functions": len(owned), "untested": len(rows), "counts": count, "classes": whole, "nodes": rows},
                               indent=1) + "\n")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["manifest"]:
        return manifest(argv[1:])
    if argv[:1] == ["untested"]:
        return untested(argv[1:])
    if argv[:1] == ["mutate"]:
        return mutate(argv[1:])
    if argv[:1] == ["graph"]:
        import testoor_graph
        return testoor_graph.main(argv[1:])
    if argv[:1] == ["facts"]:
        import testoor_done
        return testoor_done.main(argv[1:])
    if argv[:1] == ["version"]:
        print("pytest-testoor %s" % __version__)
        return 0
    sys.stderr.write("usage: python -m pytest_testoor manifest [PATH ...] [--python EXE] [--src DIR] "
                     "[--unwatched PATTERN] [--by NAME] [--topic T] [--doctest-modules DIR]\n"
                     "       python -m pytest_testoor graph [SRC ...] [--root DIR] [--out FILE]\n"
                     "       python -m pytest_testoor untested RUN.json --graph GRAPH.json [--out FILE.json]\n"
                     "       python -m pytest_testoor mutate RUN.json --graph GRAPH.json [--manifest TOURS.json] "
                     "[--out FILE.json] [--only PREFIX] [--workers N] [--seconds S]\n"
                     "       python -m pytest_testoor facts --from REVISION|FOLDER [--out FILE.json] [--timeout S] "
                     "[--workers N] [PATH ...]\n"
                     "       python -m pytest_testoor version\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
