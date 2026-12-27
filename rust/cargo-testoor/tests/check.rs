//! The check of cargo-testoor, with the `testoor` program (3.7 or later) named by TESTOOR, or on the PATH.
//! `example/` is a shop as a reader would write it; `check_cases/` holds forms of Rust and of endings.

use serde_json::Value;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

fn testoor() -> String {
    std::env::var("TESTOOR").unwrap_or_else(|_| "testoor".into())
}

fn run(dir: &Path, program: &str, args: &[&str]) -> (Output, String) {
    let o = Command::new(program).args(args).current_dir(dir).env_remove("CARGO_TARGET_DIR").output().unwrap_or_else(|e| panic!("{program}: {e}"));
    let text = String::from_utf8_lossy(&o.stdout).into_owned();
    (o, text)
}

/// a copy of a project in a folder of its own, its tours recorded
struct Recorded {
    dir: PathBuf,
    log: Value,
    exit: i32,
}

fn recorded(name: &str) -> Recorded {
    let from = Path::new(env!("CARGO_MANIFEST_DIR")).join(name);
    let dir = Path::new(env!("CARGO_TARGET_TMPDIR")).join(name);
    let _ = std::fs::remove_dir_all(dir.join("src"));
    copy(&from, &dir);
    // a case that uses the crate beside this one finds it from its copy too
    let toml = std::fs::read_to_string(dir.join("Cargo.toml")).unwrap();
    let inputs = Path::new(env!("CARGO_MANIFEST_DIR")).join("../testoor-inputs").display().to_string().replace('\\', "/");
    std::fs::write(dir.join("Cargo.toml"), toml.replace("../../testoor-inputs", &inputs)).unwrap();
    let me = env!("CARGO_BIN_EXE_cargo-testoor");
    let (o, _) = run(&dir, me, &["testoor", "manifest", "--out", "tours.json", "--", "--offline"]);
    let said = String::from_utf8_lossy(&o.stderr).into_owned();
    assert!(o.status.success(), "{said}");
    // the examples of the documentation, which cargo runs and the tours leave out, are said when there are some
    assert_eq!(said.contains("holds 4 example(s)"), name == "rules_case", "{said}");
    assert_eq!(said.contains("example(s)"), name == "rules_case", "{said}");
    graph(&dir);
    let (o, text) = run(&dir, &testoor(), &["run", "tours.json", "--json", "--values", "--ladder", "--graph", "g.json"]);
    std::fs::write(dir.join("run.json"), &text).unwrap();
    Recorded { dir, log: serde_json::from_str(&text).unwrap(), exit: o.status.code().unwrap() }
}

fn copy(from: &Path, to: &Path) {
    std::fs::create_dir_all(to).unwrap();
    for e in std::fs::read_dir(from).unwrap().map(Result::unwrap).filter(|e| e.file_name() != "target") {
        let to = to.join(e.file_name());
        if e.path().is_dir() { copy(&e.path(), &to) } else { std::fs::copy(e.path(), to).map(|_| ()).unwrap() }
    }
}

fn graph(dir: &Path) {
    let (o, _) = run(dir, env!("CARGO_BIN_EXE_cargo-testoor"), &["graph", "--out", "l.txt", "--", "--offline"]);
    assert!(o.status.success());
    let (o, _) = run(dir, &testoor(), &["graph", "--lines", "l.txt", "--out", "g.json"]);
    let said = String::from_utf8_lossy(&o.stderr);
    assert!(said.contains("complete: the tool"), "{said}");
}

