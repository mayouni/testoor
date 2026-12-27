//! cargo-testoor: a Rust project's tests, run as Testoor's tours.
//!
//!     cargo testoor manifest --out tours.json      build the tests, and write one tour for each group of them
//!     cargo testoor graph --out program.lines.txt  the program's functions and calls, for `testoor graph --lines`
//!     testoor run tours.json --json                run the tours
//!     cargo testoor untested run.json              the functions that no test ran, and why
//!     cargo testoor mutate run.json ...            stop each function that the tests ran, and see whether one notices
//!
//! The project's own files are never changed. The tests are built from a copy of its Rust sources, kept in
//! `target/testoor`, in which each function begins with a mark that says, the first time it runs, that it ran; `cargo`
//! compiles that copy in the place of the sources (`RUSTC_WORKSPACE_WRAPPER`), and everything else, the manifests, the
//! build scripts, the files that a test reads, stays where it is.

mod build;
mod graph;
mod mutate;
mod source;
mod tour;
mod untested;

use std::path::PathBuf;
use std::process::exit;

pub const USAGE: &str = "usage: cargo testoor manifest [TOUR ...] [--out FILE] [--by NAME] [--topic T] [-- CARGO ARGS]
       cargo testoor graph [--out FILE] [-- CARGO ARGS]
       cargo testoor untested RUN.json [--out FILE] [-- CARGO ARGS]
       cargo testoor mutate RUN.json --graph GRAPH.json --manifest TOURS.json [--out FILE] [--only PREFIX]
                            [--workers N] [--timeout SECONDS]
       cargo testoor version

  manifest  builds the tests from the marked copy and writes a Testoor manifest: one tour for each module of
            unit tests and for each file of tests/; TOUR ... keeps those tours only
  graph     writes the program's functions and calls, for `testoor graph --lines FILE`
  untested  lists the functions that no test ran, those that no test names first
  mutate    stops each function that the run reached, one at a time, and says which ones no test notices
  CARGO ARGS  are given to `cargo metadata` or `cargo test`, such as --features x, -p name, --release\n";

pub fn fail(why: impl std::fmt::Display) -> ! {
    eprintln!("cargo testoor: {why}");
    exit(2)
}

pub struct Args {
    pub words: Vec<String>,
    pub out: Option<PathBuf>,
    pub by: String,
    pub topic: Option<String>,
    pub cargo: Vec<String>,
    pub graph: Option<String>,
    pub manifest: Option<String>,
    pub only: String,
    pub workers: usize,
    pub timeout: f64,
}

fn args(given: &[String]) -> Args {
    let mut a = Args { words: vec![], out: None, by: "cargo-testoor".into(), topic: None, cargo: vec![], graph: None, manifest: None, only: String::new(), workers: 2, timeout: 60.0 };
    let mut it = given.iter();
    while let Some(x) = it.next() {
        let mut value = || it.next().cloned().unwrap_or_else(|| fail(format!("{x} needs a value\n{USAGE}")));
        match x.as_str() {
            "--out" => a.out = Some(value().into()),
            "--by" => a.by = value(),
            "--topic" => a.topic = Some(value()),
            "--graph" => a.graph = Some(value()),
            "--manifest" => a.manifest = Some(value()),
            "--only" => a.only = value(),
            "--workers" => a.workers = value().parse().unwrap_or_else(|_| fail("--workers needs a number")),
            "--timeout" => a.timeout = value().parse().ok().filter(|t| *t > 0.0 && *t < 1e6).unwrap_or_else(|| fail("--timeout needs a number of seconds")),
            "--" => {
                a.cargo = it.cloned().collect();
                break;
            }
            w if w.starts_with('-') => fail(format!("no such option: {w}\n{USAGE}")),
            w => a.words.push(w.into()),
        }
    }
    a
}

pub fn write_out(out: &Option<PathBuf>, text: &str) {
    match out {
        Some(p) => std::fs::write(p, text).unwrap_or_else(|e| fail(format!("cannot write {}: {e}", p.display()))),
        None => print!("{text}"),
    }
}

fn main() {
    let mut argv: Vec<String> = std::env::args().skip(1).collect();
    // cargo starts this program in the place of rustc for the project's own crates
    if std::env::var_os(build::SHADOW).is_some() && std::env::var_os(build::WRAPPING).is_some() {
        exit(build::as_rustc(&argv));
    }
    if argv.first().map(String::as_str) == Some("testoor") {
        argv.remove(0); // `cargo testoor ...` gives the name of the command first
    }
    let command = argv.first().cloned().unwrap_or_default();
    let rest = if argv.is_empty() { &[][..] } else { &argv[1..] };
    match command.as_str() {
        "manifest" => build::manifest(&args(rest)),
        "graph" => {
            let a = args(rest);
            let project = source::read(&build::metadata(&a.cargo));
            write_out(&a.out, &graph::lines(&project));
            eprintln!(
                "cargo testoor: {} files, {} functions, {} tests in them",
                project.files.len(),
                project.funcs.iter().filter(|f| !f.test).count(),
                project.funcs.iter().filter(|f| f.test).count()
            );
        }
        "untested" => untested::run(&args(rest)),
        "mutate" => exit(mutate::run(&args(rest))),
        "tour" => exit(tour::run(rest)),
        "version" | "--version" | "-V" => println!("cargo-testoor {}", env!("CARGO_PKG_VERSION")),
        _ => {
            eprint!("{USAGE}");
            exit(2)
        }
    }
}
