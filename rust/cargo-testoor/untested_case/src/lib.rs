//! A small library with each reason for which no test runs a function.

pub fn ran() -> i32 {
    system()
}

pub fn no_test_names_it() -> i32 {
    1
}

pub fn named_not_run() -> i32 {
    1
}

pub fn for_a_test_left_out() -> i32 {
    1
}

/// the compiler may work it out: it is in no record, and in no list
pub const fn constant() -> i32 {
    1
}

#[cfg(windows)]
pub fn system() -> i32 {
    1
}

#[cfg(not(windows))]
pub fn system() -> i32 {
    1
}

/// no test runs any of it
pub struct Whole;

impl Whole {
    pub fn one(&self) -> i32 {
        1
    }
    pub fn two(&self) -> i32 {
        2
    }
}

#[derive(Default)]
pub struct Part;

impl Part {
    pub fn used(&self) -> i32 {
        1
    }
    /// a word of a test that never speaks of Part
    pub fn name(&self) -> &str {
        "part"
    }
}

impl std::fmt::Display for Part {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "part")
    }
}

/// more methods of `Part`, in a module of their own: Part is a type that a test runs
pub mod more {
    impl super::Part {
        pub fn three(&self) -> i32 {
            3
        }
        pub fn four(&self) -> i32 {
            4
        }
    }
}
