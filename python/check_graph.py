"""The check of testoor_graph: small programs, each with the calls that the graph must hold and must not hold.

    python check_graph.py            # needs Python only; prints each check that fails, then the count

A case is a program (`# file: path` begins a file), then the calls: `a -> b` must be reached in one step,
`a -/> b` must not be, `a late` is a caller that the tool reports as one it cannot follow, and `top(path)` is a file's own
statements.
"""

import os
import re
import sys
import tempfile

import testoor_graph as G

CASES = {
"a function with one form for each system is one dot for each form, and a caller may reach both": ("""
# file: kit.py
import sys
if sys.platform == "win32":
    def system(): return first()
else:
    def system(): return second()
try:
    import fast
except ImportError:
    def quick(): return first()
else:
    def quick(): return second()
def first(): return 1
def second(): return 2
def asks(): return system() + quick()
class Box:
    @property
    def value(self): return first()
    @value.setter
    def value(self, v): second()
    if sys.version_info > (3, 12):
        def size(self): return first()
    elif sys.version_info > (3, 11):
        def size(self): return second()
    else:
        def size(self): return asks()
""", """
kit.asks -> kit.system
kit.asks -> kit.system#2
kit.system -> kit.first
kit.system -/> kit.second
kit.system#2 -> kit.second
kit.system#2 -/> kit.first
kit.quick -> kit.first
kit.quick#2 -> kit.second
kit.Box.value -> kit.first
kit.Box.value -> kit.second
kit.Box.size -> kit.first
kit.Box.size#2 -> kit.second
kit.Box.size#3 -> kit.asks
"""),
"a call, a call through a module, and Python's own functions": ("""
# file: shop/__init__.py
from .orders import total as add_up
# file: shop/orders.py
import json
def total(xs): return sum(xs)
def show(xs): return json.dumps(total(xs))
# file: shop/routes.py
import shop
import shop.orders as o
from shop import add_up
from . import orders
def a(): return shop.orders.total([])
def b(): return o.total([])
def c(): return add_up([])
def d(): return orders.show([])
def e(total): return total
def f():
    from shop.orders import show
    return show([])
""", """
shop.orders.show -> shop.orders.total
shop.routes.a -> shop.orders.total
shop.routes.b -> shop.orders.total
shop.routes.c -> shop.orders.total
shop.routes.d -> shop.orders.show
shop.routes.e -/> shop.orders.total
shop.routes.f -> shop.orders.show
"""),
"two functions of one name in two modules": ("""
# file: a.py
def eta(): return 1
def use(): return eta()
# file: b.py
def eta(): return 2
def use(): return eta()
""", """
a.use -> a.eta
a.use -/> b.eta
b.use -> b.eta
"""),
"methods: own, inherited, overridden, super, on an unknown object": ("""
# file: m.py
class Base:
    def __init__(self): self.x = 1
    def run(self): return self.step()
    def step(self): return 0
class Child(Base):
    def __init__(self): super().__init__()
    def step(self): return super().step() + 1
    @classmethod
    def make(cls): return cls()
    def again(self): return self.__class__()
class Other:
    def step(self): return 5
def go(): return Child().run()
def unknown(x): return x.step()
def kinds(x): return type(x)()
""", """
m.Base.run -> m.Base.step
m.Base.run -> m.Child.step
m.Base.run -/> m.Other.step
m.Child.step -> m.Base.step
m.Child.__init__ -> m.Base.__init__
m.Child.make -> m.Child.__init__
m.Child.again -> m.Child.__init__
m.go -> m.Child.__init__
m.go -> m.Base.run
m.unknown -> m.Base.step
m.unknown -> m.Child.step
m.unknown -> m.Other.step
m.kinds -> m.Base.__init__
"""),
"a function handed on, kept in a table, or in an attribute": ("""
# file: t.py
def double(x): return 2 * x
def half(x): return x / 2
TABLE = {"double": double}
def pick(name): return TABLE[name](3)
def each(xs): return list(map(half, xs))
def apply(f): return f(1)
class Box:
    ways = {"half": half}
    def __init__(self, f): self.f = f
    def set(self): self.g = double
    def use(self): return self.ways["half"](4)
    def use_g(self): return self.g(4)
""", """
t.pick -> t.double
t.each -> t.half
t.apply -/> t.half
t.Box.use -> t.half
t.Box.use_g -> t.double
top(t.py) -/> t.double
"""),
"operators, properties, with, for": ("""
# file: v.py
class Money:
    def __init__(self, n): self.n = n
    def __add__(self, o): return Money(self.n + o.n)
    def __eq__(self, o): return self.n == o.n
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def __iter__(self): return iter([1])
    def __str__(self): return "m"
    def __getattr__(self, k): return 0
    @property
    def tax(self): return self.n / 5
    @tax.setter
    def tax(self, v): check(v)
def check(v): return v
def plus(a, b): return a + b
def same(a, b): return a == b
def block(a):
    with a: pass
def loop(a):
    for x in a: pass
def text(a): return f"{a}"
def read(a): return a.tax
def write(a): a.tax = 3
def missing(a): return a.nothing_like_it
""", """
v.plus -> v.Money.__add__
v.plus -/> v.Money.__eq__
v.same -> v.Money.__eq__
v.block -> v.Money.__enter__
v.loop -> v.Money.__iter__
v.text -> v.Money.__str__
v.read -> v.Money.tax
v.write -> v.Money.tax
v.Money.tax -> v.check
v.missing -> v.Money.__getattr__
"""),
"a web application: a route, what it depends on, a model of a library": ("""
# file: app.py
from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
router = APIRouter()
def get_db(): return 1
def save(x): return x
class Line(BaseModel):
    n: int
    @field_validator("n")
    def positive(cls, v): return v
class OrderIn(BaseModel):
    lines: list[Line]
    def total(self): return 3
@router.post("/orders")
async def post_order(order: OrderIn, db=Depends(get_db)): return save(order)
def plain(): return 1
""", """
top(app.py) -> app.post_order
top(app.py) -/> app.plain
app.post_order -> app.get_db
app.post_order -> app.save
app.post_order -> app.OrderIn.total
app.post_order -> app.Line.positive
"""),
"decorators: a wrapper, a register of its own, Python's own": ("""
# file: d.py
import functools
HANDLERS = {}
def timed(f):
    @functools.wraps(f)
    def wrapper(*a): return log(f(*a))
    return wrapper
def log(x): return x
def on(name):
    def keep(f):
        HANDLERS[name] = f
        return f
    return keep
@timed
def slow(): return 1
@on("x")
def handler(): return 2
@functools.lru_cache
def cached(): return 3
@functools.singledispatch
def area(x): return 0
@area.register
def area_int(x: int): return 1
""", """
d.slow -> d.timed
d.timed -> d.log
top(d.py) -> d.timed
top(d.py) -/> d.slow
top(d.py) -> d.handler
top(d.py) -/> d.cached
d.area -> d.area_int
"""),
"import-time code, and what runs only as a script": ("""
# file: s.py
def make(): return 1
def main(): return 2
APP = make()
if __name__ == "__main__":
    main()
""", """
top(s.py) -> s.make
top(s.py) -/> s.main
"""),
"names built at run time, and what the author says of them": ("""
# file: r.py
def visit_a(self): return 1
class V:
    def visit_num(self): return 1
    def visit_str(self): return 2
    def other(self): return 3
    def go(self, k): return getattr(self, "visit_" + k)()
    def go2(self, k): return getattr(self, f"visit_{k}")()
    def go3(self): return getattr(self, "other")()
    def go4(self, k): return getattr(self, k)()
    def go5(self, k): return getattr(self, k)()   # testoor calls: r.V.other
    def go6(self, k): return getattr(self, k)     # testoor calls: none
def ev(x): return eval(x)
def lib(k):
    import os
    return getattr(os, k)
""", """
r.V.go -> r.V.visit_num
r.V.go2 -> r.V.visit_str
r.V.go -/> r.V.other
r.V.go3 -> r.V.other
r.V.go4 late
r.V.go5 -> r.V.other
r.ev late
"""),
"names that a function gives a value itself, and nested functions": ("""
# file: n.py
def total(xs): return 1
def shadow():
    total = 3
    return total
def comp(xs): return [total for total in xs], total(xs)
def outer():
    def inner(): return total([])
    return inner
def lam(): return lambda: total([])
def glob():
    global total
    return total([])
""", """
n.shadow -/> n.total
n.comp -> n.total
n.outer -> n.total
n.lam -> n.total
n.glob -> n.total
"""),
}


