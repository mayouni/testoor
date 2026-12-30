//! The tests, built from the marked copy, and the manifest that lists them as tours.

use crate::source::{self, Metadata, Project, Target};
use crate::{fail, write_out, Args};
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};

/// the marked copy's folder and the project's root, for this program when cargo starts it in the place of rustc
pub const SHADOW: &str = "CARGO_TESTOOR_COPY";
pub const WRAPPING: &str = "CARGO_TESTOOR_ROOT";

fn cargo() -> Command {
    Command::new(std::env::var_os("CARGO").unwrap_or_else(|| "cargo".into()))
}

/// a path with its `.` and `..` taken back, and no more asked of the disk
pub fn clean(p: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::CurDir => {}
            Component::ParentDir if out.file_name().is_some() => {
                out.pop();
            }
            other => out.push(other),
        }
    }
    out
}

/// the options of `cargo test` that `cargo metadata` takes too
fn for_metadata(args: &[String]) -> Vec<String> {
    let mut out = vec![];
    let mut it = args.iter();
    while let Some(a) = it.next() {
        let name = a.split('=').next().unwrap_or("");
        match name {
            "--features" | "-F" | "--manifest-path" | "--config" => {
                out.push(a.clone());
                if !a.contains('=') {
                    out.extend(it.next().cloned());
                }
            }
            "--no-default-features" | "--all-features" | "--offline" | "--locked" | "--frozen" => out.push(a.clone()),
            _ => {}
        }
    }
    out
}

pub fn metadata(args: &[String]) -> Metadata {
    let done = cargo()
        .args(["metadata", "--format-version", "1", "--no-deps"])
        .args(for_metadata(args))
        .stderr(Stdio::inherit())
        .output()
        .unwrap_or_else(|e| fail(format!("cannot start cargo: {e}")));
    if !done.status.success() {
        fail("cargo metadata failed");
    }
    let v: Value = serde_json::from_slice(&done.stdout).unwrap_or_else(|e| fail(format!("cargo metadata: {e}")));
    let path = |x: &Value| clean(Path::new(x.as_str().unwrap_or("")));
    let mut m = Metadata { root: path(&v["workspace_root"]), target_dir: path(&v["target_directory"]), targets: vec![], package_dirs: vec![] };
    let mut names = BTreeSet::new();
    for p in v["packages"].as_array().into_iter().flatten() {
        let dir = path(&p["manifest_path"]).parent().map(Path::to_path_buf).unwrap_or_default();
        m.package_dirs.push(dir.clone());
        let mut targets: Vec<&Value> = p["targets"].as_array().into_iter().flatten().collect();
        targets.sort_by_key(|t| !kind(t, "lib")); // the library's name for a file it shares with a program
        for t in targets {
            // a build script and a macro crate run while the program is built: a change to one concerns every test
            if kind(t, "custom-build") || kind(t, "proc-macro") {
                continue;
            }
            let plain = t["name"].as_str().unwrap_or("").replace('-', "_");
            let mut name = plain.clone();
            if !names.insert(name.clone()) {
                name = format!("{}/{plain}", t["kind"][0].as_str().unwrap_or("bin"));
                names.insert(name.clone());
            }
            m.targets.push(Target { root: path(&t["src_path"]), name, package_dir: dir.clone(), integration: kind(t, "test"), documented: kind(t, "lib") && t["doctest"] == true, program: kind(t, "bin") || kind(t, "example") });
        }
    }
    m
}

fn kind(t: &Value, k: &str) -> bool {
    let is = |x: &Value| x.as_str() == Some(k) || (k == "lib" && x.as_str().is_some_and(|x| x.ends_with("lib")));
    t["kind"].as_array().is_some_and(|a| a.iter().any(is))
}

