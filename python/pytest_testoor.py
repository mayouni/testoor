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
"""

import atexit
import fnmatch
import json
import os
import sys
import threading

import pytest

__version__ = "0.3.0"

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

    optimized = _CO_OPTIMIZED  # kept here: a module's globals are emptied while Python shuts down

    def _ident(self, code, frame):
        if not (code.co_flags & self.optimized):
            return None
        qual = getattr(code, "co_qualname", code.co_name)
        if "<" in qual or not self.is_program(code.co_filename):
            return None
        module = frame.f_globals.get("__name__") or os.path.splitext(os.path.basename(code.co_filename))[0]
        return module + "." + qual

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
                if event == "call" and not self.paused and (frame.f_code.co_filename, frame.f_code) not in self.ids:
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
        self.roots = [os.path.normcase(os.path.abspath(str(r))).rstrip("\\/") + os.sep for r in roots]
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
                and any(path.startswith(r) for r in self.roots)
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
        self.broken = []  # the files that could not be collected
        self.unwatched = list(config.getoption("testoor_unwatched")) + list(config.getini("testoor_unwatched"))

    def pytest_collectreport(self, report):
        if report.failed:
            self.broken.append(report)

    def pytest_collection_finish(self, session):
        _say("[testoor plan %d]" % (len(session.items) + len(self.broken)))
        for report in self.broken:  # a file that cannot be collected: a claim that is false
            self._stop("(collection)")
            self._claim(False, "the file %s can be collected" % report.nodeid, "the file to be imported",
                        _first_line(report.longrepr))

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

    def pytest_runtest_logfinish(self, nodeid, location):
        if _state.watcher is not None and _state.watcher.paused:
            _state.watcher.resume()

    def pytest_runtest_logreport(self, report):
        phases = self.reports.setdefault(report.nodeid, {})
        phases[report.when] = report
        if report.when == "teardown":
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
    parser.add_argument("--src", action="append", default=[], help="a folder whose functions are the program's")
    parser.add_argument("--unwatched", action="append", default=[], help="a pattern of the tests run unwatched")
    parser.add_argument("--pattern", action="append", default=[], help="a test file's name pattern "
                        "(default: test_*.py and *_test.py)")
    args = parser.parse_args(argv)
    paths = args.paths or (["tests"] if os.path.isdir("tests") else ["."])
    extra = [a for s in args.src for a in ("--testoor-src", s)]
    extra += [a for u in args.unwatched for a in ("--testoor-unwatched", u)]
    tours = []
    for f in _test_files(paths, args.pattern or ["test_*.py", "*_test.py"]):
        argv_ = [args.python, "-m", "pytest", "-p", "pytest_testoor", "--testoor"] + extra + [f]
        tours.append({"file": f, "cwd": ".", "argv": argv_, "readable": 1})
    record = {"run": {"by": args.by, "root": ".", "topic": args.topic}, "tours": tours}
    sys.stdout.write(json.dumps(record, indent=1) + "\n")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["manifest"]:
        return manifest(argv[1:])
    if argv[:1] == ["graph"]:
        import testoor_graph
        return testoor_graph.main(argv[1:])
    if argv[:1] == ["version"]:
        print("pytest-testoor %s" % __version__)
        return 0
    sys.stderr.write("usage: python -m pytest_testoor manifest [PATH ...] [--python EXE] [--src DIR] "
                     "[--unwatched PATTERN] [--by NAME] [--topic T]\n       python -m pytest_testoor graph "
                     "[SRC ...] [--root DIR] [--out FILE]\n       python -m pytest_testoor version\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
