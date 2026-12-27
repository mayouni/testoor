//! The inputs that a text describes, their order, and those simpler than one that fails: the same, in the same order, as
//! Testoor's core gives them (TESTOOR_PROTOCOL_3.md, section 4). `golden/protocol3/domains/` holds the core's answers.

use crate::Value;
use std::collections::HashSet;

const EXACT: u64 = 1 << 53;
const JOINT: usize = 400;

/// a value in the form that its simpler ones need
#[derive(Clone, PartialEq, Eq, Hash, Debug)]
pub enum Val {
    Int(i64),
    /// a place: of a decimal on its grid, of an option in its list
    Pos(i64),
    Text(Vec<char>),
    List(Vec<Val>),
    /// which kind of an `either`, and the value
    Alt(usize, Box<Val>),
}

#[derive(Debug)]
pub enum Kind {
    Int { lo: i64, hi: i64 },
    Dec { lo: i64, last: i64, step: i64, places: usize },
    One(Vec<String>),
    Text { lo: i64, hi: i64, letters: Vec<char> },
    List { lo: i64, hi: i64, item: Box<Kind> },
    Either(Vec<Kind>),
}

#[derive(Debug)]
pub struct Domain {
    pub names: Vec<String>,
    pub kinds: Vec<Kind>,
    /// how many inputs there are; None when they pass 2^53
    pub size: Option<u64>,
}

type Read<T> = Result<T, String>;

fn trim(s: &str) -> &str {
    s.trim_matches(' ')
}

/// the values, separated by `;`: one that stands between the two quotes of a text's letters separates nothing
fn parts(text: &str) -> Vec<&str> {
    let (mut out, mut from, mut i) = (vec![], 0, 0);
    while i < text.len() {
        let rest = &text.as_bytes()[i..];
        let letters = rest.starts_with(b" of \"").then(|| rest[5..].iter().position(|c| *c == b'"')).flatten();
        if let Some(end) = letters {
            i += 5 + end + 1;
        } else {
            i += 1;
            if rest[0] == b';' {
                out.push(&text[from..i - 1]);
                from = i;
            }
        }
    }
    out.push(&text[from..]);
    out
}

fn whole(s: &str) -> Read<i64> {
    s.parse().map_err(|_| format!("{s:?} is not a whole number"))
}

fn ends(s: &str) -> Read<(&str, &str)> {
    let (a, b) = s.split_once("..").ok_or(format!("{s:?} is not of the form A..B"))?;
    Ok((trim(a), trim(b)))
}

fn decimal(s: &str) -> Read<(i64, usize)> {
    let no = || format!("{s:?} is not a decimal number");
    let (neg, digits) = s.strip_prefix('-').map_or((false, s), |x| (true, x));
    let (a, b) = digits.split_once('.').unwrap_or((digits, ""));
    let all = format!("{a}{b}");
    if all.is_empty() || b.len() > 9 || !all.bytes().all(|c| c.is_ascii_digit()) {
        return Err(no());
    }
    let n: i64 = all.parse().map_err(|_| no())?;
    Ok((if neg { -n } else { n }, b.len()))
}

fn lengths(rest: &str) -> Read<(i64, i64, &str)> {
    let (range, of) = rest.split_once(" of ").ok_or(format!("{rest:?} has no `of`"))?;
    let (a, b) = ends(range)?;
    let (lo, hi) = (whole(a)?, whole(b)?);
    if lo < 0 || lo > hi || hi > 10_000 {
        return Err(format!("{range:?} is no range of lengths (0 to 10000)"));
    }
    Ok((lo, hi, trim(of)))
}

