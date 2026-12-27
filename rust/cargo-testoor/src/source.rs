//! The project's Rust sources, read: its functions, each with the name that a run and the graph both give it, and the
//! lines that belong to no function.

use proc_macro2::{Span, TokenStream, TokenTree};
use quote::ToTokens;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use syn::spanned::Spanned;

/// one target of one crate of the project: its root file, and the name its functions' ids begin with
pub struct Target {
    pub root: PathBuf,
    pub name: String,
    pub package_dir: PathBuf,
    pub integration: bool,
    /// a library, whose documentation `cargo test` runs
    pub documented: bool,
    /// an example or a program
    pub program: bool,
}

pub struct Metadata {
    pub root: PathBuf,
    pub target_dir: PathBuf,
    pub targets: Vec<Target>,
    pub package_dirs: Vec<PathBuf>,
}

pub struct Func {
    pub id: String,
    pub name: String,
    pub file: usize,
    pub line: usize,
    pub test: bool,
    /// where the mark goes: a line and a column of the file, or nowhere (a `const fn`)
    pub mark: (usize, usize),
    /// the type that an impl or a trait block is for, the trait it implements, and whether that trait is another crate's
    pub owner: Option<String>,
    pub of_trait: Option<String>,
    pub tokens: TokenStream,
    /// the names of generic parameters in its scope: `T::new()` may be any type's
    pub generics: HashSet<String>,
}

#[derive(Default)]
pub struct File {
    pub path: PathBuf,
    pub rel: String,
    /// lines where statements outside every function begin, and lines of private `use`
    pub loose: BTreeSet<usize>,
    pub uses: BTreeSet<usize>,
    pub has_const: bool,
    /// the tokens of those statements: what the file's own constants name
    pub outer: Vec<TokenStream>,
    /// `use a::b as c`
    pub renamed: HashSet<String>,
    pub parsed: bool,
    pub text: String,
    /// a file of a library whose documentation `cargo test` runs
    pub library: bool,
    /// a file of an example or of a program
    pub program: bool,
    /// roots of crates, where the marks' module goes
    pub root: bool,
    /// string literals of `include_str!("x")` and its like: a line, a column, a length, and the file they name
    pub includes: Vec<(usize, usize, usize, PathBuf)>,
}

pub struct Project {
    pub root: PathBuf,
    pub files: Vec<File>,
    pub funcs: Vec<Func>,
    pub types: HashSet<String>,
    pub traits: HashSet<String>,
}

struct Reader {
    p: Project,
    index: HashMap<PathBuf, usize>,
    ids: HashMap<String, usize>,
}

/// where an item stands
#[derive(Clone)]
struct Place {
    file: usize,
    path: String,
    /// the folder where `mod x;` looks for its file
    dir: PathBuf,
    owner: Option<String>,
    of_trait: Option<String>,
    generics: HashSet<String>,
    in_test: bool,
}

pub fn read(m: &Metadata) -> Project {
    let mut r = Reader {
        p: Project { root: m.root.clone(), files: vec![], funcs: vec![], types: HashSet::new(), traits: HashSet::new() },
        index: HashMap::new(),
        ids: HashMap::new(),
    };
    for t in &m.targets {
        let dir = t.root.parent().unwrap_or(Path::new("")).to_path_buf();
        let before = r.p.files.len();
        r.file(&t.root, &t.name, dir, true, t.integration);
        r.p.files[before..].iter_mut().for_each(|f| (f.library, f.program) = (t.documented, t.program));
    }
    r.p
}

/// a file's path from the project's root, with forward slashes
pub fn relative(root: &Path, p: &Path) -> String {
    p.strip_prefix(root).unwrap_or(p).to_string_lossy().replace('\\', "/")
}

fn attr_is(attrs: &[syn::Attribute], name: &str) -> bool {
    attrs.iter().any(|a| a.path().segments.last().is_some_and(|s| s.ident == name))
}

/// `#[cfg(test)]`, or a `cfg` that needs it
fn for_tests(attrs: &[syn::Attribute]) -> bool {
    attrs.iter().any(|a| {
        a.path().is_ident("cfg") && {
            let t: String = a.meta.to_token_stream().to_string().split_whitespace().collect();
            t == "cfg(test)" || t.starts_with("cfg(all(test")
        }
    })
}

