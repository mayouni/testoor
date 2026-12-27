//! One tour: a group of a test program's tests, run, and what the program printed said in Testoor's lines.

use std::io::{Read, Write};
use std::path::PathBuf;
use std::process::{Command, Output, Stdio};
use std::time::{Duration, Instant};

#[derive(Default)]
pub struct Run {
    exe: String,
    dir: String,
    env: Vec<(String, String)>,
    module: Option<String>,
    title: String,
    partial: bool,
}

/// the module of a test: `orders::tests` of `orders::tests::adds`
pub fn module(test: &str) -> &str {
    test.rsplit_once("::").map_or("", |x| x.0)
}

impl Run {
    pub fn new(argv: &[String]) -> Run {
        let mut r = Run::default();
        let mut it = argv.iter().cloned();
        while let Some(a) = it.next() {
            match a.as_str() {
                "--partial" => r.partial = true,
                "--exe" => r.exe = it.next().unwrap_or_default(),
                "--dir" => r.dir = it.next().unwrap_or_default(),
                "--module" => r.module = it.next(),
                "--title" => r.title = it.next().unwrap_or_default(),
                "--env" => {
                    if let Some((k, v)) = it.next().as_deref().and_then(|x| x.split_once('=')) {
                        r.env.push((k.into(), v.into()));
                    }
                }
                other => crate::fail(format!("tour: no such option: {other}")),
            }
        }
        r
    }

    fn command(&self) -> Command {
        let mut c = Command::new(&self.exe);
        c.current_dir(&self.dir).envs(self.env.iter().map(|(k, v)| (k, v))).stdin(Stdio::null());
        // the folders where cargo lets a test find the project's shared libraries
        let exe = PathBuf::from(&self.exe);
        let name = if cfg!(windows) { "PATH" } else if cfg!(target_os = "macos") { "DYLD_FALLBACK_LIBRARY_PATH" } else { "LD_LIBRARY_PATH" };
        let mut dirs: Vec<PathBuf> = exe.parent().into_iter().flat_map(|d| [d.to_path_buf(), d.join("..")]).collect();
        dirs.extend(std::env::var_os(name).iter().flat_map(std::env::split_paths));
        if let Ok(p) = std::env::join_paths(dirs) {
            c.env(name, p);
        }
        c
    }

    /// the program's tests, or None when it is not a program of Rust's own test runner
    pub fn list(&self) -> Option<Vec<String>> {
        let done = self.command().arg("--list").env_remove("TESTOOR_NODES").output().ok()?;
        let text = String::from_utf8_lossy(&done.stdout).into_owned();
        // Rust's runner ends its list with `3 tests, 0 benchmarks`; another program prints what it will
        let end = |l: &str| l.contains(" test") && (l.ends_with(" benchmarks") || l.ends_with(" benchmark"));
        if !done.status.success() || !text.lines().any(end) {
            return None;
        }
        Some(text.lines().filter_map(|l| l.strip_suffix(": test")).map(str::to_string).collect())
    }

    /// the tests of this tour; None for a test that is a whole program of its own
    pub fn tests(&self) -> Option<Vec<String>> {
        let group = self.module.as_ref()?;
        let all = self.list().unwrap_or_else(|| crate::fail(format!("{} lists no tests: build them again (`cargo testoor manifest`)", self.exe)));
        Some(all.into_iter().filter(|t| group == "*" || module(t) == group).collect())
    }

    /// runs these tests: what the program printed, its exit code, and None when it did not end in time
    fn timed(&self, tests: &[String], env: &[(String, String)], limit: Duration) -> Option<(String, Option<i32>)> {
        let mut c = self.command();
        c.env_remove("TESTOOR_NODES").envs(env.iter().map(|(k, v)| (k, v))).stdout(Stdio::piped()).stderr(Stdio::null());
        if self.module.is_some() {
            c.args(["--exact", "--color", "never"]).args(tests);
        }
        let mut child = c.spawn().unwrap_or_else(|e| crate::fail(format!("cannot start {}: {e}", self.exe)));
        let mut out = child.stdout.take()?;
        let reader = std::thread::spawn(move || {
            let mut all = vec![];
            let _ = out.read_to_end(&mut all);
            all
        });
        let began = Instant::now();
        let status = loop {
            match child.try_wait() {
                Ok(Some(s)) => break s,
                _ if began.elapsed() > limit => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return None;
                }
                _ => std::thread::sleep(Duration::from_millis(5)),
            }
        };
        let text = reader.join().unwrap_or_default();
        Some((String::from_utf8_lossy(&text).into_owned(), status.code()))
    }

    /// each test with true when it passed, false when it failed or never ended, None when it was left out;
    /// nothing at all when the program did not end in time
    pub fn passed(&self, tests: &[String], env: &[(String, String)], limit: Duration) -> Option<Vec<(String, Option<bool>)>> {
        let mut all = vec![];
        for now in in_lines(tests) {
            let (out, _) = self.timed(now, env, limit)?;
            all.extend(endings(&out, now).into_iter().map(|(t, e)| (t.clone(), if e == Some(End::Ignored) { None } else { Some(e == Some(End::Ok)) })));
        }
        Some(all)
    }

    /// does one of these tests fail, and was it because they did not end in time?
    pub fn notices(&self, tests: &Option<Vec<String>>, env: &[(String, String)], limit: Duration) -> (bool, bool) {
        match tests {
            None => self.timed(&[], env, limit).map_or((true, true), |(_, code)| (code != Some(0), false)),
            Some(t) => self.passed(t, env, limit).map_or((true, true), |e| (e.iter().any(|x| x.1 != Some(true)), false)),
        }
    }
}