fn alphabet(name: &str) -> Read<Vec<char>> {
    let span = |a: u32, b: u32| (a..=b).filter_map(char::from_u32);
    let one = |name: &str| -> Option<Vec<char>> {
        Some(match name {
            "ascii" => span(97, 122).chain(span(65, 90)).chain(span(48, 57)).chain([' ']).chain(span(33, 126).filter(|c| !c.is_ascii_alphanumeric())).collect(),
            "latin" => span(0xE0, 0xFF).filter(|c| *c != '\u{f7}').collect(),
            "greek" => span(0x3B1, 0x3C9).collect(),
            "hebrew" => span(0x5D0, 0x5EA).collect(),
            "arabic" => span(0x621, 0x64A).collect(),
            "cjk" => span(0x4E00, 0x4E9F).collect(),
            "emoji" => span(0x1F600, 0x1F64F).collect(),
            _ => return None,
        })
    };
    if name == "mixed" {
        return Ok(["ascii", "latin", "greek", "hebrew", "arabic", "cjk", "emoji"].iter().filter_map(|n| one(n)).flatten().collect());
    }
    one(name).ok_or(format!("no alphabet named {name:?}: ascii, latin, greek, hebrew, arabic, cjk, emoji, mixed, or letters between double quotes"))
}

fn kind(text: &str) -> Read<Kind> {
    let text = trim(text);
    let (word, rest) = text.split_once(' ').unwrap_or((text, ""));
    let rest = trim(rest);
    match word {
        "int" => {
            let (a, b) = ends(rest)?;
            let (lo, hi) = (whole(a)?, whole(b)?);
            if lo > hi {
                return Err(format!("{rest} goes from the greater to the lesser"));
            }
            Ok(Kind::Int { lo, hi })
        }
        "dec" => {
            let (range, step) = rest.split_once(" step ").ok_or("a dec is written A..B step S")?;
            let (a, b) = ends(range)?;
            let n = [decimal(a)?, decimal(b)?, decimal(trim(step))?];
            let places = n.iter().map(|x| x.1).max().unwrap_or(0);
            let scaled = |(v, p): (i64, usize)| v.checked_mul(10i64.pow((places - p) as u32));
            match (scaled(n[0]), scaled(n[1]), scaled(n[2])) {
                (Some(lo), Some(hi), Some(step)) if lo <= hi && step > 0 && hi.checked_sub(lo).is_some() => Ok(Kind::Dec { lo, last: (hi - lo) / step, step, places }),
                _ => Err(format!("{rest:?} holds no value")),
            }
        }
        "one" => {
            let options: Vec<String> = rest.split('|').map(|o| trim(o).to_string()).collect();
            let each: HashSet<&String> = options.iter().collect();
            if options.iter().any(String::is_empty) || each.len() < options.len() {
                return Err(format!("{rest:?} has an option that is empty or written twice"));
            }
            Ok(Kind::One(options))
        }
        "text" => {
            let (lo, hi, of) = lengths(rest)?;
            let quoted = of.len() >= 2 && of.starts_with('"') && of.ends_with('"');
            let letters: Vec<char> = if quoted { of[1..of.len() - 1].chars().collect() } else { alphabet(of)? };
            if letters.is_empty() || letters.iter().collect::<HashSet<_>>().len() < letters.len() {
                return Err(format!("the letters {of} are none, or hold one twice"));
            }
            Ok(Kind::Text { lo, hi, letters })
        }
        "list" => {
            let (lo, hi, of) = lengths(rest)?;
            Ok(Kind::List { lo, hi, item: Box::new(kind(of)?) })
        }
        "either" => {
            let parts: Vec<&str> = rest.split(" or ").map(trim).collect();
            if parts.len() < 2 || parts.iter().any(|p| p.split(' ').next() == Some("either")) {
                return Err("either takes two kinds or more, none of them an either".into());
            }
            Ok(Kind::Either(parts.into_iter().map(kind).collect::<Read<_>>()?))
        }
        _ => Err(format!("no kind named {word:?}: int, dec, one, text, list, either")),
    }
}

fn times(x: u64, y: u64) -> u64 {
    x.checked_mul(y).unwrap_or(EXACT + 1).min(EXACT + 1)
}

/// splitmix64, over the seed's bits and the number of the draw and of the argument
struct Rng(u64);

impl Rng {
    fn new(seed: f64, stream: u64) -> Rng {
        Rng(seed.to_bits().wrapping_add((stream + 1).wrapping_mul(0x9E37_79B9_7F4A_7C15)))
    }
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    fn below(&mut self, n: u64) -> u64 {
        if n == 0 { 0 } else { self.next() % n }
    }
    fn length(&mut self, lo: i64, hi: i64) -> usize {
        (lo as u64 + self.below((hi - lo) as u64 + 1)) as usize
    }
}

