"""testoor_graph: the graph of a Python program, as the lines that ``testoor graph --lines`` reads.

    python -m testoor_graph > program.lines.txt
    testoor graph --lines program.lines.txt --out program.graph.json

The tool reads the program's files and never runs them. It prints one line for each function and one for each
call between two functions. A function's ID is its module and its qualified name, such as
``shop.orders.create_order`` or ``shop.routes.Client.post``: the ID that pytest-testoor records when a test runs
it, so a run and the graph name the same function the same way.

    LANG|python                      the language
    LOOKED|late                      the tool looked for the calls that it cannot follow
    FILE|path                        a file; the lines after it belong to it
    METHOD|module or class|name|line a function: its ID is the two names joined by a dot
    CLASS|name|parent|line           a class; or, named <top>:path, statements outside every function
    CALL|from|to|static              `from` calls `to`, or hands `to` on to be called
    CALL|from|name|dynamic|n         `from` calls a method by its name on an object of unknown class
    CALL|from|*|late|n               n places in `from` that the tool cannot follow

How a call is followed, where Python leaves it open:

- a function named without being called (given to another, kept in a table) counts as called by whoever names it;
- ``x.save()`` on an object of unknown class calls every method of the program named ``save``;
- a class that is named may have any of its special methods called (``__init__``, ``__eq__``), a file's (``read``), and any method at all
  when it derives from a class of a library, since the library may call it;
- a function handed to a library while its module is imported (``@router.post(...)``) is called by the module's own
  statements, and a change that reaches those concerns every test;
- a name built at run time (``getattr(x, name)``, ``eval``) cannot be followed, and the caller is reported. When you
  know what it calls, say so on its line: ``# testoor calls: shop.orders.total`` or ``# testoor calls: none``.
"""

import argparse
import ast
import builtins
import configparser
import fnmatch
import os
import re
import sys
import tokenize

SKIP_DIRS = {"venv", "env", "node_modules", "__pycache__", "site-packages", "build", "dist"}
ITSELF = {"pytest_testoor.py", "testoor_graph.py"}
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
COMPREHENSION = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

# modules whose decorators return a function to call by its own name, and keep it nowhere else
PLAIN_DECORATORS = {"abc", "contextlib", "dataclasses", "enum", "functools", "typing", "typing_extensions",
                    "warnings", "builtins"}
# base classes that call none of a class's ordinary methods themselves
PLAIN_BASES = {"abc", "builtins", "dataclasses", "enum", "typing", "typing_extensions"}

OPERATORS = {ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.Div: "truediv", ast.FloorDiv: "floordiv",
             ast.Mod: "mod", ast.Pow: "pow", ast.MatMult: "matmul", ast.LShift: "lshift", ast.RShift: "rshift",
             ast.BitAnd: "and", ast.BitOr: "or", ast.BitXor: "xor"}
UNARY = {ast.USub: ("__neg__",), ast.UAdd: ("__pos__",), ast.Invert: ("__invert__",), ast.Not: ("__bool__", "__len__")}
COMPARE = {ast.Eq: ("__eq__",), ast.NotEq: ("__ne__", "__eq__"), ast.Lt: ("__lt__", "__gt__"),
           ast.Gt: ("__gt__", "__lt__"), ast.LtE: ("__le__", "__ge__"), ast.GtE: ("__ge__", "__le__"),
           ast.In: ("__contains__", "__iter__", "__getitem__", "__eq__"),
           ast.NotIn: ("__contains__", "__iter__", "__getitem__", "__eq__")}
ITERATE = ("__iter__", "__next__", "__getitem__", "__len__")
ORDER = ("__lt__", "__gt__")
TEXT = ("__str__", "__repr__", "__format__")
BUILTIN_CALLS = {"len": ("__len__",), "str": TEXT, "repr": TEXT, "print": TEXT, "format": TEXT, "bytes": ("__bytes__",),
                 "iter": ITERATE, "next": ("__next__",), "hash": ("__hash__",), "bool": ("__bool__", "__len__"),
                 "int": ("__int__", "__index__", "__trunc__"), "float": ("__float__", "__index__"),
                 "abs": ("__abs__",), "round": ("__round__",), "divmod": ("__divmod__", "__rdivmod__"),
                 "pow": ("__pow__", "__rpow__"), "reversed": ("__reversed__",) + ITERATE,
                 "sum": ITERATE + ("__add__", "__radd__"), "sorted": ITERATE + ORDER, "min": ITERATE + ORDER,
                 "max": ITERATE + ORDER, "any": ITERATE + ("__bool__",), "all": ITERATE + ("__bool__",),
                 "list": ITERATE, "tuple": ITERATE, "enumerate": ITERATE, "zip": ITERATE, "map": ITERATE,
                 "filter": ITERATE + ("__bool__",), "set": ITERATE + ("__hash__", "__eq__"),
                 "frozenset": ITERATE + ("__hash__", "__eq__"), "dict": ITERATE + ("__hash__", "__eq__", "keys"),
                 "dir": ("__dir__",), "isinstance": ("__instancecheck__",), "issubclass": ("__subclasscheck__",)}

# ordinary methods that Python's own library calls on an object it is given: a file's, and a mapping's
CALLED_BY_PYTHON = {"read", "read1", "readinto", "readline", "readlines", "readable", "write", "writelines", "writable",
                    "seek", "seekable", "tell", "truncate", "flush", "close", "fileno", "isatty", "detach", "keys"}

EXT = ("ext", None)      # something of Python or of a library: the program defines none of it
OBJ = ("obj", None)      # an object whose class the text does not say


