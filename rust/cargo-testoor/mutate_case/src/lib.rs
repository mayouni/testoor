//! A small library with each case that `cargo testoor mutate` must tell apart.

use std::sync::atomic::{AtomicBool, Ordering};

/// checked by a test
pub fn checked(x: i32) -> i32 {
    x + 1
}

/// run by a test that catches its panic, and checked by none
pub fn ran_only() -> i32 {
    1
}

/// run only by a test that any panic satisfies
pub fn refuses(x: i32) -> i32 {
    assert!(x > 0, "x must be more than 0");
    x
}

/// a panic here stops a thread that nobody asks after
pub fn on_a_thread() {}

/// a test waits for what this function says
pub fn says_it_is_done(done: &AtomicBool) {
    done.store(true, Ordering::Relaxed);
}

/// run by a test that already fails, and by no other
pub fn only_in_failing() -> i32 {
    1
}

/// checked beside a test that already fails
pub fn beside_failing() -> i32 {
    1
}

/// checked by a test program with no runner of Rust's own
pub fn in_a_whole_program() -> i32 {
    1
}

/// calls itself: the first call is not the only one that stops
pub fn sum(xs: &[i32]) -> i32 {
    xs.split_first().map_or(0, |(x, rest)| x + sum(rest))
}

pub struct Held;

impl Drop for Held {
    fn drop(&mut self) {
        CLOSED.store(true, Ordering::Relaxed);
    }
}

pub static CLOSED: AtomicBool = AtomicBool::new(false);

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_claim() {
        assert_eq!(checked(1), 2);
        assert_eq!(sum(&[1, 2, 3]), 6);
    }

    #[test]
    fn catches() {
        let _ = std::panic::catch_unwind(ran_only);
    }

    #[test]
    #[should_panic]
    fn any_panic_will_do() {
        refuses(0);
    }

    #[test]
    fn asks_nobody() {
        let _ = std::thread::spawn(on_a_thread).join();
    }

    #[test]
    fn closes() {
        drop(Held);
        assert!(CLOSED.load(Ordering::Relaxed));
    }
}
