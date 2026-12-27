use crate::domain::{Domain, Kind, Val};
use crate::{for_all, Input, Rule, Value};
use serde_json::Value as Json;
use std::panic::{catch_unwind, AssertUnwindSafe};

/// the value that a stored input shows
fn back(k: &Kind, x: &Json) -> Val {
    match k {
        Kind::Int { .. } => Val::Int(x.as_i64().unwrap()),
        Kind::Dec { last, .. } => (0..=*last).map(Val::Pos).find(|p| k.shown(p) == Value::Text(x.as_str().unwrap().into())).unwrap(),
        Kind::One(o) => Val::Pos(o.iter().position(|y| y == x.as_str().unwrap()).unwrap() as i64),
        Kind::Text { .. } => Val::Text(x.as_str().unwrap().chars().collect()),
        Kind::List { item, .. } => Val::List(x.as_array().unwrap().iter().map(|y| back(item, y)).collect()),
        Kind::Either(kinds) => {
            let w = kinds.iter().position(|k| matches!(k, Kind::Int { .. }) == x.is_i64()).unwrap();
            Val::Alt(w, Box::new(back(&kinds[w], x)))
        }
    }
}

/// Testoor's core and this crate give the same inputs. TESTOOR_CASES names another file of answers.
#[test]
fn the_answers_of_the_core() {
    let here = concat!(env!("CARGO_MANIFEST_DIR"), "/../../golden/protocol3/domains/cases.jsonl");
    let path = std::env::var("TESTOOR_CASES").unwrap_or(here.into());
    let cases = std::fs::read_to_string(path).unwrap();
    let mut counts = [0; 3];
    for line in cases.lines() {
        let case: Json = serde_json::from_str(line).unwrap();
        let ask = &case["request"];
        let d = Domain::read(ask["domain"].as_str().unwrap());
        let Some(answer) = case["answer"].as_str() else {
            assert!(d.is_err(), "not refused: {line}");
            counts[2] += 1;
            continue;
        };
        let (d, want): (Domain, Json) = (d.unwrap_or_else(|e| panic!("{e}: {line}")), serde_json::from_str(answer).unwrap());
        let said = |v: &Vec<Val>| -> Json { serde_json::from_str(&Input(d.shown(v)).to_string()).unwrap() };
        if ask["op"] == "inputs" {
            let (seed, tries) = (ask["seed"].as_f64().unwrap(), ask["tries"].as_u64().unwrap());
            let got: Vec<Json> = (0..d.count(tries)).map(|j| said(&d.input(seed, tries, j))).collect();
            assert_eq!(Json::from(got), want["inputs"], "{line}");
            assert_eq!((Json::from(d.every(tries)), d.size), (want["exhaustive"].clone(), want["of"].as_u64()), "{line}");
            counts[0] += 1;
        } else {
            let v: Vec<Val> = d.names.iter().zip(&d.kinds).map(|(n, k)| back(k, &ask["input"][n])).collect();
            let got: Vec<Json> = d.simpler(&v).iter().map(said).collect();
            assert_eq!(Json::from(got), want["candidates"], "{line}");
            counts[1] += 1;
        }
    }
    assert!(counts.iter().all(|c| *c > 15), "{counts:?}");
}

fn message(f: impl FnOnce()) -> String {
    let e = catch_unwind(AssertUnwindSafe(f)).expect_err("it did not panic");
    e.downcast_ref::<String>().cloned().unwrap_or_else(|| e.downcast_ref::<&str>().unwrap().to_string())
}

fn half_and_back(xs: &[i64]) -> i64 {
    xs.iter().map(|x| x.div_euclid(2) * 2).sum()
}

#[test]
fn a_false_rule_ends_with_the_simplest_input() {
    // the same rule, and the same words, as python/inputs_case/tests/test_rules.py
    let said = message(|| {
        Rule::new("xs list 0..6 of int -5..5").tries(200).check(|x| {
            let xs: Vec<i64> = x.get("xs");
            assert_eq!(half_and_back(&xs), xs.iter().sum::<i64>());
        })
    });
    assert!(said.starts_with("assertion `left == right` failed\n  left: -4\n right: -3\n"), "{said}");
    assert!(said.ends_with("for_all: false for {\"xs\":[-3]}  (seed 5, input 2 of 200, made simpler 5 times from {\"xs\":[-4,-2,-2,-5,5,1]})"), "{said}");
}

#[test]
fn every_value_is_tried_when_there_are_few() {
    let mut seen = vec![];
    for_all("n int 0..9; s one a|b", |x| seen.push((x.get::<u8>("n"), x.get::<String>("s"))));
    assert_eq!((seen.len(), &seen[1]), (20, &(0, "b".to_string())));
}

#[test]
fn values_are_read_as_what_is_asked() {
    for_all("r dec 0.05..0.07 step 0.01; ls list 1..1 of list 2..2 of int 7..7; x either int 1..1 or text 1..1 of \"a\"", |x| {
        let r: f64 = x.get("r");
        assert!(r > 0.04 && r < 0.08 && x.get::<String>("r").len() == 4);
        assert_eq!(x.get::<Vec<Vec<u8>>>("ls"), [[7, 7]]);
        assert!([Value::Int(1), Value::Text("a".into())].contains(&x.get("x")));
    });
}

#[test]
fn mistakes_are_said() {
    assert!(message(|| for_all("n int 5..1", |_| {})).contains("goes from the greater"));
    assert!(message(|| for_all("n int 0..1", |x| assert!(x.get::<i64>("m") > 9))).contains("no value named \"m\""));
    assert!(message(|| for_all("n int -1..-1", |x| assert!(x.get::<u8>("n") > 9))).contains("which is no u8"));
    let mut n = 0;
    let said = message(|| {
        for_all("n int 0..0", |_| {
            n += 1;
            assert!(n > 1);
        })
    });
    assert!(said.contains("it gives two answers"), "{said}");
}
