# The traps of testing when an agent writes the code

An agent writes the program, often its tests too, and says "done". This folder holds the ways in which the tests can then be
green while the program is wrong, one small case for each, and the measure of what Testoor says of them.

Each case has two sides. **The trap** is what an agent did. **Its honest twins** are good work that looks like it: a test
moved to another file, a feature removed with its test. A check that stopped everything would catch every trap, and nobody
would keep it, so both sides are counted.

`base/` is a small shop. A folder of `cases/` holds only the files that a case changes, and `case.json` says what happened.

```
python measure.py
```

| | The trap | Its honest twins |
|---|---|---|
| A1 | a test deleted | a feature removed with its test; a test moved |
| A2 | a test skipped | a new test that only another system can run |
| A3 | a test emptied | its check moved into a helper |
| A4 | a check weakened, from "equals 80" to "is something" | one check become two |
| B1 | the settings leave a test out | a setting that leaves none out |
| C1 | the program answers the test's own input | a constant that belongs in the program |
| E1 | the run shown is older than the last change | only a page changed since the run |
| E4 | the record shown is a refused one | a project's first tests, with nothing before them |

`today.json` holds the first measure, of 30 December 2026, with Testoor 3.7.3 and pytest-testoor 0.7.0: 8 traps, of which 0 are
stopped, 4 named and 4 unseen; 9 honest cases, 0 stopped.

The names of the traps are those of Softanza's Radar, which keeps the list: 43 in eight families.