fn cfg_text(attrs: &[syn::Attribute]) -> String {
    attrs
        .iter()
        .filter(|a| a.path().is_ident("cfg"))
        .map(|a| a.meta.to_token_stream().to_string().split_whitespace().collect::<String>())
        .collect()
}

/// a type or a trait written without spaces: `Vec<T>`, `Add<Price>`
fn short(t: &impl ToTokens) -> String {
    let mut out = String::new();
    let mut word = false;
    for w in t.to_token_stream().to_string().split_whitespace() {
        let alnum = |c: Option<char>| c.is_some_and(|c| c.is_alphanumeric() || c == '_');
        if word && alnum(w.chars().next()) {
            out.push('_');
        }
        out.push_str(w);
        word = alnum(w.chars().last());
    }
    out.replace('|', "/")
}

/// the last name of a type's path: `Cart` of `&mut crate::cart::Cart<T>`
fn last_name(t: &syn::Type) -> Option<String> {
    match t {
        syn::Type::Path(p) => p.path.segments.last().map(|s| s.ident.to_string()),
        syn::Type::Reference(r) => last_name(&r.elem),
        syn::Type::Paren(p) => last_name(&p.elem),
        syn::Type::Group(p) => last_name(&p.elem),
        _ => None,
    }
}

fn first_line(span: Span, attrs: &[syn::Attribute]) -> usize {
    attrs.iter().map(|a| a.span().start().line).chain([span.start().line]).min().unwrap_or(1)
}

fn generics(g: &syn::Generics, more: &HashSet<String>) -> HashSet<String> {
    let mut s = more.clone();
    s.extend(g.type_params().map(|p| p.ident.to_string()));
    s
}

impl Reader {
    fn file(&mut self, path: &Path, module: &str, dir: PathBuf, root: bool, in_test: bool) {
        let key = crate::build::clean(path);
        if self.index.contains_key(&key) {
            return; // a file that two crates share: its first name stands
        }
        let Ok(text) = std::fs::read_to_string(&key) else { return };
        let at = self.p.files.len();
        self.index.insert(key.clone(), at);
        let rel = relative(&self.p.root, &key);
        self.p.files.push(File { path: key, rel: rel.clone(), root, ..Default::default() });
        // a byte mark at the start of a file is no part of the source, and a line is counted without it
        match syn::parse_file(text.strip_prefix('\u{feff}').unwrap_or(&text)) {
            Ok(tree) => {
                self.p.files[at].parsed = true;
                let place = Place { file: at, path: module.into(), dir, owner: None, of_trait: None, generics: HashSet::new(), in_test };
                self.items(&tree.items, &place);
                self.includes(&tree.to_token_stream(), at);
            }
            Err(e) => {
                eprintln!("cargo testoor: cannot read {rel}: {e} (line {}); a change to it concerns every test", e.span().start().line);
                self.p.files[at].loose.insert(1);
            }
        }
        self.p.files[at].text = text;
    }