/// Writes the marked copy; a file whose copy has not changed is not touched, so cargo builds only what changed.
fn write_copy(p: &Project, to: &Path) {
    for i in 0..p.files.len() {
        let f = &p.files[i];
        let Ok(rel) = f.path.strip_prefix(&p.root) else { continue };
        let at = to.join(rel);
        let text = source::marked(p, i);
        if std::fs::read_to_string(&at).is_ok_and(|old| old == text) {
            continue;
        }
        let done = at.parent().map_or(Ok(()), std::fs::create_dir_all).and_then(|_| std::fs::write(&at, text));
        done.unwrap_or_else(|e| fail(format!("cannot write {}: {e}", at.display())));
    }
}

/// This program in the place of rustc: the crate's root file is its marked copy, when it has one.
pub fn as_rustc(argv: &[String]) -> i32 {
    let copy = PathBuf::from(std::env::var_os(SHADOW).unwrap_or_default());
    let root = PathBuf::from(std::env::var_os(WRAPPING).unwrap_or_default());
    let here = std::env::current_dir().unwrap_or_default();
    let mut c = Command::new(&argv[0]);
    let mut marked = false;
    for a in &argv[1..] {
        if a.ends_with(".rs") {
            let full = clean(&here.join(a));
            if let Ok(rel) = full.strip_prefix(&root) {
                let at = copy.join(rel);
                if at.is_file() {
                    c.arg(at);
                    marked = true;
                    continue;
                }
            }
        }
        c.arg(a);
    }
    if marked {
        // a path that the program prints, such as a panic's, names the project's own file
        c.arg(format!("--remap-path-prefix={}={}", copy.display(), root.display()));
    }
    match c.status() {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => {
            eprintln!("cargo testoor: cannot start rustc: {e}");
            1
        }
    }
}

struct Built {
    exe: String,
    target: usize,
    package: Value,
}

fn build(m: &Metadata, copy: &Path, args: &[String]) -> Vec<Built> {
    let me = std::env::current_exe().unwrap_or_else(|e| fail(e));
    let mut child = cargo()
        .args(["test", "--no-run", "--message-format=json-render-diagnostics"])
        .args(args)
        .env("RUSTC_WORKSPACE_WRAPPER", me)
        .env(SHADOW, copy)
        .env(WRAPPING, &m.root)
        .env("CARGO_TARGET_DIR", m.target_dir.join("testoor").join("build"))
        .stdout(Stdio::piped())
        .spawn()
        .unwrap_or_else(|e| fail(format!("cannot start cargo: {e}")));
    let mut out = vec![];
    let reader = std::io::BufReader::new(child.stdout.take().unwrap());
    for line in std::io::BufRead::lines(reader).map_while(Result::ok) {
        let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
        if v["reason"] == "compiler-artifact" && v["profile"]["test"] == true {
            if let Some(exe) = v["executable"].as_str() {
                let root = clean(Path::new(v["target"]["src_path"].as_str().unwrap_or("")));
                if let Some(target) = m.targets.iter().position(|t| t.root == root) {
                    out.push(Built { exe: exe.into(), target, package: v["manifest_path"].clone() });
                }
            }
        }
    }
    if !child.wait().is_ok_and(|s| s.success()) {
        fail("the tests did not build; `cargo test --no-run` says whether they build without Testoor");
    }
    out
}

/// what cargo tells a test that it starts
fn environment(b: &Built, m: &Metadata, packages: &Value) -> Vec<String> {
    let p = packages.as_array().into_iter().flatten().find(|p| p["manifest_path"] == b.package);
    let text = |k: &str| p.and_then(|p| p[k].as_str()).unwrap_or("").to_string();
    let version = text("version");
    let numbers: Vec<&str> = version.split(['.', '-', '+']).collect();
    let n = |i: usize| numbers.get(i).copied().unwrap_or("");
    vec![
        format!("CARGO_MANIFEST_DIR={}", m.targets[b.target].package_dir.display()),
        format!("CARGO_MANIFEST_PATH={}", b.package.as_str().unwrap_or("")),
        format!("CARGO_PKG_NAME={}", text("name")),
        format!("CARGO_PKG_VERSION={version}"),
        format!("CARGO_PKG_VERSION_MAJOR={}", n(0)),
        format!("CARGO_PKG_VERSION_MINOR={}", n(1)),
        format!("CARGO_PKG_VERSION_PATCH={}", n(2)),
        format!("CARGO_PKG_DESCRIPTION={}", text("description").replace('\n', " ")),
        format!("CARGO_PKG_REPOSITORY={}", text("repository")),
    ]
}

