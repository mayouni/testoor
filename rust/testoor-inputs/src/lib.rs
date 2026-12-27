//! Rules checked on many inputs: a test states what is true of every input, and the inputs are made for it.
//!
//! ```
//! use testoor_inputs::for_all;
//!
//! // in a test
//! for_all("xs list 0..10 of int -5..5", |x| {
//!     let xs: Vec<i64> = x.get("xs");
//!     let mut sorted = xs.clone();
//!     sorted.sort();
//!     assert_eq!(sorted.len(), xs.len());
//! });
//! ```
//!
//! The text names each value and says what it can be:
//!
//! ```text
//! n int 0..100                      a whole number: any integer type
//! rate dec 0..0.25 step 0.01        an exact decimal, given as text such as "0.07"; f64 reads it
//! algo one quick|merge|heap         one of these texts
//! s text 0..12 of ascii             a text; also of latin, greek, hebrew, arabic, cjk, emoji, mixed, or of "ab "
//! xs list 0..10 of int -5..5        a list of any of these, a list included
//! x either int 0..9 or text 0..3 of ascii        a Value
//! ```
//!
//! Several values are separated by `;`. When there are no more inputs than tries (100, or what [`Rule::tries`] says), every
//! one is tried. Otherwise the simplest is tried first, and the others are drawn from the seed, the same ones at each run and
//! on every machine. An input that fails is made simpler as long as it still fails, and the test ends with the simplest one
//! found.
//!
//! The inputs are those of Testoor's core, so a test in Rust, in Python and in Haro gives the same answer. Such a test runs
//! under `cargo test`; under `cargo testoor`, Testoor's record says how many inputs held.

mod domain;

use domain::{Domain, Val};
use std::cell::Cell;
use std::io::Write;
use std::panic::{catch_unwind, resume_unwind, AssertUnwindSafe};
use std::sync::Once;

/// one value of an input: a decimal is a text
#[derive(Clone, PartialEq, Eq, Debug)]
pub enum Value {
    Int(i64),
    Text(String),
    List(Vec<Value>),
}

/// a type that a value of an input can be read as
pub trait Take: Sized {
    fn take(v: &Value) -> Option<Self>;
}

impl Take for Value {
    fn take(v: &Value) -> Option<Value> {
        Some(v.clone())
    }
}

impl Take for String {
    fn take(v: &Value) -> Option<String> {
        if let Value::Text(t) = v { Some(t.clone()) } else { None }
    }
}

impl Take for f64 {
    fn take(v: &Value) -> Option<f64> {
        match v {
            Value::Int(n) => Some(*n as f64),
            Value::Text(t) => t.parse().ok(),
            Value::List(_) => None,
        }
    }
}

impl<T: Take> Take for Vec<T> {
    fn take(v: &Value) -> Option<Vec<T>> {
        if let Value::List(l) = v { l.iter().map(T::take).collect() } else { None }
    }
}

macro_rules! whole {
    ($($t:ty)*) => {$(
        impl Take for $t {
            fn take(v: &Value) -> Option<$t> {
                if let Value::Int(n) = v { <$t>::try_from(*n).ok() } else { None }
            }
        }
    )*};
}
whole!(i8 i16 i32 i64 i128 isize u8 u16 u32 u64 u128 usize);

fn text(out: &mut String, s: &str) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c < ' ' => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

impl Value {
    fn json(&self, out: &mut String) {
        match self {
            Value::Int(n) => out.push_str(&n.to_string()),
            Value::Text(t) => text(out, t),
            Value::List(l) => {
                out.push('[');
                for (i, x) in l.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    x.json(out);
                }
                out.push(']');
            }
        }
    }
}

/// what a rule is checked on, one at a time
pub struct Input(Vec<(String, Value)>);

impl Input {
    /// the value of this name, as the type that is asked for: `let n: usize = x.get("n");`
    #[track_caller]
    pub fn get<T: Take>(&self, name: &str) -> T {
        let Some((_, v)) = self.0.iter().find(|x| x.0 == name) else {
            panic!("the rule describes no value named {name:?}: {self}")
        };
        T::take(v).unwrap_or_else(|| panic!("{name} is {v:?}, which is no {}", std::any::type_name::<T>()))
    }
}

impl std::fmt::Display for Input {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let mut out = String::from("{");
        for (i, (name, v)) in self.0.iter().enumerate() {
            if i > 0 {
                out.push(',');
            }
            text(&mut out, name);
            out.push(':');
            v.json(&mut out);
        }
        write!(f, "{out}}}")
    }
}

/// The rule holds for every input that `domain` describes, 100 of them being tried, or all when there are no more. A test
/// states one rule. [`Rule`] says more: how many are tried, and from which seed.
#[track_caller]
pub fn for_all<F: FnMut(&Input)>(domain: &str, rule: F) {
    Rule::new(domain).check(rule)
}

/// A rule with its number of tries and its seed: `Rule::new("n int 0..9").tries(500).seed(7).check(|x| ...)`
pub struct Rule {
    text: String,
    domain: Domain,
    tries: u64,
    seed: f64,
    about: Vec<String>,
}

const SHRINKS: usize = 1000;

thread_local! { static QUIET: Cell<bool> = const { Cell::new(false) }; }