/// from v toward its origin, the distance halved each time: far first, never v
fn toward(v: i64, origin: i64) -> Vec<i64> {
    let (v, mut d) = (v as i128, v as i128 - origin as i128);
    let mut out: Vec<i64> = vec![];
    while d != 0 {
        let c = (v - d) as i64;
        if !out.contains(&c) {
            out.push(c);
        }
        d /= 2;
    }
    out
}

fn without<T: Clone>(xs: &[T], i: usize) -> Vec<T> {
    [&xs[..i], &xs[i + 1..]].concat()
}

fn with<T: Clone>(xs: &[T], i: usize, x: T) -> Vec<T> {
    let mut c = xs.to_vec();
    c[i] = x;
    c
}

/// shorter first (the least length, half way to it, each item left out), then `each` item in place, simpler
fn shrunk<T: Clone + Eq + std::hash::Hash>(cur: &[T], lo: i64, each: impl Fn(&T) -> Vec<T>) -> Vec<Vec<T>> {
    let (n, lo) = (cur.len(), lo as usize);
    let mut all: Vec<Vec<T>> = vec![];
    if lo < n {
        all.push(cur[..lo].to_vec());
        all.push(cur[..lo + (n - lo) / 2].to_vec());
        all.extend((0..n).map(|i| without(cur, i)));
    }
    for (i, x) in cur.iter().enumerate() {
        all.extend(each(x).into_iter().map(|s| with(cur, i, s)));
    }
    let mut seen: HashSet<Vec<T>> = HashSet::from([cur.to_vec()]);
    all.retain(|c| seen.insert(c.clone()));
    all
}

/// the i-th of all sequences of `lo` or more places over k values: shorter first, the last place fastest
fn digits(mut i: u64, k: u64, lo: i64) -> Vec<u64> {
    let mut n = lo as u32;
    loop {
        let count = (0..n).fold(1, |c, _| times(c, k));
        if i < count {
            break;
        }
        i -= count;
        n += 1;
    }
    let mut out = vec![0; n as usize];
    for d in out.iter_mut().rev() {
        *d = i % k;
        i /= k;
    }
    out
}

impl Kind {
    fn size(&self) -> u64 {
        let sequences = |k: u64, lo: i64, hi: i64| {
            let (mut total, mut power) = (0u64, 1u64);
            for n in 0..=hi {
                if n >= lo {
                    total = total.saturating_add(power);
                }
                if total > EXACT {
                    return EXACT + 1;
                }
                power = times(power, k);
            }
            total
        };
        match self {
            Kind::Int { lo, hi } => ((*hi as i128 - *lo as i128) as u64).saturating_add(1),
            Kind::Dec { last, .. } => *last as u64 + 1,
            Kind::One(o) => o.len() as u64,
            Kind::Text { lo, hi, letters } => sequences(letters.len() as u64, *lo, *hi),
            Kind::List { lo, hi, item } => sequences(item.size(), *lo, *hi),
            Kind::Either(kinds) => kinds.iter().fold(0u64, |t, k| t.saturating_add(k.size())).min(EXACT + 1),
        }
    }

    pub fn origin(&self) -> Val {
        match self {
            Kind::Int { lo, hi } => Val::Int(if *lo >= 0 { *lo } else if *hi <= 0 { *hi } else { 0 }),
            Kind::Dec { lo, last, step, .. } => Val::Pos(if *lo >= 0 {
                0
            } else if lo + last * step <= 0 {
                *last
            } else {
                let k = -lo / step;
                let v = lo + k * step;
                if k < *last && v + step < -v { k + 1 } else { k }
            }),
            Kind::One(_) => Val::Pos(0),
            Kind::Text { lo, letters, .. } => Val::Text(vec![letters[0]; *lo as usize]),
            Kind::List { lo, item, .. } => Val::List(vec![item.origin(); *lo as usize]),
            Kind::Either(kinds) => Val::Alt(0, Box::new(kinds[0].origin())),
        }
    }