/// the tests in groups: a command line holds only so many names
fn in_lines(tests: &[String]) -> Vec<&[String]> {
    let mut out = vec![];
    let mut rest = tests;
    while !rest.is_empty() {
        let mut size = 0;
        let n = rest.iter().take_while(|t| { size += t.len() + 3; size < 20_000 }).count().max(1);
        let (now, later) = rest.split_at(n);
        out.push(now);
        rest = later;
    }
    out
}

fn result(out: &str) -> bool {
    out.lines().rev().any(|l| l.starts_with("test result: "))
}

/// how each of these tests ended, read from what the program printed; None for one that the program never ended
fn endings<'a>(out: &str, tests: &'a [String]) -> Vec<(&'a String, Option<End>)> {
    let ended = result(out);
    let ends: Vec<(&str, End)> = out.lines().filter_map(ending).collect();
    // the names after the last `failures:` are the tests that failed, whatever a test printed over its own line
    let failed: Vec<&str> = out.rsplit_once("\nfailures:\n").map_or(vec![], |x| x.1.lines().map(str::trim).take_while(|l| !l.is_empty()).collect());
    let one = |t: &String| {
        let seen = ends.iter().find(|e| e.0 == t).map(|e| e.1);
        if ended && failed.contains(&t.as_str()) { Some(End::Failed) } else { seen.or(ended.then_some(End::Ok)) }
    };
    tests.iter().map(|t| (t, one(t))).collect()
}

fn say(line: &str) {
    println!("{}", line.replace(['\r', '\n'], " "));
}

fn claim(kept: bool, text: &str, expected: &str, got: &str) {
    say(&format!("[testoor {} {text}]", if kept { "ok" } else { "fail" }));
    if !kept {
        say(&format!("    expected: {expected}"));
        say(&format!("    got: {got}"));
    }
}

/// `[testoor watched all]`: every function that the tour ran wrote its mark
fn watched_all() {
    let line = "[testoor watched all]\n";
    match std::env::var_os("TESTOOR_NODES") {
        Some(p) => {
            let f = std::fs::OpenOptions::new().create(true).append(true).open(p);
            let _ = f.and_then(|mut f| f.write_all(line.as_bytes()));
        }
        None => print!("{line}"),
    }
}

#[derive(PartialEq, Clone, Copy)]
enum End {
    Ok,
    Failed,
    Ignored,
}

/// `test orders::adds ... ok`, `test panics - should panic ... FAILED`, `test later ... ignored, slow`
fn ending(line: &str) -> Option<(&str, End)> {
    let (name, end) = line.strip_prefix("test ")?.rsplit_once(" ... ")?;
    let name = name.strip_suffix(" - should panic").unwrap_or(name);
    let end = match end.trim_end() {
        "ok" => End::Ok,
        "FAILED" => End::Failed,
        e if e.starts_with("ignored") => End::Ignored,
        e if e.starts_with("ok <") => End::Ok,
        e if e.starts_with("FAILED <") => End::Failed,
        _ => return None,
    };
    Some((name, end))
}

