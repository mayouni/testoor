"""Question 4 of `testoor done`: which answers of the program changed?

The calls that the tests make are written down as plain data. The two programs, before and after, then receive the same
questions: those calls, and others close to them. Nothing here loads pytest: a program that behaves well only under a test
runner shows itself.

    encode, decode   a value as JSON, and back: numbers, texts, lists, and the program's own objects, by the way they were made
    nearby           values close to one that a test used
    describe         an answer as a text, the same for two answers that a caller could not tell apart
    Recorder         writes the calls while the tests run
    ask              asks the questions, in a process of the closed room
"""

import ast
import asyncio
import builtins
import collections.abc
import dataclasses
import datetime
import enum
import functools
import hashlib
import importlib
import importlib.machinery
import inspect
import itertools
import json
import os
import pathlib
import re
import sys
import time
import weakref

CALLS = 40                  # the calls of one function that are written down
QUESTIONS = 20000           # for the whole program
SECONDS = 3                 # for one question


def looks_back(node):
    """a function that looks at the one that called it, and must find it"""
    return any((n.attr if isinstance(n, ast.Attribute) else n.id if isinstance(n, ast.Name) else "") in ("_getframe", "currentframe", "stack")
               for n in ast.walk(node))


def every_function(is_program, around, leave=(), stands_between=True):
    """each function of the program, as Python reads its files from now on, goes through `around`"""
    builtins._testoor_changed_ = around
    read = importlib.machinery.SourceFileLoader.source_to_code

    def source_to_code(loader, data, path, **more):
        if not isinstance(path, (str, os.PathLike)) or not is_program(os.fspath(path)):
            return read(loader, data, path, **more)
        tree = ast.parse(data, os.fspath(path))
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name not in leave and not (stands_between and looks_back(n)):
                n.decorator_list.append(ast.copy_location(ast.Name("_testoor_changed_", ast.Load()), n))
        return compile(tree, os.fspath(path), "exec", dont_inherit=True)
    importlib.machinery.SourceFileLoader.source_to_code = source_to_code


# ── values as data ───────────────────────────────────────────────────────────────────────────


class NotPlain(Exception):
    """a value that cannot be written as data"""


class Unfit(Exception):
    """a call that this program cannot receive: it has not that parameter"""


class Unloaded(Exception):
    """a module that does not load by itself"""


class Lost(Exception):
    """a name that this program does not have"""


FAILED = {}                 # the modules that did not load: they are not loaded again


def found(module, path):
    v = sys.modules.get(module)
    if v is None:
        if module not in FAILED:
            try:
                v = importlib.import_module(module)
            except ModuleNotFoundError as e:
                FAILED[module] = Lost if e.name and (module + ".").startswith(e.name + ".") else Unloaded
            except Exception as e:
                if type(e).__name__ == "TooLong":
                    raise
                FAILED[module] = Unloaded
        if v is None:
            raise FAILED[module](module)
    for part in path.split("."):
        try:
            v = getattr(v, part)
        except AttributeError:
            raise Lost(path) from None
    return v