/// does the project build or run itself again from a test? What such a run reaches carries no mark
fn builds_itself(p: &Project) -> bool {
    p.files.iter().any(|f| {
        ["Command::new(\"cargo\")", "env!(\"CARGO\")", "var(\"CARGO\")", "var_os(\"CARGO\")", "trybuild::", "Command::new(\"rustc\")"]
            .iter()
            .any(|x| f.text.contains(x))
    })
}

pub fn manifest(a: &Args) {
    let m = metadata(&a.cargo);
    let project = source::read(&m);
    let copy = m.target_dir.join("testoor").join("copy");
    write_copy(&project, &copy);
    let built = build(&m, &copy, &a.cargo);
    let packages = cargo().args(["metadata", "--format-version", "1", "--no-deps"]).args(for_metadata(&a.cargo)).output();
    let packages: Value = packages.ok().and_then(|o| serde_json::from_slice(&o.stdout).ok()).unwrap_or(Value::Null);
    let partial = builds_itself(&project);
    let me = std::env::current_exe().unwrap_or_else(|e| fail(e)).to_string_lossy().into_owned();
    let mut tours = vec![];
    let mut unknown: BTreeSet<&String> = a.words.iter().collect();
    for b in &built {
        let t = &m.targets[b.target];
        let mut start = vec![me.clone(), "tour".into(), "--exe".into(), b.exe.clone(), "--dir".into(), t.package_dir.display().to_string()];
        for e in environment(b, &m, &packages["packages"]) {
            start.extend(["--env".into(), e]);
        }
        if partial {
            start.push("--partial".into());
        }
        let run = crate::tour::Run::new(&start[2..]);
        let groups: Vec<Option<String>> = match run.list() {
            None => vec![None], // a test that is a whole program of its own (`harness = false`)
            Some(tests) if t.integration => (!tests.is_empty()).then(|| Some("*".into())).into_iter().collect(),
            Some(tests) => tests.iter().map(|x| crate::tour::module(x).to_string()).collect::<BTreeSet<_>>().into_iter().map(Some).collect(),
        };
        for g in groups {
            let file = if t.integration || g.is_none() {
                source::relative(&m.root, &t.root)
            } else {
                let g = g.as_deref().unwrap_or("");
                if g.is_empty() { t.name.clone() } else { format!("{}::{g}", t.name) }
            };
            if !a.words.is_empty() && !a.words.contains(&file) {
                continue;
            }
            unknown.remove(&file);
            let mut argv = start.clone();
            if let Some(g) = &g {
                argv.extend(["--module".into(), g.clone()]);
            }
            argv.extend(["--title".into(), file.clone()]);
            tours.push(json!({"file": file, "cwd": ".", "argv": argv, "readable": 1, "plans": 1}));
        }
    }
    if let Some(w) = unknown.iter().next() {
        fail(format!("no such tour: {w}"));
    }
    tours.sort_by_key(|t| t["file"].as_str().unwrap_or("").to_string());
    let topic = a.topic.clone().unwrap_or_else(|| m.root.file_name().map_or("rust".into(), |n| n.to_string_lossy().into_owned()));
    let n = tours.len();
    let record = json!({"run": {"by": a.by, "root": ".", "topic": topic}, "tours": tours});
    write_out(&a.out, &(serde_json::to_string_pretty(&record).unwrap() + "\n"));
    eprintln!("cargo testoor: {n} tour(s) from {} built test program(s)", built.len());
    let examples = source::examples(&project);
    if examples > 0 {
        eprintln!("cargo testoor: the documentation holds {examples} example(s), which `cargo test --doc` runs and these tours leave out");
    }
}
