//! The shop's route, served on a thread of its own, as a web server serves it.
use crate::orders;
use crate::price::Price;

/// minutes to drive an order: the same name as the orders' estimate, in another module
pub fn estimate(km: usize) -> usize {
    5 + 3 * km
}

pub fn post_order(prices: Vec<Price>, km: usize) -> (Price, usize) {
    let work = move || (orders::total(&prices), orders::estimate(prices.len()) + estimate(km));
    std::thread::spawn(work).join().unwrap()
}