/// Runs the rule on one input; false when it panics. The panics on the way to the simplest input are not printed.
fn holds<F: FnMut(&Input)>(rule: &mut F, input: &Input) -> Result<(), Box<dyn std::any::Any + Send>> {
    static HOOK: Once = Once::new();
    HOOK.call_once(|| {
        let before = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |info| {
            if !QUIET.try_with(Cell::get).unwrap_or(false) {
                before(info)
            }
        }));
    });
    QUIET.with(|q| q.set(true));
    let done = catch_unwind(AssertUnwindSafe(|| rule(input)));
    QUIET.with(|q| q.set(false));
    done
}

impl Rule {
    #[track_caller]
    pub fn new(domain: &str) -> Rule {
        let d = Domain::read(domain).unwrap_or_else(|e| panic!("{e}"));
        Rule { text: domain.into(), domain: d, tries: 100, seed: 5.0, about: vec![] }
    }

    /// how many inputs are tried when there are more: 1 or more
    #[track_caller]
    pub fn tries(mut self, n: u64) -> Rule {
        assert!((1..=1_000_000).contains(&n), "tries is from 1 to 1000000");
        self.tries = n;
        self
    }

    /// what the inputs are drawn from: another seed draws others
    pub fn seed(mut self, seed: i32) -> Rule {
        self.seed = seed.into();
        self
    }

    /// a function that the rule is about, by its name in Testoor's graph (`shop::orders::total`): when the rule holds, the
    /// function takes the grade that the rule earns
    pub fn about(mut self, function: &str) -> Rule {
        self.about.push(function.into());
        self
    }

    /// Checks the rule, and panics with the simplest input found when it is false.
    #[track_caller]
    pub fn check<F: FnMut(&Input)>(self, mut rule: F) {
        let d = &self.domain;
        let shown = |v: &[Val]| Input(d.shown(v));
        let count = d.count(self.tries);
        let mut tried = 0;
        let mut failed = None;
        while tried < count && failed.is_none() {
            let v = d.input(self.seed, self.tries, tried);
            tried += 1;
            if holds(&mut rule, &shown(&v)).is_err() {
                failed = Some(v);
            }
        }
        let Some(first) = failed else {
            self.record::<F>(tried, None);
            return;
        };
        let (mut v, mut shrinks, mut asked) = (first.clone(), 0, 0);
        'simpler: loop {
            for c in d.simpler(&v) {
                asked += 1;
                if asked > SHRINKS {
                    break 'simpler;
                }
                if holds(&mut rule, &shown(&c)).is_err() {
                    v = c;
                    shrinks += 1;
                    continue 'simpler;
                }
            }
            break;
        }
        let last = shown(&v);
        self.record::<F>(tried, Some((&last, shrinks)));
        let made = match shrinks {
            0 => String::new(),
            n => format!(", made simpler {n} time{} from {}", if n > 1 { "s" } else { "" }, shown(&first)),
        };
        let said = format!("for_all: false for {last}  (seed {}, input {tried} of {count}{made})", self.seed);
        // once more, and this time its panic is printed, with its own place in the code
        match catch_unwind(AssertUnwindSafe(|| rule(&last))) {
            Ok(()) => panic!("the rule failed, then held, on one same input: it gives two answers\n{said}"),
            Err(e) => {
                let why = e.downcast_ref::<String>().cloned().or_else(|| e.downcast_ref::<&str>().map(|s| s.to_string()));
                match why {
                    Some(why) => panic!("{why}\n{said}"),
                    None => {
                        eprintln!("{said}");
                        resume_unwind(e)
                    }
                }
            }
        }
    }

    /// The line of the record for `cargo testoor`, which names a file for it: the test, then what was found.
    fn record<F>(&self, tried: u64, failed: Option<(&Input, usize)>) {
        let Some(path) = std::env::var_os("TESTOOR_RULES") else { return };
        // Rust's runner gives a test's name to its thread; with one thread only, the closure's own name holds it
        let thread = std::thread::current();
        let own = std::any::type_name::<F>();
        let test = match thread.name() {
            Some(n) if n != "main" => n,
            _ => own.split("::{{closure}}").next().and_then(|t| t.split_once("::")).map_or(own, |x| x.1),
        };
        let mut line = format!("{test}\t{{\"id\":");
        text(&mut line, test.rsplit("::").next().unwrap_or(test));
        line.push_str(",\"nodes\":[");
        for (i, n) in self.about.iter().enumerate() {
            if i > 0 {
                line.push(',');
            }
            text(&mut line, n);
        }
        line.push_str("],\"domain\":");
        text(&mut line, &self.text);
        line.push_str(&format!(",\"seed\":{},\"tried\":{tried}", self.seed));
        if let Some(n) = self.domain.size {
            line.push_str(&format!(",\"of\":{n}"));
        }
        match failed {
            None => line.push_str(&format!(",\"exhaustive\":{},\"held\":true}}\n", self.domain.every(self.tries))),
            Some((input, shrinks)) => line.push_str(&format!(",\"exhaustive\":false,\"held\":false,\"counterexample\":{input},\"shrinks\":{shrinks}}}\n")),
        }
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
            let _ = f.write_all(line.as_bytes());
        }
    }
}

#[cfg(test)]
mod tests;