class Module:
    def __init__(self, name, path, rel, package):
        self.name, self.path, self.rel, self.package = name, path, rel, package
        self.tree = None
        self.names = {}          # a name of the module -> what it may be
        self.stars = []          # modules whose names it takes with `*`
        self.star_ext = False
        self.forms = {}          # the line where a second form of a function begins -> its number
        self.said = {}           # a line -> what `# testoor calls:` says there


class Class:
    def __init__(self, module, qual, node):
        self.module, self.qual, self.node = module, qual, node
        self.id = module.name + "." + qual
        self.names = {}
        self.bases, self.children = [], []
        self.library = False     # derives from a class of a library
        self.handed = set()      # methods handed to a library by a decorator
        self.fields = set()      # the classes that its fields are declared with


class Func:
    def __init__(self, module, cls, name, qual, node):
        self.module, self.cls, self.name = module, cls, name
        self.id = module.name + "." + qual        # `kit.system#2` for the second form of a function
        self.shown = name + self.id[len(module.name + "." + qual.partition("#")[0]):]
        self.owner = self.id[: -len(self.shown) - 1]
        self.nodes = [node]
        self.line = node.lineno  # its decorators are not its own lines: they run when the file is imported


def first_line(node):
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])


def forms(tree):
    """The other forms of a function that is defined once for each system, or with and without a module: the line where
    each begins, its decorators included, and its number, 2 for the second form. Two definitions are two forms when they
    stand in two branches of one `if`, `try` or `match`, so that no run defines both; a property's setter is none."""
    found = {}

    def scope(body):
        named = {}

        def walk(statements, path):
            for n in statements:
                if isinstance(n, FUNCTION):
                    named.setdefault(n.name, []).append((n, path))
                elif isinstance(n, ast.ClassDef):
                    scope(n.body)
                elif isinstance(n, ast.If):
                    walk(n.body, {**path, n: 0})
                    walk(n.orelse, {**path, n: 1})
                else:
                    parts = getattr(n, "handlers", None) or getattr(n, "cases", None) or []
                    first = {**path, n: 0} if parts else path
                    walk(getattr(n, "body", None) or [], first)
                    walk(getattr(n, "orelse", None) or [], first)
                    walk(getattr(n, "finalbody", None) or [], path)
                    for i, h in enumerate(parts, 1):
                        walk(h.body, {**path, n: i})

        walk(body, {})
        for definitions in named.values():
            groups = []
            for n, path in sorted(definitions, key=lambda d: d[0].lineno):
                for no, group in enumerate(groups, 1):
                    if not any(k in p and p[k] != path[k] for p in group for k in path):
                        group.append(path)
                        break
                else:
                    groups.append([path])
                    no = len(groups)
                if no > 1:
                    found[first_line(n)] = no

    scope(tree.body)
    return found


def params(node):
    a = node.args
    return [x for x in a.posonlyargs + a.args + [a.vararg] + a.kwonlyargs + [a.kwarg] if x is not None]


def bound_names(node):
    """The names that a function, a lambda or a comprehension gives a value to, and its own imports."""
    names, imports, outer = set(), [], set()

    def visit(n, inside_comp):
        if isinstance(n, FUNCTION + (ast.ClassDef,)):
            names.add(n.name)
            for d in n.decorator_list:
                visit(d, inside_comp)
            return
        if isinstance(n, ast.Lambda):
            return
        if isinstance(n, COMPREHENSION):
            inside_comp = True
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load) and not inside_comp:
            names.add(n.id)
        elif isinstance(n, ast.NamedExpr):
            names.add(n.target.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            imports.append(n)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.MatchMapping) and n.rest:
            names.add(n.rest)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            outer.update(n.names)
        for c in ast.iter_child_nodes(n):
            visit(c, inside_comp)

    if isinstance(node, COMPREHENSION):
        for g in node.generators:
            names.update(n.id for n in ast.walk(g.target) if isinstance(n, ast.Name))
        return names, imports
    names.update(p.arg for p in params(node))
    for c in node.body if isinstance(node.body, list) else [node.body]:
        visit(c, False)
    return names - outer, imports


