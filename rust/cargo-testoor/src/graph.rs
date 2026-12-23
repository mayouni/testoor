//! The project's graph, as the lines that `testoor graph --lines` reads.
//!
//! A call is followed by the names written in a function, since the sources alone do not give every type:
//!
//! - `total(x)`: each free function named `total`; `Cart::total`: those of a `Cart`; `x.total()`: every method so named;
//! - a function named without being called counts as called by whoever names it, inside a macro too;
//! - an operator, `?`, `for`: the methods that the program writes for them;
//! - a type that is named: the methods written for it that another crate's trait asks for (`Drop`, `Display`), since
//!   that crate may call them.
//!
//! A name that could be two functions is a call to both: the graph may hold a call that never happens, and is not to miss
//! one that does. A function that a macro writes is in no graph: its lines belong to no function, and a change to them
//! concerns every test.

use crate::source::{Func, Project};
use proc_macro2::{TokenStream, TokenTree};
use std::collections::{BTreeSet, HashMap};
use std::fmt::Write;

fn flat(t: TokenStream, out: &mut Vec<String>) {
    for x in t {
        match x {
            TokenTree::Group(g) => {
                let (a, b) = match g.delimiter() {
                    proc_macro2::Delimiter::Parenthesis => ("(", ")"),
                    proc_macro2::Delimiter::Bracket => ("[", "]"),
                    proc_macro2::Delimiter::Brace => ("{", "}"),
                    proc_macro2::Delimiter::None => ("", ""),
                };
                out.push(a.into());
                flat(g.stream(), out);
                out.push(b.into());
            }
            TokenTree::Ident(i) => out.push(i.to_string().trim_start_matches("r#").into()),
            TokenTree::Punct(p) => out.push(p.as_char().to_string()),
            TokenTree::Literal(l) => {
                let s = l.to_string();
                // `format!("{x:?}")` names x in its text, and Rust writes x with its Display or Debug
                out.push(if s.starts_with('"') && s.contains('{') { "{format}".into() } else { "0".into() });
            }
        }
    }
}

const OPERATORS: &[(&str, &[&str])] = &[
    ("+", &["add", "add_assign"]),
    ("-", &["sub", "sub_assign", "neg"]),
    ("*", &["mul", "mul_assign", "deref", "deref_mut"]),
    ("/", &["div", "div_assign"]),
    ("%", &["rem", "rem_assign"]),
    ("&", &["bitand", "bitand_assign"]),
    ("|", &["bitor", "bitor_assign"]),
    ("^", &["bitxor", "bitxor_assign"]),
    ("!", &["not"]),
    ("<", &["lt", "partial_cmp", "shl", "le"]),
    (">", &["gt", "partial_cmp", "shr", "ge"]),
    ("=", &["eq", "ne"]),
    ("?", &["from", "from_residual", "branch"]),
    ("[", &["index", "index_mut"]),
    (".", &["deref", "deref_mut"]),
    ("for", &["next", "into_iter"]),
    ("await", &["poll", "into_future"]),
    ("{format}", &["fmt"]),
];

/// methods of another crate's traits that call a type's own: `x.to_string()` is `fmt`, `x.into()` is `from`
const THROUGH: &[(&str, &str)] = &[
    ("to_string", "fmt"),
    ("into", "from"),
    ("try_into", "try_from"),
    ("parse", "from_str"),
    ("collect", "from_iter"),
    ("extend", "extend"),
    ("clone_from", "clone"),
    ("to_owned", "clone"),
    ("sort", "cmp"),
    ("max", "cmp"),
    ("min", "cmp"),
    ("unwrap_or_default", "default"),
    ("sum", "add"),
    ("contains", "eq"),
];

struct Names<'a> {
    p: &'a Project,
    by_name: HashMap<&'a str, Vec<usize>>,
    /// for a type: the methods that an outside trait asks of it
    asked: HashMap<&'a str, Vec<usize>>,
}

impl<'a> Names<'a> {
    fn new(p: &'a Project) -> Self {
        let mut n = Names { p, by_name: HashMap::new(), asked: HashMap::new() };
        for (i, f) in p.funcs.iter().enumerate().filter(|(_, f)| !f.test) {
            n.by_name.entry(&f.name).or_default().push(i);
            if let (Some(o), Some(t)) = (&f.owner, &f.of_trait) {
                let t = t.split('<').next().unwrap_or(t).rsplit("::").next().unwrap_or(t);
                if !p.traits.contains(t) {
                    n.asked.entry(o).or_default().push(i);
                }
            }
        }
        n
    }