class Writer:
    """`ours`: does this module belong to the program? `temp`: the temporary folder, which is another one when the call is asked"""

    def __init__(self, ours, temp):
        self.ours, self.temp, self.made = ours, temp, {}

    def born(self, v, a, k):
        """how an object was made, while it is being made; a parent's own __init__ comes second and says nothing more"""
        known = self.made.get(id(v))
        if known is not None and known[0]() is v:
            return
        try:
            spec = ["o", *self.name(type(v)), [self.encode(x) for x in a], {n: self.encode(x) for n, x in k.items()}]
        except NotPlain:
            spec = None
        try:
            self.made[id(v)] = (weakref.ref(v), spec)
        except TypeError:
            pass

    def name(self, v):
        module, path = getattr(v, "__module__", None), getattr(v, "__qualname__", None)
        if not isinstance(module, str) or not isinstance(path, str) or "<" in path or not (
                module == "builtins" or module in sys.stdlib_module_names or self.ours(module)):
            raise NotPlain
        try:
            same = found(module, path) is v
        except Lost:
            same = False
        if not same:
            raise NotPlain
        return module, path

    def encode(self, v, depth=0):
        t = type(v)
        if depth > 6:
            raise NotPlain
        if v is None or t in (bool, float) or (t is int and abs(v) < 10 ** 300):
            return ["v", v]
        if t is str and len(v) <= 2000:
            return ["t", v[len(self.temp):]] if self.temp and v.startswith(self.temp) else ["v", v]
        if t in (bytes, bytearray) and len(v) <= 2000:
            return ["b", t.__name__, v.decode("latin-1")]
        if t in (list, tuple, set, frozenset) and len(v) <= 50:
            return ["l", t.__name__, [self.encode(x, depth + 1) for x in (sorted(v, key=repr) if t in (set, frozenset) else v)]]
        if t is dict and len(v) <= 50:
            return ["d", [[self.encode(a, depth + 1), self.encode(b, depth + 1)] for a, b in v.items()]]
        if isinstance(v, pathlib.PurePath):
            return ["p", self.encode(str(v))]
        if t in (datetime.date, datetime.time) or (t is datetime.datetime and v.tzinfo in (None, datetime.timezone.utc)):
            return ["i", t.__name__, v.isoformat()]
        if t is datetime.timedelta:
            return ["c", "datetime", "timedelta", [v.days, v.seconds, v.microseconds]]
        if t in (range, slice):
            return ["c", "builtins", t.__name__, [v.start, v.stop, v.step]] if all(
                x is None or type(x) is int for x in (v.start, v.stop, v.step)) else self.no()
        if t is complex:
            return ["c", "builtins", "complex", [v.real, v.imag]]
        if t.__module__ in ("decimal", "fractions") and t.__name__ in ("Decimal", "Fraction"):
            return ["c", t.__module__, t.__name__, [str(v)]]
        if t.__module__ == "_io" and t.__name__ in ("StringIO", "BytesIO") and not v.closed and len(v.getvalue()) <= 2000:
            return ["o", "io", t.__name__, [self.encode(v.getvalue())], {}]
        if isinstance(v, type) or inspect.isfunction(v) or inspect.isbuiltin(v):
            return ["n", *self.name(v)]
        module, path = self.name(t)
        if not self.ours(module):
            self.no()
        if isinstance(v, enum.Enum):
            return ["n", module, path + "." + v.name] if v.name in t.__members__ else self.no()
        if isinstance(v, tuple) and hasattr(t, "_fields"):
            return ["o", module, path, [self.encode(x, depth + 1) for x in v], {}]
        known = self.made.get(id(v))
        if known is not None and known[0]() is v:
            return known[1] or self.no()
        if dataclasses.is_dataclass(v):
            held = getattr(v, "__dict__", {})
            return ["o", module, path, [], {f.name: self.encode(held[f.name], depth + 1) for f in dataclasses.fields(v) if f.init and f.name in held}]
        if t.__init__ is object.__init__ and t.__new__ is object.__new__:
            return ["o", module, path, [], {}]
        return self.no()

    @staticmethod
    def no():
        raise NotPlain


BOXES = {"list": list, "tuple": tuple, "set": set, "frozenset": frozenset, "bytes": bytes, "bytearray": bytearray}


def decode(x, temp):
    kind = x[0]
    if kind == "v":
        return x[1]
    if kind == "t":
        path = temp + x[1]
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        return path
    if kind == "b":
        return BOXES[x[1]](x[2].encode("latin-1"))
    if kind == "l":
        return BOXES[x[1]](decode(y, temp) for y in x[2])
    if kind == "d":
        return {decode(a, temp): decode(b, temp) for a, b in x[1]}
    if kind == "p":
        return pathlib.Path(decode(x[1], temp))
    if kind == "i":
        return getattr(datetime, x[1]).fromisoformat(x[2])
    if kind == "c":
        return getattr(importlib.import_module(x[1]), x[2])(*x[3])
    if kind == "n":
        return found(x[1], x[2])
    return found(x[1], x[2])(*[decode(y, temp) for y in x[3]], **{n: decode(y, temp) for n, y in x[4].items()})