class Program:
    def __init__(self):
        self.modules = {}
        self.funcs = {}          # ID -> Func
        self.of = {}             # a definition -> its Func
        self.classes = []
        self.by_name = {}        # a plain name -> the functions so named
        self.kept = {}           # (module or None, name) -> functions and classes kept under a module's or a class's name
        self.edges = {}          # from -> {to}
        self.by_call_name = {}   # from -> {name}
        self.late = {}           # from -> the lines it holds
        self.unread = []

    # ── reading the files ────────────────────────────────────────────────────────

    def read(self, files):
        for name, path, rel in files:
            m = Module(name, path, rel, os.path.basename(path) == "__init__.py")
            self.modules.setdefault(name, m)
            if self.modules[name] is not m:
                sys.stderr.write("testoor_graph: %s and %s are both the module %s; the first is read\n"
                                 % (self.modules[name].rel, rel, name))
                continue
            try:
                with tokenize.open(path) as f:
                    text = f.read()
                m.tree = ast.parse(text, filename=rel)
            except (SyntaxError, UnicodeDecodeError, ValueError) as e:
                self.unread.append(m)
                sys.stderr.write("testoor_graph: cannot read %s: %s\n" % (rel, e))
                m.tree = ast.Module(body=[], type_ignores=[])
                continue
            for no, line in enumerate(text.splitlines(), 1):
                hit = re.search(r"#\s*testoor calls:\s*(.+)$", line)
                if hit:
                    m.said[no] = [w for w in re.split(r"[,\s]+", hit.group(1).strip()) if w]
        for m in self.modules.values():
            m.forms = forms(m.tree)
            self.collect(m, None, "", m.tree.body, m.names)
        for c in self.classes:
            for b in c.node.bases:
                b = b.value if isinstance(b, ast.Subscript) else b
                for kind, what in self.resolve(b, m=c.module, scopes=[], cls=self.enclosing(c)):
                    if kind == "class":
                        c.bases.append(what)
                        what.children.append(c)
                    elif not self.plain(b, c.module, PLAIN_BASES):
                        c.library = True

    def enclosing(self, c):
        return next((k for k in self.classes if k.module is c.module and k.qual == c.qual.rpartition(".")[0]), None)

    def collect(self, m, cls, prefix, body, names):
        """The definitions of a module's or a class's body, the ones under an `if` or a `try` included."""
        for n in body:
            if isinstance(n, FUNCTION):
                no = m.forms.get(first_line(n))
                f = Func(m, cls, n.name, prefix + n.name + ("#%d" % no if no else ""), n)
                if f.id in self.funcs:
                    self.funcs[f.id].nodes.append(n)      # defined twice: a property's setter, an overload
                else:
                    self.funcs[f.id] = f
                    self.by_name.setdefault(n.name, []).append(f)
                self.of[n] = self.funcs[f.id]
                names.setdefault(n.name, []).append(("func", self.funcs[f.id]))
            elif isinstance(n, ast.ClassDef):
                c = Class(m, prefix + n.name, n)
                self.classes.append(c)
                names.setdefault(n.name, []).append(("class", c))
                self.collect(m, c, prefix + n.name + ".", n.body, c.names)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                self.imports(m, n, names)
            else:
                for t in ast.walk(n) if not hasattr(n, "body") else [n]:
                    if isinstance(t, ast.Name) and isinstance(t.ctx, ast.Store):
                        names.setdefault(t.id, []).append(("var", (m if cls is None else None, t.id)))
                if hasattr(n, "body"):
                    for part in ast.iter_child_nodes(n):
                        if isinstance(part, ast.expr):
                            for t in ast.walk(part):
                                if isinstance(t, ast.Name) and isinstance(t.ctx, ast.Store):
                                    names.setdefault(t.id, []).append(("var", (m if cls is None else None, t.id)))
                    for field in ("body", "orelse", "finalbody"):
                        self.collect(m, cls, prefix, getattr(n, field, []) or [], names)
                    for h in list(getattr(n, "handlers", [])) + list(getattr(n, "cases", [])):
                        self.collect(m, cls, prefix, h.body, names)

    def imports(self, m, n, names):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    names.setdefault(a.asname, []).append(("mod", a.name))
                else:
                    names.setdefault(a.name.split(".")[0], []).append(("mod", a.name.split(".")[0]))
            return
        base = n.module or ""
        if n.level:
            parts = m.name.split(".") if m.name else []
            up = n.level - (1 if m.package else 0)
            parts = parts[: len(parts) - up] if up else parts
            base = ".".join(parts + ([n.module] if n.module else []))
        for a in n.names:
            if a.name == "*":
                if names is m.names and base in self.modules:
                    m.stars.append(base)
                elif names is m.names:
                    m.star_ext = True
            else:
                names.setdefault(a.asname or a.name, []).append(("from", (base, a.name)))

    # ── what an expression may be ────────────────────────────────────────────────

    def is_ours(self, module):
        return module in self.modules or any(k.startswith(module + ".") for k in self.modules)

    def member(self, module, name, seen=()):
        """What `module.name` may be."""
        if not self.is_ours(module):
            return {EXT}
        if (module, name) in seen:
            return set()
        seen = seen + ((module, name),)
        out = set()
        m = self.modules.get(module)
        if m is not None:
            for hit in m.names.get(name, []):
                out |= self.follow(hit, seen)
            if not out:
                for s in m.stars:
                    out |= {t for t in self.member(s, name, seen) if t is not OBJ}
        if not out and self.is_ours(module + "." + name):
            out.add(("mod", module + "." + name))
        if not out and m is not None:
            out |= {h for h in m.names.get("__getattr__", []) if h[0] == "func"}
        return out or {OBJ}

    def follow(self, hit, seen=()):
        kind, what = hit
        if kind == "from":
            return self.member(what[0], what[1], seen) if what[0] else {EXT}
        if kind == "mod" and not self.is_ours(what):
            return {EXT}
        return {hit}

    def resolve(self, e, m, scopes, cls, me=None):
        """What the expression `e` may be, in module `m`. `scopes` are the enclosing functions' own names, `cls` the
        class whose body it stands in, `me` the class of the function's first parameter."""
        if isinstance(e, ast.Name):
            for names in reversed(scopes):
                if e.id in names:
                    hits = names[e.id]
                    if hits is None:
                        return {OBJ}
                    if hits == "self":
                        return {("self", me)}
                    return set().union(*(self.follow(h) for h in hits))
            if cls is not None and not scopes and e.id in cls.names:
                return set().union(*(self.follow(h) for h in cls.names[e.id]))
            if e.id in m.names or m.stars:
                out = self.member(m.name, e.id)
                if out != {OBJ} or e.id in m.names:
                    return out
            return {EXT}
        if isinstance(e, ast.Attribute):
            out = set()
            for kind, what in self.resolve(e.value, m, scopes, cls, me):
                if e.attr == "__class__" and kind in ("self", "inst"):
                    out.add(("class", what))
                elif kind == "mod":
                    out |= self.member(what, e.attr)
                elif kind == "ext":
                    out.add(EXT)
                elif kind in ("class", "self", "inst"):
                    found = self.family(what, e.attr)
                    out |= found or {OBJ}
                elif kind == "super":
                    out |= self.above(what, e.attr) or {EXT}
                else:
                    out.add(OBJ)
            return out
        if isinstance(e, ast.Call):
            if isinstance(e.func, ast.Name) and e.func.id == "super" and me is not None:
                return {("super", me)}
            if isinstance(e.func, ast.Name) and e.func.id == "type" and len(e.args) == 1:
                return {("class", w) if k in ("self", "inst") else OBJ
                        for k, w in self.resolve(e.args[0], m, scopes, cls, me)} or {OBJ}
            return {("inst", w) if k == "class" else OBJ for k, w in self.resolve(e.func, m, scopes, cls, me)} or {OBJ}
        if isinstance(e, (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.Tuple) + COMPREHENSION):
            return {EXT}
        return {OBJ}

    def ancestors(self, c, seen=None):
        seen = [] if seen is None else seen
        if c not in seen:
            seen.append(c)
            for b in c.bases:
                self.ancestors(b, seen)
        return seen

    def descendants(self, c, seen=None):
        seen = [] if seen is None else seen
        if c not in seen:
            seen.append(c)
            for k in c.children:
                self.descendants(k, seen)
        return seen

    def family(self, c, name):
        """What `name` may be on an object of class `c`: its own, inherited, or a derived class's."""
        out = set()
        for d in self.descendants(c):
            for a in self.ancestors(d):
                if name in a.names:
                    out |= set().union(*(self.follow(h) for h in a.names[name]))
                    if len(d.bases) < 2:
                        break
        return out

    def above(self, c, name):
        out = set()
        for d in self.descendants(c):
            for a in self.ancestors(d):
                if a is not c and name in a.names:
                    out |= {h for h in a.names[name] if h[0] in ("func", "class", "var")}
        return out

    def plain(self, e, m, allowed):
        """Is this decorator or base class one of Python's own that hands the function or the methods to nobody?"""
        while isinstance(e, (ast.Call, ast.Attribute, ast.Subscript)):
            e = e.func if isinstance(e, ast.Call) else e.value
        if not isinstance(e, ast.Name):
            return False
        for kind, what in m.names.get(e.id, []):
            if kind == "mod":
                return what.split(".")[0] in allowed
            if kind == "from":
                return what[0].split(".")[0] in allowed
            return False
        return hasattr(builtins, e.id) and not m.star_ext

    # ── the calls ────────────────────────────────────────────────────────────────

    def edge(self, a, b):
        self.edges.setdefault(a, set()).add(b)

    def by(self, a, name, methods_only=True):
        """`a` calls `name` on an object of unknown class."""
        found = self.by_name.get(name, [])
        hits = [f for f in found if f.cls is not None or not methods_only]
        if hits and len(hits) == len(found):
            self.by_call_name.setdefault(a, set()).add(name)
        else:
            for f in hits:
                self.edge(a, f.id)

    def names_class(self, a, c, seen=None):
        """`a` names the class `c`: Python, or a library it derives from, may call these of its methods."""
        seen = set() if seen is None else seen
        if c.id in seen:
            return
        seen.add(c.id)
        library = any(k.library for k in self.ancestors(c))
        for k in self.ancestors(c):
            for name, hits in k.names.items():
                special = name.startswith("__") and name.endswith("__") or name in CALLED_BY_PYTHON
                for kind, what in hits:
                    if kind == "func" and (special or library or what.id in k.handed):
                        self.edge(a, what.id)
            if library:
                for other in k.fields:
                    self.names_class(a, other, seen)

    def reaches(self, a, target, seen=None):
        kind, what = target
        if kind == "func":
            self.edge(a, what.id)
        elif kind == "class":
            self.names_class(a, what)
        elif kind == "var":
            seen = set() if seen is None else seen
            if what not in seen:
                seen.add(what)
                for t in self.kept.get(what, ()):
                    self.reaches(a, t, seen)

    def follow_all(self):
        walkers = []
        for m in self.modules.values():
            top = Walker(self, m, None, "<top>:" + m.rel, [], None)
            top.body(m.tree.body)
            walkers.append(top)
        for f in self.funcs.values():
            for node in f.nodes:
                w = Walker(self, f.module, f.cls, f.id, [], None)
                w.definition(node, f)
                walkers.append(w)
        for w in walkers:              # once every table is filled, what each reader of a table may call
            w.settle()
        for m in self.unread:
            self.late.setdefault("<top>:" + m.rel, []).append(0)


