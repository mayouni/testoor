# Testoor: rules for whoever works here

*This repository is PUBLIC. Central installs the estate's block at the top of this file; until it does, the
estate's rules are those of `protocol/CLAUDE-BLOCK.md` in Central's repository, and the real paths of this machine
are in `.central/PATHS.local.md`, which is never published.*

## What this repository is

Testoor's own repository: the core and the program (`src/`, Zig 0.15.2), the golden cases (`golden/`), Testoor's
classes for Haro (`haro/`), the protocol and the design (`doc/`), and the studies (`study/`). It was taken out of
stzlib on 2026-12-21 at stzlib `5c7b290f2`, with its 127 commits (`git filter-repo`; `doc/STZLIB_COMMIT_MAP.txt`),
on the Principal's word that day (`TESTOOR-OWNREPO-01`). Every file was byte-identical to stzlib's at that commit.

- **This repository is the source of Testoor's core from 2026-12-21.** stzlib's copy (`libraries/stzlib/engine/src/
  testoor*.zig`, `libraries/stzlib/base/testoor/`) stays in place, unchanged, until its retirement is agreed with
  Central and the stzlib-rust desk (whose Rust twin is guarded against the Zig core). A fix made here before then is
  named in the outbox, so that stzlib's copy is not silently behind.
- **Five files stayed in stzlib**: `testoor.ring`, `golden_update.ring`, `rnxc_tree.ps1`, `ring_bridge_testoor.zig`
  and `stz_testoor_entry.zig` (the old runtime's face and bridge). Nothing here imports them.
- **The desk is `stzlib-testoor`** (its mailbox in Central's `mailbox/`), until Central names a desk for this id.
- The book is `mayouni/testoor-book`; its chapter 9 builds Testoor from stzlib at `cf63db163`, which still resolves.

## Build and the fast path

```
zig build              # zig-out/bin/testoor, about 11 s cold
zig build test         # 221 tests, every golden case byte for byte, about 20 s
```

Run a build under the estate's memory cap (`jobcap.py`, in stzlib's `engine/tools/`). Measured 2026-12-21: peak
committed 2,167 MB.

## The pytest plugin (`python/`)

`python/pytest_testoor.py` is one file, with no dependency but pytest; `python/testoor_graph.py` is the graph tool,
with none but Python, checked by `python python/check_graph.py` (88 checks, 1 s). The plugin's check is
`python python/check.py`: 64 checks, `example/` and `check_cases/` run as tours by the `testoor` program, with the `sys.monitoring` watcher
and the `sys.setprofile` one, about 11 s. `python/check_mutate.py` holds the command `mutate`: 21 checks, about 17 s. `python/check_inputs.py` holds the rules of
`testoor_inputs.py`: 30 checks, about 8 s. `python/check_untested.py`: 20 checks, about 6 s. `python/check_done.py` holds `testoor done`: 55 checks, about 90 s; run it under `jobcap`; it needs the core of this repository (`TESTOOR`). A test environment with pytest 9.1.1 is named in `.central/PATHS.local.md`
(machine-local, never in this repository). A change to the plugin runs the check before its commit.

## The Rust tool (`rust/cargo-testoor/`)

A crate of its own, with four direct dependencies (`Cargo.lock` is kept). Its check is `cargo test` in that folder,
with `TESTOOR` naming a testoor 3.7 or later: 5 tests, about 12 s once built.
`rust/testoor-inputs/` is a crate with no dependency, the same rules for Rust's tests: `cargo test` there, 5 tests, 1 s. It, the
Python file and the core read one file of answers, `golden/protocol3/domains/cases.jsonl`: change none without the others. It marks functions in a copy of the sources that
`RUSTC_WORKSPACE_WRAPPER` gives to rustc; coverage by the compiler was tried first and set aside, since Rust for
`x86_64-pc-windows-gnu` comes without the profiler runtime.

## A release

1. Set `pub const version` in `build.zig` to the version `testoor version` prints, and commit.
2. From a clean checkout of that commit, `tools/release.sh`: `zig build release -j1` (five platforms, one at a
   time, about 5 minutes, peak about 1.4 GB), then one archive each and `dist/SHA256SUMS`.
3. Run what this machine can run: the Windows program here, the x86-64 Linux program in WSL (Ubuntu); the core's
   tests on Linux are `zig test src/testoor.zig -target x86_64-linux-musl -lc -OReleaseSafe --test-no-exec
   -femit-bin=zig-out/linux-tests/testoor-tests`, run in WSL with `TESTOOR_GOLDEN` set to `golden/`.
4. `git tag vX.Y.Z <commit>`, push the tag, `gh release create vX.Y.Z --verify-tag` with the notes and every file
   of `dist/`; download one file back and compare its SHA-256.

## Rules local to this repository

1. **A golden case is compared byte for byte.** `golden/.gitattributes` turns off line-ending conversion; never
   remove it. A change to a judged format updates its golden case in the same commit, and says so.
2. **Public text says what Testoor is and does** (README, release notes, the site): affirmative sentences, a term
   explained before it is used, no idiom, and the author's voice, never the agent's. No public text names the
   language the library was first written in.
3. **`git add` names its paths**, and the secret check runs over every staged file before each commit.