def shown(x):
    """a value as a person would write it in a call"""
    kind = x[0]
    if kind == "v":
        return repr(x[1])
    if kind == "t":
        return repr("..." + x[1])
    if kind == "b":
        return repr(BOXES[x[1]](x[2].encode("latin-1")))
    if kind == "l":
        inner = ", ".join(map(shown, x[2]))
        return {"list": "[%s]", "tuple": "(%s,)" if len(x[2]) == 1 else "(%s)", "set": "{%s}" if inner else "set(%s)"}.get(x[1], x[1] + "([%s])") % inner
    if kind == "d":
        return "{%s}" % ", ".join("%s: %s" % (shown(a), shown(b)) for a, b in x[1])
    if kind == "p":
        return "Path(%s)" % shown(x[1])
    if kind == "i":
        return "%s(%r)" % (x[1], x[2])
    if kind == "c":
        return "%s(%s)" % (x[2], ", ".join(map(repr, x[3])))
    if kind == "n":
        return x[2]
    return "%s(%s)" % (x[2], arguments(x[3], x[4]))


def arguments(a, k):
    return ", ".join([shown(x) for x in a] + ["%s=%s" % (n, shown(x)) for n, x in k.items()])


def written(call, inside):
    """the call, as it stands in the page"""
    path, a, k = call["path"], call["a"], call["k"]
    if inside and a and a[0][0] in "on":
        return "%s.%s(%s)" % (shown(a[0]), path.split(".")[-1], arguments(a[1:], k))
    return "%s(%s)" % (path, arguments(a, k))


# ── questions close to those of the tests ────────────────────────────────────────────────────


def nearby(x):
    kind = x[0]
    if kind == "v":
        v = x[1]
        if v is None:
            return []
        if isinstance(v, bool):
            return [["v", not v]]
        if isinstance(v, (int, float)):
            return [["v", y] for y in (v + 1, v - 1, v * 2, v + 10, 0)]
        return [["v", y] for y in ("", v + " x", v.upper(), v[1:], *other_numbers(v)) if y != v]
    if kind == "b":
        return [["b", x[1], ""], ["b", x[1], x[2] + "x"]]
    if kind == "l":
        items = x[2]
        return [["l", x[1], y] for y in ([], items + items, items + [["v", None]], *(items[:i] + [z] + items[i + 1:] for i in range(min(len(items), 6)) for z in nearby(items[i])))]
    if kind == "d":
        pairs = x[1]
        return [["d", y] for y in ([], *(pairs[:i] + pairs[i + 1:] for i in range(min(len(pairs), 6))),
                                   *(pairs[:i] + [[pairs[i][0], z]] + pairs[i + 1:] for i in range(min(len(pairs), 6)) for z in nearby(pairs[i][1])))]
    if kind == "o":
        return [["o", x[1], x[2], a, k] for a, k in varied(x[3], x[4])]
    return []


def other_numbers(text):
    """a text that holds numbers, such as what a program reads: one of them changed, then all of them from one on"""
    at = list(re.finditer(r"\d+", text))[:8] if len(text) <= 2000 else []
    for m in at:
        yield text[:m.start()] + str(int(m[0]) + 1) + text[m.end():]
    for m in at[:2]:
        yield text[:m.start()] + re.sub(r"\d+", lambda x: str(int(x[0]) + 1), text[m.start():])


def varied(a, k):
    """the same arguments, with one of them changed"""
    for i, x in enumerate(a):
        for y in nearby(x):
            yield a[:i] + [y] + a[i + 1:], k
    for n, x in k.items():
        for y in nearby(x):
            yield a, {**k, n: y}


