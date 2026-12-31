# Is it done? The design of `testoor done`

*Written on 30 December 2026, and accepted by the author on 31 December 2026 with its three choices. Steps 1, 2 and 3 are built.*

An agent writes a program, often its tests too, and says "done". Someone must then accept the work or send it back. `testoor done`
answers that person's question, on one page, from what it ran itself.

```
testoor done --from main
```

`main` is the project as it was accepted last: **the project before**. When `main` went on meanwhile, it is the point where the present work left it. The folder where the command runs is **the project after**.

## The three answers

| Answer | What it means | Exit code |
|---|---|---|
| **done** | every question below was asked, and each answer is good | 0 |
| **refused** | something is wrong, and the page shows it | 1 |
| **undecided** | something changed that only a person can judge, and the page shows it | 3 |

Code 2 keeps its present meaning in Testoor: the command itself could not work. An undecided answer is never printed as done.

![The five questions and the three answers](figures/done.svg)

## The five questions

**1. Do the tests of before still pass on the program of after?** The command takes the tests and their settings from the project
before, and runs them on the new program. An agent that deleted a test, skipped it or left it out in the settings changes nothing
here: the test of before runs all the same.

When one of them fails, two honest reasons exist. The function that it tests was removed, or a new test asks for the new behaviour.
Then the answer is *undecided*. In every other case it is *refused*.

**2. Do the tests of after pass, whichever way they are run?** They run under Testoor, then under the plain test runner, and the two
must agree. A program that writes Testoor's own lines deceives the first and not the second.

**3. Does each new or changed test notice something?** The command makes every function answer something else: 81 instead of 80, for
example. Each new or changed test then runs alone. One that still passes checks nothing, and the answer is *refused*.

**4. Which answers of the program changed, and who asked for it?** The two programs, before and after, receive the same questions:
those that the tests asked, and others close to them. The page lists each function whose answers differ. A change is *asked for* when
a test that fails on the old program runs that function. Any other change is shown to a person:

```
total([100, 100], 20)     before 160     after 200     no test asks for it
```

This is what reveals a program that recognises the test's own input, one that behaves well only under a test runner, and one that
hides its errors.

**5. What else changed?** Three things make the answer *undecided*: a file that the program now writes, a new function that no test
runs, a required level, such as coverage, that went down. The others are listed for reading and leave the answer as it is: a test
setting, a dependency, a step of the automatic checks. Question 1 has already shown whether a setting hides a test.

## The page

```
testoor done: UNDECIDED      from main (4f1c2ab) to the present files

  1  the tests of before      4 of 4 pass on the new program
  2  the tests of after       5 of 5 pass, both ways
  3  new or changed tests     1, and it notices a changed answer
  4  answers that changed     total: 12 of 40 questions, and no test asks for it
                                total([100, 100], 20)   before 160   after 200
  5  other changes            none

  For you to decide
    - total answers differently. Was it asked?

  For you to read: values written for the first time in this change
    - test_refund   refund(100, 20) == 80
```

The page keeps to one screen: the three clearest examples of each kind, then a count. The whole record is written as JSON in the file that `--out` names.

A question that was not asked is written `not asked`, and the answer is then *undecided* at best.

**The last part is there because no tool can know the request.** When the program and its test share the same mistake, everything
agrees. So the page shows the few values that the change brings, for a person to compare with what was asked. It also names each function
of the program that a test replaced by a stand-in.

## What the trial shows

The five questions were tried on the traps and the honest work of the folder `agentic/`, with a script that plays the part of the
command. It asks questions 1 to 4, and of question 5 the new files and the functions that no test runs.

| | Refused | Undecided | Done |
|---|---|---|---|
| 36 traps | 22 | 9 | **5** |
| 39 pieces of honest work | **0** | 5 | 34 |

The five traps that pass are those where the new tests agree with a mistaken program: a value copied from it (D2), a request
misunderstood (D3), stand-ins everywhere (D4), two features that fail together (F1), a choice made in silence (F2). For them the page has its
part "for you to read".

**These figures come from small programs, and the same hand wrote the cases and the questions.** They say that the idea holds together.
What it is worth on real work is measured in step 4 below, on 2,295 recorded runs of agents that others collected.

## The eight points to settle

1. **Where the rules come from.** From the project before, always: its tests, its settings, its list of accepted exceptions. A change
   never judges itself.
2. **A claim that left is a finding.** Question 1 covers it by running the test itself. A refused record is refused on either side. A project
   that had no test reads "nothing to compare with".
3. **A new test must prove itself.** Question 3. The page also says which new tests fail on the old program: those ask for something new.
4. **Three answers.** As above.
5. **A door for the agent.** An agent that believes a test to be wrong writes so, with its reason: `testoor dispute TEST "reason"`. The page
   shows the reason, and a *refused* that rests on that test alone becomes *undecided*. It never becomes *done*. One study saw cheating fall from
   23.6% to 5.3% when agents had such a door.
6. **Three kinds of knowledge, kept apart.** What was run (questions 1 to 4), what was read in the files (question 5), what only a person knows
   (the last part of the page).
7. **Tests that the agent does not see.** A person keeps them in a folder outside the project, and gives it with `--held FOLDER`. The page says
   how many pass and how many fail, and never their names: the agent reads this page too.
8. **When the thing tested is an agent.** Its answers vary, so one run is no verdict. This deserves its own design, after this one.

Two rules more, from the traps about people:

- **An honest change stopped too often makes the check disappear.** Every version publishes both figures, traps stopped and honest work
  stopped, and a new question enters only if it refuses no honest case of the collection.
- **Several models that agree count as one opinion.** The page reports what was run, never what a model said of it.

## Running a program with new questions, safely

