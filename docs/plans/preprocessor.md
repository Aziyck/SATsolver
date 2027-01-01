# Plan: preprocessor

- **Written:** 2026-12-26
- **Related:** idea #388 (this is its Part A),
  [solver-techniques](solver-techniques.md) (its formulas and its script measure
  this plan, and its full run waits for this plan),
  [ADR 0032](../adr/0032-simplifying-is-a-setting-of-the-solver.md)
  (simplifying is a setting of the solver),
  [ADR 0018](../adr/0018-the-solvers-stay-plain-python.md)
  (the solvers stay plain Python),
  [ADR 0011](../adr/0011-cnf-features-are-stored-once-per-formula.md)
  (CNF features are stored once per formula),
  [Encodings](../algorithms/encodings.md)
- **Issues:** #899

## Problem statement

Our encoders write formulas with many clauses that say nothing new. A 16x16
Sudoku has 123,213 clauses, but the givens alone decide all but about 16,000 of
them. The solvers read, store and search the whole formula each time. A
**preprocessor** makes the formula smaller before the search, and keeps it SAT
exactly when the original is SAT.

A first test simplified formulas with CaDiCaL and gave them to our solvers. Some
families gained much, for DPLL and local search too, and some gained nothing. The
result needed: a user can switch simplifying on for any solver, sees what it did
to the formula, and a benchmark shows for which problems and solvers it pays.

## Requirements

### MUST

*The steps*

1. **Basic** applies forced values and pure literals, again and again, until
   nothing changes.
2. **Probing** and **Elimination** are two more steps, each with its own switch.
   "The steps" below defines all three.
3. The same formula and switches always give the same simplified formula, on each
   machine, and on CPython and PyPy alike.
4. Variables keep their numbers. `10203` in a simplified Sudoku still means row 1,
   column 2, value 3.
5. Each step has a work limit, counted in steps of work and not in seconds. At the
   limit the step stops, and the run goes on with the formula as it is then.
6. Stop, Skip and the time limit work while a formula is simplified.

*Correct answers*

7. A model of the simplified formula is turned back into a model of the original.
   The answer check uses the original formula, as today.
8. When simplifying alone decides the formula, the solver does not start. The run
   has the status SAT or UNSAT, and its log says that simplifying decided it. This
   holds for WalkSAT and ProbSAT too: UNSAT is then a proof, not a guess.
9. For each solver and each setting, the answers agree with brute force on the
   random formulas of `tests/test_solver_agreement.py`.

*The setting*

10. Each solver has a switch **Simplify first** (`simplify`). It turns Basic on.
    When it is on, two more switches appear: **Probing** (`simplify_probing`) and
    **Elimination** (`simplify_elimination`).
11. Each switch has an explanation next to it, like every other field, on the Solve
    page. Each tick in the benchmark builder has one too. It says what the step does,
    when it helps and what it costs. "The explanations" below gives the texts.
12. The switches stand in a card of their own, **Simplify the formula**, above the
    card of the solver, so that they do not read as an option of that solver (owner,
    2026-12-28). The settings tables of a result show the same section. The benchmark
    builder has its own form of it (MUST 19).
13. Each solver has its own defaults for the three switches. Turning on Simplify
    first alone gives that solver its best measured setting. Until it is measured,
    both extra switches are on. A switch shows the default of the selected solver until
    the user touches it. After that, the choice stays when the solver changes. A reset
    brings back the solver's default, and the switch follows the solver again (owner,
    2026-12-28).
14. With Simplify first off, each solver does exactly what it does today: the same
    conflicts, propagations and flips.
15. The time to simplify counts in the run's time and in its time limit. It is also
    a number of its own, for example "2.1 s, of which 0.4 s simplifying".

*Solve page*

16. **Encode only** uses the switches as the card shows them.
17. After Encode only or Solve with the switch on, the CNF tab has two parts. The
    **Simplified** part opens first and says that the solver gets this formula. The
    **Original** part is next to it. Each part has its download and its table of CNF
    features.
18. The result shows variables and clauses before and after, and how much each step
    removed. With the switch off, the page looks as it does today.

*Benchmarks and export*

19. In the benchmark builder, the section **Simplify the formula** stands before the
    solvers, and the user ticks one or more values: *Off*, *Basic*, *Basic +
    Probing*, *Basic + Elimination*, *Basic + Probing + Elimination*, and *Best for
    each solver*. Each solver entry runs once per ticked value, on the same case. The
    user adds each solver once. "Simplifying in a benchmark" below has the rules.
20. A row keeps the hash and the size of the **original** formula. It has three new
    statistics: variables after, clauses after, and simplifying time. They are CSV
    columns, and simplifying time is a chart measure. They are empty when the switch
    is off.
