//! Would the tests notice? Each function that the recorded tours ran stops with a panic, one function at a time, and the
//! tests that ran it are run again. The build is the one that `manifest` made: the mark at the start of each function
//! stops the function that the variable `TESTOOR_STOP` names, and leaves the file that `TESTOOR_STOPPED` names.

use crate::tour::Run;
use crate::{fail, write_out, Args};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::Duration;

struct Tour {
    run: Run,
    /// the tests that pass before any change; None for a test that is a whole program of its own
    tests: Option<Vec<String>>,
    /// can it notice anything: does something in it pass before any change?
    sound: bool,
    /// did something in it fail before any change?
    failing: bool,
}

fn read(path: &str) -> Value {
    let text = std::fs::read(path).unwrap_or_else(|e| fail(format!("cannot read {path}: {e}")));
    serde_json::from_slice(&text).unwrap_or_else(|e| fail(format!("{path}: {e}")))
}

fn each<'a>(v: &'a Value, k: &str) -> impl Iterator<Item = &'a Value> {
    v[k].as_array().into_iter().flatten()
}

fn text(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}

pub fn run(a: &Args) -> i32 {
    let [record] = &a.words[..] else { fail(format!("mutate needs one record of a run\n{}", crate::USAGE)) };
    let (Some(graph), Some(manifest)) = (&a.graph, &a.manifest) else { fail("mutate needs --graph GRAPH.json and --manifest TOURS.json") };
    let (record, graph, manifest) = (read(record), read(graph), read(manifest));
    let limit = Duration::from_secs_f64(a.timeout);

    let mut ran_by: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
    for t in each(&record, "tours") {
        for n in each(t, "nodes") {
            ran_by.entry(text(&n["id"])).or_default().push(text(&t["file"]));
        }
    }
    let mut owned: Vec<&Value> = each(&graph, "nodes").filter(|n| n["kind"] != "top" && ran_by.contains_key(text(&n["id"]))).collect();
    owned.sort_by_key(|n| (ran_by[text(&n["id"])].len(), text(&n["id"]).to_string()));
    let todo: Vec<&Value> = owned.iter().copied().filter(|n| text(&n["id"]).starts_with(&a.only)).collect();

    // the tours as they are, run once with nothing stopped
    let mut tours: BTreeMap<&str, Tour> = BTreeMap::new();
    for t in each(&manifest, "tours") {
        let file = text(&t["file"]);
        if !todo.iter().any(|n| ran_by[text(&n["id"])].contains(&file)) {
            continue;
        }
        let argv: Vec<String> = each(t, "argv").skip_while(|w| *w != "tour").skip(1).map(|w| text(w).to_string()).collect();
        let run = Run::new(&argv);
        let (tests, all) = match run.tests() {
            None => (None, 1),
            Some(names) => {
                let ends = run.passed(&names, &[], limit).unwrap_or_default();
                (Some(ends.iter().filter(|e| e.1 == Some(true)).map(|e| e.0.clone()).collect::<Vec<_>>()), names.len() - ends.iter().filter(|e| e.1.is_none()).count())
            }
        };
        // the tests that pass are run once more, without those that fail: a test may lean on another
        let sound = tests.as_ref().map_or(true, |t| !t.is_empty()) && !run.notices(&tests, &[], limit).0;
        let failing = !sound || tests.as_ref().is_some_and(|t| t.len() < all);
        tours.insert(file, Tour { run, tests, sound, failing });
    }

    let base = std::env::temp_dir().join(format!("cargo-testoor-mutate-{}", std::process::id()));
    std::fs::create_dir_all(&base).unwrap_or_else(|e| fail(e));
    let one = |n: &Value, worker: usize| -> Value {
        let id = text(&n["id"]);
        let files = &ran_by[id];
        let mark: PathBuf = base.join(worker.to_string());
        let env = [("TESTOOR_STOP".into(), format!("node {id}")), ("TESTOOR_STOPPED".into(), mark.display().to_string())];
        let used: Vec<&Tour> = files.iter().filter_map(|f| tours.get(f)).filter(|t| t.sound).collect();
        let mut why = String::new();
        let mut state = "unreached";
        for t in &used {
            let _ = std::fs::remove_file(&mark);
            let (noticed, late) = t.run.notices(&t.tests, &env, limit);
            if mark.exists() {
                state = if noticed { "killed" } else { "survived" };
                if noticed {
                    if late {
                        why = format!("the tests did not end in {} s", a.timeout);
                    }
                    break;
                }
            }
        }
        if state == "unreached" && files.iter().any(|f| tours.get(f).map_or(true, |t| t.failing)) {
            state = "unjudged";
            why = "only tests that were failing before the change ran it".into();
        }
        let mut row = json!({"id": id, "file": n["file"], "line": n["line"], "tours": files.len(), "state": state});
        if !why.is_empty() {
            row["why"] = why.into();
        }
        row
    };

    let next = AtomicUsize::new(0);
    let rows: Mutex<Vec<Value>> = Mutex::new(vec![]);
    std::thread::scope(|s| {
        for worker in 0..a.workers.max(1) {
            let (next, rows, todo, one) = (&next, &rows, &todo, &one);
            s.spawn(move || {
                while let Some(n) = todo.get(next.fetch_add(1, Ordering::Relaxed)) {
                    let row = one(n, worker);
                    let mut rows = rows.lock().unwrap();
                    rows.push(row);
                    let r = rows.last().unwrap();
                    let why = r["why"].as_str().map_or(String::new(), |w| format!(" ({w})"));
                    println!("testoor mutate: mutant {}/{} {} line {}: {}{why}", rows.len(), todo.len(), text(&r["id"]), r["line"], text(&r["state"]));
                }
            });
        }
    });
    let _ = std::fs::remove_dir_all(&base);

    let mut rows = rows.into_inner().unwrap();
    let states = ["survived", "unreached", "unjudged", "killed"];
    let place = |r: &Value| states.iter().position(|s| r["state"] == *s);
    rows.sort_by_key(|r| (place(r), text(&r["id"]).to_string()));
    let count = |s: &str| rows.iter().filter(|r| r["state"] == s).count();
    let (killed, survived, unreached, unjudged) = (count("killed"), count("survived"), count("unreached"), count("unjudged"));
    if a.out.is_some() {
        let record = json!({
            "testoor": "mutants", "kind": "rust", "by": concat!("cargo-testoor ", env!("CARGO_PKG_VERSION")),
            "rule": "each function that a tour ran stops with a panic at its start, one at a time, in one build",
            "functions": owned.len(), "tried": rows.len(), "killed": killed, "survived": survived, "unreached": unreached, "unjudged": unjudged,
            "mutants": rows
        });
        write_out(&a.out, &(serde_json::to_string_pretty(&record).unwrap() + "\n"));
    }
    println!("testoor mutate: {} mutant(s) of the {} function(s) that the tours ran: {killed} killed, {survived} survived, {unreached} unreached, {unjudged} unjudged", rows.len(), owned.len());
    if !rows.is_empty() && unreached == rows.len() {
        fail("no function was stopped: build the tests again with this version (`cargo testoor manifest`), and record a new run");
    }
    i32::from(survived > 0)
}
