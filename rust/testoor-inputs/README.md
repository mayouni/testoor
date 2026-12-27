# testoor-inputs

Rules checked on many inputs, for Rust's own tests. You write what is true of every input; the inputs are made for you, and
when one of them breaks the rule, the test ends with the simplest one found.

## Install

In your `Cargo.toml`:

```
[dev-dependencies]
testoor-inputs = { git = "https://github.com/mayouni/testoor" }
```

The crate has no dependency, and asks for Rust 1.74 or later.

## A rule

```rust
use testoor_inputs::for_all;

#[test]
fn sorting_keeps_every_item() {
    for_all("xs list 0..10 of int -5..5", |x| {
        let xs: Vec<i64> = x.get("xs");
        assert_eq!(my_sort(&xs).len(), xs.len());
    });
}
```

`cargo test` runs it, as any test. The text names each value and says what it can be:

| Written | A value | Read as |
|---|---|---|
| `n int 0..100` | a whole number | any integer type |
| `rate dec 0..0.25 step 0.01` | an exact decimal, such as `"0.07"` | `String`, `f64` |
| `algo one quick\|merge\|heap` | one of these texts | `String` |
| `s text 0..12 of ascii` | a text; also of `latin`, `greek`, `hebrew`, `arabic`, `cjk`, `emoji`, `mixed`, or of `"ab "` | `String` |
| `xs list 0..10 of int -5..5` | a list of any of these, a list included | `Vec` |
| `x either int 0..9 or text 0..3 of ascii` | a value of one of several kinds | `testoor_inputs::Value` |

Several values are separated by `;`, which may also be one of the letters between two quotes: `s text 0..3 of "a;b"`.

`for_all` tries 100 inputs. `Rule` says more:

```rust
Rule::new("a text 0..3 of mixed; b text 0..3 of mixed").tries(500).seed(7).check(|x| ...)
```

When there are no more inputs than tries, every one is tried: the rule is then checked on all of them. Otherwise the
simplest is tried first, and the others are drawn from the seed, the same ones at each run and on every machine.

A document, a folder or an expression is made from a list of steps, such as `steps list 0..8 of one file|folder|up`: the
[guide for Python](../../python/README.md#a-tree-from-a-list-of-steps) shows how, and it is the same here.

## When a rule is false

```
assertion `left == right` failed
  left: -4
 right: -3
for_all: false for {"xs":[-3]}  (seed 5, input 2 of 200, made simpler 5 times from {"xs":[-4,-2,-2,-5,5,1]})
```

The input that failed is made simpler as long as the rule still fails on it, so you read `[-3]` and not the six numbers that
were drawn. To keep that input for good, write it as a test of its own.

## With Testoor

`cargo testoor` ([its guide](../cargo-testoor/README.md)) runs the test as one claim, and Testoor's record says how many inputs
held, how many there are, and the simplest one that fails. Name the function that the rule is about, by its name in the
graph, and it takes the grade that the rule earns: `exhausted` when every input was tried, `generalised` otherwise.

```rust
Rule::new("n int 0..50").about("shop::price::half").check(|x| ...)
```

A test states one rule; a test with several keeps one claim of its own.

The inputs, their order and the simpler ones are those of Testoor's core, so the same text gives the same answer in Rust, in
[Python](../../python/README.md#a-rule-checked-on-many-inputs) and in Haro. `cargo test` in this folder holds the crate to the
core's stored answers, `golden/protocol3/domains/`.

MIT, as Testoor is.