21. The details of a row show the sizes before and after. They offer both formulas
    for download. The server builds the simplified one again for that. Its CNF
    features are those of the original, and the table says so.
22. In the extended export, `runs.csv` and the data dictionary have the three new
    columns. `instances.csv` and the `cnf` folder hold the original formulas only.
    The README of the zip says so, and says how to make a simplified one again.
23. A limit rule compares the size of the original formula, which is known before
    the run.
24. Two new presets tick the first five values of MUST 19: one for CDCL and DPLL, one
    for WalkSAT and ProbSAT.

*Measuring*

25. The steps are measured with the comparison set and the script of the plan
    solver-techniques, after its last CDCL technique (#887) is finished. "Quality
    targets" decides which steps stay and which defaults each solver gets.

*Docs*

26. A new page `docs/algorithms/preprocessing.md` explains each step with a small
    example, how an answer is turned back, and the measured numbers. It is written
    so that the owner can use it in the thesis.
27. The same page lists the steps that WizSAT does not have (equivalent variables
    and the others of "Considered and rejected"), with the numbers and the reason.

### MUST NOT

1. Change an encoder, or the CNF hash of a formula.
2. Add a dependency.
3. Present a simplified formula as the formula of a case.

## Non-goals

- **Simplifying during the search** (inprocessing). It changes the main loop of
  CDCL. It stays in #388 as a later idea.
- **Finding the shapes of constraints** in a formula (Part C of #388).
- **Simplified formulas in the export.** One original has a simplified formula per
  setting, so the zip would grow several times. Each can be made again.
- **CNF features of simplified formulas in a benchmark.** They would cost time for
  each solver entry of each case.
- **UNSAT proofs** (#591). Elimination makes them harder: its clauses need a
  stronger proof rule than the clauses that CDCL learns.
- **A new research question for the thesis.** The preprocessor is a section of the
  solver comparison, and one more choice for the automatic selection (RQ4).

## Architecture and contracts

### The steps

| Step | What it does | Example |
|---|---|---|
| Forced values (Basic) | a clause with one literal fixes a value; true clauses go, false literals go | `(a)`, `(-a or b)` become `a = true`, `(b)`, and then `b = true` |
| Pure literals (Basic) | a variable that has only one sign gets that sign, and its clauses go | `a` occurs, `-a` does not: `a = true` |
| Probing | sets a literal for a try and propagates; a conflict proves the opposite value | `a` leads to a conflict, so `a = false` |
| Elimination | replaces the clauses of a variable by their combinations, when that does not make more clauses | `(a or b)`, `(-a or c)` become `(b or c)` |

- The order is Basic, Probing, Basic, Elimination, Basic: one pass.
- Elimination also drops a clause that contains a smaller one (**subsumption**).
  On its own, that is not a step.
- Every choice of an order goes by variable number or by position, never by the
  order of a set. CPython and PyPy would differ there.

### The module

`solvers/preprocess.py` holds the steps. It knows clauses and the token, nothing
else ([layers](../guide/architecture.md#layers)).

```python
def simplify(clauses, *, probing: bool, elimination: bool, cancel_token=None) -> Simplified

class Simplified:
    clauses: list[list[int]]
    status: str | None              # "SAT" or "UNSAT" when nothing is left to search
    steps: dict[str, dict]          # per step: variables and clauses removed, seconds
    def restore(self, model: dict[int, bool]) -> dict[int, bool]
```

`restore` gives a value to each variable of the original, in the reverse order of
their removal.

`run_solver` (`sat_core/solver_registry.py`) calls `simplify` before the solver and
`restore` after it. So a solve job, a benchmark run and the PyPy child all behave in
the same way, and a new solver gets the setting without own code. The time of
`simplify` is added to `elapsed`.

### Settings and statistics

- The three switches are `ParamField`s of the kind `bool`, shared by all solvers.
  They have the `group` "simplify". The forms draw a section from the group, so the
  frontend names no field. The section shows what the user chose, and else the
  defaults of the selected solver.
  The two extra ones have `show_if` on `simplify`.
- The explanations are the `help` texts of the fields, so the forms, the settings
  tables and the API have them without more code:

| Switch | Explanation |
|---|---|
| Simplify first | "Makes the formula smaller before the solver starts: applies forced values and drops clauses that are true anyway. The answer stays correct for the original formula. Helps most on problems with givens, such as Sudoku. Its time counts in the run." |
| Probing | "Tries each value for a moment. When one leads to a contradiction, the opposite must be true. Finds more forced values, but takes longer on big formulas." |
| Elimination | "Removes variables by combining their clauses, when that does not make the formula larger. Can halve the number of variables, but the clauses that stay get longer, which can slow down DPLL, WalkSAT and ProbSAT." |

- An encode request takes the same three names, in an optional object:
  `{"problem": "sudoku", "params": {...}, "simplify": {"simplify": true, "simplify_probing": true, "simplify_elimination": false}}`.
- The new statistics are `StatSpec`s: `simplified_variables`, `simplified_clauses`,
  `simplify_seconds`.
- The simplified formula of a Solve or Encode only job is the file
  `instance.simplified.cnf` in the job's folder. The calls that read a CNF take
  `version=simplified`; the default is the original.

### Simplifying in a benchmark

The request has one new field beside `solvers`. A request without it means Off, so a
benchmark from before this plan keeps its results when it is started again.

```json
{"problems": ["sudoku"], "segments": [{"size": "16"}],
 "simplify": ["off", "basic", "all"],
 "solvers": [{"solver": "cdcl"}, {"solver": "dpll"}]}
```

| Value | Tick in the builder | Switches |
|---|---|---|
| `off` | Off | none |
| `basic` | Basic | Simplify first |
| `probing` | Basic + Probing | Simplify first, Probing |
| `elimination` | Basic + Elimination | Simplify first, Elimination |
| `all` | Basic + Probing + Elimination | all three |
| `best` | Best for each solver | the measured defaults of that solver; Off for a solver that gains nothing |

- `parse_request` makes one solver entry per solver and value. The example runs six
  entries per case: 2 solvers x 3 values. The builder shows this number before the
  start, and the limit on runs counts it.
- The label of an entry names its value when more than one is ticked, for example
  "CDCL, basic + probing".
- When *Best for each solver* means the same switches as another ticked value, that
  solver runs once, and its label names both.
- A row stores the switches it ran with, among its solver options. So a reader needs
  no other mark for a simplified run.
- *Best for each solver* appears when the marks are measured. Before that there is no
  best value to offer.
- A solver entry in the builder does not show the three switches again. A tick is the
  one place for them.

### Where the formula for the page comes from

The page needs the simplified formula and its features. When the solver ran in the
job process, the job has it already. When it ran in the PyPy child, the job
simplifies once more, after the result is shown and outside the run's time. MUST 3
makes both formulas the same.

## Main flow and failures

1. The user opens Sudoku, selects CDCL and turns on Simplify first. Probing and
   Elimination appear with the defaults of CDCL.
2. The user presses Encode only. The CNF tab opens on Simplified, with a table of
   the sizes before and after.
3. The user presses Solve. The log says how much each step removed.
4. CDCL solves the small formula. `restore` gives a model of the original.
5. The check against the original passes. **Success point:** the job shows a
   verified board and "0.35 s, of which 0.2 s simplifying".

Failure paths:

- **A step is wrong.** For a wrong SAT answer, the check fails, and the job says so,
  as today. A wrong UNSAT has no model to check. The app flags it only where the
  status is known in advance. MUST 9 is the protection.
- **The formula is huge.** A step meets its work limit and stops. The run goes on.
- **The time limit ends during simplifying.** The run is a `TIMEOUT`, and its time
  is all simplifying. The solver never started, so its counts are empty.
- **The user stops or skips during simplifying.** The steps ask the token, as the
  solvers do.
- **Simplifying decides the formula.** See MUST 8. The Simplified part of the CNF
  tab says "nothing left to solve".
- **A row was made by an older version of the steps.** The formula built again has
  another size than the row says. The details say that the formula differs from the
  one that ran, and still offer the original.
- **Simplifying costs more than it saves.** This is expected on easy formulas. The
  page shows its time, and the marks decide the default.

## Quality targets

The marks are set before our own steps are measured. They use the total time of a
run, simplifying included. A mark run is that of
[solver-techniques](solver-techniques.md#quality-targets): shuffled formulas, off
and on taking turns, the 95% interval, on CPython, twice with other shuffles. PyPy is
reported and decides nothing. CDCL and local search use the main set, local search
only its satisfiable formulas. DPLL uses its small set.

| Question | Mark |
|---|---|
| Does a step stay in the app? | for at least one solver, it saves at least 10% on at least one family, with the whole interval below zero |
| Is Simplify first on by default for a solver? | it passes the first mark for that solver, and no family is clearly slower |
| Which extra switches are on by default for a solver? | the setting with the lowest PAR-2 over all families |

**Clearly slower** means at least 5% more time with the whole interval above zero
and at least 0.1 seconds more per run on average, or more than 5% fewer runs finished.
The 0.1 seconds are a change by the owner on 2027-01-01: a win on a hard formula is
worth more than some milliseconds on an easy one. It was made after the first 1,237
of the 8,900 CDCL runs, and before any other solver was measured. The report also
names what the 5% alone would count.

| Measure | Target | Condition |
|---|---|---|
| Time of Basic | at most 2 seconds | Sudoku 25x25 with 40% givens (750,875 clauses), CPython, on the machine of the mark run |

**N-Queens is measured too**, for each solver, in two sizes that it finishes: the
original formula and four shuffles of each. It is not in the comparison set and no
part of the marks. A setting that is clearly slower there does not become a default
without the owner's yes (owner, 2027-01-01, after SOLT-9).

**When settings differ.** The default of a solver is the setting with the lowest
PAR-2 of those that pass the marks and have a lower PAR-2 than Off. Each family
counts the same in it. When none passes, Simplify first is off.

A step that fails goes out of the code. The docs keep its numbers and the reason. If
Basic is the only step that passes, the two extra switches go.

## Solutions and decision

**A. A setting of the solver (chosen).** Each solver entry can have its own. The
time counts where the user waits for it.

**B. An option of the problem**, like the encodings. Encode only, sweeps and the
hash would work without new code. But each setting would be another case with
another hash, so "with" and "without" would not share their formula. All solvers of
a case would get the same setting, and the measurements say that they need different
ones. The time would count as encoding, where nobody sees it as a cost.

The deciding reason: a benchmark must compare a solver with and without simplifying
on the same case, and each solver needs its own best setting.

The builder still offers it like an encoding: before the solvers, with ticks.

**Downside of A:** the same formula is simplified again for each solver entry and
each repeat. Encode only has no solver, so it uses the switches as the card shows
them.

### Considered and rejected

These numbers were measured inside CaDiCaL (PySAT) on 2026-12-26. "Equivalent
variables" was tested on 49 formulas: 23 from SATLIB, 26 from our encoders with
every at-most-one and set encoding.

| Option | Numbers | Why not |
|---|---|---|
| Equivalent variables (A3 of #388): two variables that are always equal become one | our encoders: 2 variables less, in one of 26 formulas. Circuit formulas after probing: 1,279 to 443 variables in one of them, but with Elimination on as well most of that gain is gone | nothing to gain on our problems |
| Subsumption as a step of its own | not measured apart | it is a helper of Elimination |
| Blocked, covered and globally blocked clauses, instantiation | off by default in CaDiCaL 1.9.5 | more code for steps that CaDiCaL itself leaves off |

- **One choice with five values on the Solve page.** Rejected by the owner for
  switches: they read better, and a new step is one more switch. The benchmark
  builder has the values as ticks, because there the user picks several.
- **A second solver entry by hand for each setting.** Rejected by the owner: with four
  solvers and five settings that is 20 entries. The cost of the ticks is that one
  benchmark cannot give two solvers different settings, except through *Best for each
  solver*.
- **A separate switch for Basic.** Rejected: the other steps find forced values, and
  only Basic applies them.
- **CaDiCaL's preprocessor through PySAT.** Rejected: ADR 0018, and the thesis needs
  our own.
- **A time limit in seconds for a step.** Rejected: the same formula would give
  another result on a slower computer.

What the first test of the steps showed, with 1 to 4 formulas per family and a limit
of 1.5 seconds:

| Step | Seen |
|---|---|
| Forced values | Sudoku 16x16: 123,213 to 15,932 clauses; no change on the other families |
| Pure literals | after forced values, Sudoku 9x9 with the sequential encoding: 618 of 2,016 variables less |
| Probing | logistics: 9,010 to 3,550 clauses; DPLL on Hamiltonian path: 0.47 to 0.06 seconds |
| Elimination | about half the variables less in colouring and logistics; DPLL solved 20-Queens, which it did not before |
| Probing against Elimination | DPLL on Sudoku 16x16: 2 of 2 solved with Probing, 0 of 2 with Elimination |

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| A step is wrong for a rare formula | a false UNSAT that the app does not show as wrong | MUST 9 for every setting, with unit clauses, repeated literals, tautologies and empty formulas | no |
| Python needs too long to simplify | easy formulas get slower | the work limits, and the marks decide the default | no |
| WalkSAT and ProbSAT can now answer UNSAT | a reader takes it for a mistake, because local search cannot prove UNSAT | the log and the result say "decided by simplifying", and the glossary names the exception | no |
| Elimination makes longer clauses, and pure literals take away solutions that local search could find | WalkSAT and ProbSAT get slower | each solver has its own defaults | no |
| Many ticks make a benchmark long | five values make five times as many runs | the builder shows the number of runs before the start, as today | no |
| A PyPy job simplifies twice for the page | a few seconds more until the CNF tab is ready | after the result, outside the run's time | no |
| The thesis starts in January | the plan competes with chapter 4 | Basic comes first and is useful alone. Probing and Elimination can be dropped one by one | no |