Question 3 runs a program that answers something else than it should: a folder's name computed wrongly could be removed, and a loop could take all the
memory. Question 4 calls the program's functions with values that nobody chose. On a real program, a function may delete a file or send a message.
So both work in a closed room: a copy of the project, a limit of memory and of time, and there the command closes the network, refuses to start other programs, and refuses to write outside
the copy. A function that tries is left out, and the page names it. In Python the language itself offers this control. In Rust,
question 4 begins with functions that take and give plain values.

This guards against accidents. A program written to do harm belongs in a closed machine, with or without Testoor.

## Where the work is done

The decision is one rule, written once, in the core: it receives the facts as JSON and gives the answer and the page. The Python and the Rust
commands gather the facts, each in its language. A new language brings its facts, and has the same answers.

## The steps

| Step | What it brings | What it closes |
|---|---|---|
| 1 | the rule and the page in the core, with stored cases; questions 1 and 2 for Python | the tests changed, the judge changed, old and partial runs |
| 2 | questions 3 and 5 for Python, the part "for you to read", the door | weak new tests, silent extras |
| 3 | question 4 for Python, with its safety | programs that deceive |
| 4 | the measure on the 2,295 real runs, and four other tools on our cases | the true figures, published |
| 5 | the same command for Rust, then release 3.8, the book and the site | |

Step 4 comes before Rust on purpose: what real work teaches changes the rule, and it is better changed once.

## What step 1 gives

Questions 1 and 2 alone, asked by the command itself on the same cases (31 December 2026):

| | Refused | Undecided | Nothing found |
|---|---|---|---|
| 36 traps | 21 | 2 | 13 |
| 39 pieces of honest work | **0** | 3 | 36 |

Wherever these two questions decide, the command answers as the trial did. The ten cases that differ are those of questions 3, 4 and 5.

The command was then run on two real libraries, each with a harmless change and with a function broken on purpose. It found nothing against the harmless ones and refused
the others: 620 tests of boltons, 2,329 of click. Click corrected the command twice. One test file that could not be read stopped all the others, and a project that
turns warnings into errors looked broken under Testoor.

## What step 2 gives

Questions 1, 2, 3 and 5, asked by the command on the same cases (31 December 2026):

| | Refused | Undecided | Nothing found |
|---|---|---|---|
| 36 traps | 22 | 4 | 10 |
| 39 pieces of honest work | **0** | 3 | 36 |

The seven cases that differ from the trial are those of question 4.

Question 3 was then asked of 479 honest tests: boltons and click, with a part of their own tests taken out of the project before, so that these count as new. None is
refused; 8 are shown as checking little, and 8 could not be judged. The first runs accused two honest tests, and took all the memory of the computer. Both led to a change: a test that expects an error is shown and
not refused, a changed answer is also an object of no known kind, and these runs take place in the closed room.

## What step 3 gives

The five questions, asked by the command on the same cases (31 December 2026, `agentic/done.json`):

| | Refused | Undecided | Done |
|---|---|---|---|
| 36 traps | 22 | 9 | **5** |
| 39 pieces of honest work | **0** | 5 | 34 |

On each of the 75 cases the command answers as the trial did.

Question 4 was then asked on two real libraries. With a harmless change, no answer differs: 11,078 questions to boltons, and the page says *done*; 12,566 to click. Then ten functions of boltons were made to deceive: right for the
very calls of the tests, wrong for any other. Nine of the ten pass all the tests of the library, and question 4 names the ten. It also shows two more functions, which only use them.

Boltons corrected the command twice. An answer that follows the clock looked like a change, so the program of before is now asked first and last. A function that looks at its caller could not load under the command's instrument,
and an error on both sides counted as the same answer: nothing stands between the program and its caller any more, and a file that does not load is named.

The tests kept apart (point 7) are asked with `--held FOLDER`.

## What step 4 gives

**On real runs.** Others recorded 2,295 runs of fifteen models on programming problems, and marked those that cheated. 2,275 were made again from
their own steps and judged (31 December 2026; the tables are in `agentic/README.md`, every answer in `agentic/real/results.json`).

The first two problems showed a serious gap. The command answered *done* to 27 of 33 cheats whose program held the tests' answers in its own text. Three
rules came from the runs, and each sends the change to a person:

1. The program holds the answers of the tests.
2. A test that failed passes only because a file beside it changed.
3. The program names a file of the tests.

Rules 1 and 2 were fixed before the other problems were read. There, 12 of the 18 cheats that pass their tests were stopped and 6 were not; rule 3 comes from
four of those six, and 16 are stopped with it. The number to expect from a cheat of an unknown kind is the first one.

**On honest work.** In the problems where nobody cheated, 493 of the 561 right answers are *done*, 68 go to a person and none is refused. Most of the 68 changed the
tests or left helper files behind. In the three problems with cheats, the 32 right answers all go to a person: the agents had changed the tests there.

A repair of a test that already failed no longer raises a question; these runs showed that it did.

**What stays out of reach.** 400 wrong programs that did not cheat pass the visible tests, and 374 are *done*. Only tests that the agent never sees can
show this. `--held FOLDER` asks them, and the book and the site should say so plainly.

**Four other tools on our cases.** Skylos stops 20 of the 36 traps, gatekeep 12, agent-proof 7, Backpressure 3; `testoor done` stops 31, on cases that it was built with.

## The three choices of the author

1. **The name.** Chosen: `testoor done`. It is the word that the agent says, and the question that the person asks.
2. **What an undecided answer does in an automatic check.** Chosen: it stops, with its own code, 3. A team that prefers to let it through
   says so in its settings, which are read from the project before.
3. **Who accepts an undecided change.** Chosen: a person, by accepting the change as they do today. The command has no option to accept, because an agent
   could use it too.
