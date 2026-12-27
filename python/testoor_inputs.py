"""Rules checked on many inputs: a test that states what is true of every input, and the inputs made for it.

    from testoor_inputs import for_all

    @for_all("xs list 0..10 of int -5..5", tries=200)
    def test_sorting_keeps_every_item(xs):
        assert len(my_sort(xs)) == len(xs)

The text names each argument and says what its values are:

    n int 0..100                      a whole number
    rate dec 0..0.25 step 0.01        an exact decimal (decimal.Decimal)
    algo one quick|merge|heap         one of these texts
    s text 0..12 of ascii             a text; also of latin, greek, hebrew, arabic, cjk, emoji, mixed, or of "ab "
    xs list 0..10 of int -5..5        a list of any of these, a list included
    x either int 0..9 or text 0..3 of ascii

Several arguments are separated by `;`, which may also be one of the letters between quotes. When there are no more inputs than `tries`, every one is tried. Otherwise the
simplest is tried first, and the others are drawn from `seed`, the same ones at each run and on every machine. An input
that fails is made simpler as long as it still fails, and the test ends with the simplest one found.

The inputs, their order and the way a failure is made simpler are those of Testoor's core (TESTOOR_PROTOCOL_3.md, section
4), so a test in Python, in Rust and in Haro gives the same answer. This file needs Python only: such a test runs under
plain pytest, and under Testoor its record says how many inputs held.
"""

import decimal
import functools
import inspect
import json
import os
import re
import struct

__all__ = ["for_all", "Domain"]

_EXACT = 1 << 53
_M = (1 << 64) - 1
_I64 = 1 << 63
_JOINT = 400
_SHRINKS = 1000


def _span(a, b):
    return [chr(c) for c in range(a, b + 1)]


def _alphabet(name):
    ascii_ = _span(97, 122) + _span(65, 90) + _span(48, 57) + [" "] + [c for c in _span(33, 126) if not c.isalnum()]
    sets = {"ascii": ascii_, "latin": [c for c in _span(0xE0, 0xFF) if c != "\u00f7"], "greek": _span(0x3B1, 0x3C9),
            "hebrew": _span(0x5D0, 0x5EA), "arabic": _span(0x621, 0x64A), "cjk": _span(0x4E00, 0x4E9F),
            "emoji": _span(0x1F600, 0x1F64F)}
    if name == "mixed":
        return [c for s in sets.values() for c in s]
    if name not in sets:
        raise ValueError("no alphabet named %r: one of %s, mixed, or letters between double quotes" % (name, ", ".join(sets)))
    return sets[name]


def _whole(s):
    if not re.fullmatch(r"[+-]?[0-9]+", s) or not -_I64 <= int(s) < _I64:
        raise ValueError("%r is not a whole number" % s)
    return int(s)


def _ends(s):
    a, dots, b = s.partition("..")
    if not dots:
        raise ValueError("%r is not of the form A..B" % s)
    return a.strip(" "), b.strip(" ")


def _decimal(s):
    m = re.fullmatch(r"(-?)([0-9]*)(?:\.([0-9]*))?", s)
    if not m or not (m[2] or m[3]) or len(m[3] or "") > 9:
        raise ValueError("%r is not a decimal number" % s)
    places = m[3] or ""
    return int(m[2] + places) * (-1 if m[1] else 1), len(places)


class _Rng:
    """splitmix64, over the seed's bits and the number of the draw and of the argument"""

    def __init__(self, seed, stream):
        self.x = (struct.unpack("<Q", struct.pack("<d", seed))[0] + (stream + 1) * 0x9E3779B97F4A7C15) & _M

    def below(self, n):
        self.x = (self.x + 0x9E3779B97F4A7C15) & _M
        z = self.x
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9 & _M
        z = (z ^ (z >> 27)) * 0x94D049BB133111EB & _M
        return (z ^ (z >> 31)) % n


def _count(k, lo, hi):
    """how many texts or lists of lo to hi items over k values, above 2^53 meaning too many to say"""
    total, power = 0, 1
    for n in range(hi + 1):
        if n >= lo:
            total += power
        if total > _EXACT:
            return _EXACT + 1
        power = min(power * k, _EXACT + 1)
        if power == 0 and n >= lo:
            break
    return total


def _toward(v, origin):
    """from v toward its origin, the distance halved each time: far first, never v"""
    out, d = [], v - origin
    while d:
        if v - d not in out:
            out.append(v - d)
        d = d // 2 if d > 0 else -(-d // 2)
    return out