class Walker(ast.NodeVisitor):
    """Reads one function, or one module's own statements, and records what it calls."""

    def __init__(self, program, module, cls, owner, scopes, me):
        self.p, self.m, self.cls, self.owner, self.scopes, self.me = program, module, cls, owner, scopes, me
        self.keep = None         # the tables that the value being read goes to
        self.reads = []          # tables read: (what is called there is known once all are filled)
        self.top = owner.startswith("<top>:")

    def resolve(self, e):
        return self.p.resolve(e, self.m, self.scopes, self.cls, self.me)

    def settle(self):
        for t in self.reads:
            self.p.reaches(self.owner, t)

    def hit(self, target):
        if self.keep is not None and target[0] in ("func", "class", "var"):
            for k in self.keep:
                self.p.kept.setdefault(k, set()).add(target)
        else:
            self.reads.append(target)

    def special(self, *names):
        for n in names:
            if n in self.p.by_name:
                self.p.by(self.owner, n)

    def cannot_follow(self, node):
        for no in range(node.lineno, (node.end_lineno or node.lineno) + 1):
            if no in self.m.said:
                for w in self.m.said[no]:
                    if w == "none":
                        continue
                    if w not in self.p.funcs:
                        sys.exit("testoor_graph: %s line %d: `# testoor calls: %s` names no function of the program"
                                 % (self.m.rel, no, w))
                    self.p.edge(self.owner, w)
                return
        self.p.late.setdefault(self.owner, []).append(node.lineno)

    # ── a module's or a class's own statements ───────────────────────────────────

    def body(self, statements):
        for n in statements:
            if isinstance(n, FUNCTION):
                self.defined(n)
            elif isinstance(n, ast.ClassDef):
                self.class_body(n)
            elif isinstance(n, ast.If) and self.is_main(n.test):
                self.body(n.orelse)      # `if __name__ == "__main__":` runs in no test that imports the file
            else:
                self.visit(n)

    @staticmethod
    def is_main(test):
        return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == "__name__"
                and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
                and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value == "__main__")

    def defined(self, n):
        """A function defined at import: its decorators run then, and may hand it to a library."""
        f = self.p.of[n]
        for d in n.decorator_list:
            called = isinstance(d, ast.Call)
            for kind, what in self.resolve(d.func if called else d):
                if kind == "func":
                    self.p.edge(self.owner, what.id)
                    if self.keeps_it(what, called):
                        self.hand(f)
                elif kind == "class":
                    self.p.names_class(self.owner, what)
                    self.hand(f)
                elif not self.p.plain(d, self.m, PLAIN_DECORATORS):
                    root = d.func if called else d
                    if isinstance(root, ast.Attribute):
                        mine = [w for k, w in self.resolve(root.value) if k == "func"]
                        for g in mine:                       # `@area.register`, `@total.setter`
                            self.p.edge(g.id, f.id)
                        if mine:
                            continue
                    self.hand(f)
        for d in n.args.defaults + [d for d in n.args.kw_defaults if d is not None]:
            for c in ast.walk(d):
                if isinstance(c, ast.Call):
                    for kind, what in self.resolve(c.func):  # a default is worked out once, at import
                        self.reads.append((kind, what))

    def hand(self, f):
        if f.cls is not None:
            f.cls.handed.add(f.id)
        else:
            self.p.edge(self.owner, f.id)

    @staticmethod
    def keeps_it(decorator, called):
        """Does the program's own decorator put the function somewhere, such as a table of handlers?"""
        for node in decorator.nodes:
            takers = [n for n in ast.walk(node) if isinstance(n, FUNCTION) and n is not node] if called else [node]
            given = {p.arg for t in takers for p in params(t)[:1]}
            for n in ast.walk(node):
                if isinstance(n, ast.Call):
                    name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                    if name not in ("wraps", "update_wrapper", "partial", "iscoroutinefunction", "signature", "callable") \
                            and any(isinstance(a, ast.Name) and a.id in given for a in n.args):
                        return True
                elif isinstance(n, ast.Assign) and any(isinstance(t, ast.Subscript) for t in n.targets):
                    if any(isinstance(v, ast.Name) and v.id in given for v in ast.walk(n.value)):
                        return True
        return False

    def class_body(self, n):
        qual = (self.cls.qual + "." if self.cls else "") + n.name
        c = next(k for k in self.p.classes if k.module is self.m and k.qual == qual and k.node is n)
        for k in self.p.ancestors(c)[1:]:
            for kind, what in k.names.get("__init_subclass__", []):
                if kind == "func":
                    self.p.edge(self.owner, what.id)
        for kw in n.keywords:
            self.visit(kw.value)
        for d in n.decorator_list:
            self.visit(d)
            if not self.p.plain(d, self.m, PLAIN_DECORATORS):
                self.p.names_class(self.owner, c)
        inner = Walker(self.p, self.m, c, self.owner, [], None)
        inner.body(n.body)
        inner.settle()
        for s in n.body:
            if isinstance(s, ast.AnnAssign):
                for t in ast.walk(s.annotation):
                    if isinstance(t, (ast.Name, ast.Attribute)):
                        c.fields.update(w for k, w in inner.resolve(t) if k == "class")

    # ── a function ───────────────────────────────────────────────────────────────

    def definition(self, node, f):
        for d in node.decorator_list:
            self.visit(d)
        self.signature(node)
        static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in node.decorator_list)
        if f.cls is not None and not static and params(node):
            self.me = f.cls
        self.enter(node, first="self" if self.me is not None else None)

    def signature(self, node):
        for d in node.args.defaults + [d for d in node.args.kw_defaults if d is not None]:
            self.visit(d)
        for a in params(node):
            if a.annotation is not None:
                self.visit(a.annotation)

    def enter(self, node, first=None):
        names, imports = bound_names(node)
        scope = dict.fromkeys(names)
        own = {}
        for i in imports:
            self.p.imports(self.m, i, own)
        scope.update(own)
        if first and params(node):
            scope[params(node)[0].arg] = first
        self.scopes = self.scopes + [scope]
        if isinstance(node, COMPREHENSION):
            self.generic_visit(node)
        else:
            for s in node.body if isinstance(node.body, list) else [node.body]:
                self.visit(s)
        self.scopes = self.scopes[:-1]

    def visit_FunctionDef(self, n):
        for d in n.decorator_list:       # a function inside a function: its calls are the outer one's
            self.visit(d)
        self.signature(n)
        self.enter(n)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, n):
        for part in n.decorator_list + n.bases + [k.value for k in n.keywords] + n.body:
            self.visit(part)

    def visit_Lambda(self, n):
        for d in n.args.defaults + [d for d in n.args.kw_defaults if d is not None]:
            self.visit(d)
        self.enter(n)

    def comprehension(self, n):
        self.special(*ITERATE)
        if any(g.is_async for g in n.generators):
            self.special("__aiter__", "__anext__")
        self.enter(n)

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = comprehension

    # ── statements ───────────────────────────────────────────────────────────────

    def visit_If(self, n):
        self.truth(n.test)
        self.visit(n.test)
        (self.body if self.top else self.each)(n.body)
        (self.body if self.top else self.each)(n.orelse)

    def each(self, statements):
        for s in statements:
            self.visit(s)

    def visit_Try(self, n):
        run = self.body if self.top else self.each
        run(n.body)
        for h in n.handlers:
            if h.type is not None:
                self.visit(h.type)
            run(h.body)
        run(n.orelse)
        run(n.finalbody)

    visit_TryStar = visit_Try

    def visit_With(self, n):
        self.special("__enter__", "__exit__")
        for i in n.items:
            self.visit(i)
        (self.body if self.top else self.each)(n.body)

    def visit_AsyncWith(self, n):
        self.special("__aenter__", "__aexit__")
        self.generic_visit(n)

    def visit_For(self, n):
        self.special(*ITERATE)
        self.visit(n.target)
        self.visit(n.iter)
        (self.body if self.top else self.each)(n.body)
        (self.body if self.top else self.each)(n.orelse)

    def visit_AsyncFor(self, n):
        self.special("__aiter__", "__anext__")
        self.generic_visit(n)

    def visit_While(self, n):
        self.truth(n.test)
        self.visit(n.test)
        (self.body if self.top else self.each)(n.body)
        (self.body if self.top else self.each)(n.orelse)

    def visit_Assign(self, n):
        self.assign(n.targets, n.value)

    def visit_AnnAssign(self, n):
        if not self.top:
            self.visit(n.annotation)
        self.assign([n.target], n.value)

    def visit_AugAssign(self, n):
        name = OPERATORS[type(n.op)]
        self.special("__i%s__" % name, "__%s__" % name, "__r%s__" % name)
        self.assign([n.target], n.value)

    def assign(self, targets, value):
        tables = set()
        for t in targets:
            self.visit(t)
            for part in ast.walk(t):
                if isinstance(part, (ast.Tuple, ast.List)):
                    self.special(*ITERATE)
                if self.top and isinstance(part, ast.Name):
                    tables.add((self.m if self.cls is None else None, part.id))
                elif isinstance(part, ast.Attribute):
                    tables.add((None, part.attr))      # `self.handler = total`: whoever reads `.handler` may call it
        if value is None:
            return
        if self.top:
            self.keep = tables or None       # at import a function put in a table is kept there, not called
            self.visit(value)
            self.keep = None
        else:
            self.visit(value)
            if tables:
                self.keep = tables
                for part in ast.walk(value):
                    if isinstance(part, (ast.Name, ast.Attribute)) and isinstance(part.ctx, ast.Load):
                        for t in self.resolve(part):
                            if t[0] in ("func", "class", "var"):
                                self.hit(t)
                self.keep = None

    def visit_Delete(self, n):
        self.special("__delitem__", "__delattr__")
        self.generic_visit(n)

    # ── expressions ──────────────────────────────────────────────────────────────

    def visit_Name(self, n):
        if isinstance(n.ctx, ast.Load):
            for t in self.resolve(n):
                self.hit(t)

    def visit_Attribute(self, n):
        self.attribute(n, n.attr, self.resolve(n), stored=not isinstance(n.ctx, ast.Load))
        self.visit(n.value)

    def attribute(self, n, name, targets, stored=False):
        unknown = False
        for t in targets:
            if t is OBJ or t == OBJ:
                unknown = True
            else:
                self.hit(t)
                if t[0] == "var":
                    self.reads.append(("var", (None, name)))
        if unknown:
            self.special("__getattr__", "__getattribute__")
            if not stored or self.is_property(name):
                self.p.by(self.owner, name)
            if not stored:
                self.reads.append(("var", (None, name)))

    def is_property(self, name):
        return any(f.cls is not None and any(node.decorator_list for node in f.nodes)
                   for f in self.p.by_name.get(name, []))

    def visit_Subscript(self, n):
        self.special({ast.Load: "__getitem__", ast.Store: "__setitem__", ast.Del: "__delitem__"}[type(n.ctx)])
        self.special("__class_getitem__", "__missing__")
        if isinstance(n.value, ast.Attribute) and n.value.attr == "modules" and self.resolve(n.value) == {EXT} \
                and isinstance(n.value.value, ast.Name) and n.value.value.id == "sys":
            self.cannot_follow(n)
        self.generic_visit(n)

    def visit_BinOp(self, n):
        name = OPERATORS[type(n.op)]
        self.special("__%s__" % name, "__r%s__" % name)
        if isinstance(n.op, ast.Mod):
            self.special(*TEXT)
        self.generic_visit(n)

    def visit_UnaryOp(self, n):
        if isinstance(n.op, ast.Not):
            self.truth(n.operand)
        else:
            self.special(*UNARY[type(n.op)])
        self.generic_visit(n)

    def visit_BoolOp(self, n):
        for v in n.values:
            self.truth(v)
        self.generic_visit(n)

    def visit_IfExp(self, n):
        self.truth(n.test)
        self.generic_visit(n)

    def visit_Assert(self, n):
        self.truth(n.test)
        self.generic_visit(n)

    def truth(self, e):
        if isinstance(e, (ast.Name, ast.Attribute, ast.Call, ast.Subscript, ast.Await, ast.NamedExpr)):
            self.special("__bool__", "__len__")

    def visit_Compare(self, n):
        for op in n.ops:
            self.special(*COMPARE.get(type(op), ()))
        self.generic_visit(n)

    def visit_FormattedValue(self, n):
        self.special(*TEXT)
        self.generic_visit(n)

    def visit_Starred(self, n):
        self.special(*ITERATE)
        self.generic_visit(n)

    def visit_YieldFrom(self, n):
        self.special(*ITERATE)
        self.generic_visit(n)

    def visit_Await(self, n):
        self.special("__await__")
        self.generic_visit(n)

    def visit_MatchClass(self, n):
        self.special("__instancecheck__")
        self.generic_visit(n)

    def visit_Call(self, n):
        kept, self.keep = self.keep, None    # what a call is given leaves for whoever is called
        targets = self.resolve(n.func)
        if targets == {EXT} and isinstance(n.func, ast.Name):
            self.builtin(n, n.func.id)
        elif targets == {EXT} and isinstance(n.func, ast.Attribute):
            self.library(n, n.func.attr)
        if any(k in ("obj", "inst", "self", "var") for k, _ in targets):
            self.special("__call__")
        for kind, what in targets:           # `cls(...)`, `self.__class__(...)`: the class, or one derived from it
            if kind in ("self", "class") and what is not None:
                for c in self.p.descendants(what) if kind == "self" or not isinstance(n.func, ast.Name) else [what]:
                    self.p.names_class(self.owner, c)
        made = n.func.func if isinstance(n.func, ast.Call) else None
        if OBJ in targets and (getattr(made, "id", "") == "type" or getattr(n.func, "attr", "") == "__class__"):
            self.special("__init__", "__new__", "__post_init__")     # `type(x)(...)`: a class nobody names
        self.generic_visit(n)
        self.keep = kept

    def builtin(self, n, name):
        origin = [w for k, w in self.m.names.get(name, []) if k == "from"]
        if origin:
            return self.library(n, origin[0][1])
        self.special(*BUILTIN_CALLS.get(name, ()))
        if name in ("eval", "exec", "__import__", "globals"):
            self.cannot_follow(n)
        elif name in ("vars", "locals") and not n.args:
            self.cannot_follow(n)
        elif name in ("getattr", "hasattr", "setattr", "delattr") and len(n.args) > 1:
            self.by_text(n, n.args[0], n.args[1], reads=name == "getattr")

    def library(self, n, name):
        if name == "import_module":
            self.cannot_follow(n)
        elif name in ("attrgetter", "methodcaller"):
            for a in n.args if name == "attrgetter" else n.args[:1]:
                self.by_text(n, None, a, reads=True)

    def by_text(self, n, on, name, reads):
        """`getattr(on, name)`: followed when the text, or the beginning of it, is written there."""
        base = self.resolve(on) if on is not None else {OBJ}
        if base == {EXT}:
            return
        if isinstance(name, ast.Constant) and isinstance(name.value, str):
            for part in name.value.split("."):
                fake = ast.Attribute(value=on, attr=part, ctx=ast.Load()) if on is not None else None
                self.attribute(n, part, self.resolve(fake) if fake is not None else {OBJ})
            return
        if not reads:
            return
        start = ""
        if isinstance(name, ast.JoinedStr) and name.values and isinstance(name.values[0], ast.Constant):
            start = name.values[0].value
        elif isinstance(name, ast.BinOp) and isinstance(name.left, ast.Constant) and isinstance(name.left.value, str):
            start = name.left.value.split("%")[0].split("{")[0]
        if len(start) > 2:
            for other in self.p.by_name:
                if other.startswith(start):
                    self.p.by(self.owner, other, methods_only=not any(k == "mod" for k, _ in base))
        else:
            self.cannot_follow(n)