    fn items(&mut self, items: &[syn::Item], at: &Place) {
        for i in items {
            match i {
                syn::Item::Fn(f) => {
                    let place = Place { generics: generics(&f.sig.generics, &at.generics), ..at.clone() };
                    self.func(&f.sig, &f.attrs, Some(&f.block), &place, f.to_token_stream());
                }
                syn::Item::Mod(m) => self.module(m, at),
                syn::Item::Impl(b) => {
                    let owner = last_name(&b.self_ty).unwrap_or_else(|| short(&b.self_ty));
                    let of = b.trait_.as_ref().map(|(_, p, _)| p);
                    let place = Place {
                        path: format!("{}::{}", at.path, short(&b.self_ty)),
                        owner: Some(owner),
                        of_trait: of.map(short),
                        generics: generics(&b.generics, &at.generics),
                        in_test: at.in_test || for_tests(&b.attrs),
                        ..at.clone()
                    };
                    self.loose(at.file, first_line(b.span(), &b.attrs));
                    for x in &b.items {
                        match x {
                            syn::ImplItem::Fn(f) => {
                                let p = Place { generics: generics(&f.sig.generics, &place.generics), ..place.clone() };
                                self.func(&f.sig, &f.attrs, Some(&f.block), &p, f.to_token_stream());
                            }
                            other => {
                                let kept = matches!(other, syn::ImplItem::Const(_) | syn::ImplItem::Macro(_));
                                self.outer(at.file, other.span(), &[], if kept { other.to_token_stream() } else { TokenStream::new() });
                            }
                        }
                    }
                }
                syn::Item::Trait(t) => {
                    self.p.traits.insert(t.ident.to_string());
                    let place = Place {
                        path: format!("{}::{}", at.path, t.ident),
                        owner: Some(t.ident.to_string()),
                        generics: generics(&t.generics, &at.generics),
                        ..at.clone()
                    };
                    self.loose(at.file, first_line(t.span(), &t.attrs));
                    for x in &t.items {
                        match x {
                            syn::TraitItem::Fn(f) if f.default.is_some() => {
                                let p = Place { generics: generics(&f.sig.generics, &place.generics), ..place.clone() };
                                self.func(&f.sig, &f.attrs, f.default.as_ref(), &p, f.to_token_stream());
                            }
                            other => {
                                let kept = matches!(other, syn::TraitItem::Const(_) | syn::TraitItem::Macro(_));
                                self.outer(at.file, other.span(), &[], if kept { other.to_token_stream() } else { TokenStream::new() });
                            }
                        }
                    }
                }
                syn::Item::Use(u) => {
                    self.renames(&u.tree, at.file);
                    let line = first_line(u.span(), &u.attrs);
                    if matches!(u.vis, syn::Visibility::Inherited) && u.attrs.is_empty() {
                        self.p.files[at.file].uses.insert(line);
                    } else {
                        self.loose(at.file, line);
                    }
                }
                syn::Item::Const(_) | syn::Item::Static(_) | syn::Item::Macro(_) => {
                    self.p.files[at.file].has_const = true;
                    self.outer(at.file, i.span(), &[], i.to_token_stream());
                }
                syn::Item::Struct(s) => {
                    self.p.types.insert(s.ident.to_string());
                    self.outer(at.file, s.span(), &s.attrs, TokenStream::new());
                }
                syn::Item::Enum(s) => {
                    self.p.types.insert(s.ident.to_string());
                    self.outer(at.file, s.span(), &s.attrs, TokenStream::new());
                }
                syn::Item::Union(s) => {
                    self.p.types.insert(s.ident.to_string());
                    self.outer(at.file, s.span(), &s.attrs, TokenStream::new());
                }
                other => self.outer(at.file, other.span(), &[], TokenStream::new()),
            }
        }
    }

    fn renames(&mut self, t: &syn::UseTree, file: usize) {
        match t {
            syn::UseTree::Path(p) => self.renames(&p.tree, file),
            syn::UseTree::Group(g) => g.items.iter().for_each(|x| self.renames(x, file)),
            syn::UseTree::Rename(r) => {
                self.p.files[file].renamed.insert(r.rename.to_string());
            }
            _ => {}
        }
    }

    fn loose(&mut self, file: usize, line: usize) {
        self.p.files[file].loose.insert(line);
    }

    fn outer(&mut self, file: usize, span: Span, attrs: &[syn::Attribute], tokens: TokenStream) {
        self.loose(file, first_line(span, attrs));
        self.p.files[file].outer.push(tokens);
    }

    fn module(&mut self, m: &syn::ItemMod, at: &Place) {
        let name = m.ident.to_string();
        let name = name.trim_start_matches("r#");
        let place = Place {
            path: format!("{}::{name}", at.path),
            dir: at.dir.join(name),
            in_test: at.in_test || for_tests(&m.attrs),
            ..at.clone()
        };
        let named = m.attrs.iter().find(|a| a.path().is_ident("path")).and_then(|a| match &a.meta {
            syn::Meta::NameValue(v) => match &v.value {
                syn::Expr::Lit(syn::ExprLit { lit: syn::Lit::Str(s), .. }) => Some(s.value()),
                _ => None,
            },
            _ => None,
        });
        self.loose(at.file, first_line(m.span(), &m.attrs));
        if let Some((_, items)) = &m.content {
            return self.items(items, &place);
        }
        if let Some(n) = named {
            let here = self.p.files[at.file].path.parent().unwrap_or(Path::new("")).to_path_buf();
            let p = here.join(n);
            let dir = p.parent().unwrap_or(Path::new("")).to_path_buf();
            return self.file(&p, &place.path, dir, false, place.in_test);
        }
        let flat = at.dir.join(format!("{name}.rs"));
        let deep = at.dir.join(name).join("mod.rs");
        let p = if flat.is_file() { flat } else { deep };
        self.file(&p, &place.path, place.dir.clone(), false, place.in_test);
    }