def _shorter(cur, lo):
    n = len(cur)
    if lo < n:
        yield cur[:lo]
        mid = lo + (n - lo) // 2
        if mid > lo:
            yield cur[:mid]
        for i in range(n):
            yield cur[:i] + cur[i + 1:]


def _distinct(cur, candidates):
    seen, out = {cur}, []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


# Each kind holds a value in the form that its candidates need: an int, a place (dec, one), a text, a tuple, or a pair
# (which alternative, its value). `given` is what a test receives, `shown` what the record writes.

class _Int:
    def __init__(self, rest):
        self.lo, self.hi = map(_whole, _ends(rest))
        if self.lo > self.hi:
            raise ValueError("%s goes from the greater to the lesser" % rest)
        self.size = min(self.hi - self.lo + 1, _M)
        self.origin = self.lo if self.lo >= 0 else self.hi if self.hi <= 0 else 0

    def nth(self, i):
        return self.lo + i

    def draw(self, rng):
        return self.lo + rng.below(self.hi - self.lo + 1)

    def simpler(self, v):
        return _toward(v, self.origin)

    def shown(self, v):
        return v

    given = shown


class _Dec:
    def __init__(self, rest):
        ends, word, step = rest.partition(" step ")
        if not word:
            raise ValueError("a dec is written A..B step S")
        numbers = [_decimal(x) for x in (*_ends(ends), step.strip(" "))]
        self.places = max(p for _, p in numbers)
        self.lo, self.hi, self.step = (n * 10 ** (self.places - p) for n, p in numbers)
        if self.lo > self.hi or self.step <= 0 or max(abs(self.lo), abs(self.hi), self.step) >= _I64:
            raise ValueError("%r holds no value" % rest)
        self.last = (self.hi - self.lo) // self.step
        self.size = self.last + 1
        if self.lo >= 0:
            self.origin = 0
        elif self.lo + self.last * self.step <= 0:
            self.origin = self.last
        else:
            k = -self.lo // self.step
            v = self.lo + k * self.step
            self.origin = k + 1 if k + 1 <= self.last and v + self.step < -v else k

    def nth(self, i):
        return i

    def draw(self, rng):
        return rng.below(self.size)

    def simpler(self, v):
        return _toward(v, self.origin)

    def shown(self, v):
        n = self.lo + v * self.step
        digits = str(abs(n)).rjust(self.places + 1, "0")
        return ("-" if n < 0 else "") + (digits[:-self.places] + "." + digits[-self.places:] if self.places else digits)

    def given(self, v):
        return decimal.Decimal(self.shown(v))


class _One:
    origin = 0

    def __init__(self, rest):
        self.options = [o.strip(" ") for o in rest.split("|")]
        if "" in self.options or len(set(self.options)) < len(self.options):
            raise ValueError("%r has an option that is empty or written twice" % rest)
        self.size = len(self.options)

    def nth(self, i):
        return i

    def draw(self, rng):
        return rng.below(self.size)

    def simpler(self, v):
        return list(range(v))

    def shown(self, v):
        return self.options[v]

    given = shown


def _lengths(rest):
    ends, word, of = rest.partition(" of ")
    if not word:
        raise ValueError("%r has no `of`" % rest)
    lo, hi = map(_whole, _ends(ends))
    if not 0 <= lo <= hi <= 10000:
        raise ValueError("%r is no range of lengths (0 to 10000)" % ends)
    return lo, hi, of.strip(" ")


class _Text:
    def __init__(self, rest):
        self.lo, self.hi, of = _lengths(rest)
        self.letters = list(of[1:-1]) if len(of) >= 2 and of[0] == of[-1] == '"' else _alphabet(of)
        if not self.letters or len(set(self.letters)) < len(self.letters):
            raise ValueError("the letters %s are none, or hold one twice" % of)
        self.size = _count(len(self.letters), self.lo, self.hi)
        self.origin = self.letters[0] * self.lo
        self.place = {c: i for i, c in enumerate(self.letters)}

    def nth(self, i):
        return "".join(self.letters[x] for x in _digits(i, len(self.letters), self.lo))

    def draw(self, rng):
        n = self.lo + rng.below(self.hi - self.lo + 1)
        return "".join([self.letters[rng.below(len(self.letters))] for _ in range(n)])

    def simpler(self, v):
        def every():
            yield from _shorter(v, self.lo)
            for i, c in enumerate(v):
                for p in _toward(self.place[c], 0):
                    yield v[:i] + self.letters[p] + v[i + 1:]
        return _distinct(v, every())

    def shown(self, v):
        return v

    given = shown