impl Recorded {
    fn tour(&self, file: &str) -> &Value {
        self.log["tours"].as_array().unwrap().iter().find(|t| t["file"] == file).unwrap_or_else(|| panic!("no tour {file}"))
    }
    fn ran(&self, file: &str) -> Vec<String> {
        self.tour(file)["nodes"].as_array().into_iter().flatten().map(|n| n["id"].as_str().unwrap().to_string()).collect()
    }
    fn claim(&self, file: &str, name: &str) -> Value {
        let stops = self.tour(file)["stops"].as_array().unwrap();
        stops.iter().flat_map(|s| s["claims"].as_array().unwrap()).find(|c| c["claim"] == name).cloned().unwrap_or(Value::Null)
    }
    /// changes the project, one text for another, and gives the tours that Testoor selects
    fn after(&self, file: &str, old: &str, new: &str) -> Vec<String> {
        let path = self.dir.join(file);
        let was = std::fs::read_to_string(&path).unwrap().replace("\r\n", "\n");
        assert_eq!(was.matches(old).count(), 1, "{file}: {old}");
        let now = was.replace(old, new);
        std::fs::write(&path, &now).unwrap();
        graph(&self.dir);
        std::fs::write(&path, &was).unwrap();
        // the diff of the two texts: the lines before and after the change that differ
        let (a, b): (Vec<&str>, Vec<&str>) = (was.lines().collect(), now.lines().collect());
        let start = a.iter().zip(&b).take_while(|(x, y)| x == y).count();
        let end = a.iter().rev().zip(b.iter().rev()).take_while(|(x, y)| x == y).count().min(a.len().min(b.len()) - start);
        let (x, y) = (&a[start..a.len() - end], &b[start..b.len() - end]);
        let at = |n: usize, s: usize| if n == 0 { s } else { s + 1 };
        let mut d = format!("diff --git a/{file} b/{file}\n--- a/{file}\n+++ b/{file}\n@@ -{},{} +{},{} @@\n", at(x.len(), start), x.len(), at(y.len(), start), y.len());
        x.iter().for_each(|l| d += &format!("-{l}\n"));
        y.iter().for_each(|l| d += &format!("+{l}\n"));
        std::fs::write(self.dir.join("c.diff"), d).unwrap();
        let (o, text) = run(&self.dir, &testoor(), &["impact", "g.json", "--diff", "c.diff", "--logbook", "run.json", "--repo", ".", "--list"]);
        assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
        text.lines().map(str::to_string).collect()
    }
}

#[test]
fn the_shop() {
    let r = recorded("example");
    assert_eq!(r.exit, 0);
    let files: Vec<_> = r.log["tours"].as_array().unwrap().iter().map(|t| t["file"].as_str().unwrap()).collect();
    assert_eq!(files, ["shop::orders::tests", "shop::price::tests", "tests/web.rs"]);
    assert!(files.iter().all(|f| r.tour(f)["watched"] == true), "each record is whole");
    assert_eq!(r.tour("tests/web.rs")["unjudged"], 1, "the ignored test is a claim that could not be judged");
    let web = r.ran("tests/web.rs");
    for f in ["shop::routes::post_order", "shop::routes::estimate", "shop::orders::estimate", "shop::orders::total", "shop::price::Price::add@Add"] {
        assert!(web.contains(&f.to_string()), "{f} ran, on another thread: {web:?}");
    }
    assert_eq!(r.log["ladder"]["owned"], 8, "a test is no function of the program: {}", r.log["ladder"]);

    let orders = "shop::orders::tests";
    let every = ["shop::orders::tests", "shop::price::tests", "tests/web.rs"];
    assert_eq!(r.after("src/orders.rs", "10 + 2 * items", "11 + 2 * items"), ["tests/web.rs"]);
    assert_eq!(r.after("src/orders.rs", "if *v > best", "if *v >= best"), [orders]);
    assert_eq!(r.after("src/orders.rs", "\"total: {}\"", "\"sum: {}\""), [""; 0], "no test runs receipt");
    assert_eq!(r.after("src/price.rs", "{} TND", "{} DT"), ["shop::price::tests"]);
    assert_eq!(r.after("src/orders.rs", "usize = 5", "usize = 1"), every, "a constant concerns every test");
    assert_eq!(r.after("src/orders.rs", "Price(4), Price(10)]), Price(14)", "Price(4)]), Price(4)"), [orders], "a test changed");
    assert_eq!(r.after("src/orders.rs", "    #[test]\n    fn the_l", "    #[test]\n    fn more() {}\n\n    #[test]\n    fn the_l"), [orders], "a test added");
    assert_eq!(r.after("tests/web.rs", "14 + 11", "25"), ["tests/web.rs"]);
    assert_eq!(r.after("src/routes.rs", "use crate::orders;", "use crate::orders;\nuse std::fmt as _;"), ["tests/web.rs"], "a private use concerns its file");
    assert_eq!(r.after("src/price.rs", "    fn add(", "    #[inline]\n    fn add("), [orders, "tests/web.rs"]);
    assert_eq!(r.after("Cargo.toml", "0.1.0", "0.2.0"), every);
}

