//! Rules checked on many inputs: one that holds, one tried on every value, one that is false.
//!
//! ```
//! assert_eq!(money::halve(5), 2);
//! ```
//!
//! ```text
//! no example: this is a text
//! ```
#![doc = include_str!("../GUIDE.md")]

pub fn join(a: &str, b: &str) -> String {
    format!("{a}{b}")
}

/// ```should_panic
/// assert_eq!(money::halve(5), 3);
/// ```
pub fn halve(n: u32) -> u32 {
    n / 2
}

pub fn half_and_back(xs: &[i64]) -> i64 {
    xs.iter().map(|x| x.div_euclid(2) * 2).sum()
}

pub fn plain() -> i32 {
    1
}

#[cfg(test)]
mod tests {
    use super::*;
    use testoor_inputs::{for_all, Rule};

    #[test]
    fn joins() {
        Rule::new("a text 0..3 of mixed; b text 0..3 of mixed").about("money::join").check(|x| {
            let (a, b): (String, String) = (x.get("a"), x.get("b"));
            assert_eq!(join(&a, &b).len(), a.len() + b.len());
        });
    }

    #[test]
    fn a_half_is_no_more() {
        Rule::new("n int 0..50").about("money::halve").check(|x| assert!(halve(x.get("n")) <= x.get("n")));
    }

    #[test]
    fn adds_up() {
        Rule::new("xs list 0..6 of int -5..5").tries(200).check(|x| {
            let xs: Vec<i64> = x.get("xs");
            assert_eq!(half_and_back(&xs), xs.iter().sum::<i64>());
        });
    }

    #[test]
    fn two_rules() {
        for_all("n int 0..3", |x| assert!(x.get::<i64>("n") < 4));
        for_all("n int 0..5", |x| assert!(x.get::<i64>("n") < 6));
    }

    #[test]
    #[should_panic(expected = "for_all: false for {\"n\":3}")]
    fn known_to_be_false() {
        for_all("n int 0..9", |x| assert!(x.get::<i64>("n") < 3));
    }

    #[test]
    fn has_no_rule() {
        assert_eq!(plain(), 1);
    }
}