def _digits(i, k, lo):
    """the i-th of all sequences of lo or more places over k values: shorter first, the last place fastest"""
    n = lo
    while i >= k ** n:
        i -= k ** n
        n += 1
    out = []
    for _ in range(n):
        i, d = divmod(i, k)
        out.append(d)
    return out[::-1]


class _List:
    def __init__(self, rest):
        self.lo, self.hi, of = _lengths(rest)
        self.item = _kind(of)
        self.size = _count(self.item.size, self.lo, self.hi)
        self.origin = (self.item.origin,) * self.lo

    def nth(self, i):
        return tuple(self.item.nth(x) for x in _digits(i, self.item.size, self.lo))

    def draw(self, rng):
        n = self.lo + rng.below(self.hi - self.lo + 1)
        return tuple([self.item.draw(rng) for _ in range(n)])

    def simpler(self, v):
        def every():
            yield from _shorter(v, self.lo)
            for i, x in enumerate(v):
                for s in self.item.simpler(x):
                    yield v[:i] + (s,) + v[i + 1:]
        return _distinct(v, every())

    def shown(self, v):
        return [self.item.shown(x) for x in v]

    def given(self, v):
        return [self.item.given(x) for x in v]


class _Either:
    def __init__(self, rest):
        parts = [p.strip(" ") for p in rest.split(" or ")]
        if len(parts) < 2 or any(p.split(" ")[0] == "either" for p in parts):
            raise ValueError("either takes two kinds or more, none of them an either")
        self.kinds = [_kind(p) for p in parts]
        self.size = min(sum(k.size for k in self.kinds), _EXACT + 1)
        self.origin = (0, self.kinds[0].origin)

    def nth(self, i):
        for w, k in enumerate(self.kinds):
            if i < k.size:
                return w, k.nth(i)
            i -= k.size

    def draw(self, rng):
        w = rng.below(len(self.kinds))
        return w, self.kinds[w].draw(rng)

    def simpler(self, v):
        w, x = v
        return [(e, self.kinds[e].origin) for e in range(w)] + [(w, s) for s in self.kinds[w].simpler(x)]

    def shown(self, v):
        return self.kinds[v[0]].shown(v[1])

    def given(self, v):
        return self.kinds[v[0]].given(v[1])


_KINDS = {"int": _Int, "dec": _Dec, "one": _One, "text": _Text, "list": _List, "either": _Either}


def _kind(text):
    word, _, rest = text.strip(" ").partition(" ")
    if word not in _KINDS:
        raise ValueError("no kind named %r: one of %s" % (word, ", ".join(_KINDS)))
    return _KINDS[word](rest.strip(" "))


def _parts(text):
    """the arguments, separated by `;`: one that stands between the two quotes of a text's letters separates nothing"""
    out, from_, i = [], 0, 0
    while i < len(text):
        if text.startswith(' of "', i) and text.find('"', i + 5) > 0:
            i = text.find('"', i + 5) + 1
        elif text[i] == ";":
            out.append(text[from_:i])
            i = from_ = i + 1
        else:
            i += 1
    return out + [text[from_:]]


