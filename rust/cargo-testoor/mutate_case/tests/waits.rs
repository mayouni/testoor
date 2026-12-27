use std::sync::atomic::{AtomicBool, Ordering};

#[test]
fn waits_for_the_word() {
    static DONE: AtomicBool = AtomicBool::new(false);
    std::thread::spawn(|| kit::says_it_is_done(&DONE));
    while !DONE.load(Ordering::Relaxed) {
        std::thread::yield_now();
    }
}
