# pytest-testoor

A pytest plugin that runs your suite as Testoor's tours. Each test file is one tour, each test is one claim,
and the plugin records every function of your program that the tour reaches: on every thread, from the first
import to the last teardown. Your tests stay as they are.

## Install

```
pip install "git+https://github.com/mayouni/testoor#subdirectory=python"
```

The package is three files, the plugin `pytest_testoor.py`, the graph tool `testoor_graph.py` and the rules of
`testoor_inputs.py`; copies of them on
your `PYTHONPATH` work as well. You also need the
`testoor` program: see [Install](../README.md#install). Python 3.11 or later, pytest 7 or later.

With `--testoor` the plugin speaks to Testoor. Without it, the plugin does nothing, so every other run of
pytest stays as it was.

## The tests of a library, from its source folder

To run the tests of a library that you downloaded or cloned, install it from its folder first, in an environment of its own:

```
python -m venv env                            (then activate it)
python -m pip install pytest
python -m pip install --no-deps -e .
```

`-e` keeps the library in its folder: the tests run the files that you see there, and so do Testoor's record and its
mutants. The library also has its version, which some tests ask for. A library that needs others gets them without
`--no-deps`. When its code is in a folder `src`, name it: `python -m pytest_testoor manifest tests --src src`. When it is one file, name the file: `--src xmltodict.py`.

## Run your suite with Testoor

From the root of your project:

```
python -m pytest_testoor manifest tests > tours.json
testoor run tours.json --prose --values
```

The first command writes a manifest with one tour for each test file, run by the Python that ran the command
(your virtual environment's, if it is active). The second runs the tours and prints the record; for the
`example/` folder beside this file:

```
KEPT        tests/test_limiter.py  1 stops: 1 kept  (0.87 s)
KEPT        tests/test_orders.py  1 stops: 3 kept  (0.90 s)
KEPT        tests/test_settings.py  1 stops: 2 kept  (0.80 s)
owned 3 tours, run 3 (two figures, never summed)
  claims: 6 kept, 0 diverged, 0 unreached, 0 unjudged
  tours: 3 finished, 0 finished-timed, 0 not-started, 0 broke, 0 hung, 0 unreadable
```

`testoor run tours.json --json > run.json` writes the same record as JSON. Each tour's `nodes` lists the
functions it reached, such as `shop.orders.create_order`: the module, then the function's name inside it
(`shop.routes.Client.post` for a method), so two functions of the same name in two modules stay two.

## The graph of your program

Testoor sees a program as a graph: its functions, and the calls between them. The graph tool reads your files,
without running them, and writes that graph:

```
python -m pytest_testoor graph --out program.lines.txt
testoor graph --lines program.lines.txt --out program.graph.json
```

A function has the same name in the graph and in a run, so the two can be read together. Two questions then have
an answer, and a third in the next section:

```
testoor run tours.json --graph program.graph.json --ladder --prose
testoor run tours.json --graph program.graph.json --json > run.json
testoor recall run.json --graph program.graph.json
```

- **Which functions does no test run?** The ladder of the first command. For the `example/` folder: `8 exemplified,
  0 observed, 2 named, of 10 owned`: the two *named* functions were run by no watched test.
- **Does the graph explain what the tests ran?** `recall` lists each function that a test ran and that the words of
  the test do not lead to, such as one that only a fixture calls.

How the tool reads a call:

| In the code | In the graph |
|---|---|
| `total(xs)`, `orders.total(xs)`, a name imported from another file | a call to that function |
| `self.step()` | the method of the class, of its parents, or of a class derived from it |
| `x.save()`, where the text does not say what `x` is | a call to every method of the program named `save` |
| `map(half, xs)`, `Depends(get_db)`, `TABLE = {"half": half}` | a function handed on is called by whoever names it, or reads the table |
| `a + b`, `with a:`, `a.tax` for a property | the methods that Python calls for them |
| `@router.post("/orders")` above a function, `APP = make_app()` | import-time code: a change that reaches it selects every test |
| `getattr(x, name)`, `eval(text)` | a place the tool reports, with its file and line |

While one place of the last kind remains, the graph is not complete. When you know what the line calls, say it there:

```python
handler = getattr(self, name)      # testoor calls: shop.routes.Client.post
value = getattr(row, field)        # testoor calls: none
```

The tool finds your modules through pytest's `pythonpath` setting, a `src` folder, and the project's root;
`--root DIR` names another folder that they are imported from. Naming folders after `graph` reads only those.

## The functions that no test runs

```
python -m pytest_testoor untested run.json --graph program.graph.json
```

For click, a public library of 505 functions, the answer begins so:

```
testoor untested: 80 function(s) of 505 were run by no test
  classes that no test runs at all: click._winconsole.ConsoleStream (7 methods), click.core.CommandCollection (4 methods)
  no test names it: 60
```

The functions follow, each with its file and its line, sorted by the reason:

| The reason | What to do |
|---|---|
| no test names it | begin here, and with the classes of the second line |
| a test names it, and does not run it | read that test: it may stop before the function, or replace it |
| a test skipped here names it | run the tests where that one is not skipped |
| a form for another system | run the tests on that system |

A function that is defined once for each system, in two branches of an `if` or of a `try`, has one name for each form:
`kit.system`, then `kit.system#2`. The list says which one this system uses.

The reasons are read from the words of the tests, so they are leads for a person. `--out FILE.json` writes the list as JSON.

## The tests that a change concerns

A test that ran none of the functions you changed does the same after your change as before it, so it can wait. Record
one whole run on the code you start from, such as your main branch:

```
python -m pytest_testoor manifest tests > tours.json
testoor run tours.json --json > run.json
```

Then change the program, and ask which test files to run again (Testoor 3.6 or later):

```
git add --intent-to-add .
git diff main > change.diff
python -m pytest_testoor graph --out program.lines.txt
testoor graph --lines program.lines.txt --out program.graph.json
testoor impact program.graph.json --diff change.diff --logbook run.json --list
```

`git add --intent-to-add .` puts your new files in the diff. `--list` prints the test files, one a line; without it you
get the whole record.

| You changed | The tests it selects |
|---|---|
| the inside of a function | the test files that ran it |
| a function that no test ran | none, and the record names it under `never_ran`: it has no test |
| a new function | the test files that ran a function that can now call it; the record names it under `never_ran` too |
| code outside every function, a decorator, `conftest.py`, the project's settings; a function removed, a module renamed | every test file |
| a test file | that file |

A test file is skipped only when its record is **whole**: it ran to its end, no test ran with the watcher stopped, and
no test started another process. Any other test file is selected every time. Files that are no part of the
program, such as data that a test reads, are listed under `outside` for you to judge. When your main branch moves on,
record it again.

## Would your tests notice?

A test can run a function and check nothing of what it does. To find such functions, put an error in each function that
your tests ran, one function at a time, and see whether a test notices. Testoor calls the program with that error a
**mutant**. From the record and the graph of the sections above:

```
python -m pytest_testoor mutate run.json --graph program.graph.json --manifest tours.json --out mutants.json
```

The command works in copies of your project, so your own files stay as they are. For each mutant it runs only the test
files that reached the function, without the tests that were already failing, and it gives one of four states:

| State | What it says |
|---|---|
| `killed` | a test failed: your tests notice |
| `survived` | every test passed, though the error was met: the function is run by a test and checked by none |
| `unreached` | the tests did not meet the error this time |
| `unjudged` | the command could not say, and gives the reason: a destructor whose error Python ignored; a body on the line of the function's name; a function that only failing tests ran |

It ends with 1 when a mutant survived, with 0 when none did, and with 2 when your tests do not pass in an unchanged copy.
`--workers 3` uses three copies at once, `--only shop.orders` takes the functions whose name begins so, and
`--seconds 300` starts no new mutant after five minutes. Give the same `--out` file again and the command goes on from
where it stopped, as long as the record and the graph are the same.

## A rule, checked on many inputs

A test usually checks a few inputs that its author thought of. A rule says what is true of every input, and the inputs are
made for it:

```python
from testoor_inputs import for_all

@for_all("xs list 0..10 of int -5..5", tries=200)
def test_sorting_keeps_every_item(xs):
    assert len(my_sort(xs)) == len(xs)
```

The text names each argument and says what its values are:

| Written | A value |
|---|---|
| `n int 0..100` | a whole number |
| `rate dec 0..0.25 step 0.01` | an exact decimal, `decimal.Decimal` |
| `algo one quick\|merge\|heap` | one of these texts |
| `s text 0..12 of ascii` | a text; also of `latin`, `greek`, `hebrew`, `arabic`, `cjk`, `emoji`, `mixed`, or of `"ab "` |
| `xs list 0..10 of int -5..5` | a list of any of these, a list included |
| `x either int 0..9 or text 0..3 of ascii` | a value of one of several kinds |

Several arguments are separated by `;`, and the test's other arguments are its fixtures, as usual: one fixture serves all the
inputs of a test. When there are no more inputs than `tries` (100 when you say nothing), every one is tried. Otherwise the
simplest is tried first, and the others are drawn from `seed`, the same ones at each run and on every machine.

The letters between two quotes may hold a `;`: `s text 0..3 of "a;b"`. An option of `one` may not.

When an input breaks the rule, it is made simpler as long as the rule still fails, and the test ends with the simplest one
found:

```
E       assert -4 == -3
E       for_all: false for {"xs":[-3]}  (seed 5, input 2 of 200, made simpler 5 times from {"xs":[-4,-2,-2,-5,5,1]})
```

The rule runs under plain pytest. Under Testoor it is one claim, and the record keeps how many inputs held and the simplest
one that fails. A function that the rule ran takes a higher grade in the ladder: `generalised` when the rule held on every
input tried, and `exhausted` when every input there is was tried.

### A tree, from a list of steps

Some programs read a document, a folder or an expression: things that hold things. Describe the steps that make one, and
build it in the test:

```python
from testoor_inputs import for_all


def tree(steps):
    """A list of folders and files, each folder a list too, from the steps that make it."""
    root = []
    open_ = [root]
    for step in steps:
        if step == "folder":
            open_[-1].append([])
            open_.append(open_[-1][-1])
        elif step == "up" and len(open_) > 1:
            open_.pop()
        elif step == "file":
            open_[-1].append("file")
    return root


def count(folder):
    """the program under test"""
    return sum(count(x) if isinstance(x, list) else 1 for x in folder)


@for_all("steps list 0..8 of one file|folder|up", tries=500)
def test_every_file_is_counted_once(steps):
    assert count(tree(steps)) == steps.count("file")
```

A step that makes no sense, such as `up` at the top, does nothing, so that any list of steps makes a tree. When the rule
is false, the list of steps is made shorter, and the tree with it.

Work out from the steps what the program should answer, as `steps.count("file")` does here. A program compared with its own
answer agrees with its mistakes.

The inputs and the simpler ones are those of Testoor's core, so the same text gives the same answer in Python, in
[Rust](../rust/testoor-inputs/README.md) and in Haro.

## The examples of your documentation

`manifest tests --doctest-modules shop` adds one tour for each module of the folder `shop`: the examples written in the
documentation of its functions, as pytest runs them with its option of the same name.

## How a test's ending reads

| The test | Testoor's claim |
|---|---|
| passed | kept |
| an `assert` was false | not kept; *expected* the comparison to be true, *got* the comparison, such as `assert 2.0 == 3` |
| raised an error | not kept; *expected* no error, *got* the error, such as `ZeroDivisionError: division by zero` |
| a fixture failed | not kept; *expected* the setup of the test to pass |
| marked `xfail`, and failed | kept: it failed as its author said |
| marked `xfail`, and passed | not kept |
| skipped | no claim: Testoor counts a planned claim that it could not judge |
| its file cannot be imported | the tour is BROKE, with a claim that says the line and the error: `line 2, ModuleNotFoundError: No module named 'kit'` |

A failed test is a claim that is false, so its tour still finishes; a tour is BROKE only when pytest cannot
run it.

## Where the plugin looks

- **The program's functions** are those in files under the project's root folder, outside the Python
  installation and its packages, and outside the test files and `conftest.py`. `--testoor-src src` (or the
  ini option `testoor_src`) narrows them to a folder.
- **Every thread.** A test client that serves a route on a thread of its own, as FastAPI's does, is watched
  there too.
- **From the first import.** Code that runs when `conftest.py` imports your application, and code that only a
  fixture runs, is reached by the tour like the test's own calls.
- **Its output.** Under `--testoor`, Testoor's lines go to the standard output and pytest's own report goes to
  the error stream, so your options (`-q`, `-v`, `-r`) keep their meaning. Node lines go to the file Testoor
  names by `TESTOOR_NODES`.

## What watching costs

On Python 3.12 and later the plugin uses `sys.monitoring`, and reports each function the first time it starts,
then no more: a test that calls one function a million times took 0.05 s, as it did without Testoor. On
Python 3.11 it uses `sys.setprofile`, which sees every call: the same test took 0.39 s. For a test that
measures time, mark it, or name it without touching it:

```python
@pytest.mark.testoor_unwatched
def test_a_burst_is_cut_at_the_limit(): ...
```

```
python -m pytest_testoor manifest tests --unwatched "tests/test_limits.py::test_quote_path_floods_into_429"
```

The watcher stops while that test runs; the functions only it reaches are not in the tour's nodes.

## The check

`python check.py` runs `example/` and `check_cases/` as Testoor's tours, with each of the two watchers, and
then the graph of `example/`, and prints each of its 64 checks. `python check_graph.py` holds the graph tool to 88 calls
that small programs make or do not make. `example/` is a small shop with a route served on another thread, two functions
of the same name in two modules, a function that only a fixture runs, an application made when `conftest.py`
imports it, and a test that measures time. `check_cases/` holds a test for each way a test can end.
`python check_mutate.py` holds `mutate` to 21 checks on `mutate_case/`, a small library with each case that the command
tells apart. `python check_untested.py` holds `untested` and the words on an unread file to 20 checks. `python check_inputs.py` holds the rules to the stored answers of Testoor's core and to `inputs_case/`: 30 checks.

The plugin is MIT, as Testoor is.