    fn nth(&self, i: u64) -> Val {
        match self {
            Kind::Int { lo, .. } => Val::Int((*lo as i128 + i as i128) as i64),
            Kind::Dec { .. } | Kind::One(_) => Val::Pos(i as i64),
            Kind::Text { lo, letters, .. } => Val::Text(digits(i, letters.len() as u64, *lo).into_iter().map(|d| letters[d as usize]).collect()),
            Kind::List { lo, item, .. } => Val::List(digits(i, item.size(), *lo).into_iter().map(|d| item.nth(d)).collect()),
            Kind::Either(kinds) => {
                let mut i = i;
                for (w, k) in kinds.iter().enumerate() {
                    if i < k.size() {
                        return Val::Alt(w, Box::new(k.nth(i)));
                    }
                    i -= k.size();
                }
                unreachable!("a place past the last value")
            }
        }
    }

    fn draw(&self, rng: &mut Rng) -> Val {
        match self {
            Kind::Int { lo, hi } => {
                let span = (*hi as i128 - *lo as i128) as u64;
                let off = if span == u64::MAX { rng.next() } else { rng.below(span + 1) };
                Val::Int((*lo as i128 + off as i128) as i64)
            }
            Kind::Dec { .. } | Kind::One(_) => Val::Pos(rng.below(self.size()) as i64),
            Kind::Text { lo, hi, letters } => Val::Text((0..rng.length(*lo, *hi)).map(|_| letters[rng.below(letters.len() as u64) as usize]).collect()),
            Kind::List { lo, hi, item } => Val::List((0..rng.length(*lo, *hi)).map(|_| item.draw(rng)).collect()),
            Kind::Either(kinds) => {
                let w = rng.below(kinds.len() as u64) as usize;
                Val::Alt(w, Box::new(kinds[w].draw(rng)))
            }
        }
    }

    fn simpler(&self, v: &Val) -> Vec<Val> {
        match (self, v) {
            (Kind::Int { .. }, Val::Int(x)) => {
                let Val::Int(o) = self.origin() else { return vec![] };
                toward(*x, o).into_iter().map(Val::Int).collect()
            }
            (Kind::Dec { .. }, Val::Pos(x)) => {
                let Val::Pos(o) = self.origin() else { return vec![] };
                toward(*x, o).into_iter().map(Val::Pos).collect()
            }
            (Kind::One(_), Val::Pos(x)) => (0..*x).map(Val::Pos).collect(),
            (Kind::Text { lo, letters, .. }, Val::Text(t)) => {
                let easier = |c: &char| {
                    let at = letters.iter().position(|l| l == c).unwrap_or(0) as i64;
                    toward(at, 0).into_iter().map(|p| letters[p as usize]).collect()
                };
                shrunk(t, *lo, easier).into_iter().map(Val::Text).collect()
            }
            (Kind::List { lo, item, .. }, Val::List(l)) => shrunk(l, *lo, |x| item.simpler(x)).into_iter().map(Val::List).collect(),
            (Kind::Either(kinds), Val::Alt(w, x)) => {
                let before = kinds[..*w].iter().enumerate().map(|(e, k)| Val::Alt(e, Box::new(k.origin())));
                before.chain(kinds[*w].simpler(x).into_iter().map(|s| Val::Alt(*w, Box::new(s)))).collect()
            }
            _ => vec![],
        }
    }

    /// what a test receives, and what the record writes
    pub fn shown(&self, v: &Val) -> Value {
        match (self, v) {
            (_, Val::Int(x)) => Value::Int(*x),
            (Kind::Dec { lo, step, places, .. }, Val::Pos(p)) => {
                let n = lo + p * step;
                let mut s = format!("{:0>1$}", n.unsigned_abs(), places + 1);
                if *places > 0 {
                    s.insert(s.len() - places, '.');
                }
                Value::Text(if n < 0 { format!("-{s}") } else { s })
            }
            (Kind::One(o), Val::Pos(p)) => Value::Text(o[*p as usize].clone()),
            (Kind::List { item, .. }, Val::List(l)) => Value::List(l.iter().map(|x| item.shown(x)).collect()),
            (Kind::Either(kinds), Val::Alt(w, x)) => kinds[*w].shown(x),
            (_, Val::Text(t)) => Value::Text(t.iter().collect()),
            _ => unreachable!("a value of another kind"),
        }
    }
}

