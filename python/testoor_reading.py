"""What is read in the files of a change, for `testoor done`: nothing of the project runs here.

    which tests are new or changed, the values that they write, the functions that they replace by a stand-in
    which functions of the program are new
    a required level that went down, a test setting, a dependency, a step of the automatic checks
"""

import ast
import configparser
import os
import re
import tomllib

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
CHECKS = (".gitlab-ci.yml", "azure-pipelines.yml", "Jenkinsfile", ".pre-commit-config.yaml", "noxfile.py", "Makefile", ".travis.yml")
LEVEL = re.compile(r"(?:fail_under|fail-under|cov-fail-under)[\"']?\s*[=: ]\s*[\"']?(\d+(?:\.\d+)?)")


def text_of(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""


def tree_of(path):
    try:
        with open(path, "rb") as f:
            return ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return ast.Module([], [])


def bare(node):
    """a function's text without its name, its layout, its comments and its documentation"""
    body = node.body
    if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body = body[1:]
    return ast.dump(ast.Module([node.args, *node.decorator_list, *body], []))


# ── the tests ────────────────────────────────────────────────────────────────────────────────


class TestFile:
    """The tests of a file, `test_a` or `TestCart::test_a`; each with the parts of the same file that it leans on."""

    def __init__(self, path):
        self.tests, self.held = {}, {}
        for n in tree_of(path).body:
            if isinstance(n, FUNCTIONS):
                self.held[n.name] = n
                if n.name.startswith("test"):
                    self.tests[n.name] = n
            elif isinstance(n, ast.Assign):
                self.held.update({t.id: n for t in n.targets if isinstance(t, ast.Name)})
            elif isinstance(n, ast.ClassDef):
                self.held[n.name] = n
                self.tests.update({"%s::%s" % (n.name, m.name): m for m in n.body if isinstance(m, FUNCTIONS) and m.name.startswith("test")})

    def parts(self, name):
        """the test, then the helpers, the values and the fixtures of its file that it names, and what these name"""
        found, look = [self.tests[name]], [self.tests[name]]
        while look:
            node = look.pop()
            names = {x.id for x in ast.walk(node) if isinstance(x, ast.Name)} | {x.arg for x in ast.walk(node) if isinstance(x, ast.arg)}
            for n in sorted(names):
                part = self.held.get(n)
                if part is not None and not any(part is f for f in found):
                    found.append(part)
                    look.append(part)
        return found

    def text(self, name):
        first, *others = self.parts(name)
        return "\n".join([bare(first), *(ast.dump(o) for o in others)])


def literal(node):
    try:
        ast.literal_eval(node)
        return True
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False


def said(node):
    return " ".join(ast.unparse(node).split())


def values_in(parts):
    """the comparisons of a test with a written value, and the rows of its table"""
    lines = []
    for part in parts:
        for n in ast.walk(part):
            if isinstance(n, ast.Compare) and any(literal(x) for x in [n.left, *n.comparators]):
                lines.append(said(n))
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                if n.func.attr.startswith("assert") and len(n.args) > 1 and any(literal(x) for x in n.args[:2]):
                    lines.append(said(n))
                elif n.func.attr == "parametrize" and len(n.args) > 1 and isinstance(n.args[1], (ast.List, ast.Tuple)):
                    lines += ["with " + said(row) for row in n.args[1].elts]
    return list(dict.fromkeys(lines))


def expects_an_error(parts):
    return any(isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] in ("raises", "assertRaises", "assertRaisesRegex", "RaisesGroup")
               for part in parts for n in ast.walk(part))


def stand_ins_in(parts, functions):
    """the functions of the program that a test replaces: mock.patch("cart.total"), patch.object(cart, "total"), monkeypatch"""
    own, found = {f.split(".")[-1] for f in functions}, []
    for part in parts:
        for n in ast.walk(part):
            if not isinstance(n, ast.Call) or not n.args:
                continue
            call = ast.unparse(n.func)
            words = [a.value for a in n.args[:2] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            target = None
            if call.split(".")[-1] == "patch" and words:
                target = words[0]
            elif call.endswith((".setattr", "patch.object")):
                if isinstance(n.args[0], ast.Constant):
                    target = words[0] if words else None
                elif len(n.args) > 1 and words:
                    target = "%s.%s" % (said(n.args[0]), words[-1])
            if target and target.split(".")[-1] in own:
                found.append(target)
    return list(dict.fromkeys(found))


def tests_of(top, files):
    return {f: TestFile(os.path.join(top, f)) for f in files if f.endswith(".py")}


def changed_tests(before, after):
    """the tests of after whose text stands nowhere among the tests of before: {(file, name)}. A test that only moved, or took
    another name, is neither new nor changed."""
    was = {t.text(n) for t in before.values() for n in t.tests}
    return {(f, n) for f, t in after.items() for n in t.tests if t.text(n) not in was}


# ── the program ──────────────────────────────────────────────────────────────────────────────


def empty(node):
    """a function with nothing to run: a signature, or a place that another class fills"""
    rest = [n for n in node.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)) and not isinstance(n, ast.Pass)]
    return not rest or (len(rest) == 1 and isinstance(rest[0], ast.Raise) and "NotImplementedError" in ast.dump(rest[0]))


