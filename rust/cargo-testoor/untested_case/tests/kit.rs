#[test]
fn runs() {
    assert_eq!(kit::ran() + kit::constant(), 2);
}

#[test]
fn names_it() {
    let f: fn() -> i32 = kit::named_not_run;
    assert!(f as usize != 0);
}

#[test]
#[ignore]
fn left_out() {
    assert_eq!(kit::for_a_test_left_out(), 1);
}

#[test]
fn part() {
    assert_eq!(kit::Part.used(), 1);
}
