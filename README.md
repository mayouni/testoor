# Testoor

*Testing for Refinement-Oriented Programming: every program a graph, every test a tour.*

Testoor is a testing framework for software that people and AI agents write together. It sees a program as a
**graph**: each function is a point, and each call from one function to another is a line between two points. When a
test runs, the functions it passes through form its **tour** of the graph. From the tours, Testoor answers four
questions about a program, including one that an AI wrote:

| Question | How Testoor answers |
|---|---|
| Which functions did each test run? | each tour, recorded in the run's logbook |
| Which functions does no test reach? | the functions that no tour passes through |
| Which tests should run again after a change? | `testoor impact`: the tests that ran the changed function, from the record of a run |
| How strong is the evidence for each function? | a grade on a ladder of six, from *named* (no test ran it) to *proved* |

Testoor is one native program, and tests in any language talk to it by printing a few short lines. It comes from
Softanza, and it does the most with programs written in Haro, Softanza's programming language: there it reads the
program itself, tries small changes to see whether the tests notice them, and gives the highest grades.

The name comes from Testour, a village in the north of Tunisia. The clock of its Great Mosque turns the other way
round and tells the right time.

**See it on its site: [mayouni.github.io/testoor-site](https://mayouni.github.io/testoor-site/)**, where you can click a small
program's functions and see which tests to run.

## Install

Testoor is one program, with nothing else to install. Download the file for your system from the
[latest release](https://github.com/mayouni/testoor/releases/latest), unpack it, and put `testoor` on your `PATH`.

| System | File |
|---|---|
| Windows, x86-64 | `testoor-3.7.1-x86_64-windows.zip` |
| Linux, x86-64 | `testoor-3.7.1-x86_64-linux.tar.gz` |
| Linux, ARM 64-bit | `testoor-3.7.1-aarch64-linux.tar.gz` |
| macOS, Apple silicon | `testoor-3.7.1-aarch64-macos.tar.gz` |
| macOS, Intel | `testoor-3.7.1-x86_64-macos.tar.gz` |

On Linux or macOS, in a terminal (the Linux programs are static, so they run on any distribution):

```
curl -LO https://github.com/mayouni/testoor/releases/download/v3.7.1/testoor-3.7.1-x86_64-linux.tar.gz
tar xzf testoor-3.7.1-x86_64-linux.tar.gz
mv testoor-3.7.1-x86_64-linux/testoor ~/.local/bin/
testoor version
```

On macOS, a file downloaded with `curl` runs as it is; one downloaded with a browser runs after
`xattr -d com.apple.quarantine testoor`.

On Windows, in PowerShell:

```
Invoke-WebRequest https://github.com/mayouni/testoor/releases/download/v3.7.1/testoor-3.7.1-x86_64-windows.zip -OutFile testoor.zip
Expand-Archive testoor.zip -DestinationPath .
.\testoor-3.7.1-x86_64-windows\testoor.exe version
```

Each release carries `SHA256SUMS`, the SHA-256 of every file; `sha256sum -c SHA256SUMS --ignore-missing` checks
the files you downloaded.

## Build from the source

You need [Zig 0.15.2](https://ziglang.org/download/).

```
git clone https://github.com/mayouni/testoor
cd testoor
zig build
zig-out/bin/testoor version
```

`zig build` writes the program to `zig-out/bin/testoor`, and `testoor version` prints
`testoor 3.7.1 (protocol 2; the Zig core)`. `zig build test` runs the core's 215 tests, including every golden case,
each compared byte for byte.

## A first run, on a program in Python

A test talks to Testoor by printing short lines. The first test of the book's example `shop-python` prints these:

```
[testoor plan 1]
[testoor stop Three prices]
[testoor node average]
[testoor node total]
[testoor ok their average is 6]
```

`plan 1` says that the test will make one claim, `stop` opens a step and gives it a title, each `node` line names a
function that the test ran, and `ok` reports a claim that held (`fail` reports one that did not). A small tool of the
program's language prints the graph, one line for each function and each call. The example holds both, in 116
lines of Python. With `testoor` on your `PATH`:

```
git clone https://github.com/mayouni/testoor-book
cd testoor-book/examples
(cd shop-python && python graph_lines.py shop.py) > shop.lines.txt
testoor graph --lines shop.lines.txt --out shop.graph.json
testoor run shop-python/manifest.json --graph shop.graph.json --ladder --prose
```

On a system where Python's command is `python3` (most of Linux, and macOS), write `python3` in the third
command and in the two `argv` of `shop-python/manifest.json`.

The last command runs the two tests that the manifest lists and prints:

```
KEPT        shop-python/average_test.py  1 stops: 1 kept  (0.05 s)
KEPT        shop-python/largest_test.py  1 stops: 1 kept  (0.05 s)
owned 2 tours, run 2 (two figures, never summed)
  claims: 2 kept, 0 diverged, 0 unreached, 0 unjudged
  graph: 4 owned, 0 mentioned, 3 reached (three figures, never summed)
  ladder: 3 exemplified, 0 observed, 1 named, of 4 owned
```

Both tests kept their claims. Three of the program's four functions were run by a test that kept its claims, so
they are *exemplified*; the fourth, `receipt`, is run by no test, so it stays *named*.

## A suite of pytest tests

[`python/`](python/README.md) holds **pytest-testoor**, a pytest plugin that runs an existing suite as
Testoor's tours, with no test changed: each test file a tour, each test a claim, and every function of the
program that the tour reaches, on every thread, recorded by its module and name. With it comes a tool that writes
the program's graph, for the grades and for choosing the tests that a change concerns.

```
pip install "git+https://github.com/mayouni/testoor#subdirectory=python"
python -m pytest_testoor manifest tests > tours.json
testoor run tours.json --prose --values
```

## A Rust project

[`rust/cargo-testoor/`](rust/cargo-testoor/README.md) holds **cargo-testoor**, which does the same for `cargo test`:
each module of tests a tour, each test a claim, every function that a tour runs recorded, and the program's graph.

```
cargo install --git https://github.com/mayouni/testoor cargo-testoor
cargo testoor manifest --out tours.json
testoor run tours.json --prose --values
```

It needs Testoor 3.7 or later.

## The main commands

`testoor` with no argument prints every command and its options.

| Command | What it does |
|---|---|
| `testoor run MANIFEST.json` | starts each test that the manifest lists and judges the lines it prints |
| `testoor graph --lines LINES.txt` | turns a language tool's lines into Testoor's graph |
| `testoor recall LOGBOOK.json --graph GRAPH.json` | checks the graph against what the tests ran |
| `testoor impact GRAPH.json --diff FILE --logbook RUN.json` | chooses the tests to run after a change, by what each one ran |
| `testoor report LOGBOOK.json --graph GRAPH.json` | writes one page about a run, for those who decide |
| `testoor map LOGBOOK.json --graph GRAPH.json` | draws the graph's files, coloured by what their tests found |
| `testoor walk FOLDER` | runs every Haro test of a folder as tours |
| `testoor mutants`, `testoor mutate` | makes small changes to a Haro program and records the tests that catch each one |
| `testoor gate` | keeps or refuses a change to a Haro program on the evidence of its tests |

## What is in this repository

| Folder | What it holds |
|---|---|
| `src/` | the core and the program, in Zig: the judge, the logbook, the graph, the tours, impact, the grades |
| `golden/` | the golden cases: inputs and the exact output the core must give for each |
| `haro/` | Testoor's classes for programs written in Haro |
| `doc/` | the protocol (`TESTOOR_PROTOCOL_3.md` is the current one), the ladder of grades, and the design |
| `study/` | studies of Testoor on Haro's own tests |
| `rust/` | cargo-testoor, the command that runs a Rust project's tests as tours, with its example and its check |
| `python/` | pytest-testoor, the plugin that runs a pytest suite as tours, with its example and its check |

## The book

*Testoor: Testing for Refinement-Oriented Programming*, by Mansour Ayouni, teaches the framework from its seven
principles, with every command run as printed. Read it at
[mayouni.github.io/ayouni/books/testoor](https://mayouni.github.io/ayouni/books/testoor/en/); its sources and
examples are in [mayouni/testoor-book](https://github.com/mayouni/testoor-book). Chapters 48 to 51 use Testoor on a
program in Python.

## History

Testoor was built inside [Softanza's library](https://github.com/mayouni/stzlib), whose tests it was first made to
read, from 5 October 2026. This repository carries that history: 127 commits with their authors, dates and messages.
`doc/STZLIB_COMMIT_MAP.txt` pairs each commit with the stzlib commit it was taken from, so that a commit id cited in
a message or in the book can be found here.

## Licence

MIT. See [LICENSE](LICENSE).