class Domain:
    """The inputs that a text describes: `inputs(seed, tries)`, and `simpler(input)` for one that fails."""

    def __init__(self, text):
        self.text, self.names, self.kinds = text, [], []
        for part in _parts(text):
            if not part.strip(" "):
                continue
            name, _, rest = part.strip(" ").partition(" ")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                raise ValueError("%r is no name for an argument, in %r" % (name, text))
            if name.lower() in (n.lower() for n in self.names):
                raise ValueError("%s is described twice, in %r" % (name, text))
            self.names.append(name)
            self.kinds.append(_kind(rest))
        if not self.names:
            raise ValueError("the text describes no input")
        size = 1
        for k in self.kinds:
            size = min(size * k.size, _EXACT + 1)
        self.size = size if size <= _EXACT else None  # None: too many to count

    def every(self, tries):
        """are all the inputs tried, with so many tries?"""
        return self.size is not None and self.size <= tries

    def inputs(self, seed, tries):
        if self.every(tries):
            for i in range(self.size):
                out = []
                for k in reversed(self.kinds):
                    i, d = divmod(i, k.size)
                    out.append(k.nth(d))
                yield tuple(reversed(out))
            return
        yield tuple(k.origin for k in self.kinds)
        for j in range(1, tries):
            yield tuple(k.draw(_Rng(seed, j * 1024 + p)) for p, k in enumerate(self.kinds))

    def simpler(self, v):
        for p, k in enumerate(self.kinds):
            for s in k.simpler(v[p]):
                yield v[:p] + (s,) + v[p + 1:]
        lists = [p for p, k in enumerate(self.kinds) if isinstance(k, _List)]
        n = 0
        for x, p in enumerate(lists):
            for q in lists[x + 1:]:
                a, b = v[p], v[q]
                if not a or not b or len(a) - 1 < self.kinds[p].lo or len(b) - 1 < self.kinds[q].lo:
                    continue
                pairs = [(i, i) for i in range(min(len(a), len(b)))]
                pairs += [(i, j) for i in range(len(a)) for j in range(len(b)) if i != j]
                for i, j in pairs:
                    if n >= _JOINT:
                        return
                    n += 1
                    c = list(v)
                    c[p], c[q] = a[:i] + a[i + 1:], b[:j] + b[j + 1:]
                    yield tuple(c)

    def given(self, v):
        return {n: k.given(x) for n, k, x in zip(self.names, self.kinds, v)}

    def shown(self, v):
        return {n: k.shown(x) for n, k, x in zip(self.names, self.kinds, v)}

    def json(self, v):
        return json.dumps(self.shown(v), ensure_ascii=False, separators=(",", ":"))


last = None  # what the last rule found, for the plugin that writes Testoor's record


def _is_failure(e):
    # a skipped test, an interruption and the like are not a rule that is false; pytest.fail() is
    return isinstance(e, Exception) or type(e).__name__ == "Failed"


def for_all(domain, *, tries=100, seed=5):
    """The test below holds for every input that `domain` describes. `tries` inputs are tried, or all of them when there
    are no more; the others of a larger domain are drawn from `seed`. With `seed="run"` the seed is the one that Testoor
    gives to the run, so that each run draws others."""
    d = Domain(domain)
    if not isinstance(tries, int) or not 1 <= tries <= 1000000:
        raise ValueError("tries is a whole number from 1 to 1000000")

    def around(test):
        if inspect.iscoroutinefunction(test):
            raise TypeError("for_all takes a plain function, and %s is async" % test.__name__)
        sig = inspect.signature(test)
        missing = [n for n in d.names if n not in sig.parameters]
        if missing:
            raise TypeError("%s has no argument named %s" % (test.__name__, ", ".join(missing)))

        @functools.wraps(test)
        def rule(*args, **kwargs):
            global last
            last = None
            from_ = float(os.environ.get("TESTOOR_SEED") or 5) if seed == "run" else float(seed)
            record = {"domain": domain, "seed": int(from_) if from_ == int(from_) else from_, "tried": 0}
            if d.size is not None:
                record["of"] = d.size

            def fails(v):
                try:
                    test(*args, **kwargs, **d.given(v))
                except BaseException as e:
                    if _is_failure(e):
                        return True
                    raise
                return False

            for v in d.inputs(from_, tries):
                record["tried"] += 1
                if fails(v):
                    break
            else:
                record.update(exhaustive=d.every(tries), held=True)
                last = record
                return
            first, shrinks, asked, going = v, 0, 0, True
            while going:
                going = False
                for c in d.simpler(v):
                    asked += 1
                    if asked > _SHRINKS:
                        break
                    if fails(c):
                        v, going = c, True
                        shrinks += 1
                        break
            record.update(exhaustive=False, held=False, counterexample=d.shown(v), shrinks=shrinks)
            last = record
            made = ", made simpler %d time%s from %s" % (shrinks, "s" if shrinks > 1 else "", d.json(first)) if shrinks else ""
            said = "for_all: false for %s  (seed %s, input %d of %d%s)" % (d.json(v), record["seed"], record["tried"], tries, made)
            try:
                test(*args, **kwargs, **d.given(v))
            except BaseException as e:
                if _is_failure(e) and hasattr(e, "add_note"):
                    e.add_note(said)
                raise
            raise AssertionError("the test failed, then passed, on one same input: it gives two answers\n" + said)

        kept = [p for n, p in sig.parameters.items() if n not in d.names]
        rule.__signature__ = sig.replace(parameters=kept)  # what remains is for pytest: its fixtures, `self`
        rule.testoor_rule = d
        return rule

    return around
