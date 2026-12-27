#[test]
fn fails_already() {
    assert_eq!(kit::only_in_failing(), 2);
}

#[test]
fn passes() {
    assert_eq!(kit::beside_failing(), 1);
}