    fn func(&mut self, sig: &syn::Signature, attrs: &[syn::Attribute], body: Option<&syn::Block>, at: &Place, tokens: TokenStream) {
        let line = sig.span().start().line;
        let top = first_line(sig.span(), attrs);
        let body = match body {
            // the compiler may work out a `const fn` while it builds, which no run shows
            Some(b) if sig.constness.is_none() && !attr_is(attrs, "naked") => b,
            _ => {
                self.p.files[at.file].has_const = true;
                return self.outer(at.file, sig.span(), attrs, tokens);
            }
        };
        let plain = attrs.iter().all(|a| {
            ["doc", "inline", "must_use", "allow", "expect", "warn", "test", "ignore", "should_panic", "cold", "deprecated", "track_caller"]
                .iter()
                .any(|n| a.path().is_ident(n))
        });
        if top < line && !plain {
            self.loose(at.file, top); // an attribute that may rewrite the function, or say when it exists
        }
        let name = sig.ident.to_string();
        let test = attr_is(attrs, "test") || at.in_test;
        let mut id = format!("{}::{name}", at.path);
        if let Some(t) = &at.of_trait {
            id = format!("{id}@{t}");
        }
        if self.ids.contains_key(&id) {
            let c = cfg_text(attrs);
            if !c.is_empty() {
                id = format!("{id}#{}", c.replace('|', "/"));
            }
        }
        let n = self.ids.entry(id.clone()).or_insert(0);
        *n += 1;
        if *n > 1 {
            id = format!("{id}#{n}");
        }
        let start = match body.stmts.first() {
            Some(s) => s.span().start(),
            None => body.brace_token.span.close().start(),
        };
        // a statement's attributes stand before its span in no version of syn: the span begins at the first of them
        self.p.funcs.push(Func {
            id,
            name,
            file: at.file,
            line: if plain { top.min(line) } else { line },
            test,
            mark: (start.line, start.column),
            owner: at.owner.clone(),
            of_trait: at.of_trait.clone(),
            tokens,
            generics: at.generics.clone(),
        });
    }

    /// `include_str!("x")`: the file is named from the source's own folder, which the copy does not share
    fn includes(&mut self, t: &TokenStream, file: usize) {
        let v: Vec<TokenTree> = t.clone().into_iter().collect();
        for (i, x) in v.iter().enumerate() {
            if let TokenTree::Group(g) = x {
                let macro_name = (i >= 2).then(|| (&v[i - 2], &v[i - 1]));
                if let Some((TokenTree::Ident(n), TokenTree::Punct(p))) = macro_name {
                    if p.as_char() == '!' && ["include_str", "include_bytes", "include"].iter().any(|k| n == k) {
                        if let Some(TokenTree::Literal(l)) = g.stream().into_iter().next() {
                            if let Ok(s) = syn::parse_str::<syn::LitStr>(&l.to_string()) {
                                let f = &mut self.p.files[file];
                                let to = f.path.parent().unwrap_or(Path::new("")).join(s.value());
                                let (a, b) = (l.span().start(), l.span().end());
                                if a.line == b.line && to.exists() {
                                    f.includes.push((a.line, a.column, b.column - a.column, to));
                                }
                            }
                        }
                    }
                }
                self.includes(&g.stream(), file);
            }
        }
    }
}

/// How many of these lines of documentation begin a block of Rust; None is a line that is no documentation.
fn blocks<'a>(lines: impl Iterator<Item = Option<&'a str>>) -> usize {
    let rust = |w: &str| {
        let begins = ["edition", "ignore", "E0"].iter().any(|x| w.starts_with(x));
        w.is_empty() || begins || ["rust", "no_run", "should_panic", "compile_fail", "standalone_crate"].contains(&w)
    };
    let mut n = 0;
    let mut open: Option<&str> = None;
    for line in lines {
        let doc = line.map_or("", str::trim_start);
        let fence = ["```", "~~~"].into_iter().find(|x| doc.starts_with(x));
        match (open, fence) {
            _ if line.is_none() => open = None,
            (None, Some(x)) => {
                open = Some(x);
                n += doc.trim_start_matches(['`', '~']).split([',', ' ', '\t']).all(|w| rust(w.trim())) as usize;
            }
            (Some(x), Some(y)) if x == y => open = None,
            _ => {}
        }
    }
    n
}