# ── the lines ───────────────────────────────────────────────────────────────────────────────


def loose_lines(tree):
    """The lines where import-time statements begin again after a function or a class, in a module's or a class's
    body: a function's decorators are among them, since they run when the file is imported."""
    out = []

    def body(statements, after):
        for n in statements:
            if isinstance(n, FUNCTION):
                if n.decorator_list:
                    out.append(first_line(n))
                after = True
            elif isinstance(n, ast.ClassDef):
                body(n.body, True)
                after = True
            else:
                if after:
                    out.append(first_line(n))
                for field in ("body", "orelse", "finalbody"):
                    after = body(getattr(n, field, []) or [], after)
                for h in list(getattr(n, "handlers", [])) + list(getattr(n, "cases", [])):
                    after = body(h.body, after)
        return after

    body(tree.body, False)
    return out


def lines(program):
    out = ["LANG|python", "LOOKED|late"]

    calls = []

    def call_lines(a, shown):
        rows = ["CALL|%s|%s|static" % (shown, b) for b in sorted(program.edges.get(a, ()))]
        rows += ["CALL|%s|%s|dynamic|1" % (shown, b) for b in sorted(program.by_call_name.get(a, ()))]
        if a in program.late:
            rows.append("CALL|%s|*|late|%d" % (shown, len(program.late[a])))
        return rows

    for m in sorted(program.modules.values(), key=lambda m: m.rel):
        out.append("FILE|" + m.rel)
        rows = [(f.line, 1, "METHOD|%s|%s|%d" % (f.owner, f.shown, f.line))
                for f in program.funcs.values() if f.module is m]
        for c in program.classes:
            if c.module is m:
                line = first_line(c.node)
                rows.append((line, 0, "CLASS|%s|%s|%d" % (c.id, c.bases[0].id if c.bases else "", line)))
        rows += [(no, 0, "CLASS|<top>:%s||%d" % (m.rel, no)) for no in loose_lines(m.tree)]
        out += [r[2] for r in sorted(rows)]
        out += call_lines("<top>:" + m.rel, "<top>")
        for f in program.funcs.values():
            if f.module is m:
                calls += call_lines(f.id, f.id)
    out += calls
    return out