/// what a failed test printed, in one line: the panic's message, and the two values that an `assert_eq!` compared
fn found(out: &str, test: &str) -> (String, String) {
    let head = format!("---- {test} stdout ----");
    let block: Vec<&str> = out
        .lines()
        .skip_while(|l| l.trim_end() != head)
        .skip(1)
        .take_while(|l| !(l.starts_with("---- ") && l.trim_end().ends_with(" ----")) && l.trim_end() != "failures:")
        .collect();
    let at = block.iter().rposition(|l| l.contains("panicked at "));
    let mut message = String::new();
    let mut values = vec![];
    for l in at.map_or(&block[..], |i| &block[i + 1..]) {
        let t = l.trim();
        if t.starts_with("note: run with") || t.starts_with("stack backtrace") {
            break;
        }
        if t.starts_with("left:") || t.starts_with("right:") {
            values.push(t);
        } else if message.is_empty() {
            message = t.to_string();
        }
    }
    let expected = if message.starts_with("assertion") {
        "the assertion to hold"
    } else if message.contains("did not panic") {
        "the test to panic, as its author marked it"
    } else if at.is_none() && message.starts_with("Error:") {
        "the test to end without an error"
    } else {
        "no panic"
    };
    if !values.is_empty() {
        message = format!("{message} ({})", values.join(", "));
    }
    let short: String = message.chars().take(300).collect();
    (expected.into(), if short.is_empty() { "the test failed".into() } else { short })
}

/// What the tests that state a rule found (`testoor_inputs`), in a file that this tour names: a test's name, a tab, the
/// record. A test with one rule is that rule's claim; a test with several keeps its own claim.
struct Rules(PathBuf);

impl Rules {
    fn new() -> Rules {
        Rules(std::env::temp_dir().join(format!("cargo-testoor-rules-{}", std::process::id())))
    }
    fn of(&self, test: &str) -> Option<serde_json::Value> {
        let text = std::fs::read_to_string(&self.0).ok()?;
        let mut found = text.lines().filter_map(|l| l.split_once('\t')).filter(|x| x.0 == test);
        let one = found.next()?.1;
        if found.next().is_some() { None } else { serde_json::from_str(one).ok() }
    }
    fn line(&self, test: &str) -> Option<String> {
        let text = std::fs::read_to_string(&self.0).ok()?;
        text.lines().filter_map(|l| l.split_once('\t')).find(|x| x.0 == test).map(|x| x.1.to_string())
    }
}

impl Drop for Rules {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

fn code(o: &Output) -> i32 {
    o.status.code().unwrap_or(1)
}

pub fn run(argv: &[String]) -> i32 {
    let r = Run::new(argv);
    let title = if r.title.is_empty() { r.exe.clone() } else { r.title.clone() };
    let Some(tests) = r.tests() else {
        // a program of its own: its exit code is its one claim
        say("[testoor plan 1]");
        say(&format!("[testoor stop {title}]"));
        let done = r.command().output().unwrap_or_else(|e| crate::fail(format!("cannot start {}: {e}", r.exe)));
        let _ = std::io::stderr().write_all(&[&done.stdout[..], &done.stderr[..]].concat());
        claim(code(&done) == 0, "the program ends with 0", "the exit code 0", &format!("the exit code {}", code(&done)));
        if done.status.code().is_some() && !r.partial {
            watched_all();
        }
        return 0;
    };
    say(&format!("[testoor plan {}]", tests.len()));
    let rules = Rules::new();
    let mut whole = !r.partial;
    let mut last = 0;
    let mut step = String::new();
    for now in in_lines(&tests) {
        let done = r
            .command()
            .env("TESTOOR_RULES", &rules.0)
            .args(["--exact", "--color", "never"])
            .args(now)
            .output()
            .unwrap_or_else(|e| crate::fail(format!("cannot start {}: {e}", r.exe)));
        let out = String::from_utf8_lossy(&done.stdout).into_owned();
        let _ = std::io::stderr().write_all(&[&done.stdout[..], &done.stderr[..]].concat());
        let ended = result(&out);
        for (t, end) in endings(&out, now) {
            let m = if module(t).is_empty() { title.clone() } else { module(t).to_string() };
            if m != step && end.is_some_and(|e| e != End::Ignored) {
                say(&format!("[testoor stop {m}]"));
                step = m;
            }
            let name = t.rsplit("::").next().unwrap_or(t);
            // a rule whose test ended as the rule did is one claim, with the inputs it was checked on
            let held = matches!(end, Some(End::Ok));
            if let (true, Some(line)) = (rules.of(t).is_some_and(|x| x["held"] == held) && end != Some(End::Ignored), rules.line(t)) {
                say(&format!("[testoor property {line}]"));
                if !held {
                    say("    expected: the rule to hold for every input");
                    say(&format!("    got: {}", found(&out, t).1));
                }
                continue;
            }
            match end {
                Some(End::Ok) => claim(true, name, "", ""),
                Some(End::Failed) => {
                    let (e, g) = found(&out, t);
                    claim(false, name, &e, &g);
                }
                // left out by `#[ignore]`: no line, and Testoor counts a planned claim that it could not judge
                Some(End::Ignored) => {}
                // the program ended before this test did
                None => {}
            }
        }
        if !ended {
            whole = false;
            last = if code(&done) == 0 { 1 } else { code(&done) };
        }
    }
    if whole {
        watched_all();
    }
    last
}
