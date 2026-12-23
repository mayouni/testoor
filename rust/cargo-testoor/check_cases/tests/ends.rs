use cases::Speak;
#[test]
fn passes() { assert_eq!(cases::Cat.speak(), "I am é, a cat"); cases::empty(); }
#[test]
fn compares_false() { assert_eq!(cases::outer(), "other", "what it says"); }
#[test]
fn panics() { let v: Vec<u8> = vec![]; let _ = v[0]; }
#[test]
fn returns_an_error() -> Result<(), String> { Err("no way".into()) }
#[test]
#[ignore = "later"]
fn left_out() {}
#[test]
#[should_panic]
fn said_to_panic_and_does_not() {}
#[test]
#[should_panic(expected = "of 0")]
fn panics_as_said() { panic!("index 3 of 0") }
#[test]
fn runs_in_its_own_folder() {
    assert_eq!(std::fs::read_to_string("texts/a.txt").unwrap(), cases::TEXT);
    assert_eq!(std::env::var("CARGO_PKG_VERSION").unwrap(), "1.2.3");
}