# ── the files, and the name each is imported by ─────────────────────────────────────────────


def settings(root):
    """pytest's own settings that say where the program is: `pythonpath`, `testoor_src`, `python_files`."""
    found = {}
    path = os.path.join(root, "pyproject.toml")
    if os.path.isfile(path):
        import tomllib
        with open(path, "rb") as f:
            tool = tomllib.load(f).get("tool", {}).get("pytest", {})
        found = dict({k: v for k, v in tool.items() if k != "ini_options"}, **tool.get("ini_options", {}))
    for name, section in (("pytest.ini", "pytest"), (".pytest.ini", "pytest"), ("tox.ini", "pytest"),
                          ("setup.cfg", "tool:pytest")):
        ini = configparser.ConfigParser(interpolation=None)
        try:
            ini.read(os.path.join(root, name), encoding="utf-8")
        except (configparser.Error, UnicodeDecodeError):
            continue
        if ini.has_section(section):
            found = dict(ini.items(section))
            break
    out = {}
    for key in ("pythonpath", "testoor_src", "python_files"):
        v = found.get(key, [])
        out[key] = v.split() if isinstance(v, str) else list(v)
    return out


def program_files(src=(), roots=(), root="."):
    ini = settings(root)
    patterns = ini["python_files"] or ["test_*.py", "*_test.py"]
    src = list(src) or ini["testoor_src"] or ["."]
    given = list(roots) or ini["pythonpath"] + ["src", "."]
    import_roots = {os.path.abspath(os.path.join(root, r)) for r in given if os.path.isdir(os.path.join(root, r))}
    if os.path.isfile(os.path.join(root, "src", "__init__.py")) and not roots and "src" not in ini["pythonpath"]:
        import_roots.discard(os.path.abspath(os.path.join(root, "src")))

    def is_test(name):
        return name == "conftest.py" or any(fnmatch.fnmatch(name, p) for p in patterns)

    paths = []
    for s in src:
        top = os.path.join(root, s)
        if os.path.isfile(top):
            paths.append(top)
            continue
        if not os.path.isdir(top):
            sys.exit("testoor_graph: no such file or folder: %s" % s)
        for folder, dirs, files in os.walk(top):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")
                             and not os.path.isfile(os.path.join(folder, d, "pyvenv.cfg")))
            if any(is_test(f) for f in files if f.endswith(".py")) and "__init__.py" not in files:
                import_roots.add(os.path.abspath(folder))    # pytest imports a test's neighbours from its own folder
            paths += [os.path.join(folder, f) for f in sorted(files)
                      if f.endswith(".py") and not is_test(f) and f not in ITSELF]
    out, seen = [], set()
    for p in paths:
        full = os.path.abspath(p)
        if full in seen:
            continue
        seen.add(full)
        best = max((r for r in import_roots if full.startswith(r.rstrip(os.sep) + os.sep)), key=len,
                   default=os.path.abspath(root))
        parts = os.path.relpath(full, best)[:-3].split(os.sep)
        if parts[-1] == "__init__":
            parts = parts[:-1] or [os.path.basename(best)]
        out.append((".".join(parts), full, os.path.relpath(full, root).replace(os.sep, "/")))
    return out