    /// the functions that `tokens` may call
    fn calls(&self, tokens: TokenStream, me: Option<&Func>, file: usize) -> BTreeSet<usize> {
        let mut t = vec![];
        flat(tokens, &mut t);
        let mut out = BTreeSet::new();
        let at = |i: usize| t.get(i).map_or("", String::as_str);
        for i in 0..t.len() {
            let w = at(i);
            if let Some((_, names)) = OPERATORS.iter().find(|x| x.0 == w) {
                for n in names.iter() {
                    out.extend(self.by_name.get(n).into_iter().flatten().filter(|f| self.p.funcs[**f].of_trait.is_some()));
                }
            }
            if !w.starts_with(|c: char| c.is_alphabetic() || c == '_') {
                continue;
            }
            out.extend(self.asked.get(w).into_iter().flatten());
            if w == "Self" {
                if let Some(o) = me.and_then(|m| m.owner.as_deref()) {
                    out.extend(self.asked.get(o).into_iter().flatten());
                }
            }
            if let Some((_, n)) = THROUGH.iter().find(|x| x.0 == w) {
                out.extend(self.by_name.get(n).into_iter().flatten().filter(|f| self.p.funcs[**f].of_trait.is_some()));
            }
            let Some(all) = self.by_name.get(w) else { continue };
            if at(i.wrapping_sub(1)) == "." {
                out.extend(all.iter().filter(|f| self.p.funcs[**f].owner.is_some()));
            } else if i > 2 && at(i - 1) == ":" && at(i - 2) == ":" {
                // `Cart::total`, `orders::total`, `Vec::<T>::new`, `<T as Trait>::x`
                let q = at(i - 3);
                let of = if q == "Self" { me.and_then(|m| m.owner.as_deref()).unwrap_or(q) } else { q };
                let generic = me.is_some_and(|m| m.generics.contains(q)) || q == ">" || self.p.files[file].renamed.contains(q) || q == "Self";
                if generic || self.p.traits.contains(of) {
                    out.extend(all);
                } else if self.p.types.contains(of) {
                    out.extend(all.iter().filter(|f| {
                        let g = &self.p.funcs[**f];
                        // its own, or one that a trait gives it with a body of its own
                        g.owner.as_deref() == Some(of) || g.owner.as_ref().is_some_and(|o| self.p.traits.contains(o))
                    }));
                } else {
                    out.extend(all.iter().filter(|f| self.p.funcs[**f].owner.is_none())); // a module's
                }
            } else {
                out.extend(all.iter().filter(|f| self.p.funcs[**f].owner.is_none()));
            }
        }
        out
    }
}

pub fn lines(p: &Project) -> String {
    let names = Names::new(p);
    let mut out = String::from("LANG|rust\nLOOKED|late\n");
    let mut calls = String::new();
    for (n, f) in p.files.iter().enumerate() {
        let _ = writeln!(out, "FILE|{}", f.rel);
        let mut rows: Vec<(usize, u8, String)> = vec![];
        for x in p.funcs.iter().filter(|x| x.file == n) {
            rows.push((x.line, 1, format!("{}|{}|{}|{}", if x.test { "TEST" } else { "NODE" }, x.id, x.name, x.line)));
        }
        rows.extend(f.loose.iter().map(|l| (*l, 0, format!("CLASS|<top>:{}||{l}", f.rel))));
        // a private `use` gives its names to its own file, unless a constant there is worked out with them
        let name = if f.has_const { format!("<top>:{}", f.rel) } else { format!("<file>:{}", f.rel) };
        rows.extend(f.uses.iter().map(|l| (*l, 0, format!("CLASS|{name}||{l}"))));
        rows.sort();
        for r in rows {
            let _ = writeln!(out, "{}", r.2);
        }
        for t in &f.outer {
            for c in names.calls(t.clone(), None, n) {
                let _ = writeln!(out, "CALL|<top>|{}|static", p.funcs[c].id);
            }
        }
    }
    for f in &p.funcs {
        for c in names.calls(f.tokens.clone(), Some(f), f.file) {
            if p.funcs[c].id != f.id {
                let _ = writeln!(calls, "CALL|{}|{}|static", f.id, p.funcs[c].id);
            }
        }
    }
    out + &calls
}