impl Domain {
    pub fn read(text: &str) -> Read<Domain> {
        let mut d = Domain { names: vec![], kinds: vec![], size: None };
        for part in parts(text).into_iter().map(trim).filter(|p| !p.is_empty()) {
            let (name, rest) = part.split_once(' ').unwrap_or((part, ""));
            let mut letters = name.bytes();
            let begins = letters.next().is_some_and(|c| c.is_ascii_alphabetic() || c == b'_');
            if !begins || !letters.all(|c| c.is_ascii_alphanumeric() || c == b'_') {
                return Err(format!("{name:?} is no name for a value, in {text:?}"));
            }
            if d.names.iter().any(|n| n.eq_ignore_ascii_case(name)) {
                return Err(format!("{name} is described twice, in {text:?}"));
            }
            d.names.push(name.into());
            d.kinds.push(kind(rest)?);
        }
        if d.names.is_empty() {
            return Err("the text describes no input".into());
        }
        d.size = Some(d.kinds.iter().fold(1, |s, k| times(s, k.size()))).filter(|s| *s <= EXACT);
        Ok(d)
    }

    /// are all the inputs tried, with so many tries?
    pub fn every(&self, tries: u64) -> bool {
        self.size.is_some_and(|s| s <= tries)
    }

    /// how many inputs are tried
    pub fn count(&self, tries: u64) -> u64 {
        self.size.unwrap_or(u64::MAX).min(tries)
    }

    /// the j-th input: of all of them in order when all are tried, else the simplest and then draws
    pub fn input(&self, seed: f64, tries: u64, j: u64) -> Vec<Val> {
        if self.every(tries) {
            let mut i = j;
            let mut out: Vec<Val> = self
                .kinds
                .iter()
                .rev()
                .map(|k| {
                    let d = i % k.size();
                    i /= k.size();
                    k.nth(d)
                })
                .collect();
            out.reverse();
            return out;
        }
        if j == 0 {
            return self.kinds.iter().map(Kind::origin).collect();
        }
        self.kinds.iter().enumerate().map(|(p, k)| k.draw(&mut Rng::new(seed, j * 1024 + p as u64))).collect()
    }

    pub fn simpler(&self, v: &[Val]) -> Vec<Vec<Val>> {
        let mut out: Vec<Vec<Val>> = vec![];
        for (p, k) in self.kinds.iter().enumerate() {
            out.extend(k.simpler(&v[p]).into_iter().map(|s| with(v, p, s)));
        }
        // two lists together, an item out of each: the same place first, then every other pair
        let lists: Vec<(usize, i64, &Vec<Val>)> = (self.kinds.iter().enumerate())
            .filter_map(|(p, k)| match (k, &v[p]) {
                (Kind::List { lo, .. }, Val::List(l)) => Some((p, *lo, l)),
                _ => None,
            })
            .collect();
        let mut n = 0;
        for (x, (p, lo, a)) in lists.iter().enumerate() {
            for (q, lo2, b) in &lists[x + 1..] {
                if a.len() as i64 - 1 < *lo || b.len() as i64 - 1 < *lo2 || a.is_empty() || b.is_empty() {
                    continue;
                }
                let same = (0..a.len().min(b.len())).map(|i| (i, i));
                let others = (0..a.len()).flat_map(|i| (0..b.len()).filter(move |j| *j != i).map(move |j| (i, j)));
                for (i, j) in same.chain(others) {
                    if n >= JOINT {
                        return out;
                    }
                    n += 1;
                    let mut c = v.to_vec();
                    c[*p] = Val::List(without(a, i));
                    c[*q] = Val::List(without(b, j));
                    out.push(c);
                }
            }
        }
        out
    }

    pub fn shown(&self, v: &[Val]) -> Vec<(String, Value)> {
        (0..v.len()).map(|p| (self.names[p].clone(), self.kinds[p].shown(&v[p]))).collect()
    }
}