def run(source):
    with tempfile.TemporaryDirectory() as root:
        parts = re.split(r"^# file: (.+)$", source, flags=re.M)[1:]
        for path, text in zip(parts[::2], parts[1::2]):
            full = os.path.join(root, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text.lstrip("\n"))
        program = G.read_program(root=root)
    calls = {a: set(b) for a, b in program.edges.items()}
    for a, names in program.by_call_name.items():
        for n in names:
            calls.setdefault(a, set()).update(f.id for f in program.by_name[n])
    return program, calls


def main():
    n = bad = 0
    for title, (source, wanted) in CASES.items():
        program, calls = run(source)
        late = {w[: -len(" late")] for w in wanted.split("\n") if w.endswith(" late")}
        for w in wanted.strip().split("\n"):
            m = re.fullmatch(r"(\S+) (->|-/>) (\S+)", w)
            if not m:
                continue
            a = re.sub(r"top\((.+)\)", r"<top>:\1", m[1])
            n += 1
            if m[3] not in program.funcs or (m[3] in calls.get(a, ())) != (m[2] == "->"):
                bad += 1
                print("  FAIL  %s: %s" % (title, w))
        n += 1
        if set(program.late) != late:
            bad += 1
            print("  FAIL  %s: cannot follow %s, expected %s" % (title, sorted(program.late), sorted(late)))
    print("check_graph: %d of %d" % (n - bad, n))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
