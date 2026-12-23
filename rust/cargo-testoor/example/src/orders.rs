//! Orders: the total of a cart, the largest price, and the time to prepare an order.
use crate::price::Price;

/// at most this many prices in one order
pub const MOST: usize = 5;

pub fn total(prices: &[Price]) -> Price {
    prices.iter().take(MOST).fold(Price(0), |sum, p| sum + *p)
}

pub fn largest<T: PartialOrd + Copy>(values: &[T]) -> Option<T> {
    let mut best = *values.first()?;
    for v in values {
        if *v > best {
            best = *v;
        }
    }
    Some(best)
}

pub fn estimate(items: usize) -> usize {
    10 + 2 * items
}

/// a function that no test runs
pub fn receipt(prices: &[Price]) -> String {
    format!("total: {}", total(prices))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_cart_has_a_total() {
        assert_eq!(total(&[Price(4), Price(10)]), Price(14));
    }

    #[test]
    fn the_largest_of_any_type() {
        assert_eq!(largest(&[1.5, 2.5]), Some(2.5));
        assert_eq!(largest::<u8>(&[]), None);
    }
}
