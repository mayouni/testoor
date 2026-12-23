use shop::price::Price;

#[test]
fn an_order_is_posted() {
    assert_eq!(shop::routes::post_order(vec![Price(4), Price(10)], 2), (Price(14), 14 + 11));
}

#[test]
#[ignore = "a slow road"]
fn an_order_far_away() {
    assert_eq!(shop::routes::post_order(vec![], 900).1, 10 + 2705);
}

#[test]
#[should_panic]
fn a_total_too_large() {
    shop::routes::post_order(vec![Price(u32::MAX), Price(1)], 0);
}
