//! Forms of Rust that the tool must read, compile and name.
#![no_std]
#![deny(warnings)]
#![forbid(unsafe_code)]
extern crate alloc;
use alloc::string::String;

pub const fn at_build(n: u32) -> u32 {
    n + 1
}
pub static TEXT: &str = include_str!("../texts/a.txt");

macro_rules! written {
    ($n:ident) => {
        pub fn $n() -> u32 {
            7
        }
    };
}
written!(by_macro);

#[cfg(windows)]
pub fn here() -> &'static str {
    "windows"
}
#[cfg(not(windows))]
pub fn here() -> &'static str {
    "elsewhere"
}

pub trait Speak {
    fn name(&self) -> String;
    fn speak(&self) -> String {
        alloc::format!("I am {}", self.name())
    }
}
pub struct Cat;
pub struct Dog;
impl Speak for Cat {
    fn name(&self) -> String { "é, a cat".into() }
}
impl Speak for Dog {
    fn name(&self) -> String { String::from("a dog") }
    fn speak(&self) -> String { outer() }
}
pub fn outer() -> String {
    fn inner() -> String { "nested".into() }
    inner()
}
pub fn empty() {}
pub fn all(who: &[&dyn Speak]) -> usize { who.iter().map(|w| w.speak().len()).sum() }
