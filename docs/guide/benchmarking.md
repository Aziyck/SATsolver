# Benchmarking

This guide explains how WizSAT benchmarks work, what each preset measures,
how to read the results and the CSV, and how to keep comparisons fair. For
the buttons and screens, see the [user guide](user-guide.md#benchmarks).

## Vocabulary

| Term | Meaning |
|---|---|
| **case** | one parameter combination and a repeat number, such as `n=100 r=4.25 Planted SAT seed=7`, repeat 1 |
| **grid** (segment) | a set of parameter values; its cases are all combinations of them |
| **run** | one solver on one case (one row in the results and the CSV) |
| **repeat** | running the same instance again with a new solver seed |
| **solver seed** | the random seed that one run of a solver used (`solver_seed` on its row) |
| **limit rule** | "cap solver X at S seconds" or "skip solver X" once a formula reaches N variables |

The number of runs is `cases x solvers`, times the number of values ticked under **Simplify the formula**. Each repeat counts as its own case.
The plan panel shows the number before you start; a single benchmark is limited to 200,000 runs.

## Writing parameter values

Every field marked as sweepable accepts several values:

| You type | Values |
|---|---|
| `50` | 50 |
| `50, 100, 150` or `50; 100; 150` or `50 100 150` | 50, 100, 150 |
| `1..10` | 1, 2, ..., 10 |
| `3..6:0.25` | 3, 3.25, 3.5, ..., 6 |
| `1..5, 10, 20` | 1, 2, 3, 4, 5, 10, 20 |

The Random 3-SAT formula mode is a multi-select. Fields that depend on a
choice only apply to the cases where that choice is active: with the modes
*Planted SAT* and *Mixed* selected, the SAT share is swept for the mixed cases
only. The graph generator and the Sudoku source are one per grid.

Several grids in one benchmark are combined as a union. Use them to mix graph
generators, or to run many seeds on small formulas and fewer on large ones, as
the presets do.

### Comparing encodings

Some problems offer a choice of encoding: **At-most-one encoding**
(`amo_encoding`) for Sudoku, N-Queens and Hamiltonian Path, and **Set
encoding** (`set_encoding`) for Independent Set and Clique. Both fields are sweepable
like any other parameter. Select *Pairwise* and *Sequential* to get one case per
encoding, with the other values the same. Every choice of these two fields has
the same solutions, so the cases differ only in their CNF. The three fields
below add or leave out clauses. **Symmetry breaking** also removes solutions,
and **Colors per node** at *At least one* allows more of them.

Sudoku and N-Queens also have the field **Implied clauses** (`implied_clauses`). Select both
*Off* and *On* to compare the formula with and without them
(what they add to [Sudoku](../algorithms/encodings.md#implied-clauses-of-sudoku)
and to [N-Queens](../algorithms/encodings.md#implied-clauses-of-n-queens)). In a
request to the API, write `"implied_clauses": "off, on"`. Implied clauses add no
variable, so a limit rule treats both values the same. A generated Sudoku puzzle
can have many solutions, which can hide the effect of the implied clauses.

Graph Coloring has the field **Colors per node** (`node_colors`). Select both
*Exactly one* and *At least one* to compare them
([what changes](../algorithms/encodings.md#graph-coloring)). In a request to
the API, write `"node_colors": "exactly_one, at_least_one"`. This field adds no
variable, so a limit rule on variables treats both values the same.

It also has the field **Symmetry breaking** (`symmetry_breaking`). Select both
*Off* and *On* to compare the formula with and without fixed colors for one
clique
([what it adds](../algorithms/encodings.md#symmetry-breaking-of-graph-coloring)).
In a request to the API, write `"symmetry_breaking": "off, on"`. *On* leaves
fewer solutions, which can make a local search slower. It adds no variable
either.

N-Queens and Hamiltonian Path have the field **Symmetry breaking** too
([N-Queens](../algorithms/encodings.md#symmetry-breaking-of-n-queens),
[Hamiltonian Path](../algorithms/encodings.md#symmetry-breaking-of-hamiltonian-path)).

Independent Set and Clique have it with the set encoding *Slots*
([what it adds](../algorithms/encodings.md#symmetry-breaking-of-the-slots)).
*Counter* has no slots to order. So *Slots* and *Counter* with *Off* and *On*
give three cases, and the CSV cell of the *Counter* case is empty. When Graph
Coloring or Hamiltonian Path is in the same benchmark, the form always shows
the field, because these two use it with every set encoding.

The points below about the CNF and the CSV hold for these fields too.

- Each encoding is a different CNF, with its own CNF hash and its own CNF
  features.
- Helper variables count in the size that the limit rules compare
  ([Limit rules](#limit-rules)). One encoding of a case can therefore be
  capped or skipped, and another encoding of the same case not.
- In the CSV, the field is one parameter column. A row from a benchmark that
  ran before the field existed used the default encoding. In an export with
  newer rows, its cell is empty; an export of old rows only has no column.

### Comparing with and without simplifying

The section **Simplify the formula** of the builder has one tick per value.
Every solver runs once for each ticked value, on the same case. Two solvers with
three ticks make six runs per case.

| Tick | Value in a request | What runs before the solver |
|---|---|---|
| Off | `off` | nothing |
| Basic | `basic` | forced values and pure literals |
| Basic + Probing | `probing` | Basic, then Probing |
| Basic + Elimination | `elimination` | Basic, then Elimination |
| Basic + Probing + Elimination | `all` | all three steps |
| Best for each solver | `best` | the default of each solver, which was [measured](performance.md#simplifying-the-formula-pre-8-907) |

The [user guide](user-guide.md#simplify-the-formula) says what the steps do. In a
request to the API, write `"simplify": ["off", "basic", "all"]`. A request without
`simplify` does not simplify, unless a solver entry turns on `simplify` in its own
`options`.

- **Off is a value too.** Tick it with the others to see what simplifying saves.
- **Labels.** With several ticks, the label of a run names its value: "CDCL, basic
  + probing". With one tick, the label stays as it is.
- **Best for each solver** is the same as another tick for some solvers. Such a
  solver runs once for both ticks, and the label names both: "DPLL, off (best for
  each solver)". A benchmark that is started again takes the defaults of today. Each row stores the
  switches that it ran with.
- **The case is the original formula.** Its hash, its size and its CNF features are
  on every row, whatever the value. A [limit rule](#limit-rules) compares the
  original size too.
- **What the solver got** is in three statistics of the row:
  `simplified_variables`, `simplified_clauses` and `simplify_seconds`. They are
  empty when the run did not simplify. The time is part of the run's time.
- **The same solver seed.** The runs of one solver entry on one case differ in the
  switches only.
- A simplified formula is not stored. The details of a run make it again for the
  download, and say so when it has another size than the one that ran.

## Fair comparisons by construction

- **Same formula for every solver.** Each case is encoded once and every
  solver runs on that exact CNF.
- **CNF features once per case.** After encoding, the case's
  [CNF features](../algorithms/cnf-features.md) are computed once, before the
  first run. Their time is the features' `cnf_seconds`, never part of a run's
  `elapsed` or of its time limit. The server stores them once per formula;
  every row of the case, skipped rows included, carries only the formula's
  hash (`cnf_sha256`), which is not a CSV column. A Stop during the features
  ends the benchmark as a Stop during encoding does, with no row of that case;
  a Skip applies to the case's runs, which become SKIPPED with the hash.
- **Same graphs across problems.** Selecting several graph problems (a graph
  suite) builds each graph once from the graph fields and encodes every
  problem on it. Clique and Independent Set, for example, are compared on
  identical graphs.
- **Reproducible cases.** Every generated case has a seed. A grid whose seed
  is left blank uses the benchmark seed. So **Open in Solve** on any row
  rebuilds exactly the instance that was measured, and rerunning the
  benchmark gives the same cases again. One exception: when a later version
  gives a problem a field that the graph suite already sets for another
  problem, a rerun uses the value for both. An old suite of Graph Coloring and
  Independent Set with **Symmetry breaking** *On* is an example.
- **Repeats run the same instance.** Every repeat of a case has the same
  formula and the same `cnf_sha256`. Only the solver seed changes. For more
  instances, use a wider seed range in the grid (`1..20`), not more repeats.
- **Reproducible runs.** Each run of a solver with the `random_seed` option
  (CDCL, WalkSAT, ProbSAT) gets a solver seed, and its row records the seed as
  `solver_seed` (`solver_run_seed` in `sat_core/seeds.py`):
  - A solver entry with its own random seed uses that seed for repeat 1. Each
    later repeat derives a seed from it and the repeat number.
  - A solver entry without one gets a seed derived from the benchmark seed,
    the problem, the case parameters that differ from their default, and the
    repeat number ([ADR 0023](../adr/0023-only-changed-parameters-count-in-a-derived-seed.md)).
    The place of the entry in the solver list does not matter. Two such entries
    get the same seed on the same case and repeat.
  - The file name of a loaded formula does not count, only its text. The same
    text under another name gets the same seeds.
  - A parameter that a later version adds changes no seed while it is at its
    default. When a version changes the default of a parameter, the derived
    seeds of that problem can change.
  - A benchmark that ran before 2026-12-23 gets other derived seeds when you
    run it again. The `solver_seed` on its rows still repeats each old run.
  - DPLL has no such option, so its rows have `null`. A skipped run has
    `null` too.

  The log line that starts a run names the seed (`Solving with WalkSAT (run
  seed 5)...`). To repeat that run, open its case in Solve. Then choose the same
  solver, set the options and the time limit that the run details show, and type
  the seed in **Random seed**.

  A request without a benchmark seed gets a random one when the benchmark
  starts. The job stores that seed, so a rerun gives the same solver seeds.
  A negative benchmark seed is refused, as a negative seed in a grid is.
  CDCL uses its seed only with *Random* branching or *Random* phase: with the
  default options, every repeat makes the same search.
- **Checked answers.** Every SAT model is checked against the clauses, the
  decoded answer is checked by the problem's own rules, and generators that
  know the answer (planted SAT, forced UNSAT, N-Queens) record the expected
  status. Mismatches are flagged as suspicious.

## Limit rules

A rule has a solver (or *any solver*), an action, a variable threshold and,
for caps, seconds:

```text
cap  DPLL    at 10 s  when variables >= 200
skip DPLL             when variables >= 200
cap  WalkSAT at 1 s   when variables >= 0
```

A cap's seconds and the time limit of a run are finite numbers, 0 or more.
The server refuses `inf` and `nan`.

- The variable count is the instance's *size*: n for Random 3-SAT, the header
  count for DIMACS files, otherwise the number of distinct CNF variables.
  The distinct variables include the helper variables of an encoding, so the
  size changes with the encoding ([Comparing encodings](#comparing-encodings)).
  It is the size of the original formula, also for a run that simplifies it.
- `skip` wins over `cap`; when several caps match, the smallest one applies.
  A cap never raises the benchmark's own time limit.
- Skipped runs appear as `SKIPPED` rows with the rule in the `rule` column, so
  the table stays rectangular.

**The DPLL fallback.** New benchmarks and all presets start with *cap DPLL at
10 s when variables >= 200*. DPLL never learns from a conflict and can take
minutes or hours on formulas that CDCL solves in milliseconds; the cap keeps
it in the comparison without stalling the run. Edit or remove it in **Limit
rules**. To change the default for everyone, edit
`DPLL_FALLBACK_RULE` in `sat_core/benchmark.py`.

## Parallel runs

By default a benchmark solves one case at a time, on one CPU core. **Parallel
cases** in the builder (`"workers"` in a request, 1 up to the number of CPU
cores) solves that many cases at the same time:

- Each case still goes to one worker as a whole: it is encoded once and every
  solver runs on that same CNF, so the comparison stays fair.
- The rows are identical to a sequential run; only their arrival order and
  the timings change. Row numbers come from the case and the solver, not
  from the order in which they finish.
- **Skip case** skips the cases running at that moment (all of them);
  **Stop** stops every worker.
- Runs compete for the CPU, caches and memory bandwidth, so individual times
  are noisier, and processors lower their clock speed when every core is busy.
  Use parallel runs to explore quickly, and 1 for the timings you report.

On a 4-core machine, 24 cases took 16.7 s with 1 worker, 9.4 s with 2 and
6.9 s with 4. How the processes are organised is described in
[How it works](how-it-works.md#parallel-benchmark-runs).

## Measuring memory

**Measure memory** in the builder (`"measure_memory": true` in a request, off
by default) records how much memory each run needed:

- Every run goes through the solver runner, in a child process of the job's
  interpreter, even on CPython. A process's peak only ever grows, so the
  number of one run exists only in a process that ran just that run; in the
  shared job process every row after a big case would report that case's peak
  ([the measurement](../plans/done/memory-measurement.md#why-the-obvious-ways-mislead-measured-2026-10-19)).
- Each row's `stats` gets `peak_memory_mb` and `baseline_memory_mb` (MiB; the
  baseline is read in the child after the interpreter, the imports and the
  clauses, before the solver starts). A platform that cannot report memory
  leaves them out.
- The numbers include the interpreter and the imports, about 17 MiB on
  CPython with the solvers loaded, so a small instance's peak is mostly
  that. **Peak minus baseline** is the share of the solver, and of simplifying
  when **Simplify first** is on. The baseline
  alone shows what the interpreter costs. Compare memory only between runs
  on the same interpreter and machine.
- `peak_stored_literals` is the other number, independent of Python and the
  machine: the most literals the solver kept in clauses at once. It is in
  every run whose solver started, with **Measure memory** on or off. With
  **Simplify first** on, it counts the simplified formula. DPLL and WalkSAT/ProbSAT
  report the formula's own count; CDCL's grows with its learned clauses, so
  it is the number to compare algorithms by. Measured values are in
  [performance](performance.md#memory).
- It costs time on every run to start the CPython child: about 0.05 s on
  Linux and 0.3 s on Windows
  ([performance](performance.md#the-solver-child-process)). That is nothing
  for long runs, but on a benchmark of 200,000 tiny runs it adds about
  2.8 hours on Linux and 17 hours on Windows. Times are the solver's
  own and do not include it.
- The CSV has both numbers as columns (`peak_memory_mb`, `baseline_memory_mb`),
  and the charts offer **Peak memory** as a measure next to time and the
  counts. Memory and time are separate measures, never two axes on one chart.
- Off, rows carry no memory numbers (never 0): an empty CSV cell, "not
  measured" in the Runs table and the charts, also on a PyPy benchmark whose
  runs are in a child anyway. Compare memory only between runs on the same
  interpreter.

## Presets

Presets are plain benchmark requests (see `sat_core/presets.py`). Opening one
fills the builder, so you can change anything before starting. All presets
use a 30 s time limit per run and benchmark seed 1.

To run several presets one after another, tick them on the Benchmarks page and
press **Run selected** (see the [user guide](user-guide.md#start-from-a-preset)).
They run as one tag group. Start nothing else during a run whose times count:
another job that runs beside a tagged benchmark disturbs its times. The
benchmarks of an [imported manifest](user-guide.md#import-manifest) start the
same way.

To export a tag group in one file, press **Export** on its section of the
Benchmarks page (see the [user guide](user-guide.md#while-it-runs)). The
results page then opens with the done benchmarks of the tag, and its
**Export** button covers all of them ([extended export](#extended-export)).

### Random 3-SAT A: Planted SAT (350 cases, 1,400 runs)

Formulas satisfiable by construction, so every correct answer is SAT.

| n | ratio m/n | seeds | solvers |
|---|---|---|---|
| 50, 100, 150, 200 | 2.5, 3.5, 4.25, 5.5 | 1..20 | CDCL, DPLL, WalkSAT, ProbSAT |
| 300 | 3.5, 4.25, 5.5 | 1..10 | CDCL, DPLL, WalkSAT, ProbSAT |

DPLL is skipped from n = 200 (rows marked SKIPPED). This preset suits all four
solvers because every instance has a solution that local search can find.

### Random 3-SAT B: Forced UNSAT (100 cases, 200 runs)

Formulas with a small unsatisfiable core (all 8 sign patterns over three
variables), so every correct answer is UNSAT.

| n | ratio | seeds | solvers |
|---|---|---|---|
| 50, 100 | 3.5, 4.25, 5.5 | 1..10 | CDCL, DPLL |
| 150, 200 | 4.25, 5.5 | 1..10 | CDCL, DPLL |

DPLL is capped at 10 s from n = 150 and skipped from n = 200. WalkSAT and
ProbSAT are left out: they can never prove UNSAT, so on these formulas they
could only answer UNKNOWN.

### Random 3-SAT C: Mixed SAT/UNSAT (270 cases, 1,080 runs)

Ratio 4.25, near the satisfiability threshold. Each formula is planted SAT
with probability 30%, 50% or 70% and forced UNSAT otherwise.

| n | ratio | SAT share | seeds | solvers |
|---|---|---|---|---|
| 100, 150, 200 | 4.25 | 30, 50, 70 % | 1..30 | CDCL, DPLL, WalkSAT, ProbSAT |

WalkSAT and ProbSAT are capped at 1 s: on the UNSAT formulas they would
otherwise use their whole budget before answering UNKNOWN. DPLL is capped at
10 s from n = 200.

### Random 3-SAT phase transition (260 cases)

Plain random formulas (the answer is not known in advance), n = 30 and 50,
ratio 3 to 6 in steps of 0.25, seeds 1..10, solved by CDCL. Plot **Answers by
ratio** to see the SAT share fall from almost 100% to almost 0% around 4.26,
and the median time (or conflicts) to see the easy-hard-easy peak at the same
place.

### CDCL branching heuristics (50 cases, 200 runs)

Ten random formulas with n = 60 at ratio 4.26, each solved by CDCL with VSIDS,
MOMS, DLIS and random branching, labelled `CDCL VSIDS`, `CDCL MOMS`, ... so
charts show one line per heuristic. (Entries without a label are named after
their options, such as `CDCL (branching=DLIS)`.)

This preset runs 5 repeats, because one random search can be lucky or unlucky.
`CDCL random` uses solver seed 1 for repeat 1 and a derived seed for each later
repeat. The other three entries make the same search in every repeat, so for
them the repeats only give a steadier time.

### Graph suite: Clique vs Independent Set (120 cases)

Both problems on the same `G(n,p)` graphs: n = 10, 20, 30, p = 0.3 and 0.5,
k = 3 and 4, seeds 1..5, solved by CDCL. Dense graphs tend to contain
k-cliques and no independent k-sets, sparse graphs the reverse.

### 3-coloring threshold (90 cases)

Graph 3-coloring on `G(n,d)` graphs with n = 20 and 40 and average degree
2 to 6 in steps of 0.5, seeds 1..5. Random graphs stop being 3-colorable
around d = 4.7; the SAT share chart shows the drop.

### Colors per node: exactly one vs at least one (20 cases, 80 runs)

Graph 4-coloring on `G(n,d)` graphs with n = 20 and 50, average degree 4 and
seeds 1..5, solved by all four solvers. Each graph runs with both values of
**Colors per node**. The seeds are chosen so that every graph has a coloring:
every correct answer is SAT.

Open a run with *At least one* on the results page. Its **Answer** box draws
each node with several colors as a pie. The runs end in milliseconds, so this
preset shows what the option does to an answer. It does not measure speed.

### Sudoku sizes (18 cases, 36 runs)

Generated puzzles of size 4, 9 and 16 with 30% and 50% givens, seeds 1..3,
CDCL against DPLL.

### Encoding presets (fourteen presets, preset label `encodings`)

These presets compare the encodings of one problem with each solver on the
same instances (thesis research question RQ2). Each comparison has two presets:
CDCL and DPLL, which run once (a second run gives a deterministic solver
nothing new), and WalkSAT and ProbSAT, which run 5 repeats (local search needs
several seeds). The complete presets use 1 repeat. All fourteen use a 30 s limit
and the DPLL cap of the other presets.

| Preset | Problem and encoding field | Sizes | Cases | Runs |
|---|---|---|---|---|
| `encodings_queens_complete` | N-Queens, `amo_encoding` (5 choices) | n = 16, 24, 32, 48 | 20 | 40 |
| `encodings_queens_local` | N-Queens, `amo_encoding` | n = 12, 16, 20, 24 | 100 | 200 |
| `encodings_sudoku_complete` | Sudoku, `amo_encoding` | generated 9x9 and 16x16, 40% givens, seeds 1..5 | 50 | 100 |
| `encodings_sudoku_local` | Sudoku, `amo_encoding` | the same | 250 | 500 |
| `encodings_hamiltonian_complete` | Hamiltonian Path, `amo_encoding` | G(n,p), n = 12, 16, 20, 24, p = 0.3, seeds 1..5 | 100 | 200 |
| `encodings_hamiltonian_local` | Hamiltonian Path, `amo_encoding` | the same | 500 | 1,000 |
| `encodings_graphs_complete` | Clique and Independent Set, `set_encoding` (`slots`, `counter`) | G(n,p), n = 20, 30, 40, p = 0.5, k = 5, 7, seeds 1..5 | 120 | 240 |
| `encodings_graphs_local` | Clique and Independent Set, `set_encoding` | the same | 600 | 1,200 |
| `encodings_queens_implied_complete` | N-Queens, `implied_clauses` x `amo_encoding` | n = 16, 24, 32, 48, 64 | 20 | 40 |
| `encodings_queens_implied_local` | N-Queens, `implied_clauses` x `amo_encoding` | n = 12, 16, 20, 24 | 80 | 160 |
| `encodings_sudoku_implied_complete` | Sudoku, `implied_clauses` x `amo_encoding` | generated 9x9 and 16x16, 30%, 40% and 50% givens, seeds 1..5 | 120 | 240 |
| `encodings_sudoku_implied_local` | Sudoku, `implied_clauses` x `amo_encoding` | the same | 600 | 1,200 |
| `encodings_coloring_complete` | Graph Coloring, `symmetry_breaking` x `node_colors` | G(n,d), seeds 1..5: k = 3 with n = 200, 300 and d = 4.3, 4.6, 4.9; k = 5 with n = 40, 60 and d = 11, 12, 13 | 240 | 480 |
| `encodings_coloring_local` | Graph Coloring, `symmetry_breaking` x `node_colors` | the same | 1,200 | 2,400 |

The five `amo_encoding` choices are `pairwise`, `sequential`, `commander`,
`product` and `binary`. The presets of the implied clauses compare `pairwise` and
`sequential` only. Clique and Independent Set run on exactly the same
graphs, as in the graph suite.

- N-Queens and generated Sudoku are always SAT. Hamiltonian Path, Graph
  Coloring, Clique and Independent Set on random graphs give SAT and UNSAT
  cases. Local search can
  never finish an UNSAT case: it ends with UNKNOWN. Report the two apart.
- In the local-search presets, each repeat of a case runs the same instance
  with a new solver seed. The benchmark seed fixes these seeds, so every run
  can be reproduced. Every encoding of one instance sees the same graph or
  puzzle, but its runs get other solver seeds, because the encoding is one of
  the case parameters. Except for N-Queens, whose sizes differ, the local-search preset
  uses the same instances as the complete-solver preset.
- Generated Sudoku puzzles can have many solutions, which hides the effect of
  the encoding. The 16x16 size shows it best.

**How the sizes were chosen.** A pilot run on PyPy 7.3.19 (Python 3.10) with
one worker, a 30 s limit and DPLL capped at 10 s checked each grid, with
seeds 1 to 3 (Hamiltonian Path) or 1 to 2 (Sudoku, graphs). The rule: the
slowest solver reaches the limit on some cases but not on all, and not every
run ends in milliseconds, because then overhead decides the times. Two pilots
ran at the same time on a 4-core machine, so the times are only a rough guide.
Both pilots of this section ran WalkSAT and ProbSAT with their old budget of
10 x 100,000 flips. Since #969 the default is 5 x 1,000,000 flips. So local search
solves more cases than these pilots say, and a run that ends with UNKNOWN takes
longer ([times](performance.md#the-defaults-of-local-search-969)). A big formula on
CPython can reach the 30 s limit first and ends with TIMEOUT.

- **N-Queens, complete.** CDCL needs 0.1 to 0.9 s up to n = 32 and 0.3 to
  3.3 s at n = 48. DPLL needs 2 to 3 s at n = 24 and reaches its 10 s cap
  for all five encodings from n = 32. At n = 8 every run took under 0.05 s,
  so the sizes start at 16.
- **N-Queens, local.** Every local-search run ended in under 1.5 s, with SAT
  or UNKNOWN, because it used up its tries before the limit. At n = 8 every
  run was SAT. The SAT share of the pilot runs falls with the size: 9 of 10
  at n = 12, 6 of 10 at n = 16, 4 of 10 at n = 20, 3 of 10 at n = 24.
- **Sudoku.** CDCL needs 0.07 to 0.7 s. DPLL needs under 0.1 s at 9x9. At
  16x16 it needs under 0.3 s on seed 1 and reaches the cap on seed 2, for
  all five encodings. WalkSAT and ProbSAT solved 9x9 with some encodings and
  16x16 only with `pairwise`.
- **Hamiltonian Path.** At p = 0.3, n = 8 and 12 give UNSAT for some seeds.
  CDCL needs 0.03 to 1.1 s up to n = 24. DPLL reached its cap on 7 of 15
  runs at n = 20 and on 5 of 15 at n = 24. At n = 20 and 24 local search
  ended with UNKNOWN on some SAT cases.
- **Clique and Independent Set.** A first grid (p = 0.3, n = 20, 40, 60,
  k = 4, 6) had 3 of 48 CDCL runs above 1 s, so most runs ended in
  milliseconds. A grid with p = 0.5, n = 40 and 60, k = 8 to 12 was too hard:
  CDCL with `slots` reached the limit on every n = 40 case, while `counter`
  needed under 0.6 s. The chosen grid (p = 0.5, n = 20, 30, 40, k = 5, 7) has
  8 of 48 CDCL runs above 1 s and 1 run at the limit (`slots`, n = 40).
  CDCL with `counter` needed under 0.3 s on every case, and DPLL finished
  every run (under 1.7 s).

A second pilot chose the sizes of the implied-clause and Graph Coloring
presets. It ran on PyPy (Python 3.10) with one worker, one pilot at a time, on
seeds 1 to 2 (Sudoku, 3 colors) or 1 to 3 (5 colors). DPLL was capped at 10 s.

- **N-Queens, implied clauses.** The complete preset has the sizes of the
  preset above and n = 64. CDCL needs under 0.9 s up to n = 48. At n = 64 it
  needs 5.3 s with `sequential` and *Off*, and under 0.3 s otherwise. DPLL
  reaches its cap from n = 32. Local search ended in about 1 s.
- **Sudoku, implied clauses.** At 16x16 with *Off*, DPLL reaches its cap on
  seed 2 at 30% and 40% givens. With *On*, every complete run takes under
  0.5 s. Local search ended in under 3 s, often with UNKNOWN.
- **Graph Coloring, 3 colors.** At n = 50 and 100 every run takes under 0.2 s.
  At n = 200 and 300, DPLL reaches its cap on some pilot cases at d = 4.6 and
  4.9, and CDCL needs under 1.6 s. On other seeds, DPLL also reaches its cap at
  d = 4.3 (n = 300, seed 3). Degrees 4.3 to 4.9 give SAT and UNSAT cases.
- **Graph Coloring, 5 colors.** At n = 60 and d = 12, CDCL needs up to 15 s and
  DPLL reaches its cap on some cases. Degrees 11 to 13 give SAT and UNSAT
  cases. Local search ended in about 1 s.

### Simplify the formula presets (two presets, preset label `simplify`)

These two presets compare all five values of **Simplify the formula** (*Off*,
*Basic*, *Basic + Probing*, *Basic + Elimination* and *Basic + Probing +
Elimination*) on generated 9x9 and 16x16 Sudoku puzzles with 40% givens and
seeds 1..5. Every puzzle has a solution, so local search can finish them too.
Both presets use a 30 s time limit, benchmark seed 1 and the DPLL cap.

| Preset | Solvers | Repeats | Cases | Runs |
|---|---|---|---|---|
| `simplify_sudoku_complete` | CDCL, DPLL | 1 | 10 | 100 |
| `simplify_sudoku_local` | WalkSAT, ProbSAT | 5 | 50 | 500 |

Each case runs 10 solver entries (2 solvers x 5 simplify values).

On the 16x16 puzzles, ProbSAT with a blank `cb` uses 8 with *Off* and 5.4 to about 6 with the
other values, because it computes `cb` from the formula that it gets
([ProbSAT](../algorithms/walksat.md#probsat)). To measure simplifying alone, set `cb`.

## Reading results

- **Status first, time second.** A fast `UNKNOWN` is not a fast answer.
  Compare times only between runs that answered, and report the status counts
  next to the times (the status share chart and the tiles do this).
- **UNKNOWN is not UNSAT.** WalkSAT and ProbSAT answer `UNKNOWN` when they
  run out of tries and flips. That says nothing about satisfiability. Only
  CDCL and DPLL can prove `UNSAT` by search. Simplifying before the search
  (**Simplify first**) can prove it too, so a WalkSAT run can end as `UNSAT`.
  Keep `UNKNOWN` and `UNSAT` apart in tables.
- **TIMEOUT and capped runs** are censored measurements: the true time is at
  least the cap. Medians are more robust than means when some runs time out.
  Before #140 (December 2026), the limit also covered the count of the
  formula's variables (about 2.5 s at the clause limit). Near the limit, an
  older run on a very large formula can be `TIMEOUT` where a new run finishes.
- **Use facets, not a second axis.** To compare two parameters (for example
  n and ratio), put one on the x axis and split into panels by the other.
- **Watch the suspicious filter.** A verified-false or unexpected answer
  means a bug in an encoder or solver, not a slow run.

Measures available in the charts: time, and every `StatSpec` with
`chart=True` (`sat_core/solver_registry.py`). Today:

| Measure | Solvers | Meaning |
|---|---|---|
| Time | all | wall-clock time of the run: the solver, and simplifying when it is on; excluding encoding |
| Decisions | CDCL, DPLL | branching decisions |
| Conflicts | CDCL, DPLL | dead ends reached |
| Propagations | CDCL, DPLL | literals forced by unit propagation |
| Learned clauses | CDCL | clauses learned from conflicts |
| Flips | WalkSAT, ProbSAT | variable flips over all tries |
| Final noise | WalkSAT | the noise at the end of the run; with adaptive noise off, the noise of the settings |
| cb | ProbSAT | the `cb` that the run used, also when the field was blank and ProbSAT [computed it from the formula](../algorithms/walksat.md#probsat); with adaptive cb, the value at the start of each try. Do not compare it between formulas with and without a clause of more than 3 literals: the weight function is another one |
| Stored literals | all | the most literals the solver kept in clauses at once |
| Simplifying time | all | the share of the run's time that went into simplifying; no value for a run that did not simplify |
| Peak memory | all | MiB, with **Measure memory** on ([Measuring memory](#measuring-memory)) |

## CSV columns

Every benchmark exports the same format, whatever the problem:

| Column | Meaning |
|---|---|
| `benchmark` | the job label (J12); tells the benchmarks apart when several are exported together. Exports made before 2026-12-06 call this column `run` |
| `case` | case number, starting at 1 |
| `problem` | problem key (`random_3sat`, `graph_coloring`, ...) |
| `case_label` | readable case description |
| *one column per parameter* | the case's parameter values (`variables`, `ratio`, `mode`, `seed`, `nodes`, ...). A parameter whose name collides with a base column gets a `param_` prefix; so does a parameter named like a prefixed one (`param_status`), so no header repeats. A row made before a parameter existed has an empty cell for it, and an export of such rows only has no column for it; for an encoding field, both mean the default |
| `repeat` | repeat number |
| `solver_seed` | the random seed the run of the solver used. The cell is empty for a solver without a random seed (DPLL), for a skipped run, for a case whose encoding failed, and for a row stored before the seed was recorded |
| `solver`, `solver_label` | solver key and its label in this benchmark (`CDCL (VSIDS)`) |
| `status` | SAT, UNSAT, UNKNOWN, TIMEOUT, CANCELLED, SKIPPED or ERROR |
| `expected` | SAT/UNSAT when known by construction, else empty |
| `verified` | whether a SAT answer passed the checks |
| `elapsed` | time of the run in seconds: the solver, and simplifying when it is on |
| `cnf_variables`, `cnf_clauses` | size of the CNF, before any simplifying |
| `size_variables` | the size used by limit rules |
| `timeout` | the time limit that applied to this run, counted from the start of the solver, or of simplifying when it is on |
| `rule` | the limit rule that applied, if any |
| `decisions`, `conflicts`, `propagations`, `learned_clauses`, `restarts` | CDCL/DPLL statistics (`learned_clauses` and `restarts` are CDCL only) |
| `tries`, `flips`, `best_unsatisfied` | WalkSAT/ProbSAT statistics |
| `final_noise` | WalkSAT's noise at the end of the run; with adaptive noise off, the noise of the settings |
| `cb`, `final_cb` | ProbSAT's `cb` at the start of each try and at the end of the run; they differ only with adaptive cb. `final_cb` is empty for a run stored before that option existed |
| `peak_stored_literals` | the most literals the solver kept in clauses at once; every solver reports it, and only CDCL's grows beyond the formula's |
| `simplified_variables`, `simplified_clauses` | size of the formula that the solver got; empty for a run that did not simplify, or that ended before it had. When simplifying decided the formula, the solver did not start: 0 variables, and 0 clauses for SAT or 1 (the empty clause) for UNSAT |
| `simplify_seconds` | the part of `elapsed` that simplifying took; empty for a run that did not simplify |
| `peak_memory_mb`, `baseline_memory_mb` | MiB used by the run's own process, and before the solver started; empty unless the benchmark ran with **Measure memory** ([below](#measuring-memory)) |
| `error` | the error message for ERROR rows |
| `python` | the interpreter that ran the solvers, such as `CPython 3.11.15`: the job's own, or the PyPy one when the benchmark's `interpreter` is `"pypy"` |
| `cpu`, `cores` | the processor model and its logical core count |
| `ram_gb` | RAM the run could use (the container's limit when that is smaller) |
| `os` | operating system, release and architecture |
| `wizsat_commit` | the git commit of WizSAT, with `-dirty` added when the working tree had uncommitted changes |

The statistic columns are the entries of `STAT_SPECS`
(`sat_core/solver_registry.py`) marked `csv`, in the order of that list.

Read the columns by name, not by position: a new column such as `solver_seed`
moves the columns after it.

The six machine columns come last, after `error`.
They repeat the job's recorded environment on every row, so a file that
joins benchmarks from different machines still says which row ran where. A
cell is empty when the fact could not be read, and all six are empty for a
benchmark stored before the environment was recorded. The computer's name is
not recorded, so a shared file does not say whose machine it came from.

Download a single benchmark with **Benchmark CSV** (under **Export**) on its
results page, or several at once by comparing them first; the API also offers
`GET /api/export.csv?jobs=3,4,5`. This file never changes with the extended
export below.

## Extended export

The CSV holds the runs and nothing else. For statistical analysis, the
**extended export** is one zip with more: the runs with the CNF features of
their formulas, one row per distinct formula, the formulas themselves, a data
dictionary, and a manifest that says how the data was made
([plan](../plans/done/benchmark-export.md)). A reader can check the analysis
and repeat it from the zip alone. The Results page starts it, under **Export**
([user guide](user-guide.md#benchmarks)); an **export job** builds it.

| File | Holds | In the zip |
|---|---|---|
| `runs.csv` | one line per run: the CSV above, then the CNF feature columns and `cnf_match` | always |
| `manifest.json` | how the data was made: time, app commit, each benchmark with its full request, which run used which formula, the mismatched cases | always |
| `instances.csv` | one line per distinct original formula: hash, problem, parameters, features; no solver results | checked at first |
| `dictionary.json` and `README.md` | what every column of the two CSVs means: the JSON for a program, the README for a person (one checkbox); `README.md` also explains how to rebuild a simplified formula | checked at first |
| `cnf/<cnf_sha256>.cnf` | one DIMACS file per distinct original formula, named by its hash | unchecked at first |

`EXPORT_FILES` in `sat_core/export.py` holds the exact description of each
file. The README, `dictionary.json`, the size estimate and the hover texts of
the dialog all read it, so no text exists twice. The meaning of each column is
in the generated dictionary, not here.

With benchmarks compared on the Results page, the export covers all of them.
`runs.csv` has their rows, and the `benchmark` column tells them apart. A
formula that several benchmarks share is one row of `instances.csv` and one CNF
file.

### The export job

- **When it is possible.** A benchmark can be exported when it is finished and
  its stored result has a `cnf_features_version`, which a benchmark that ran
  before the CNF features does not have. The button is greyed out otherwise,
  and the server refuses such a source with a 422.
- **Snapshot.** When the owner starts an export, the server writes
  `snapshot.jsonl` into the job's folder: one line per source benchmark (label,
  id, request, features version), one per row as stored, and one per distinct
  hash with its features table entry, or a line that says the hash has none. A
  job process has no database access, so it reads only this file. The job
  deletes the file when it ends. The file takes about 5 KB per row while the job
  runs; the size estimate shows it as `snapshot_bytes`. A benchmark deleted
  during the export does not stop it.
- **Job.** It has the kind `export` ([ADR 0010](../adr/0010-an-export-is-a-job.md)).
  It waits for a free job slot like any job, runs in its own process and reports
  progress as cases done of cases total. **Stop** cancels it: the job deletes
  the partial zip and the snapshot. The job reads the rows and the features
  table and never changes them.
- **Memory and disk.** The job holds the snapshot and at most the formula of
  one case in memory. It writes the zip to disk one entry at a time, under the
  name `export.zip.part`, and renames it to `export.zip` when it is complete.
  So no half-written zip can be downloaded, also after a crash: the next
  start of the server deletes the leftovers of an export job.
- **Where to find it.** The export is an ordinary job in the Jobs tab. It keeps
  its zip in its folder until the job is deleted, so the browser can close
  while it runs ([user guide](user-guide.md#jobs)).
- **The same export twice** and **outdated**: see
  [The zip](#the-zip-of-the-extended-export), below.

### Columns of the extended export

The extended export writes two more CSV files, built by `write_runs_csv` and `write_instances_csv` in
`sat_core/export.py`. The "CSV" above stays as it is.

- `runs.csv` has every column above, in the same order. Then it has one
  column per CNF feature, named by its key in the
  [CNF feature catalogue](../algorithms/cnf-features.md) (`cnf_literals`,
  `cnf_pure_variables`, ...). `cnf_variables` and `cnf_clauses` stay where they
  are and are not written twice. A parameter named like a new column gets the
  `param_` prefix. The last three columns are `cnf_features_version`,
  `cnf_features_error` and `cnf_match`.
- `instances.csv` has one row per distinct pair of `cnf_sha256` and
  `cnf_features_version`: the hash, the version, the problem, the case's
  parameters, every other feature and `cnf_features_error`. It holds the
  original formulas only, never simplified ones. A formula that
  several benchmarks share is one row. The problem and the parameters are
  those of the first run that met the formula. A case without a hash (its
  encoding failed) is one row too, with an empty hash, so a failed case
  stays visible; its `cnf_features_error` holds the encoding error.

A row holds only the hash of its formula. The feature cells come from the
features table entry of that hash at the benchmark's features version. When
the entry has an `error`, or the table has no entry (or the run has no hash
because its encoding failed), the feature cells are empty and
`cnf_features_error` says why: the entry's message, or `no stored features`.
The `cnf_sha256` cell stays filled whenever the row has a hash.

The meaning of every column of these two files is not written by hand
anywhere. `dictionary()` in `sat_core/export.py` builds it, for each column
a name, type, unit, group and meaning, from the catalogue that owns the
column: the statistics (`STAT_SPECS`), the parameter fields of every problem,
and the CNF feature catalogue. Only the base, error, machine and status
columns have their entries in `export.py` itself, as no other catalogue
describes them. Given the exported rows, it also describes a parameter that
the rows have and no problem has any more (it was renamed or removed). A
parameter that two problems describe differently gets one description per
problem. `dictionary_json()` writes `dictionary.json`, and
`readme_text()` writes `README.md` with the same entries as tables, the file
list, steps to rebuild a simplified formula from the original CNF, and the
changes between format versions (`FORMAT_CHANGES`). A test
(`tests/test_export_dictionary.py`) fails when a CSV column has no entry.
`EXPORT_FILES` holds what each file of the zip contains, for the README and
for the hover texts of the export dialog.

### The zip of the extended export

`write_export_zip()` in `sat_core/export.py` writes the zip to disk, one entry
at a time: it never holds the whole zip, and holds the formula of one case at
a time. Its inputs are one `ExportSource` per benchmark (label, id, the full
stored request with the text of each pasted formula and the job's title as
`title` when the request has none and a person gave the title, not the server
(`export_sources` in `sat_web/export_snapshot.py`), the features version, the
rows and the job's environment), the features table entries, the files the
owner chose (`instances`, `dictionary`, `cnf`; `runs.csv` and `manifest.json`
are always in) and the fingerprint of the snapshot.

- **CNF files.** With `cnf` chosen, the writer rebuilds each case's original
  formula from its benchmark's request, or for a graph problem from the
  parameters of its row, as "Download CNF" does, and hashes the rebuilt
  formula. Simplified formulas are not stored in the zip; `README.md` gives
  the steps to rebuild one from the original file.
  When the hash equals the `cnf_sha256` of every row of the case, it adds
  `cnf/<cnf_sha256>.cnf`. The file holds the canonical DIMACS text of
  [ADR 0009](../adr/0009-cnf-hash-is-sha256-of-canonical-dimacs.md), so
  `sha256sum` of the file equals its name. Cases that share a formula, also
  across benchmarks, share one file.
- **Mismatch.** When the hashes differ, or the case fails to encode (a
  generator changed), the case gets no CNF file. Its runs get `cnf_match`
  `false` in `runs.csv` (`true` for the others), and the manifest lists the
  case with the stored hashes, the rebuilt hash and the error, if any. The
  export goes on. A request that no longer parses fails all the cases of its
  benchmark in the same way, except those of graph problems. A case with a row made under the old repeat rule
  (a repeat above 1 and no `solver_seed` key,
  [ADR 0019](../adr/0019-a-repeat-keeps-its-instance.md)) is also a mismatch.
  The writer does not rebuild it. Without `cnf` chosen nothing is rebuilt:
  `cnf_match` is empty and no case is listed.
- **Order.** The CNF files are written first, because `runs.csv` needs the
  result of the check. Then come `runs.csv`, `instances.csv`, the dictionary
  and README, and last `manifest.json`.
- **`manifest.json`** has `format_version`, `exported_at`, `wizsat_commit`,
  `fingerprint`, `files` (the files chosen, by their names in the list of
  files), `benchmarks` (label, id, `cnf_features_version`, `interpreter` and the
  full request of each), `runs` (one entry per run: its benchmark's label and id, its row
  index and its `cnf_sha256`) and `mismatched_cases`. It also has a top-level
  `interpreter` when all its benchmarks ran on the same one. A benchmark
  saved without the field counts with the interpreter that it ran on. The
  import gives that interpreter to a request that names none.
- **Stop and failure.** The writer checks the token between cases and between
  files. A stop deletes the partial zip and returns `None`; a failed write
  deletes it and raises.
- **The same export twice.** The fingerprint is the SHA-256 of the snapshot:
  the source benchmarks, their rows and their feature entries.
  `write_snapshot()` returns it, and "Start export" compares it with the done
  exports of the same benchmarks and files. The fingerprint does not hold the
  export format, so the format version of the zip is compared too. When both are
  equal, the server gives the done job back, so its zip downloads again. When one
  differs, or the done job has no format version, a new export starts, and the
  done job is outdated. Data changes, for example, when a feature entry that held
  an error is replaced by a successful one. The server stores the mark for changed
  data. It stores no mark for the format: `Job.outdated` compares the version each
  time, so an old export shows as outdated right after an update.

- **The size estimate.** `estimate_export()` in `sat_core/export.py` gives the
  size of each file, and of the job's snapshot, before the export starts
  (`POST /api/exports/estimate`, [API](api.md)). It rebuilds no case. It
  goes through the rows one by one and does not keep them
  ([How it works](how-it-works.md#persistence)). It measures `runs.csv`,
  `instances.csv` and `manifest.json` on a sample of at most 200 lines, writes
  the dictionary as the export does, and computes each
  CNF file from the counts of its entry in the features table, at the
  benchmark's features version as the snapshot reads it (the newest entry
  when that one holds an error): the header, the
  digits of each literal, its space and minus sign, and `0` and a newline per
  clause. On the test benchmarks every estimate is within 10 % of the real
  file (`tests/test_export_estimate.py`); the plan asks for a factor of two.

## Writing a manifest by hand

The Benchmarks page can open a `manifest.json` ("Import manifest"). The file
can come from an [extended export](#extended-export) or you can write it
yourself, for example to prepare an experiment for a colleague. The import
starts no benchmark. You open one in the builder and start it there, or you
tick several and [start them as a group](user-guide.md#import-manifest).

**The minimal shape.** A manifest needs two keys. The import also reads
`exported_at` and `fingerprint` of the manifest and `id` of each benchmark
into the origin of the new benchmark (`imported_from`, [API](api.md#post-apibenchmarksmanifest)).
It reads the top-level `interpreter` as the one interpreter of the file. Without
it, or with a value other than `python` or `pypy`, the file has the interpreter
that all its open benchmarks share, else Python. A request that names no
interpreter gets the top-level one.
It ignores every other key.

```json
{
  "format_version": 1,
  "benchmarks": [
    {"label": "Queens, boards 4 to 8", "request": {"problems": ["n_queens"], "segments": [{"size": "4..8"}], "solvers": [{"solver": "cdcl"}]}}
  ]
}
```

[`input/examples/manifest_minimal.json`](../../input/examples/manifest_minimal.json)
is a complete example with two benchmarks. JSON has no comments, so this is
what each key means:

| Key | Meaning |
|---|---|
| `_comment` | free text for the reader; the import ignores it |
| `format_version` | `1` to `4`; the import reads them in the same way. An export and **Save as manifest** write `4`, since `runs.csv` has the columns `final_noise`, `cb` and `final_cb`. A file without it is refused as not a WizSAT manifest. A higher number is refused with "This file was made by a newer WizSAT (format N). Update WizSAT to load it." |
| `benchmarks` | the list of benchmarks; each one is a line of the import list |
| `label` | the name in the list, and the title of the builder when `request.title` is blank |
| `request` | the same object that `POST /api/jobs` takes as `request` ([API](api.md#post-apijobs---201)) |
| `request.problems` | problem keys, such as `n_queens` |
| `request.segments` | the grids; each has the fields of its problem, written as in the form (`"size": "4..8"` is a sweep, see [Writing parameter values](#writing-parameter-values)) |
| `request.solvers` | the solvers; each is `{"solver": "<key>", "options": {...}}` |
| `request.simplify` | optional: the values of [Simplify the formula](#comparing-with-and-without-simplifying), such as `["off", "basic"]` |
| `request.repeats`, `timeout`, `seed` | repeats of each case, the time limit of a run in seconds, and the benchmark seed |

**Where the valid names are.** `GET /api/catalog` lists every problem and
solver with its `fields`: the `name` of each field, its kind, range, choices
and default. Write the `name`, not the label of the form. A field you leave
out takes its default.

**Check the file with one command.** The server must be running:

```bash
curl -X POST http://127.0.0.1:8000/api/benchmarks/manifest \
  -H "Content-Type: application/json" \
  --data-binary @input/examples/manifest_minimal.json
```

The answer has one entry per benchmark: its `label`, the normalized `request` (every default filled in, except the seed and the solver labels),
`dropped` and `blocked`. Beside the entries, the answer has the `interpreter` of
the file and a `dropped` list of its own. That list holds `interpreter=pypy` when
the file asks for PyPy and the server found none. It also holds a top-level value
that is not an interpreter: `interpreter=PyPy` for a wrong capital letter.

- `dropped` lists each key that this WizSAT does not know, for example
  `segments.0.sizee` for a misspelled field. The benchmark still opens, and the
  field takes its default. A clean file gives `[]` for every benchmark: read
  this list as the spell check of the file.
  A choice value that the field no longer offers (a removed CDCL `branching`,
  for example) is listed with its old value, `solvers.0.options.branching=old_name`.
  The field then takes its default, or keeps the other values of its sweep. A
  removed value of `simplify` is listed as `simplify=old_name`. In a request with
  `simplify`, the list also names each of the three switches that a solver entry
  sets itself, because `simplify` sets them for every solver.
  `"interpreter": "pypy"` on a server without PyPy is listed as
  `interpreter=pypy`, and the benchmark opens with Python.
  A `workers` above the number of CPU cores of the server is listed as
  `workers=64`, for example, and the benchmark opens with the number of cores.
- `blocked` is `null` when the benchmark can open. Otherwise it is the
  reason: an unknown solver or problem, or a value out of range.
- A file that is not a manifest gets 422 with one message and no list.

The [API reference](api.md#post-apibenchmarksmanifest) has the full answer.

## Running a benchmark from a script

The web UI sends a JSON request that you can also post yourself (the server
must be running):

```bash
curl -X POST http://127.0.0.1:8000/api/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "kind": "benchmark",
    "title": "3-SAT, n=50",
    "request": {
      "problems": ["random_3sat"],
      "segments": [{"variables": 50, "ratio": "3..6:0.5", "mode": "random", "seed": "1..10"}],
      "solvers": [{"solver": "cdcl"}, {"solver": "dpll"}],
      "repeats": 1,
      "timeout": 30,
      "rules": [{"solver": "dpll", "action": "cap", "min_variables": 200, "seconds": 10}],
      "seed": 1,
      "workers": 1
    }
  }'
```

Then fetch `GET /api/jobs/<id>/export.csv` when it is done. Invalid requests
come back as `422` with one message per field. The [API reference](api.md)
lists every endpoint.

To run several benchmarks one after another, start them as a
[tag group](../../GLOSSARY.md) with one call:

```bash
curl -X POST http://127.0.0.1:8000/api/benchmarks/group \
  -H "Content-Type: application/json" \
  -d '{
    "tag": "queens",
    "interpreter": "python",
    "workers": 1,
    "benchmarks": [
      {"title": "Queens, CDCL", "request": {"problems": ["n_queens"], "segments": [{"size": "4..8"}], "solvers": ["cdcl"]}},
      {"title": "Queens, DPLL", "request": {"problems": ["n_queens"], "segments": [{"size": "4..8"}], "solvers": ["dpll"]}}
    ]
  }'
```

- All of them start, or none does. When one is refused, the message names it by
  its place in the list, counted from 0 (`benchmarks.1.solvers`).
- They run one at a time, in the order of the list. Another job that runs at the
  same time still disturbs their times.
- The interpreter and the workers replace those of each request. With
  `"workers": null`, each benchmark keeps its own.

The [API reference](api.md#post-apibenchmarksgroup---201) has the full answer.
Two more calls take only the tag, as `{"tag": "queens"}`:

- `POST /api/benchmarks/group/stop` cancels the waiting benchmarks of the group
  and stops the running one.
- `POST /api/benchmarks/group/rerun` runs the failed, cancelled and interrupted
  ones again. The new benchmarks take over the tag.

Without the server, the same engine is available in Python:

```python
from sat_core.benchmark import parse_request, run_benchmark
from sat_core.export import rows_to_csv

plan = parse_request({...})            # the "request" object above
rows = run_benchmark(plan)
print(rows_to_csv(rows))
```

`parse_cases(request)` gives only the cases (problems, grids, repeats, seeds),
in row order, and does not look at the solvers or limit rules. The server uses
it to rebuild the formula of one stored row, so an old job still opens after a
solver option has been removed. Pass it a saved request: one without a seed
gets a fresh seed on every call. With `validate=False` it skips each case's
problem check (for DIMACS, parsing the formula) but keeps the same order; the
row view uses that, with each stored formula file standing in by name, and
then reads and builds only the row's own case (`_rebuild_case` in
`sat_web/api.py`). The row of a graph problem does not need the request:
`case_from_row` in `sat_core/benchmark.py` makes its case from its parameters. A row made under the old repeat rule is refused before that
([ADR 0019](../adr/0019-a-repeat-keeps-its-instance.md)).

## Checklist for report-quality experiments

1. Use the same time limit for every solver in a series, and write down the
   limit rules that applied.
2. Fix the benchmark seed (and use seed ranges in the grids) so the formulas
   can be regenerated.
3. Record solver options: for CDCL the branching heuristic, phase, target
   phases, restart schedule, learned-clause clean-up, minimising of learned
   clauses and reason bumping; for WalkSAT the tries, flips, noise, adaptive
   noise and seed; for ProbSAT the tries, flips, cb, adaptive cb and seed (for a blank cb, the value
   in the statistics of each run: it depends on the formula). Solver labels (named after the options
   unless you set one) carry them into the CSV, and the results page's **Setup**
   tab lists every option of every solver.
4. Keep **Parallel cases** at 1 for the runs whose timings you report.
5. Report SAT, UNSAT, UNKNOWN and TIMEOUT counts separately.
6. Prefer medians, and show how many runs each point summarises (the table
   view shows `n=`).
7. Export the CSV right after the run and keep it with the request (use
   **Edit as new** to see it).
8. Say what the timings ran on. The CSV already carries it in its machine
   columns (interpreter, processor, cores, RAM, operating system, WizSAT
   commit), and the results page's **Setup** tab shows the same as **Machine**.
   Compare times only between rows with the same machine columns. A
   `wizsat_commit` ending in `-dirty` means the code had uncommitted changes,
   so the commit alone does not reproduce the run; commit first, then run.
9. Keep CPython as the interpreter of the results you report. With
   `"interpreter": "pypy"` in the request, every solver of the benchmark runs
   on PyPy (one interpreter per benchmark), so never put a PyPy run of one solver next to a CPython
   run of another: that compares runtimes, not algorithms. If you report PyPy
   results, say so, name the version (the `python` column carries it), and
   note the warm-up: PyPy is slower on runs under about half a second, which
   can change the ranking on small instances
   ([numbers](performance.md#running-the-solvers-under-pypy)).
