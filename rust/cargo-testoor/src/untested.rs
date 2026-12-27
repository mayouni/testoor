//! Which functions did no test run, and why: no test names them, a test that names them was left out, a test names them and
//! did not run them, the function is a form for another build, or it is part of a program that no test starts.
//!
//! The sources are read as `graph` reads them, and the record says what ran. The reasons are read from the words of the
//! tests, so they are leads for a person. A `const fn` is in no record, since the compiler may work it out: it is in no
//! list either.

use crate::source::{self, Func, Project};
use crate::{fail, write_out, Args};
use proc_macro2::{TokenStream, TokenTree};
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, HashSet};

const REASONS: [&str; 5] = [
    "no test names it",
    "a test names it, and does not run it",
    "a test left out here names it",
    "a form for another build",
    "in an example or a program that no test starts",
];

fn words(t: &TokenStream, out: &mut HashSet<String>) {
    for x in t.clone() {
        match x {
            TokenTree::Group(g) => words(&g.stream(), out),
            TokenTree::Ident(i) => {
                out.insert(i.to_string().trim_start_matches("r#").to_string());
            }
            _ => {}
        }
    }
}

/// `kit::Cart::total` of `kit::Cart::total@Sum#cfg(windows)`
fn plain(id: &str) -> &str {
    let id = id.split("#cfg(").next().unwrap_or(id);
    let id = id.rsplit_once('#').filter(|x| x.1.bytes().all(|c| c.is_ascii_digit())).map_or(id, |x| x.0);
    id.split('@').next().unwrap_or(id)
}

fn form(id: &str) -> &str {
    id.split('#').next().unwrap_or(id)
}

struct Row<'a> {
    f: &'a Func,
    why: usize,
    test: Option<&'a str>,
    used: Option<&'a str>,
}

fn look<'a>(p: &'a Project, ran: &HashSet<String>, tests_run: &HashSet<String>) -> Vec<Row<'a>> {
    let tests: Vec<(&Func, HashSet<String>)> = p
        .funcs
        .iter()
        .filter(|f| f.test)
        .map(|f| {
            let mut w = HashSet::new();
            words(&f.tokens, &mut w);
            (f, w)
        })
        .collect();
    let mut rows = vec![];
    for f in p.funcs.iter().filter(|f| !f.test && !ran.contains(&f.id)) {
        // a method asked for by a trait, such as `eq` or `drop`, is run by who names its type
        let by_type = f.of_trait.is_some();
        let names = |w: &HashSet<String>, file: usize| match &f.owner {
            Some(o) if by_type => w.contains(o),
            // tests beside a type may make one without its name
            Some(o) => w.contains(&f.name) && (file == f.file || tests.iter().any(|t| t.0.file == file && t.1.contains(o))),
            None => w.contains(&f.name),
        };
        let mut named = None;
        let mut left_out = None;
        for (t, w) in &tests {
            if names(w, t.file) {
                let place = if tests_run.contains(&t.id) { &mut named } else { &mut left_out };
                place.get_or_insert(t.id.as_str());
            }
        }
        let used = p.funcs.iter().find(|g| g.id != f.id && form(&g.id) == form(&f.id) && ran.contains(&g.id)).map(|g| g.id.as_str());
        let (why, test) = match (named, left_out) {
            _ if used.is_some() => (3, None),
            _ if p.files[f.file].program => (4, None),
            (Some(t), _) => (1, Some(t)),
            (None, Some(t)) => (2, Some(t)),
            _ => (0, None),
        };
        rows.push(Row { f, why, test, used });
    }
    rows.sort_by_key(|r| (r.why, p.files[r.f.file].rel.clone(), r.f.line));
    rows
}

pub fn run(a: &Args) {
    let [record] = &a.words[..] else { fail(format!("untested needs one record of a run\n{}", crate::USAGE)) };
    let text = std::fs::read(record).unwrap_or_else(|e| fail(format!("cannot read {record}: {e}")));
    let record: Value = serde_json::from_slice(&text).unwrap_or_else(|e| fail(format!("{record}: {e}")));
    let gather = |key: &str| -> HashSet<String> {
        let tours = record["tours"].as_array().into_iter().flatten();
        let each = tours.flat_map(|t| t[key].as_array().into_iter().flatten());
        each.filter_map(|n| n.as_str().or(n["id"].as_str()).map(str::to_string)).collect()
    };
    let (ran, tests_run) = (gather("nodes"), gather("tests"));
    let p = source::read(&crate::build::metadata(&a.cargo));
    let owned = p.funcs.iter().filter(|f| !f.test).count();
    if !p.funcs.iter().any(|f| tests_run.contains(&f.id)) {
        fail("the record holds no test of this project: run it again (`cargo testoor manifest`, then `testoor run`)");
    }
    let rows = look(&p, &ran, &tests_run);

    // the types of two methods or more of which none ran; a type's blocks of methods may stand in several modules
    let mut types: BTreeMap<&str, (&str, usize, bool)> = BTreeMap::new();
    for f in p.funcs.iter().filter(|f| !f.test && !p.files[f.file].program) {
        if let (Some(owner), Some((path, _))) = (&f.owner, plain(&f.id).rsplit_once("::")) {
            let x = types.entry(owner).or_insert((path, 0, false));
            x.1 += 1;
            x.2 |= ran.contains(&f.id);
        }
    }
    let mut whole: Vec<(&str, usize)> = types.into_values().filter(|x| x.1 > 1 && !x.2).map(|x| (x.0, x.1)).collect();
    whole.sort();

    let count = |w: usize| rows.iter().filter(|r| r.why == w).count();
    println!("testoor untested: {} function(s) of {owned} were run by no test", rows.len());
    if !whole.is_empty() {
        let said: Vec<String> = whole.iter().map(|(t, n)| format!("{t} ({n} methods)")).collect();
        println!("  types that no test runs at all: {}", said.join(", "));
    }
    let mut seen = BTreeSet::new();
    for r in &rows {
        if seen.insert(r.why) {
            println!("  {}: {}", REASONS[r.why], count(r.why));
        }
        let more = r.test.map(|t| format!("  ({t})")).or(r.used.map(|u| format!("  (this build uses {u})"))).unwrap_or_default();
        println!("    {}  {}:{}{more}", r.f.id, p.files[r.f.file].rel, r.f.line);
    }
    if a.out.is_some() {
        let nodes: Vec<Value> = rows
            .iter()
            .map(|r| {
                let mut n = json!({"id": r.f.id, "file": p.files[r.f.file].rel, "line": r.f.line, "why": REASONS[r.why]});
                r.test.iter().for_each(|t| n["test"] = (*t).into());
                r.used.iter().for_each(|u| n["used"] = (*u).into());
                n
            })
            .collect();
        let counts: serde_json::Map<String, Value> = (0..REASONS.len()).map(|w| (REASONS[w].to_string(), count(w).into())).collect();
        let types: Vec<&str> = whole.iter().map(|x| x.0).collect();
        let record = json!({"testoor": "untested", "kind": "rust", "by": concat!("cargo-testoor ", env!("CARGO_PKG_VERSION")),
            "functions": owned, "untested": rows.len(), "counts": counts, "classes": types, "nodes": nodes});
        write_out(&a.out, &(serde_json::to_string_pretty(&record).unwrap() + "\n"));
    }
}