#[test]
fn forms_and_endings() {
    let r = recorded("check_cases");
    assert_eq!(r.exit, 1);
    let end = |n: &str| r.claim("tests/ends.rs", n);
    assert_eq!((&r.tour("tests/ends.rs")["end"], &r.tour("tests/ends.rs")["watched"]), (&"finished".into(), &true.into()), "a failed test is a claim, not a broken tour");
    for (n, state) in [("passes", "kept"), ("panics_as_said", "kept"), ("runs_in_its_own_folder", "kept"), ("compares_false", "diverged"), ("panics", "diverged"), ("returns_an_error", "diverged"), ("said_to_panic_and_does_not", "diverged")] {
        assert_eq!(end(n)["state"], state, "{n}: {}", end(n));
    }
    assert_eq!(end("left_out"), Value::Null);
    assert_eq!(end("compares_false")["got"], "assertion `left == right` failed: what it says (left: \"nested\", right: \"other\")");
    assert!(end("panics")["got"].as_str().unwrap().starts_with("index out of bounds"));
    assert_eq!(end("returns_an_error")["got"], "Error: \"no way\"");
    assert_eq!(end("said_to_panic_and_does_not")["expected"], "the test to panic, as its author marked it");

    let early = r.tour("tests/early.rs");
    assert_eq!((&early["end"], &early["watched"]), (&"broke".into(), &Value::Null), "a program that ends before its tests is a broken tour");
    assert_eq!(r.tour("tests/allocator.rs")["state"], "kept");
    let ran = r.ran("tests/allocator.rs");
    for f in ["cases::Speak::speak", "cases::Cat::name@Speak", "cases::Dog::speak@Speak", "cases::outer", "cases::all"] {
        assert!(ran.contains(&f.to_string()), "{f}: {ran:?}");
    }
    assert_eq!(r.tour("tests/whole.rs")["state"], "kept", "a test program with no runner of Rust's own");
    let here = if cfg!(windows) { "cases::here" } else { "cases::here#cfg(not(windows))" };
    assert_eq!(r.ran("tests/whole.rs"), [here]);
    let n = r.log["tours"].as_array().unwrap().len();
    assert_eq!(r.after("src/lib.rs", "            7", "            8").len(), n, "a function that a macro writes");
    assert_eq!(r.after("src/lib.rs", "    n + 1", "    n + 2").len(), n, "a const fn, which the build may work out");
    assert!(r.after("src/lib.rs", "\"nested\"", "\"n\"").contains(&"tests/allocator.rs".to_string()), "a function inside another is the other's");
}

/// `mutate`: its exit code, what it printed, and the state of each function
fn mutants(r: &Recorded, more: &[&str]) -> (i32, String, Vec<(String, String)>) {
    let mut args = vec!["testoor", "mutate", "run.json", "--graph", "g.json", "--manifest", "tours.json", "--out", "m.json"];
    args.extend(more);
    let (o, said) = run(&r.dir, env!("CARGO_BIN_EXE_cargo-testoor"), &args);
    let record: Value = serde_json::from_slice(&std::fs::read(r.dir.join("m.json")).unwrap()).unwrap();
    let states = record["mutants"].as_array().unwrap().iter().map(|m| (m["id"].as_str().unwrap().to_string(), m["state"].as_str().unwrap().to_string())).collect();
    (o.status.code().unwrap(), said, states)
}