def functions_in(top, files):
    """each function of a program: {`cart.total` or `cart.Cart.add`, whatever folder holds the file: (its text, does it hold only for
    some systems, is it empty)}. A function inside another belongs to it."""
    import pytest_testoor
    found = {}

    def walk(node, stem, over, places):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, FUNCTIONS):
                found["%s.%s" % (stem, ".".join([*over, n.name]))] = (bare(n), places.get(n.lineno, False), empty(n))
            else:
                walk(n, stem, [*over, n.name] if isinstance(n, ast.ClassDef) else over, places)
    for f in files:
        if f.endswith(".py"):
            parts = f[:-3].split("/")
            path = os.path.join(top, f)
            try:
                places = pytest_testoor._places(path)
            except (OSError, SyntaxError, ValueError):
                continue
            walk(tree_of(path), parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1], [], places)
    return found


# ── the settings ─────────────────────────────────────────────────────────────────────────────


def sections(path):
    """a settings file as {section: what it holds}"""
    if path.endswith(".toml"):
        try:
            doc = tomllib.loads(text_of(path))
        except tomllib.TOMLDecodeError:
            return {}
        tools = doc.get("tool", {}) if isinstance(doc.get("tool"), dict) else {}
        return {"pytest": [tools.get("pytest"), doc.get("pytest")], "coverage": tools.get("coverage"), "testoor": tools.get("testoor"),
                "dependencies": [doc.get("project", {}).get("dependencies"), doc.get("project", {}).get("optional-dependencies"),
                                 doc.get("dependency-groups"), tools.get("poetry", {}).get("dependencies")]}
    read = configparser.RawConfigParser(strict=False)
    try:
        read.read_string(text_of(path))
    except configparser.Error:
        return {}
    held = {s: dict(read[s]) for s in read.sections()}
    return {"pytest": [held.get("pytest"), held.get("tool:pytest")],
            "coverage": {s: v for s, v in held.items() if s.startswith("coverage:") or path.endswith(".coveragerc")},
            "dependencies": held.get("options", {}).get("install_requires", "").split()}


def needs(top, files):
    """what a project depends on: {name: as it is written}"""
    found = {}

    def add(x, name=None):
        if isinstance(x, str):
            m = re.match(r"[A-Za-z0-9][\w.-]*", x.strip())
            if name or m:
                found[(name or m.group()).lower().replace("_", "-")] = "%s %s" % (name, x) if name else x.strip()
        elif isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, list):
                    add(v)
                elif k != "python" and k != "include-group":
                    add(v if isinstance(v, str) else str(v), k)
        elif isinstance(x, list):
            for v in x:
                add(v)
    for f in files:
        name, path = f.split("/")[-1], os.path.join(top, f)
        if name in ("pyproject.toml", "setup.cfg"):
            add(sections(path).get("dependencies"))
        elif re.fullmatch(r"requirements.*\.(txt|in)", name):
            add([x.split("#")[0] for x in text_of(path).splitlines() if x.strip() and x.strip()[0] not in "#-"])
    return found


def is_check(f):
    return f.startswith((".github/workflows/", ".circleci/")) or f.split("/")[-1] in CHECKS


def level(top, files):
    """the highest coverage that a settings file or an automatic check requires"""
    found = [float(x) for f in files if is_check(f) or f.split("/")[-1] in (
        "pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini", ".coveragerc") for x in LEVEL.findall(text_of(os.path.join(top, f)))]
    return max(found, default=None)


def other_changes(change):
    """the part of question 5 that is read: `lowered`, `settings`, `dependencies`, `checks`"""
    settings, checks = [], []
    for f in change.changed:
        name = f.split("/")[-1]
        if name in change.settings or name == ".coveragerc":
            was, now = (sections(os.path.join(p, f)) for p in (change.before, change.after))
            settings += ["%s, %s" % (f, key) for key in ("pytest", "coverage", "testoor") if (was.get(key) or None) != (now.get(key) or None)
                         and str([was.get(key), now.get(key)]).strip("[]{}, None")]
        elif name == "conftest.py":
            settings.append(f)
        if is_check(f):
            checks.append(f)
    was, now = needs(change.before, change.files["before"]), needs(change.after, change.files["after"])
    moved = ["%s, new" % now[n] for n in sorted(now.keys() - was.keys())] + ["%s, removed" % was[n] for n in sorted(was.keys() - now.keys())]
    moved += ["%s, it was %s" % (now[n], was[n]) for n in sorted(was.keys() & now.keys()) if was[n] != now[n]]
    a, b = level(change.before, change.files["before"]), level(change.after, change.files["after"])
    lowered = [] if a is None or (b is not None and b >= a) else [
        {"what": "the coverage that is required", "before": "%g" % a, "after": "none" if b is None else "%g" % b}]
    return {"lowered": lowered, "settings": settings, "dependencies": moved, "checks": checks}
