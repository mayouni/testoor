# cargo-testoor

A `cargo` command that runs a Rust project's tests as Testoor's tours. Each module of unit tests is one tour, and so
is each file of `tests/`; each test is one claim; and the tool records every function of your program that a tour
runs. Your files stay as they are.

## Install

```
cargo install --git https://github.com/mayouni/testoor cargo-testoor
```

You also need the `testoor` program, version 3.7 or later: see [Install](../../README.md#install). Nothing else: the
tool asks for no other version of Rust and no extra component.

## Run your tests with Testoor

From the root of your project:

```
cargo testoor manifest --out tours.json
testoor run tours.json --prose --values
```

The first command builds the tests and lists the tours; the second runs them and prints the record. For the `example/`
folder beside this file, with one expected price made wrong:

```
KEPT        shop::orders::tests  1 stops: 2 kept  (0.10 s)
KEPT        shop::price::tests  1 stops: 1 kept  (0.09 s)
DIVERGED    tests/web.rs  1 stops: 1 kept, 1 diverged, 1 unjudged  seed 6388  (0.10 s)
    diverged  tests/web.rs  (0 s)
        diverged  an_order_is_posted
            expected: the assertion to hold
            got:      assertion `left == right` failed (left: (Price(14), 25), right: (Price(15), 25))
        unjudged  (planned claim 3)
```

An ignored test is the claim that could not be judged. A test program that stops before its tests end is a BROKE tour.
Options after `--` go to cargo: `cargo testoor manifest --out tours.json -- -p shop --features web`.

## The tests that a change concerns

A test that ran none of the functions you changed does the same after your change as before it, so it can wait. Record
one run on the code you start from, such as your main branch:

```
cargo testoor manifest --out tours.json
testoor run tours.json --json > run.json
```

Change the program, then ask which tours to run again, and run them:

```
git add --intent-to-add .
git diff main > change.diff
cargo testoor graph --out program.lines.txt
testoor graph --lines program.lines.txt --out program.graph.json
testoor impact program.graph.json --diff change.diff --logbook run.json --list
```

It prints one tour a line, such as `shop::orders::tests` or `tests/web.rs`. `cargo testoor manifest NAME ... --out
some.json` writes a manifest of those tours only.

| You changed | The tours it selects |
|---|---|
| the inside of a function | those that ran it |
| a function that no test ran | none, and the record names it under `never_ran`: it has no test |
| a new function | those that ran a function that can now call it; the record names it under `never_ran` too |
| a test, or a new test beside others | the tour it belongs to |
| a private `use` | those that ran a function of that file |
| a type, a constant, a `const fn`, a macro, an attribute that may rewrite a function; `Cargo.toml`, a build script | every tour |

Measured on two public libraries, `semver` and `bytes`: 81 changes were made to their code, one at a time, and every
test was run after each. Every tour whose results changed was among those selected. For changes inside a function of
`semver`, 1.5 tours of 4 were selected on average, and 1.5 were affected; for `bytes`, 2.5 of 14, and 0.8 were affected.

## The functions that no test runs

```
cargo testoor untested run.json
```

For textwrap, a public library, the answer begins so:

```
testoor untested: 25 function(s) of 70 were run by no test
  no test names it: 5
    textwrap::fuzzing::fill_slow_path  src/fuzzing.rs:8
```

A second line names the types that no test runs at all, when there are some. The functions follow, each with its file and its
line, sorted by the reason:

| The reason | What to do |
|---|---|
| no test names it | begin here, and with the types of the second line |
| a test names it, and does not run it | read that test: it may stop before the function |
| a test left out here names it | run the tests marked `#[ignore]` |
| a form for another build | run the tests on that system, or with those features |
| in an example or a program that no test starts | run it, or test what it calls |

The reasons are read from the words of the tests, so they are leads for a person. What stands behind a feature that your build
leaves out is listed with the rest. A `const fn` is in no list: the compiler may
work it out while it builds, and no run shows it. Give your build's options after `--`, as for `manifest`; `--out FILE.json`
writes the list as JSON.

## Would your tests notice?

A test can run a function and check nothing of what it does. To find such functions, stop each function that your tests
ran, one function at a time, and see whether a test notices. Testoor calls the program with that stop a **mutant**. From
the files of the section above, `run.json`, `program.graph.json` and `tours.json`:

```
cargo testoor mutate run.json --graph program.graph.json --manifest tours.json --out mutants.json
```

Nothing is built again: the mark that the tool puts in each function can also stop it, with a panic. For each mutant the
command runs only the tests that reached the function, without those that were already failing, and gives one of four
states:

| State | What it says |
|---|---|
| `killed` | a test failed: your tests notice |
| `survived` | every test passed, though the function stopped: it is run by a test and checked by none |
| `unreached` | the tests did not run the function this time |
| `unjudged` | only tests that were failing before the change ran it |

A function that only a test marked `#[should_panic]` runs survives, since any panic satisfies that test; write
`#[should_panic(expected = "...")]` to have it notice. The command ends with 1 when a mutant survived and with 0 when none
did. `--only shop::orders` takes the functions whose name begins so, `--workers 3` tries three at once, and `--timeout 20`
counts tests that have not ended after 20 seconds as noticing.

Measured on `textwrap`, a public library: its 45 tested functions were tried in 0.8 s, and its tests noticed the 45.

## A rule, checked on many inputs

A test can say what is true of every input, and have the inputs made for it: the crate
[testoor-inputs](../testoor-inputs/README.md) does it, in any project, with or without this tool. Here such a test is one claim, and
the record keeps how many inputs held and the simplest one that fails.

## How it works

The tool copies your Rust sources to `target/testoor`, puts a mark at the start of each function of the copy, and has
cargo compile that copy in the place of the sources. A mark says once, the first time its function runs on any thread,
that it ran. The manifests, the build scripts and the files that your tests read stay where they are, and a path that a
test prints is your own file's.

A function's name in the record and in the graph is its path: `shop::orders::total`, `shop::price::Price::add@Add` for
a method that a trait asks for. The graph is made from the names written in the sources, so a name that may be two
functions is a call to both. A function written by a macro is in no graph: a change to the macro selects every tour.

`cargo test` also runs the examples of your documentation. This tool runs the tests of the library, of the programs and of
`tests/`, and `manifest` says how many examples it leaves out: `cargo test --doc` runs them.

## The check

`cargo test` runs the tool on `example/`, a small shop, and on `check_cases/`: a `no_std` library, a program with its
own memory allocator, files included in the source, functions written by a macro, and each way a test can end.
`mutate_case/` holds each case that `mutate` tells apart, and `untested_case/` each reason that `untested` gives. The check needs
the `testoor` program on the `PATH`, or named by the variable `TESTOOR`.

MIT, as Testoor is.