#[test]
fn would_the_tests_notice() {
    let r = recorded("mutate_case");
    let (exit, said, mut got) = mutants(&r, &["--timeout", "4"]);
    got.sort();
    let want = [
        ("kit::Held::drop@Drop", "killed"),
        ("kit::beside_failing", "killed"),
        ("kit::checked", "killed"),
        ("kit::in_a_whole_program", "killed"),
        ("kit::on_a_thread", "survived"),
        ("kit::only_in_failing", "unjudged"),
        ("kit::ran_only", "survived"),
        ("kit::refuses", "survived"),
        ("kit::says_it_is_done", "killed"),
        ("kit::sum", "killed"),
    ];
    assert_eq!(got.iter().map(|x| (x.0.as_str(), x.1.as_str())).collect::<Vec<_>>(), want, "{said}");
    assert_eq!(exit, 1, "a mutant survived");
    assert!(said.contains("kit::says_it_is_done") && said.contains("(the tests did not end in 4 s)"), "{said}");
    let (exit, _, got) = mutants(&r, &["--only", "kit::checked"]);
    assert_eq!((exit, got.len()), (0, 1), "only the functions asked for, and none survived");

    // the shop, whose tests notice every function that they run
    let r = recorded("example");
    let (exit, said, got) = mutants(&r, &[]);
    assert_eq!((exit, got.iter().filter(|x| x.1 == "killed").count()), (0, got.len()), "{said}");
    assert!(got.len() >= 7, "{said}");

    // programs built without the stop: the command says so, and gives no verdict
    let text = std::fs::read_to_string(r.dir.join("run.json")).unwrap().replace("shop::", "shoq::");
    std::fs::write(r.dir.join("run.json"), text).unwrap();
    let graph = std::fs::read_to_string(r.dir.join("g.json")).unwrap().replace("shop::", "shoq::");
    std::fs::write(r.dir.join("g.json"), graph).unwrap();
    let tours = std::fs::read_to_string(r.dir.join("tours.json")).unwrap().replace("\"file\": \"shop::", "\"file\": \"shoq::");
    std::fs::write(r.dir.join("tours.json"), tours).unwrap();
    let (exit, _, got) = mutants(&r, &[]);
    assert!(exit == 2 && got.iter().all(|x| x.1 == "unreached"), "{got:?}");
}