/// How many examples of the documentation `cargo test` runs in the libraries' files: the blocks of Rust in the comments
/// `///` and `//!`, and in a page that the documentation includes, such as the README.
pub fn examples(p: &Project) -> usize {
    let mut n = 0;
    for f in p.files.iter().filter(|f| f.library) {
        n += blocks(f.text.lines().map(|l| {
            let t = l.trim_start();
            t.strip_prefix("///").or(t.strip_prefix("//!"))
        }));
        for l in f.text.lines().filter(|l| l.trim_start().starts_with('#') && l.contains("doc")) {
            let page = l.split_once("include_str!(\"").and_then(|x| x.1.split_once('"')).map(|x| x.0);
            let text = page.and_then(|x| std::fs::read_to_string(f.path.parent()?.join(x)).ok());
            n += text.map_or(0, |t| blocks(t.lines().map(Some)));
        }
    }
    n
}

/// The marked copy of a file: the same lines, each function beginning with its mark.
pub fn marked(p: &Project, file: usize) -> String {
    let f = &p.files[file];
    let mut at: BTreeMap<(usize, usize), (usize, String)> = BTreeMap::new();
    if f.parsed {
        for x in p.funcs.iter().filter(|x| x.file == file) {
            let kind = if x.test { "test" } else { "node" };
            let mark = format!(
                "{{static M:crate::__testoor::Mark=crate::__testoor::Mark::new(false);crate::__testoor::ran(&M,\"{kind} {}\");}}",
                x.id.replace('\\', "\\\\").replace('"', "\\\"")
            );
            at.insert(x.mark, (0, mark));
        }
        for (line, col, len, to) in &f.includes {
            at.insert((*line, *col), (*len, format!("{:?}", to.to_string_lossy())));
        }
    }
    let mut out = String::with_capacity(f.text.len() * 2);
    for (n, line) in f.text.strip_prefix('\u{feff}').unwrap_or(&f.text).split_inclusive('\n').enumerate() {
        let mut from = 0; // a column counts characters
        let chars: Vec<(usize, char)> = line.char_indices().collect();
        let byte = |c: usize| chars.get(c).map_or(line.len(), |x| x.0);
        for ((_, col), (len, text)) in at.range((n + 1, 0)..(n + 2, 0)) {
            out.push_str(&line[byte(from)..byte(*col)]);
            out.push_str(text);
            from = col + len;
        }
        out.push_str(&line[byte(from)..]);
    }
    if f.root && f.parsed {
        out.push_str(MARKS);
    }
    out
}

const MARKS: &str = r#"
#[doc(hidden)] #[allow(warnings, clippy::all)] pub mod __testoor { extern crate std; use std::{io::Write, prelude::v1::*, sync::{Mutex, OnceLock}, fs::File};
pub use std::sync::atomic::AtomicBool as Mark; static OUT: OnceLock<Option<Mutex<File>>> = OnceLock::new(); static STOP: OnceLock<Option<String>> = OnceLock::new();
std::thread_local! { static BUSY: std::cell::Cell<bool> = const { std::cell::Cell::new(false) }; }
#[inline] pub fn ran(m: &Mark, what: &str) { if !m.load(std::sync::atomic::Ordering::Relaxed) { first(m, what) } }
// the program may bring the allocator that this very function uses: a function met while a mark is written waits for its next call
#[cold] fn first(m: &Mark, what: &str) { if BUSY.try_with(|b| b.replace(true)).unwrap_or(true) { return; }
// `cargo testoor mutate` names one function, which stops here at every call
let stop = STOP.get_or_init(|| std::env::var("TESTOOR_STOP").ok()).as_deref() == Some(what);
if !stop && !m.swap(true, std::sync::atomic::Ordering::Relaxed) {
let out = OUT.get_or_init(|| std::env::var_os("TESTOOR_NODES").and_then(|p| std::fs::OpenOptions::new().create(true).append(true).open(p).ok()).map(Mutex::new));
if let Some(f) = out { let line = std::format!("[testoor {what}]\n"); let _ = f.lock().unwrap_or_else(|e| e.into_inner()).write_all(line.as_bytes()); } }
if stop { if let Some(p) = std::env::var_os("TESTOOR_STOPPED") { let _ = File::create(p); } }
let _ = BUSY.try_with(|b| b.set(false));
if stop { std::panic!("a mutant of testoor") } } }
"#;
