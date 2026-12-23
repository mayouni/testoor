// the program's own allocator: a mark is written while memory is asked for, by code that carries a mark
use std::alloc::{GlobalAlloc, Layout, System};
struct Counting;
fn count() {}
unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 { count(); System.alloc(l) }
    unsafe fn dealloc(&self, p: *mut u8, l: Layout) { System.dealloc(p, l) }
}
#[global_allocator]
static A: Counting = Counting;
#[test]
fn asks_for_memory() { assert_eq!(cases::all(&[&cases::Cat, &cases::Dog]), 5 + "é, a cat".len() + 6); }