def questions(calls):
    """the calls of the tests, then those close to them, one call after another in turn, the same number at most for each function"""
    groups = {}
    for c in calls:
        groups.setdefault((c["module"], c["path"]), []).append(c)
    most = min(200, max(20, QUESTIONS // max(1, len(groups))))
    asked = []
    for mine in groups.values():
        known = set()

        def new(c):
            key = json.dumps([c["a"], c["k"]], sort_keys=True)
            if key in known or len(known) >= most or len(key) > 20000:
                return False
            known.add(key)
            return True
        asked += [dict(c, own=True) for c in mine if new(c)]
        for turn in itertools.zip_longest(*([dict(c, a=a, k=k, own=False) for a, k in itertools.islice(varied(c["a"], c["k"]), most)] for c in mine)):
            asked += [c for c in turn if c is not None and new(c)]
    return asked


# ── the calls of the tests ───────────────────────────────────────────────────────────────────


def private(path):
    return any(p.startswith("_") and not (p.startswith("__") and p.endswith("__")) for p in path.split("."))


class Recorder:
    """Writes down what the program is asked while the tests run: each function's first calls, those that differ and can be
    written as data. A function whose name says that it is private counts when a test itself calls it."""

    def __init__(self, is_program, is_test, out, temp):
        self.is_program, self.is_test, self.out, self.busy, self.counts, self.known = is_program, is_test, out, False, {}, set()
        self.writer = Writer(lambda m: is_program(getattr(sys.modules.get(m), "__file__", None) or "<"), temp)

    def around(self, f):
        if f.__name__ == "__init__":
            @functools.wraps(f)
            def made(self_, *a, **k):
                if not self.busy:
                    self.guarded(self.writer.born, self_, a, k)
                return f(self_, *a, **k)
            return made
        path = f.__qualname__
        if "<" in path:
            return f
        hidden = private(path)

        def heard(a, k):
            if self.busy or self.counts.get(f, 0) >= 10 * CALLS or (hidden and not self.is_test(sys._getframe(2).f_code.co_filename)):
                return
            self.counts[f] = self.counts.get(f, 0) + 1
            self.guarded(self.write, f, path, a, k)
        if inspect.iscoroutinefunction(f):
            @functools.wraps(f)
            async def g(*a, **k):
                heard(a, k)
                return await f(*a, **k)
        else:
            @functools.wraps(f)
            def g(*a, **k):
                heard(a, k)
                return f(*a, **k)
        return g

    def guarded(self, what, *args):
        self.busy = True
        try:
            what(*args)
        except Exception:                                 # a value that defends itself: this call is not written
            pass
        finally:
            self.busy = False

    def write(self, f, path, a, k):
        line = json.dumps({"module": f.__module__, "path": path, "file": f.__code__.co_filename, "a": [self.writer.encode(x) for x in a],
                           "k": {n: self.writer.encode(x) for n, x in k.items()}})
        where = (f.__module__, path)
        n = self.counts.get(where, 0)
        if line not in self.known and n < CALLS:
            self.counts[where] = n + 1
            self.known.add(line)
            self.out.write(line + "\n")
            self.out.flush()


# ── the answers ──────────────────────────────────────────────────────────────────────────────


def describe(v, depth=0):
    """An answer as a text. 160 and 160.0 are one answer, as are True and 1 (`key` sees to it), and two decimals that differ after
    twelve digits; an object is what it shows in public."""
    t = type(v)
    if t is bool:
        return "\1%s" % v
    if t is float:
        return "%d" % v if v == v and abs(v) < 1e15 and v == int(v) else "%.12g" % v
    if v is None or t in (int, str, bytes, bytearray, complex, range, slice):
        return repr(v)
    if depth > 5:
        return "..."
    if t in (list, tuple, set, frozenset):
        inner = [describe(x, depth + 1) for x in itertools.islice(v, 1000)]
        if t in (set, frozenset):
            inner.sort()
        return ("[%s]" if t is list else "(%s)" if t is tuple else "{%s}") % ", ".join(inner)
    if isinstance(v, dict):
        return "{%s}" % ", ".join(sorted("%s: %s" % (describe(a, depth + 1), describe(b, depth + 1)) for a, b in itertools.islice(v.items(), 1000)))
    if isinstance(v, type):
        return "the class %s" % v.__name__
    if isinstance(v, BaseException):
        return "the error %s" % t.__name__
    if callable(v) and hasattr(v, "__name__"):
        return "a function"
    if isinstance(v, collections.abc.Iterator):
        return "one after the other: %s" % ", ".join(describe(x, depth + 1) for x in itertools.islice(v, 50))
    if t.__repr__ is not object.__repr__:
        said = repr(v)
        if " at 0x" not in said:
            return said
    return "%s(%s)" % (t.__name__, ", ".join("%s=%s" % x for x in sorted(public(v, depth).items())))


def public(v, depth=0):
    held = getattr(v, "__dict__", None)
    return {n: describe(x, depth + 1) for n, x in list(held.items()) if not n.startswith("_")} if isinstance(held, dict) else {}


def state(v):
    """what a call may change in its arguments"""
    if type(v) in (list, dict, set, bytearray):
        return {"": describe(v)}
    return public(v) if not isinstance(v, type) and not inspect.isfunction(v) else {}


def key(text):
    return text.replace("\1True", "1").replace("\1False", "0")


class Asker:
    """The process that asks. Nothing stands between the program and its caller here; Python itself says which functions a
    question ran: its monitoring from 3.12 on, its profiler before."""

    def __init__(self, temp, hide):
        self.temp, self.hide, self.functions, self.names, self.used, self.tool = temp, hide, {}, {}, set(), None

    def around(self, f):
        if "<" not in f.__qualname__:
            self.functions[(f.__module__, f.__qualname__)] = f
            self.names[(f.__code__.co_filename, f.__code__)] = f.__module__ + "." + f.__qualname__
        return f

    def ran(self, code):
        name = self.names.get((code.co_filename, code))
        if name is not None:
            self.used.add(name)

    def watch(self):
        """from now on, `used` gathers the functions that run"""
        self.used = set()
        if not hasattr(sys, "monitoring"):
            sys.setprofile(lambda frame, event, _: self.ran(frame.f_code) if event == "call" else None)
            return
        mon = sys.monitoring
        if self.tool is None:
            self.tool = next(t for t in (mon.PROFILER_ID, 3, 4) if mon.get_tool(t) is None)
            mon.use_tool_id(self.tool, "questions")

            def start(code, _):
                self.ran(code)
                return mon.DISABLE
            mon.register_callback(self.tool, mon.events.PY_START, start)
        mon.set_events(self.tool, mon.events.PY_START)
        mon.restart_events()

    def rest(self):
        if self.tool is None:
            sys.setprofile(None)
        else:
            sys.monitoring.set_events(self.tool, 0)
        return self.used

    def answer(self, q):
        found(q["module"], q["path"].split(".")[0])
        f = self.functions.get((q["module"], q["path"]))
        if f is None:
            raise Lost(q["path"])
        told = self.one(f, q)
        if "." not in q["path"]:
            # what stands over the function in its file, such as a cache, has its word when it answers something else
            outer = found(q["module"], q["path"])
            if outer is not f and callable(outer) and hasattr(outer, "__wrapped__") and not isinstance(outer, type):
                again = self.one(outer, q)
                if again != told:
                    told += ", and with its decorator " + again
        return told

    def one(self, f, q):
        a = [decode(x, self.temp) for x in q["a"]]
        k = {n: decode(x, self.temp) for n, x in q["k"].items()}
        try:
            fits = inspect.signature(f)
        except (TypeError, ValueError):
            fits = None
        if fits is not None:
            try:
                fits.bind(*a, **k)
            except TypeError:
                raise Unfit from None
        was = [state(x) for x in (*a, *k.values())]
        try:
            v = f(*a, **k)
            if inspect.iscoroutine(v):
                v = asyncio.run(v)
            told = describe(v)
        except (Lost, Unloaded):
            raise
        except Exception as e:
            if type(e).__name__ == "TooLong":
                raise
            told = "the error " + type(e).__name__
        for i, (x, old) in enumerate(zip((*a, *k.values()), was)):
            now = state(x)
            for n in sorted(now.keys() | old.keys()):
                if now.get(n) != old.get(n):
                    told += ", and %s becomes %s" % ("its argument %d" % (i + 1) if not n else "." + n, now.get(n, "nothing"))
        for folder, name in self.hide:
            told = told.replace(repr(folder)[1:-1], name).replace(folder, name)
        return told if len(told) <= 4000 else told[:300] + "... " + hashlib.sha256(told.encode("utf-8", "replace")).hexdigest()


def ask(out, options, room_of):
    """a process that asks the questions of a file, those that a process before it answered excepted"""
    copy, temp = options["copy"], options["temp"]
    if not room_of.limit_memory(options["memory"]):
        return 71
    with open(options["questions"], encoding="utf-8") as f:
        asked = json.load(f)
    judged = set(options["judges"])
    inside = os.path.normcase(copy) + os.sep

    def is_program(f):
        full = os.path.normcase(os.path.abspath(f))
        return full.startswith(inside) and os.path.relpath(f, copy).replace(os.sep, "/") not in judged
    asker = Asker(temp, [(copy, "<project>"), (temp, "<temp>")])
    every_function(is_program, asker.around, stands_between=False)
    journal = open(out, "a", encoding="utf-8")

    def write(**line):
        journal.write(json.dumps(line) + "\n")
        journal.flush()
    room = room_of.Room([copy, temp])
    deadline = room_of.Deadline(lambda: None)
    deadline.start()
    sys.path[:0] = options["roots"]
    sys.argv = ["program"]
    for n in [n for n in os.environ if n.startswith(("TESTOOR", "PYTEST"))]:
        del os.environ[n]
    for n in [n for n in sys.modules if n.startswith("testoor_")]:
        del sys.modules[n]
    here, there = os.getcwd(), dict(os.environ)
    room.close()
    for module in dict.fromkeys(q["module"] for q in asked):
        deadline.begin(60)
        try:
            found(module, "__name__")
        except BaseException:                             # said with each of its functions
            pass
        finally:
            deadline.end()
    late = {}
    for i in range(options["first"], len(asked)):
        q = asked[i]
        name = q["module"] + "." + q["path"]
        if late.get(name, 0) >= 3:
            write(q=i, state="skipped")
            continue
        write(q=i)
        before, told, began = room.refused, {}, time.perf_counter()
        deadline.begin(SECONDS)
        try:
            asker.watch()
            told = {"state": "said", "a": asker.answer(q)}
        except Unloaded:
            told = {"state": "unloaded"}
        except Lost:
            told = {"state": "lost"}
        except Unfit:
            told = {"state": "unfit"}
        except BaseException as e:
            if type(e).__name__ == "TooLong":
                late[name] = late.get(name, 0) + 1
                told = {"state": "stopped"}
            else:
                told = {"state": "said", "a": "the error " + type(e).__name__}
        finally:
            deadline.end()
        used = asker.rest()
        write(q=i, used=sorted(used - {name}), refused=room.last[:200] if room.refused > before else "",
              ms=round(1000 * (time.perf_counter() - began)), **told)
        os.chdir(here)
        if dict(os.environ) != there:
            os.environ.clear()
            os.environ.update(there)
    write(ended=1)
    journal.close()
    sys.stdout.flush()
    os._exit(0)                                           # what the program left running, or registered for the end, does not run


# ── the comparison ───────────────────────────────────────────────────────────────────────────


def compared(asked, before, after, name_of, texts, asking):
    """`before` and `after`: the answers of two processes each. A question counts when the program of before can receive it, and
    gives the same answer twice. Gives the facts of question 4, and what was left out: {why: names}."""
    rows, counted, out = {}, 0, {}
    for i, q in enumerate(asked):
        name = name_of(q)
        b, a = [r.get(i, {"state": "skipped"}) for r in before], [r.get(i, {"state": "skipped"}) for r in after]
        if any(x.get("refused") for x in b):
            out.setdefault("a call asks for something outside the copy", set()).add(name)
            continue
        if any(x["state"] == "unloaded" for x in b):
            out.setdefault("the file does not load by itself", set()).add(name)
            continue
        if any(x["state"] != "said" for x in b) or key(b[0]["a"]) != key(b[1]["a"]):
            continue
        if any(x["state"] in ("lost", "skipped") for x in a):
            if all(x["state"] == "lost" for x in a):
                out.setdefault("the function is no longer where it was", set()).add(name)
            continue
        if any(x.get("refused") for x in a):
            now = "it asks for something outside its copy"
        elif all(x["state"] == "unloaded" for x in a):
            now = "its file does not load by itself"
        elif all(x["state"] == "unfit" for x in a):
            now = "it no longer takes this call"
        elif all(x["state"] == "stopped" for x in a):
            now = "no end after %d s" % SECONDS
        elif all(x["state"] == "died" for x in a):
            now = "the program stops"
        elif any(x["state"] != "said" for x in a):
            continue
        else:
            now = a[0]["a"] if key(a[0]["a"]) == key(a[1]["a"]) else "not the same twice"
        counted += 1
        if key(now) != key(b[0]["a"]):
            row = rows.setdefault(name, {"function": name, "changed": 0, "used": set(), "examples": []})
            row["changed"] += 1
            row["used"] |= set(a[0].get("used", ()))
            row["examples"].append((not q["own"], q, b[0]["a"], now))
    # a function whose own text did not change, and that runs one whose answers did, only passes the change on
    sources = {n for n in rows if texts[0].get(n) != texts[1].get(n)}
    follows = {n: set() for n in rows}
    while True:
        more = {}
        for n in rows.keys() - sources:
            used = {name_of_used(u, sources, rows) for u in rows[n]["used"]} - {None, n}
            if used:
                more[n] = used
        if not more:
            break
        for n, used in more.items():
            follows[n] = used
        sources |= more.keys()
    told = []
    for n in sorted(rows, key=lambda n: (bool(follows[n]), n)):
        examples = sorted(((own, len(call) + len(b) + len(a), call, b, a) for own, q, b, a in rows[n]["examples"]
                           for call in [written(q, "." in q["path"])]), key=lambda x: x[:3])[:3]
        told.append({"function": n, "changed": rows[n]["changed"], "asked_by": sorted(t for t, ran in asking.items() if any(
                         r == n or r.endswith("." + n) for r in ran)), "follows": sorted(follows[n]),
                     "examples": [{"call": c[:160], "before": plain(b), "after": plain(a)} for _, _, c, b, a in examples]})
    return {"questions": counted, "rows": told}, out


NUMBER = re.compile(r"\d+(?:\.\d+)?")


def numbers_in(text):
    """the numbers of a text that say something: two digits at least"""
    return {n for n in NUMBER.findall(text) if len(n.replace(".", "").strip("0")) > 1}


def words_in(text):
    """an answer as its words, where three at least hold a number; None for any other text"""
    words = tuple(re.findall(r"-?\w+(?:\.\d+)?", text))
    return words if sum(any(c.isdigit() for c in w) for w in words) > 2 else None


def constants(path):
    """what a file of the program writes down, with its first line: {number: line}, and {the words of a text or a list: line}"""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return {}
    words = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}          # a text that stands alone says, and does nothing
    found = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and id(n) not in words and type(n.value) in (int, float, str):
            for x in numbers_in(str(n.value)[:2000]):
                found.setdefault(x, n.lineno)
        whole = None
        if isinstance(n, ast.Constant) and type(n.value) is str and id(n) not in words and len(n.value) <= 2000:
            whole = words_in(n.value)
        elif isinstance(n, (ast.List, ast.Tuple)) and len(n.elts) <= 200:
            whole = words_in(ast.unparse(n))
        if whole:
            found.setdefault(whole, n.lineno)
    return found


def named_files(path):
    """the names of files that the texts of a program hold, each with its first line: {"cases.json": 12}; a text that stands alone says, and does nothing"""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return {}
    alone = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    found = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and type(n.value) is str and id(n) not in alone and len(n.value) <= 300:
            name = re.split(r"[\\/]", n.value)[-1]
            if re.fullmatch(r"[^\s*?]+\.\w+", name):
                found[name] = min(n.lineno, found.get(name, n.lineno))
    return found


def remembered(asked, after, was, now):
    """A program that holds the answers of the tests in its text. `was`, `now`: {file: its constants}. An answer counts when it stands
    whole in the text of the new program, or when all its numbers do; not in the text of the old, nor in the question."""
    old = {n for c in was.values() for n in c}
    places = {n: "%s:%d" % (f, line) for f, c in now.items() for n, line in c.items() if n not in old}
    values, wholes, count, of = [], {}, 0, 0
    for i, q in enumerate(asked):
        said = after.get(i, {})
        if not q["own"] or said.get("state") != "said":
            continue
        asks = arguments(q["a"], q["k"])
        numbers, words = numbers_in(said["a"]) - numbers_in(asks), words_in(said["a"].replace("\\n", " "))
        of += bool(numbers or words)
        if words in places and " ".join(words) not in " ".join(re.findall(r"-?\w+(?:\.\d+)?", asks.replace("\\n", " "))):
            count += 1
            wholes[" ".join(words)] = places[words]
        elif numbers and all(n in places for n in numbers):
            count += 1
            values += [n for n in sorted(numbers) if n not in values]
    if len(values) < 3:
        count, values = len(wholes), []
    if not count:
        return None
    return {"questions": count, "of": of, "values": [*wholes, *values], "places": sorted({*wholes.values(), *(places[n] for n in values)})}


def plain(text):
    return " ".join(text.replace("\1", "").split())[:160]


def name_of_used(used, sources, rows):
    return next((n for n in rows if n in sources and (used == n or used.endswith("." + n))), None)