def read_program(src=(), roots=(), root="."):
    program = Program()
    program.read(program_files(src, roots, root))
    program.follow_all()
    return program


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m testoor_graph",
                                     description="Print the graph of a Python program as the lines that "
                                                 "`testoor graph --lines` reads. Run it from the project's root.")
    parser.add_argument("src", nargs="*", help="files or folders of the program (default: this folder)")
    parser.add_argument("--root", action="append", default=[], metavar="DIR",
                        help="a folder that modules are imported from (default: pytest's pythonpath, src, and this one)")
    parser.add_argument("--out", metavar="FILE", help="write the lines to a file")
    args = parser.parse_args(argv)
    program = read_program(args.src, args.root)
    text = "\n".join(lines(program)) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    held = sorted(program.late.items())
    sys.stderr.write("testoor_graph: %d files, %d functions, %d place(s) that cannot be followed\n"
                     % (len(program.modules), len(program.funcs), sum(len(v) for v in program.late.values())))
    for owner, nos in held:
        where = owner[6:] if owner.startswith("<top>:") else program.funcs[owner].module.rel
        for no in nos:
            sys.stderr.write("  %s:%d in %s\n" % (where, no, "the file's own statements" if owner.startswith("<top>:")
                                                   else owner))
    return 0


if __name__ == "__main__":
    sys.exit(main())