#[test]
fn rules_checked_on_many_inputs() {
    let r = recorded("rules_case");
    assert_eq!(r.exit, 1);
    let tour = r.tour("money::tests");
    assert_eq!((&tour["kept"], &tour["diverged"], &tour["unjudged"]), (&5.into(), &1.into(), &0.into()), "one claim for each test: {tour}");
    let rules = tour["properties"].as_array().unwrap();
    let rule = |id: &str| rules.iter().find(|p| p["id"] == id).cloned().unwrap_or(Value::Null);
    assert_eq!(rules.len(), 3, "a test with two rules, and one that must panic, keep their own claim: {rules:?}");
    let joins = serde_json::json!({"id": "joins", "nodes": ["money::join"], "domain": "a text 0..3 of mixed; b text 0..3 of mixed", "seed": 5, "tried": 100, "exhaustive": false, "held": true});
    assert_eq!(rule("joins"), joins);
    assert_eq!((&rule("a_half_is_no_more")["exhaustive"], &rule("a_half_is_no_more")["of"]), (&true.into(), &51.into()));
    assert_eq!((&rule("adds_up")["counterexample"], &rule("adds_up")["shrinks"]), (&serde_json::json!({"xs": [-3]}), &5.into()), "as Python finds");
    let claim = r.claim("money::tests", "property adds_up");
    assert!(claim["got"].as_str().unwrap().starts_with("assertion `left == right` failed (left: -4, right: -3)"), "{claim}");
    let grade = |f: &str| r.log["ladder"]["nodes"].as_array().unwrap().iter().find(|n| n["id"] == f).unwrap()["grade"].clone();
    // the tour has a false claim, and so no function of it stands higher than observed
    assert_eq!(grade("money::join"), "observed");

    // without the false rule, each function takes the grade that its rule earns
    let lib = r.dir.join("src/lib.rs");
    std::fs::write(&lib, std::fs::read_to_string(&lib).unwrap().replace("x.div_euclid(2) * 2", "x + 0")).unwrap();
    let me = env!("CARGO_BIN_EXE_cargo-testoor");
    let (o, _) = run(&r.dir, me, &["testoor", "manifest", "--out", "tours.json", "--", "--offline"]);
    assert!(o.status.success());
    graph(&r.dir);
    let (o, text) = run(&r.dir, &testoor(), &["run", "tours.json", "--json", "--ladder", "--graph", "g.json"]);
    std::fs::write(r.dir.join("run.json"), &text).unwrap();
    let log: Value = serde_json::from_str(&text).unwrap();
    let grade = |f: &str| log["ladder"]["nodes"].as_array().unwrap().iter().find(|n| n["id"] == f).unwrap()["grade"].clone();
    assert_eq!(o.status.code(), Some(0));
    assert_eq!((grade("money::join"), grade("money::halve"), grade("money::plain")), ("generalised".into(), "exhausted".into(), "exemplified".into()));
    let (exit, said, got) = mutants(&r, &[]);
    assert_eq!((exit, got.len()), (0, 4), "a rule notices a function that stops: {said}");
}

#[test]
fn the_functions_that_no_test_ran() {
    let r = recorded("untested_case");
    assert_eq!(r.exit, 0);
    let me = env!("CARGO_BIN_EXE_cargo-testoor");
    let (o, said) = run(&r.dir, me, &["testoor", "untested", "run.json", "--out", "u.json", "--", "--offline"]);
    assert!(o.status.success(), "{}", String::from_utf8_lossy(&o.stderr));
    let u: Value = serde_json::from_slice(&std::fs::read(r.dir.join("u.json")).unwrap()).unwrap();
    let got: Vec<(&str, &str)> = u["nodes"].as_array().unwrap().iter().map(|n| (n["id"].as_str().unwrap(), n["why"].as_str().unwrap())).collect();
    // the form of `system` that this build does not hold, and the one that it does
    let forms = ["kit::system", "kit::system#cfg(not(windows))"];
    let (other, used) = if cfg!(windows) { (forms[1], forms[0]) } else { (forms[0], forms[1]) };
    let want = [
        ("kit::no_test_names_it", "no test names it"),
        ("kit::Whole::one", "no test names it"),
        ("kit::Whole::two", "no test names it"),
        ("kit::Part::name", "no test names it"),
        ("kit::more::super::Part::three", "no test names it"),
        ("kit::more::super::Part::four", "no test names it"),
        ("kit::named_not_run", "a test names it, and does not run it"),
        ("kit::Part::fmt@std::fmt::Display", "a test names it, and does not run it"),
        ("kit::for_a_test_left_out", "a test left out here names it"),
        (other, "a form for another build"),
        ("show::main", "in an example or a program that no test starts"),
    ];
    assert_eq!(got, want, "{said}");
    assert_eq!(u["classes"], serde_json::json!(["kit::Whole"]));
    assert!(said.lines().nth(1).unwrap().ends_with("no test runs at all: kit::Whole (2 methods)"), "{said}");
    assert!(said.contains(&format!("(this build uses {used})")) && said.contains("::left_out)"), "{said}");
    // the record of another project is refused
    std::fs::write(r.dir.join("run.json"), "{\"tours\":[]}").unwrap();
    assert_eq!(run(&r.dir, me, &["testoor", "untested", "run.json", "--", "--offline"]).0.status.code(), Some(2));
}
