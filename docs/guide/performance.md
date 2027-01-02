# Solver performance

The solvers are plain Python, so they are hundreds of times slower than C
solvers such as MiniSat. Within that limit, a few implementation choices make
a large difference. This page describes how the solvers were measured, what
was slow, what changed, and how to measure them yourself.

## How to measure

```bash
python scripts/solver_timings.py        # fixed set of instances, 60 s limit each
python scripts/solver_timings.py 10     # 10 s limit
python scripts/solver_timings.py 300 restarts=false   # an option on every CDCL case
```

The script prints the status, the time, the number of conflicts,
**conflicts per second**, the number of propagations and **propagations per
second** for each instance. These two rates measure how fast the solver
works, independently of how lucky its search was. Propagations per second is
the fairer one when a change makes the search different, because the same
formula then needs another number of conflicts. Total
time on satisfiable instances depends a lot on luck: a different restart or
decision can find a model ten times sooner or later.

A `name=value` argument after the time limit sets one option of the CDCL
cases (the names are those of `CDCL_FIELDS` in `sat_core/solver_registry.py`,
the value is read as JSON). The DPLL cases keep their own options.

To find out *where* the time goes, profile one run:

```python
import cProfile, pstats
from problems import build_problem
from sat_core.solver_registry import run_solver

instance = build_problem("random_3sat", {"variables": 250, "ratio": 4.26, "mode": "random", "seed": 2})
profiler = cProfile.Profile()
profiler.enable()
run_solver(instance.clauses, "cdcl", timeout=15)
profiler.disable()
pstats.Stats(profiler).sort_stats("tottime").print_stats(12)
```

`tottime` is the time spent inside a function itself; the functions at the
top are the ones worth optimising.

## What was slow in CDCL, and the fixes

Profiling the earlier CDCL on a 25x25 Sudoku and on random 3-SAT showed four
problems. None of them was in the algorithm itself; they were in its
bookkeeping.

| Problem | Share of run time | Fix |
|---|---|---|
| After every conflict, the statistics "active learned clauses" and "average LBD" were recomputed by scanning every clause, twice | 40% (Sudoku 25x25, 750k clauses), 16% (3-SAT) | keep running totals, updated when a clause is learned or deleted |
| The cancel/timeout check ran on every clause visited during propagation, 2.7 million times in 20 s; each check reads a shared event and the clock | 36% (3-SAT) | check every 2,048 steps |
| VSIDS scanned all variables to find the most active one at every decision | grows with variables x decisions | a binary heap: O(log n) per decision |
| Conflict analysis allocated a fresh array the size of the largest variable number at every conflict (252,525 entries for a 25x25 Sudoku) | about 1 ms per conflict there | one array, reset after use |

Two search changes then made long runs much faster:

- **Learned-clause clean-up.** Learned clauses were never deleted by
  default, so propagation slowed down the longer the search ran. Now half of
  the weak learned clauses are removed periodically (Glucose-style, see
  [CDCL](../algorithms/cdcl.md#cleaning-up-learned-clauses)).
- **Restarts** are on by default, with the Luby schedule.

Smaller changes: literal values in one list indexed by literal (a lookup
instead of a function call), watch lists in a list instead of a dictionary,
and the watched literals kept at positions 0 and 1 of each clause.

CDCL builds a debug line for each decision and each conflict only in the
debug mode, below the debug-line limit (#508). Before, it formatted each line
and then discarded it. The guard made 40-Queens 13%, 60-Queens 9% and the
25x25 Sudoku 5% faster, with the same conflict counts.

CDCL and DPLL sized their arrays by the largest variable number. The two
clauses `10000000 0` and `-5 0` took CDCL 20 s and 2.3 GB and DPLL 10 s and
1.5 GB, and variable 1,000,000,000 ran the process out of memory.
CDCL and DPLL now renumber a formula 1..n themselves (#108) when its
largest number is above its number of literals, so both cases take under a
millisecond, also for a direct caller of `cdcl()` or `dpll()`. Below that,
copying the formula costs more than the longer arrays: renumbering every
formula made 60-Queens (700,000 literals, largest number 6,060) 0.25 s
slower. The order of the variables is kept, so decisions and conflicts do
not change.

One correctness detail was fixed along the way: the second watched literal
of a learned clause is now the one with the highest decision level (as in
MiniSat). Before, a propagation could be noticed late after certain
backjumps.

Every change was checked with a randomised test that compares the solvers
with brute force on thousands of small formulas
(`tests/test_solver_agreement.py` runs 400 of them on every test run).

## Results

Same machine, same instances, 60 s limit per run, before and after the
changes:

| Instance | Before | After | Conflicts per second |
|---|---|---|---|
| 3-SAT n=150, ratio 4.26 | SAT, 0.03 s | SAT, 0.02 s | 4,800 -> 7,900 |
| 3-SAT n=200, ratio 4.26 | SAT, 3.3 s | SAT, 3.8 s | 1,400 -> 3,500 |
| 3-SAT n=250, ratio 4.26 | **timeout** | **UNSAT, 48.5 s** | 400 -> 2,100 |
| 3-SAT n=120, ratio 5.5 | UNSAT, 0.05 s | UNSAT, 0.02 s | 5,100 -> 8,400 |
| Sudoku 25x25, 40% givens | **timeout** | **SAT, 25 s** | 32 -> 1,600 |
| 40-Queens | **timeout** | **SAT, 0.3 s** | |
| 60-Queens | **timeout** | **SAT, 1.4 s** | |
| DPLL, 3-SAT n=100, ratio 4.26 | SAT, 1.19 s | SAT, 0.11 s | |
| DPLL, 25-Queens | SAT, 5.0 s | SAT, 2.1 s | |

The 3-SAT n=200 run is the example of luck: the new solver handles conflicts
2.5 times faster, but with restarts it took a different path that needed
13,400 conflicts instead of 4,600. Over many instances the faster solver
wins; on any single satisfiable instance it may not.

DPLL's numbers come from rewriting it iteratively with clause counters (see
[DPLL](../algorithms/dpll.md#how-this-implementation-works)); it makes
exactly the same decisions as before.

## Where the time goes now

In CDCL, propagation is now about three quarters of the run time, which is
the normal profile of a CDCL solver: the remaining cost is the Python
interpreter executing the watch-list loop. Going much further would need a
compiled language or a different runtime (for example running the solvers
with PyPy), not a different algorithm.

MOMS and DLIS remain slow on large formulas by design: they look at every
clause at every decision. That cost is part of what comparing them with
VSIDS shows.

## Where DPLL and WalkSAT spend their time

Profiled for OPT-6 (#153) on 2026-12-17: CPython 3.13.18, Linux, 4 cores,
one run at a time. The method is the one in "How to measure". `cProfile`
makes a run about 1.4 to 3.3 times slower, and it charges the most to code
that makes many small calls, so read the shares as a ranking, not as exact
numbers. The instances run long enough to profile: DPLL on 3-SAT n=200
(ratio 4.26, seed 1, SAT, 91,191 conflicts), 25-Queens and 30-Queens (10 s
limit, TIMEOUT), and WalkSAT and ProbSAT on 3-SAT n=60 (ratio 6, seed 1,
UNSAT) with 10 tries of 100,000 flips.

**DPLL** (share of the profiled run):

| Function | 3-SAT n=200 | 25-Queens | 30-Queens |
|---|---:|---:|---:|
| `propagate` (counter updates, unit search) | 44% | 34% | 33% |
| `undo` (restore the counters) | 17% | 21% | 20% |
| `assign` | 13% | 5% | 4% |
| `abs()` calls from the three above | 11% | 6% | 5% |
| `choose_variable` (scan for the shortest clause) | 2% | 23% | 31% |
| the main loop, `append`, `len` | about 11% | about 8% | about 5% |

On random 3-SAT the whole run is the counter bookkeeping of `propagate` and
`undo`: one Python statement per clause update, so what remains is interpreter
overhead (PyPy runs DPLL up to 8 times faster,
[below](#running-the-solvers-under-pypy)). On the Queens formulas
`choose_variable` joins them. When this was profiled, it started at clause 0
at every decision and walked past every satisfied clause, so its cost grew
with the formula and the depth, not with the work done. That was the one cost
here that is not interpreter overhead; OPT-9 removed it
([below](#dpll-the-scan-skips-satisfied-clauses-opt-9-520)).

**WalkSAT and ProbSAT** on 1,000,000 flips (one run takes 2.6 to 3.2 s, so
about 350,000 flips per second on this machine):

| Part | WalkSAT | ProbSAT |
|---|---:|---:|
| `LocalSearchState.flip` | 30% | 34% |
| the loop in `walksat()` (choose a clause and a variable) | 27% | 31% |
| `random.randrange` (two calls per flip in WalkSAT, one in ProbSAT) | 27% | 16% |
| `abs()`, `len()`, `append()`, `pop()` | about 15% | about 17% |

**What a rough version gave.** Each idea was built as a throwaway copy of the
solver outside the repository, and timed without the profiler: best of three
runs, alternating with the unchanged code, same instances. Run-to-run
spread on this machine is 10 to 20%.

| Idea | Result | Same search? |
|---|---|---|
| DPLL without `abs()`: values and occurrence lists indexed by the literal (negative index wraps) | 25-Queens 1.51 s -> 1.50 s; 3-SAT n=200 5.29 s -> 5.20 s | yes |
| DPLL `choose_variable` starts after the clauses already satisfied higher in the decision stack | 25-Queens 1.51 s -> 1.05 s (31% faster); 3-SAT n=200 5.29 s -> 5.30 s | yes: 7,271 decisions, 7,255 conflicts, 239,421 propagations |
| WalkSAT/ProbSAT with `flip` written inside the main loop | WalkSAT 2.62 s -> 2.61 s; ProbSAT 2.55 s -> 2.58 s | yes |
| WalkSAT/ProbSAT with `int(rng.random() * n)` instead of `rng.randrange(n)` | WalkSAT 2.62 s -> 2.32 s; ProbSAT 2.55 s -> 2.38 s | no: other random numbers, so a seed gives another run |

**Verdict.**

- DPLL on 3-SAT and the WalkSAT and ProbSAT flip loop have nothing worth
  doing. The profile is flat interpreter overhead, and the hand-tuned
  versions above stay inside the run-to-run spread or gain 7 to 11% by
  changing what a seed means. Counters in local variables and the
  critical-variable trick, already in the code, were the gains that
  mattered.
- DPLL's `choose_variable` is worth a task on large structured formulas:
  OPT-9 (#520), with the bar "at least 10% faster on 25-Queens, same
  conflicts". Done:
  [below](#dpll-the-scan-skips-satisfied-clauses-opt-9-520).

## The garbage collector and big formulas

CPython's cyclic garbage collector (3.13 and earlier) runs a full collection
whenever the objects that survived since the last one exceed a quarter of
the long-lived ones, and each full collection scans every object it tracks,
every clause list of the formula among them. A solver that builds lists on a
formula of a million clauses pays that scan again and again, and finds
nothing: lists of ints cannot be part of a cycle. Since
[F13](../reviews/findings.md), `run_solver` calls `gc.freeze()` just before
the solver starts, so the collector leaves alone
every object that exists at that point, and `gc.unfreeze()` when the solver
returns or raises, because a job process or a pool worker goes on after the
run. When something is frozen already, it leaves the freeze alone. The
search does not change. PyPy has no `gc.freeze`, and a PyPy child runs as
before. CPython 3.14 collects incrementally, so its gain may differ; it was
not measured.

That freeze covers the input's lists only. Each solver then copies the
formula into its own structures (CDCL cleans every clause into a new list,
then wraps it in a `Clause` object with its watches, or for a clause of
two literals adds it to the two-literal lists). Since F14 (#142) the
collector is off while a solver builds that copy. The solver calls
`search_starts()` (`sat_core/runtime.py`) when the copy is complete, which
freezes the copy too and turns the collector on for the search. A run that
ends during the setup gets its collector back from `run_solver`. The numbers
are [below](#the-collector-is-off-during-the-setup-f14-142).

The input's freeze alone (F13), measured on 2026-11-24: Windows 11, AMD
Ryzen 7 4800H, CPython 3.13.14, one run at a time with nothing else running. First
`scripts/solver_timings.py` (60 s limit) before and after the change:

| Instance | Before | After | Conflicts |
|---|---:|---:|---:|
| 3-SAT n=150 ratio 4.26 | SAT, 0.03 s | SAT, 0.03 s | 169 |
| 3-SAT n=200 ratio 4.26 | SAT, 7.93 s | SAT, 5.67 s | 13,417 |
| 3-SAT n=250 ratio 4.26 | timeout (972 per s) | timeout (1,134 per s) | |
| 3-SAT n=120 ratio 5.5 | UNSAT, 0.03 s | UNSAT, 0.03 s | 172 |
| Sudoku 16x16, 40% givens | SAT, 0.70 s | SAT, 0.53 s | 16 |
| Sudoku 25x25, 40% givens | SAT, 52.69 s | SAT, 49.98 s | 40,804 |
| 40-Queens | SAT, 0.56 s | SAT, 0.55 s | 220 |
| 60-Queens | SAT, 2.65 s | SAT, 2.30 s | 403 |
| 3-coloring G(60, d=4.5) | UNSAT, 0.01 s | UNSAT, 0.01 s | 33 |
| 3-SAT n=100, CDCL DLIS | SAT, 0.03 s | SAT, 0.02 s | 25 |
| 3-SAT n=100, DPLL | SAT, 0.18 s | SAT, 0.17 s | 2,549 |
| 25-Queens, DPLL | SAT, 3.31 s | SAT, 3.40 s | 7,255 |

Every run that finished made the same number of conflicts; the n=250 runs
stop at the limit, so their counts only show the speed. One pair of runs
is not enough to tell a gain from noise, so the bigger cases were run again
in fresh processes, the freeze off and on in turn, twice each (the two
runs of each):

| Instance | Clauses | Freeze off | Freeze on |
|---|---:|---:|---:|
| CDCL, 100-Queens | 1,646,800 | 11.26 s, 11.31 s | 9.38 s, 9.46 s |
| CDCL, Sudoku 25x25 40% seed 1 | 750,875 | 48.66 s, 58.58 s | 50.61 s, 51.36 s |
| CDCL, 3-SAT n=200 r=4.26 seed 1 | 852 | 8.07 s, 7.20 s | 8.03 s, 6.86 s |
| CDCL, 3-SAT n=250 r=4.26 seed 2, conflicts per second in 60 s | 1,065 | 1,107, 1,135 | 1,106, 1,163 |
| DPLL, 25-Queens | 24,825 | 3.19 s, 3.13 s | 3.22 s, 3.13 s |
| WalkSAT, planted n=100,000 r=4.2, 1,000,000 flips | 420,000 | 32.07 s, 26.82 s | 28.18 s, 32.89 s |

What the numbers say:

- **Only the largest formula gains clearly**: 100-Queens, 1.6 million
  clauses, runs about 17% faster on both repeats. The threefold gain F13
  measured came from building a million new lists right after a formula of
  2,000,000 clauses, with nothing else tracked; in a real solve the
  solver's own copies of the formula were still scanned (until F14, below), it spends most of
  its time elsewhere, and on smaller formulas each full collection costs
  less.
- **Everything else is within the noise** of this machine, which is wider
  than the effect: the same Sudoku 25x25 run took 48.7 s and 58.6 s with
  the same code. The 7.93 s against 5.67 s of the first table did not repeat.
- **The other tables on this page still hold.** Their instances are the
  ones above, where the change is lost in the noise, so they were not
  measured again.

### The collector is off during the setup (F14, #142)

F14 first proposed to freeze the solver's copy after the setup and nothing
else. That gains nothing, because every full collection of a CDCL run falls
inside the setup. The collector's own callbacks counted six in the setup and
none in the search, on 100-Queens and on Sudoku 25x25 alike.

Measured on 2026-12-25 with CDCL: a Linux cloud container with 4 cores,
CPython 3.13.18, each run alone in a fresh process, the variants in turn. The
times are averages of three runs (100-Queens) and two runs (Sudoku), made
with a prototype of the change:

| Instance | Input freeze only | Plus a freeze after the setup | Collector off during the setup | Conflicts |
|---|---:|---:|---:|---:|
| 100-Queens | 2.76 s | 2.76 s | 2.19 s (21% faster) | 829 |
| Sudoku 25x25, 40% givens | 13.09 s | 13.07 s | 12.61 s (4% faster) | 40,804 |

The finished code was timed later the same day, when the container was
busier and the same run varied by a factor of two. Over 13 pairs of
100-Queens runs, old and new in turn, the median went from 3.61 s to 3.28 s,
the fastest run from 2.82 s to 2.23 s, and the new code won 10 pairs. The
conflicts of `scripts/solver_timings.py` did not change in any row.

The gain is the time of the collections in the setup, about 0.6 s for the 1.6
million clauses of 100-Queens. A long search hides it. The peak memory of the
process did not change: 468 MiB on 100-Queens and 295 MiB on Sudoku 25x25,
because the setup makes no cycles that only the collector could free.

## Local search: why WalkSAT and ProbSAT used to lose

On satisfiable formulas you would expect local search to beat CDCL. In the
first version of the app it did not, for four reasons:

- **The problems.** Sudoku, N-Queens and the graph problems are structured,
  with many short "at most one" clauses. Unit propagation solves much of
  them for free, and CDCL has it while local search does not. Local search
  shines on large *random* formulas.
- **A slow implementation.** It recomputed make and break for every candidate
  by scanning its clauses: about 50,000 flips per second.
- **Non-standard strategies.** ProbSAT combined a noise step with a
  make/break weight, which is neither of the published algorithms.
- **A small budget.** 10 tries x 10,000 flips was too little for anything
  hard.

The rewrite (see [WalkSAT and ProbSAT](../algorithms/walksat.md)) uses the
textbook WalkSAT/SKC and ProbSAT. It keeps break counts incrementally with the
critical-variable trick, renumbers the variables compactly, and raises the
budget to 10 x 100,000 flips (#969 raised it again, [below](#the-defaults-of-local-search-969)). Throughput is now 120,000 to 300,000 flips per
second.

Median over seeds, 20 s limit, before and after the rewrite (WalkSAT /
ProbSAT), with CDCL for reference:

| Instance | Before | After | CDCL |
|---|---|---|---|
| 3-SAT n=150, ratio 4.2, SAT | 0.81 / 2.64 s | 0.02 / 0.01 s | 0.32 s |
| Planted 3-SAT n=2000, ratio 4.0 | 0.13 / 0.26 s | 0.04 / 0.04 s | timeout |
| Planted 3-SAT n=5000, ratio 4.2 | 0.65 / 18.75 s | 0.17 / 0.14 s | timeout |
| 20-Queens | 0.04 / 12.36 s | 0.02 / 0.03 s | 0.06 s |
| Sudoku 9x9, 25% givens | 0.20 s / timeout | 0.05 / 0.05 s | 0.07 s |
| Hamiltonian path, G(20, 0.3) | timeouts | 0.12 / 0.73 s (one timeout) | 0.05 s |

What this shows:

- On large satisfiable random formulas local search now wins by a wide margin:
  CDCL cannot finish n=2000 in 20 s, while WalkSAT needs 0.04 s.
- On the structured problems they are now close to CDCL, but CDCL stays the
  safer choice, especially for path and ordering problems.
- On UNSAT formulas local search spends its whole budget and says `UNKNOWN`.
  It cannot do better. Use a limit rule in benchmarks that mix SAT and UNSAT
  cases.

## Adaptive noise in WalkSAT (#921)

The option `adaptive_noise` made WalkSAT worse: its noise climbed to 0.9 and
stayed there. It now follows the rule of Hoos (2002) with two changes
([how it works](../algorithms/walksat.md#adaptive-noise)).

Measured on 2027-01-01 with PyPy on satisfiable formulas, with the default of
that day, 10 tries of 100,000 flips. With the longer tries of today, the option is
on by default ([#969](#the-defaults-of-local-search-969)). Each cell is solved runs of all runs: five solver
seeds for each formula, two for Sudoku and the large formulas.

| Family | Formulas | Noise 0.567 (default then) | Adaptive, old rule | Adaptive, new rule |
|---|---:|---:|---:|---:|
| Random 3-SAT, 200 variables (`uf200`) | 20 | 98 of 100 | 88 of 100 | 97 of 100 |
| Logistics planning | 4 | 10 of 20 | 0 of 20 | 16 of 20 |
| 3-colouring, 250 nodes, degree 4.6 | 15 | 28 of 75 | 3 of 75 | 32 of 75 |
| Hamiltonian path, 25 nodes, degree 4.5 | 15 | 21 of 75 | 2 of 75 | 75 of 75 |
| Sudoku 25x25, 40% givens | 5 | 0 of 10 | 0 of 10 | 0 of 10 |
| **These five** | 59 | 157 of 280 | 93 of 280 | 220 of 280 |
| Planted 3-SAT, 5,000 to 20,000 variables | 32 | 64 of 64 | 62 of 64 | 63 of 64 |
| 3-SAT, 2,000 variables, ratio 4.0, not planted | 8 | 16 of 16 | 1 of 16 | 14 of 16 |
| 3-SAT, 10,000 variables, ratio 3.8, not planted | 8 | 13 of 16 | 2 of 16 | 5 of 16 |

- The constants and the two changes were chosen on other formulas of the same
  kinds, except logistics, which has no others. Before the first change was
  added, seven variants of the constants solved about as many of them as the
  published ones, which stayed.
- Most of the gain is on Hamiltonian path. On 3-colouring the two are about
  equal: on the other formulas, the default noise solved 12 and the new rule 8 of
  24 runs.
- On large 3-SAT that is not planted, the fixed noise stays the better choice
  (last two rows).
- No setting solves Sudoku 25x25 with this budget, but the best assignment is
  closer: on average 11 false clauses, against 53 with the default noise.
- Without the first change, which keeps the noise in the first descent of a
  try, adaptive noise solved none of four runs on planted 3-SAT with 10,000 and
  20,000 variables. Starting each try again from the configured noise matters too: when the
  noise stayed from try to try, a try could inherit almost no noise.
- With the option off, this change keeps the flips of each seeded run. #956, in the
  same pull request, ends a run earlier when the last flip of a try finds
  the model.

## The defaults of local search (#969)

With their old defaults, WalkSAT and ProbSAT gave up early on structured formulas.
The defaults are now:

| Setting | Old | New |
|---|---|---|
| tries x flips, both solvers | 10 x 100,000 | 5 x 1,000,000 |
| adaptive noise, WalkSAT | off | on |
| `cb` of ProbSAT, longest clause of 7 literals or more | 5.4 | 10 when a variable is in 50 or more clauses and a clause has fewer than 3 literals, both on average; else 5.4. #980 replaced this rule |

The values were chosen on one set of formulas and measured on another one. The tables of this
section use the `cb` of that time. [#980](#the-cb-of-probsat-follows-the-formula-980) has newer numbers
for ProbSAT.

### The result

Measured on 2027-01-01 with PyPy. Each cell is solved runs of all runs. The first
seven families are the satisfiable formulas of the comparison set, each with one
shuffle and five solver seeds (20 for logistics and Clique). They use the default
encoding, `pairwise`. The column "1 try" shows the new settings with the old total
of 1,000,000 flips, so it shows the gain without the larger budget.

| Family | Runs | WalkSAT, old | 1 try | **New** | ProbSAT, old | 1 try | **New** |
|---|---:|---:|---:|---:|---:|---:|---:|
| Random 3-SAT, 200 variables | 250 | 244 | 243 | 247 | 242 | 242 | 246 |
| Flat graph colouring | 250 | 193 | 186 | 239 | 182 | 181 | 230 |
| Logistics planning | 80 | 45 | 76 | 80 | 50 | 70 | 80 |
| Sudoku 25x25, 40% givens | 50 | 0 | 2 | 5 | 0 | 12 | 30 |
| 3-colouring, 250 nodes, degree 4.6 | 95 | 43 | 49 | 83 | 45 | 56 | 83 |
| Clique of 6, 40 nodes | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| Hamiltonian path, 25 nodes, degree 4.5 | 205 | 53 | 191 | 201 | 26 | 136 | 179 |
| **Comparison set** | 970 | **618** | 787 | **895** | **585** | 737 | **888** |
| N-Queens, 20, 40 and 60 | 60 | 60 | 60 | 60 | 60 | 60 | 60 |
| 3-SAT, 2,000 variables, ratio 4.0, not planted | 40 | 40 | 40 | 40 | 40 | 40 | 40 |
| 3-SAT, 10,000 variables, ratio 3.8, not planted | 40 | 34 | 40 | 40 | 27 | 40 | 40 |
| Random 7-SAT, 120 variables, ratio 75 | 40 | 0 | 40 | 40 | 40 | 40 | 40 |
| Random 7-SAT, 200 variables, ratio 76 | 40 | 0 | 12 | 30 | 27 | 26 | 40 |
| Sudoku 16x16, 40% givens | 50 | 29 | 45 | 50 | 47 | 40 | 49 |

- The mark was at least 10% more solved runs over all families, and no family that
  loses more than 5% of its solved runs. WalkSAT solves 45% more and ProbSAT 52%
  more, and no family loses a run. With the old total of flips they still solve 27%
  and 26% more. There the largest losses are 4% (WalkSAT on flat colouring) and 15%
  (ProbSAT on Sudoku 16x16).
- Long tries remove the weak spot of adaptive noise: with 100,000 flips, it was the
  worse choice on 3-SAT with 10,000 variables
  ([#921](#adaptive-noise-in-walksat-921)).
- Sudoku 25x25 stays hard for WalkSAT. Simplify first is off here. On the
  formulas for choosing, Basic simplifying made it easier for WalkSAT.

### The other encodings

The first choice was `cb` 10 for every formula with a clause of 7 literals or more. The
reviews of #969 found that this loses runs on the encodings that are not `pairwise`, and
on random 7-SAT. So the five `amo_encoding` choices were measured apart, with new formulas: N-Queens with 12,
16, 20 and 24 queens, and 17 Hamiltonian paths with 16 to 25 nodes, five solver seeds
each.

| Encoding | Runs | WalkSAT, old | **New** | ProbSAT, old | New budget, `cb` 5.4 | New budget, `cb` 10 | **New** |
|---|---:|---:|---:|---:|---:|---:|---:|
| Hamiltonian path, `pairwise` | 85 | 67 | 85 | 62 | 70 | 77 | 77 |
| Hamiltonian path, `sequential` | 85 | 63 | 72 | 65 | 75 | 73 | 75 |
| Hamiltonian path, `commander` | 85 | 69 | 79 | 74 | 80 | 80 | 80 |
| Hamiltonian path, `product` | 85 | 56 | 71 | 64 | 74 | 65 | 74 |
| Hamiltonian path, `binary` | 85 | 19 | 59 | 56 | 70 | 56 | 70 |
| N-Queens, `pairwise` | 20 | 20 | 20 | 20 | 20 | 20 | 20 |
| N-Queens, `sequential` | 20 | 3 | 12 | 12 | 20 | 14 | 20 |
| N-Queens, `commander` | 20 | 9 | 19 | 18 | 20 | 20 | 20 |
| N-Queens, `product` | 20 | 9 | 19 | 3 | 15 | 3 | 15 |
| N-Queens, `binary` | 20 | 18 | 20 | 0 | 5 | 1 | 5 |
| **All** | 525 | **333** | **456** | **374** | 449 | 409 | **456** |

- On the comparison set, 5.4 with the new budget solves 764 of 970 runs, 10 solves
  880, and the rule 888.
- **Why clauses must be short too.** In random 7-SAT a variable is in more than 500
  clauses, but they have 7 literals. On the formulas with 200 variables, 5.4 solved 40
  of 40 runs and 10 solved 30.
- **Limits of that rule,** which #980 replaced. In the formulas for choosing, it separated
  the encodings of Hamiltonian path: 10 was better only with `pairwise`, where a variable is
  in 58 clauses or more, against at most 42 with the others. Two kinds of Sudoku did
  not fit. A variable of a Sudoku 16x16 is in 61 clauses, so it got 10, but 5.4 needed
  about a quarter of the flips (and solved 50 of 50 runs instead of 49). After Basic
  simplifying, a variable of a Sudoku 25x25 is in about 30 clauses, so it got 5.4,
  but 10 was better: 7 of 15 runs with one try, against 0. The cutoff was also set after
  part of the table above was known.

### What a run without a solution costs

The budget is five times as large. So a run that finds nothing takes longer before it
says `UNKNOWN`. Seconds for one run, one run at a time, on a 4-core cloud machine:

| Formula | Solver | PyPy, old | PyPy, new | CPython, old | CPython, new |
|---|---|---:|---:|---:|---:|
| Random 3-SAT, 150 variables (UNSAT) | WalkSAT | 1.2 | 4.3 | 3.3 | 16.6 |
| Random 3-SAT, 150 variables (UNSAT) | ProbSAT | 1.0 | 4.4 | 3.1 | 16.2 |
| 3-colouring, 250 nodes (UNSAT) | WalkSAT | 0.7 | 3.4 | 3.2 | 17.1 |
| 3-colouring, 250 nodes (UNSAT) | ProbSAT | 0.8 | 3.9 | 3.2 | 16.2 |
| Hamiltonian path, 25 nodes (UNSAT) | WalkSAT | 2.5 | 11.4 | 20.4 | 98.6 |
| Hamiltonian path, 25 nodes (UNSAT) | ProbSAT | 2.4 | 11.4 | 20.4 | 98.6 |
| Clique of 6, 40 nodes (UNSAT) | WalkSAT | 3.0 | 15.6 | 26.7 | 129.6 |
| Clique of 6, 40 nodes (UNSAT) | ProbSAT | 3.1 | 15.3 | 25.4 | 129.4 |
| Sudoku 25x25, 40% givens (a seed that found nothing) | WalkSAT | 8.5 | 19.4 | 51.3 | 144.3 |
| Sudoku 25x25, 40% givens (a seed that found nothing) | ProbSAT | 8.0 | 21.0 | 51.4 | 148.7 |

A Sudoku or a Clique on CPython can need minutes. Set a time limit, or a smaller
budget, for formulas that may have no solution.

### How the values were chosen

The choice used 70 other formulas with their own seeds: Hamiltonian path (25 and 35
nodes), Sudoku 16x16 and 25x25 (also after Basic simplifying), blocks world planning
from SATLIB, 3-colouring (200 and 250 nodes) and random 3-SAT (200 to 10,000
variables). The numbers are the average share of solved runs over the families, for
1,000,000 flips in total. The share for several tries is calculated from single long
tries.

| Setting | 10 x 100,000 | 4 x 250,000 | 2 x 500,000 | 1 x 1,000,000 |
|---|---:|---:|---:|---:|
| Long clauses: WalkSAT, noise 0.567 | 15% | 19% | 20% | 22% |
| Long clauses: WalkSAT, adaptive noise | 42% | 56% | 62% | **69%** |
| Long clauses: ProbSAT, `cb` 5.4 | 19% | 29% | 29% | 28% |
| Long clauses: ProbSAT, `cb` 10 | 20% | 26% | 39% | **43%** |
| 3 literals: WalkSAT, noise 0.567 | 70% | 86% | 90% | 90% |
| 3 literals: WalkSAT, adaptive noise | 60% | 87% | 88% | **90%** |
| 3 literals: ProbSAT, `cb` 2.06 | 79% | 88% | 91% | **91%** |

- **Long tries win.** A new try starts from a random assignment and throws the progress
  away.
- **`cb`.** These formulas use the `pairwise` encoding. With one try, the values 8, 10,
  12, 15 and 20 scored 41% to 47%. New seeds for three of them gave 51% for 10, 46%
  for 12 and 43% for 15. On 50 more formulas with all five encodings, 5.4, 6, 7, 8 and
  10 scored 65%, 64%, 62%, 58% and 52%. There 10 was clearly better only on
  Hamiltonian path with `pairwise`.
- **More settings for ProbSAT.** ProbSAT had more settings to choose from than WalkSAT:
  eight values of `cb`, against adaptive noise on or off. So these tables do not
  show which solver is better with equal tuning.
- **No `cb` is best everywhere.** With the new seeds, `cb` 10 solved 2 of 40 runs on
  Hamiltonian path with 35 nodes, and `cb` 15 solved 25. On Sudoku 25x25, `cb` 10 solved
  9 of 25, and `cb` 15 solved 2. So #970 made
  [a `cb` that adapts during the run](#adaptive-cb-in-probsat-970).

## Adaptive cb in ProbSAT (#970)

The option `adaptive_cb` tunes the `cb` of ProbSAT during the run
([how it works](../algorithms/walksat.md#adaptive-cb)). It is **off by default**: since the
default `cb` follows the formula (#980), it solves about as many runs in total, and fewer on Sudoku 25x25.
Try it when ProbSAT finds nothing on a formula with long clauses.

### Measured again with the cb of #980

The option starts from the default `cb`, so its gain changed with that rule. The same runs as in the
[tables of #980](#the-cb-of-probsat-follows-the-formula-980):

| Formulas | Runs | 1 try, fixed | 1 try, **adaptive** | 5 tries, fixed | 5 tries, **adaptive** |
|---|---:|---:|---:|---:|---:|
| First table, all | 1,090 | 917 | 927 | 1,019 | 1,013 |
| of these: Hamiltonian path, 25 nodes | 205 | 184 | **192** | 195 | **203** |
| of these: Sudoku 25x25 | 50 | **12** | 3 | **30** | 18 |
| of these: N-Queens, `sequential` | 20 | **14** | 10 | 20 | 18 |
| New families, all | 590 | 375 | 389 | 436 | 435 |
| of these: inductive inference | 100 | 71 | **81** | 86 | 88 |

The marks are those below. The gain with one try is 1.1%, not 10%, and Sudoku 25x25 loses 75%. Both are
missed, so the option stays off. The rest of this section was measured with the rule of #969.

### The result

Measured on 2027-01-02 with PyPy, on the formulas and solver seeds of the tables of
[#969](#the-defaults-of-local-search-969). Each cell is solved runs. Both sides have the same
flips: one try of 1,000,000, or the full default budget of 5 tries. "Fixed" is the
default `cb`, which depends on the formula.

| Family | Runs | 1 try, fixed | 1 try, **adaptive** | 5 tries, fixed | 5 tries, **adaptive** |
|---|---:|---:|---:|---:|---:|
| Logistics planning | 80 | 70 | 73 | 80 | 80 |
| Sudoku 25x25, 40% givens | 50 | **12** | 3 | **30** | 18 |
| Clique of 6, 40 nodes | 40 | 40 | 40 | 40 | 40 |
| Hamiltonian path, 25 nodes, degree 4.5 | 205 | 136 | **181** | 179 | **195** |
| Three families with 3 literals | 595 | 479 | 479 | 559 | 559 |
| **Comparison set** | 970 | 737 | **776** | 888 | **892** |
| N-Queens, 20, 40 and 60 | 60 | 60 | 60 | 60 | 60 |
| Two families of large 3-SAT | 80 | 80 | 80 | 80 | 80 |
| Random 7-SAT, 120 variables, ratio 75 | 40 | 40 | 40 | 40 | 40 |
| Random 7-SAT, 200 variables, ratio 76 | 40 | 26 | 28 | 40 | 40 |
| Sudoku 16x16, 40% givens | 50 | 40 | **44** | 49 | 50 |
| Hamiltonian path, `pairwise` | 85 | 73 | **79** | 77 | **84** |
| Hamiltonian path, `sequential` | 85 | 69 | 68 | 75 | 76 |
| Hamiltonian path, `commander` | 85 | 76 | 75 | 80 | **84** |
| Hamiltonian path, `product` | 85 | 65 | **69** | 74 | 76 |
| Hamiltonian path, `binary` | 85 | 64 | 63 | 70 | 70 |
| N-Queens, `pairwise` | 20 | 20 | 20 | 20 | 20 |
| N-Queens, `sequential` | 20 | 16 | 15 | 20 | 20 |
| N-Queens, `commander` | 20 | 19 | 19 | 20 | 20 |
| N-Queens, `product` | 20 | 6 | **17** | 15 | **20** |
| N-Queens, `binary` | 20 | 1 | **18** | 5 | **20** |
| **All** | 1,765 | 1,392 | **1,471** | 1,613 | **1,652** |

The marks were set before the runs, for one try: with the full budget, no solver
could gain 10%.

- **At least 10% more solved runs: missed.** The gain is 5.7%, and 2.4% with the full
  budget. In 675 of the runs no clause has more than 3 literals, and the option does nothing
  there. On the other 1,090 runs the gain is 9.5%, and 4.0% with the full budget.
- **No family loses more than 5%: missed.** Sudoku 25x25 loses 75%, and 40% with the full
  budget. N-Queens with `sequential` loses one run of 16 with one try.
- **A flip takes at most 10% more time on CPython: met.** On four formulas (Hamiltonian
  path, Sudoku 16x16, random 7-SAT and N-Queens with `binary`), a flip took 3% to 10% less.

The option stays, although it missed the first mark: on N-Queens with `binary` and `product`, the
fixed `cb` solves 7 of 40 runs with one try and the adaptive one 35. A lower fixed `cb`
gets a large part of that gain, but each value loses on another family. On the formulas for
choosing, with one try:

| Family | Runs | Fixed 5.4 (default) | Fixed 4 | Fixed 3 | Adaptive |
|---|---:|---:|---:|---:|---:|
| N-Queens, `binary` | 9 | 1 | 1 | 6 | 9 |
| N-Queens, `product` | 9 | 1 | 5 | 9 | 9 |
| N-Queens, `sequential` | 9 | 6 | 7 | 3 | 7 |
| Hamiltonian path, `product` | 21 | 15 | 18 | 12 | 18 |
| Hamiltonian path, `binary` | 21 | 14 | 13 | 14 | 12 |

#980 made [a default that follows the formula](#the-cb-of-probsat-follows-the-formula-980).

### Why Sudoku 25x25 loses

On this Sudoku the best `cb` is in a narrow range: of the fixed values, 10 solved
9 of 25 runs, 12 solved 3 and 15 solved 2. The rule sees much progress there and raises `cb`, and most runs
ended between 10 and 15. With a ceiling of 2 times the start value, this Sudoku solved
10 of 40 runs instead of 7 (the fixed `cb`: 13). But Hamiltonian path with 35 nodes then solved 8 of 15 runs
instead of 12.

After Basic simplifying, the same Sudokus are the opposite case. They start from 5.4, and the
fixed `cb` solved 0 of 15 runs and the adaptive one 13 (formulas for choosing).

### How the rule was chosen

We found no published rule for a `cb` that changes during the run. So the start was the
rule of the [adaptive noise](#adaptive-noise-in-walksat-921). The choice used the formulas for choosing of
#969 and six new ones of random 7-SAT, with one try of 1,000,000 flips and three solver
seeds. The next table has the 15 families whose longest clause has 4 literals or more and that are not
solved by every setting. They include the simplified Sudoku 25x25. The Sudoku 25x25 that is not simplified was
measured apart, with eight seeds.

| Setting | `cb` range | Step after stagnation, after progress | Limit | Solved of 249 | Sudoku 25x25, of 40 |
|---|---|---|---|---:|---:|
| Fixed `cb` | | | | 151 | 13 |
| The rule of the noise | 2.5 | 0.2, 0.1 | clauses / 6 | 185 | |
| Wide range | 4 | 0.2, 0.1 | clauses / 24 | 199 | |
| **Chosen: small steps** | 4 | 0.04, 0.02 | clauses / 24 | **199** | 7 |
| Lower ceiling | 2 up, 4 down | 0.04, 0.02 | clauses / 24 | 184 | 10 |
| Lower ceiling, smaller steps | 2 up, 4 down | 0.02, 0.01 | clauses / 24 | 192 | |

- **The constants matter little.** All 16 settings solved more than the fixed `cb`: 177 to 199 runs.
  The small steps were taken because `cb` then moves evenly.
- **The default `cb` stays the start value.** Starting from 5.4 on each formula solved
  fewer runs on Hamiltonian path.
- **Clauses of at most 3 literals:** on 216 runs of 3-colouring and random 3-SAT, the fixed
  2.06 solved 194, and four settings of the rule solved 142 to 192. So the option does nothing there.

## The cb of ProbSAT follows the formula (#980)

A blank `cb` was 10 or 5.4 when the longest clause has 7 literals or more
([#969](#the-defaults-of-local-search-969)). Now ProbSAT computes it, from 3 to 20
([the rule](../algorithms/walksat.md#probsat)):

```text
cb = 2 * longest clause / ((1 + mixed short clauses of a variable) * (variables) ^ (1/6))
```

A mixed short clause has 2 or 3 literals and both signs. The rule applies when 90% of the clauses or more
have exactly two literals, as in the encodings of this app. The others get the published 5.4.

### The result

Measured on 2027-01-02 with PyPy. The first table has the formulas and solver seeds of #969 and
#970 whose longest clause has 7 literals or more. Each cell is solved runs. "Old" is the rule of #969. Both
sides have the same flips: one try of 1,000,000, or the full default budget of 5 tries.

| Family | Runs | New `cb` | 1 try, old | 1 try, **new** | 5 tries, old | 5 tries, **new** |
|---|---:|---:|---:|---:|---:|---:|
| Logistics planning | 80 | 5.4 | 70 | 70 | 80 | 80 |
| Sudoku 25x25, 40% givens | 50 | 10 | 12 | 12 | 30 | 30 |
| Clique of 6, 40 nodes | 40 | 20 | 40 | 40 | 40 | 40 |
| Hamiltonian path, 25 nodes, degree 4.5 | 205 | 17.1 | 136 | **184** | 179 | **195** |
| N-Queens, 20, 40 and 60 | 60 | 14.7 to 20 | 60 | 60 | 60 | 60 |
| Random 7-SAT, 120 variables, ratio 75 | 40 | 5.4 | 40 | 40 | 40 | 40 |
| Random 7-SAT, 200 variables, ratio 76 | 40 | 5.4 | 26 | 26 | 40 | 40 |
| Sudoku 16x16, 40% givens | 50 | 8.0 | 40 | **42** | 49 | 49 |
| Hamiltonian path, `pairwise` | 85 | 12.7 to 17.1 | 73 | **80** | 77 | **83** |
| Hamiltonian path, `sequential` | 85 | 4.7 to 6.3 | **69** | 67 | 75 | 74 |
| Hamiltonian path, `commander` | 85 | 4.8 to 6.4 | 76 | 77 | 80 | 80 |
| Hamiltonian path, `product` | 85 | 3.8 to 4.8 | 65 | **67** | 74 | 75 |
| Hamiltonian path, `binary` | 85 | 3.2 to 4.0 | 64 | **66** | 70 | **73** |
| N-Queens, `pairwise` | 20 | 10.5 to 16.6 | 20 | 20 | 20 | 20 |
| N-Queens, `sequential` | 20 | 3.3 to 5.1 | **16** | 14 | 20 | 20 |
| N-Queens, `commander` | 20 | 3.5 to 5.0 | **19** | 14 | 20 | 20 |
| N-Queens, `product` | 20 | 3.0 to 3.7 | 6 | **18** | 15 | **20** |
| N-Queens, `binary` | 20 | 3.0 | 1 | **20** | 5 | **20** |
| **All** | 1,090 | | 833 | **917** | 974 | **1,019** |

The comparison set, with its three families of 3 literals that did not change, goes from 737 to 785 of 970
runs with one try, and from 888 to 904 with the full budget.

The marks were set in the issue before the runs:

- **At least 5% more solved runs with one try: met.** The gain is 10.1%, and 4.6% with
  the full budget.
- **No family loses more than 5% with one try, where one or two runs do not count: missed once.** N-Queens
  with `commander` loses 5 of 19 runs. It is not luck: with 40 more solver seeds
  for each formula, it solved 127 of 160 runs instead of 151. With `sequential`, the same check gave
  133 instead of 127.
- **No family loses more with the full budget: met.** In the check with more seeds, N-Queens with
  `commander` solved 156 of 160 runs instead of 160.

The rule is the default although it missed one mark: with the full budget, which is the
default, the loss is small, and N-Queens with `binary` and `product` solve all their runs instead of half.

### Families that no earlier measurement had

These formulas are from problems and sizes that #969 and #970 did not use, and from SATLIB. They were not
used for choosing, but the choosing set had other formulas of the same kinds.

| Family | Runs | New `cb` | 1 try, old | 1 try, **new** | 5 tries, old | 5 tries, **new** |
|---|---:|---:|---:|---:|---:|---:|
| Sudoku 25x25 after Basic simplifying | 30 | 6.4 to 8.0 | 1 | **22** | 1 | **30** |
| Sudoku 16x16 after Basic simplifying | 30 | 5.9 to 7.2 | 30 | 28 | 30 | 30 |
| Hamiltonian path, 25 nodes, after Basic simplifying | 30 | 17.1 | 18 | **25** | 22 | **28** |
| Sudoku 9x9, 30% givens, `sequential` | 30 | 3.0 | 0 | **13** | 2 | **25** |
| Sudoku 9x9, 30% givens, `commander` | 30 | 3.0 | 16 | **29** | 28 | **30** |
| Sudoku 9x9, 30% givens, `product` | 30 | 3.0 | 0 | 1 | 0 | **5** |
| Sudoku 9x9, 30% givens, `binary` | 30 | 3.0 | 0 | 0 | 0 | 0 |
| Graph colouring, 8 and 12 colours | 60 | 4.9 and 7.1 | 60 | 60 | 60 | 60 |
| Graph colouring, `g125.17` (SATLIB) | 20 | 9.5 | 3 | 5 | 10 | **13** |
| Clique of 8, and independent set of 22 | 60 | 20 | 60 | 60 | 60 | 60 |
| Circuits and blocks world (SATLIB, Bejing) | 30 | 5.4 | 11 | **16** | 18 | 18 |
| Inductive inference (SATLIB, `ii`) | 100 | 3.0 to 5.4 | 70 | 71 | 87 | 86 |
| Random, mixed clause lengths (SATLIB, `jnh`) | 40 | 5.4 | 40 | 40 | 40 | 40 |
| Quasigroups (SATLIB, `qg`) | 40 | 5.4 | 6 | 5 | 11 | 11 |
| Model checking (SATLIB, `bmc`) | 30 | 5.4 | 0 | 0 | 0 | 0 |
| **All** | 590 | | 315 | **375** | 369 | **436** |

With *Implied clauses* on, the new `cb` is the same as with the option off. On 30 formulas (N-Queens 16, 20
and 24 and Sudoku 9x9, all five encodings, 150 runs) it solved 103 runs instead of 63 with one try, and 114
instead of 82 with the full budget.

### How the rule was chosen

The choosing set had 187 formulas of 35 families, with their own seeds. They ran with 8 fixed values of `cb`
from 2.5 to 20, one try of 1,000,000 flips: 5,206 runs. Each family has at least 16 runs for each value, and
some have more runs for the values that mattered. So a rule can be scored without new runs.

The score of a rule compares the solved runs with those of the best fixed `cb`, as an average over the 26 families
that the rule changes. Families that no `cb` solves are left out. Each form of the rule was fitted without one group of related
families, and then scored on that group.

| The rule reads | Score, family left out |
|---|---:|
| The rule of #969 (not fitted) | 74% |
| Variable degree and the share of positive literals | 65% |
| Variables and the share of positive literals | 77% |
| Longest clause and mixed short clauses | 82% |
| Literals in long clauses, for each variable | 82% |
| **Longest clause, mixed short clauses and variables** | **86%** |

- **Why not the single number.** Literals in long clauses score 82% alone, but that rule gives N-Queens with
  `commander` and `sequential` a `cb` of 3. They fall from 95% and 89% of the runs to 33% and 28%.
- **It reads more than planned.** The issue allowed two characteristics and three constants, so that the
  rule does not fit by chance. It reads three numbers, and the share of two-literal clauses as its limit. Its four
  constants are 2, 1/6, 90% and "at most 3 literals", next to the lowest and highest value.
- **The constants are round on purpose.** The fitted powers were 1.1, -1.1 and -0.2. The shipped rule,
  with 1, -1 and -1/6, scores 92% on all families together (the fitted one also 92%).
- **The pair that #980 proposed was wrong.** Variable degree and positive literals explained where the
  adaptive `cb` ends. They do not say which `cb` solves most runs.
- **The lowest value is 3.** On N-Queens with `binary`, 2.5 solved 18 of 18 runs, 3 solved 14 and 4 solved
  6. But Sudoku 9x9 with `commander` solved 61% of its runs with 2.5 and 94% with 3.
- **The limit was added late.** The first version of the rule also covered logistics planning, and the
  measuring runs showed that it lost runs there. The limit comes from the choosing formulas, where planning,
  circuits and all-interval series solved more with 5.4. So the row of logistics is not an independent test,
  but the SATLIB rows of the second table are.
- **Two corrections came from the review.** The first version counted positive literals, so a formula
  with the opposite signs got another `cb`. It also used the mean clause length as its limit, and *Implied clauses*
  moved that. The tables have the corrected rule.
- **What it cannot do.** N-Queens with `commander` and with `product` have nearly the same numbers, but need
  about 7 and 3. The rule gives both about 3 to 5. Hamiltonian path with `sequential` and `binary` also
  lost a little on the choosing formulas: 71% to 65%, and 68% to 61%.
- **After Elimination** the rule often does not apply, because that step makes clauses longer. On the choosing
  formulas, Sudoku 16x16 then solves all its runs with 5.4, but Sudoku 25x25 solved 5 of 16 with 14 and none
  with 5.4.
- **The cost** is one more pass over the clauses: about 0.2 s on CPython for a Sudoku 25x25 with 750,875 clauses,
  whose setup takes 2 s.

## Benchmarks: running cases in parallel

A benchmark normally solves its cases one after another on one CPU core. The
builder's **Parallel cases** setting (the `workers` field of a benchmark
request) solves several cases at the same time in separate processes:

| Workers | 24 cases of 3-SAT (n=120 and 150), CDCL and DPLL, 4-core machine |
|---|---|
| 1 | 16.7 s |
| 2 | 9.4 s |
| 4 | 6.9 s |

The rows were identical in all three runs; only the timings changed. Two
things limit the speed-up: starting the worker processes takes a moment, and
the last few cases can leave some workers idle.

When the timings are the result you report, keep it at 1: parallel runs
compete for the CPU, caches and memory bandwidth, so individual times get
noisier (and turbo clock speeds drop when every core is busy). See
[Benchmarking](benchmarking.md#parallel-runs) and
[How it works](how-it-works.md#parallel-benchmark-runs).

## Running the solvers under PyPy

PyPy is an alternative Python with a just-in-time compiler. The solvers are
pure Python, so it runs them unchanged. Make it available to the server
([README](../../README.md#running-the-solvers-under-pypy)) and a job whose
request says `"interpreter": "pypy"` runs every solve and benchmark run in a
child process of it; the server stays on CPython. The work counts (conflicts, flips) are identical
under both, so the comparison is like for like.

```bash
python scripts/pypy_timings.py /path/to/pypy3 --limit 300 --repeat 3
```

The script sends every case through `run_solver`, the path of solve jobs and
benchmarks: once with the setting unset (CPython runs the solver in its own
process) and once with it set to PyPy (a child process). "Solver" is the run
time the result reports, without the child's start-up; "with start-up" is
the whole `run_solver` call. The conflicts and flips matched on every case.

Measured on 2026-11-23 (RUNNER-10): Windows 11, AMD Ryzen 7 4800H (8 cores,
16 logical CPUs), 16 GB, CPython 3.13.14 as the server side, PyPy 8.0.1
(Python 3.12.15) as the child, median of 3 runs, one run at a time with
nothing else running:

| Instance | CPython | PyPy solver | Speed-up | PyPy with start-up | Speed-up |
|---|---:|---:|---:|---:|---:|
| CDCL, 3-SAT n=250 r=4.26 seed 2 (UNSAT) | 78.81 s | 26.34 s | 3.0x | 26.63 s | 3.0x |
| CDCL, Sudoku 25x25 40% seed 1 | 47.83 s | 11.31 s | 4.2x | 12.53 s | 3.9x |
| CDCL, 3-SAT n=200 r=4.26 seed 1 | 7.38 s | 3.23 s | 2.3x | 3.65 s | 2.0x |
| DPLL, 25-Queens | 3.52 s | 0.44 s | 8.0x | 0.90 s | 3.9x |
| WalkSAT, 3-SAT n=60 r=6 (UNSAT), 10 x 100,000 flips | 5.76 s | 1.91 s | 3.0x | 2.32 s | 2.5x |
| WalkSAT, planted n=5000 r=4.2 | 0.35 s | 0.55 s | 0.6x | 0.96 s | 0.4x |
| ProbSAT, planted n=5000 r=4.2 | 0.37 s | 0.34 s | 1.1x | 0.73 s | 0.5x |
| CDCL, 3-SAT n=150 r=4.26 seed 3 | 0.04 s | 0.16 s | 0.25x | 0.50 s | 0.1x |
| CDCL, Sudoku 16x16 40% seed 1 | 0.56 s | 0.41 s | 1.4x | 0.86 s | 0.8x |
| CDCL, 40-Queens | 0.49 s | 0.48 s | 1.0x | 0.88 s | 0.6x |
| DPLL, 3-SAT n=100 r=4.26 seed 1 | 0.17 s | 0.14 s | 1.2x | 0.45 s | 0.4x |

The CPython column includes the in-process overhead of `run_solver` (under
0.1 s, more for the larger Sudoku formulas). The first table, measured on
2026-10-19 in a Linux container with PyPy 7.3.15 (Python 3.9) and CPython
3.11.15 running the solvers directly, gave the same picture: 2.9x, 3.4x,
1.8x and 8.6x on the four longest runs, slower on the short ones.

**The warm-up caveat.** Every run is a fresh process, so PyPy pays its JIT
warm-up on every run, and with the setting also about 0.3 to 0.5 s to start
the child and send it the formula. Runs that take seconds gain 2 to 4 times
(up to 8 times in the solver for DPLL); runs under about a second get
slower once the start-up is counted, up to 10 times slower for the very
short ones. In a benchmark that mixes both, PyPy can change the ranking of
the solvers on the small instances. Use PyPy for long runs and big formulas,
and CPython for sweeps of many small cases.

Measure on both CPython and PyPy, and name the interpreter of each number:
[Benchmarking](benchmarking.md#checklist-for-report-quality-experiments).

## The solver child process

With `WIZSAT_SOLVER_PYTHON` set, every run starts a child interpreter and
sends it the formula as one line of JSON (`sat_core/solver_process.py`). That
costs time on every run, before the solver starts:

```bash
python scripts/child_cost.py                    # this interpreter as the child
python scripts/child_cost.py /path/to/pypy3     # other interpreters as the child
```

The script times a 4x4 Sudoku solved with CDCL 20 times (the solve itself
takes about a millisecond, so the difference is the child's start-up), and a
random formula of 2,000,000 clauses, the clause limit, cancelled at its first
log line (so the solver does no work and only the cost of getting the formula
to it is left). "Window" is the time from starting the child to its first log
line. For a run with a time limit, the parent counts the limit from that
line, and until it arrives it allows `START_UP_SECONDS` on top of the limit
before it kills a silent child as hung; the window is what that allowance
must cover.

Measured on 2026-11-23: Windows 11, AMD Ryzen 7 4800H (8 cores, 16 logical
CPUs), 16 GB, CPython 3.13.14 as the parent and the child. The PyPy rows
(PyPy 8.0.1, Python 3.12.15, as the child) come from a second run on the same
machine and day ([RUNNER-10](../plans/done/pypy-solver-runner.md)); their "without
the setting" column is that run's own.

| Run | Without the setting | With the setting | Window |
|---|---:|---:|---:|
| 4x4 Sudoku, CPython child, median of 20 (max) | 0.03 s (0.06 s) | 0.32 s (0.45 s) | 0.29 s (0.40 s) |
| 4x4 Sudoku, PyPy child, median of 20 (max) | 0.02 s (0.03 s) | 0.35 s (0.46 s) | 0.33 s (0.43 s) |
| 2,000,000 clauses of 3 literals (53.6 MB of JSON), CPython child, median of 3 (max) | 2.6 s (2.8 s) | 7.6 s (7.8 s) | 4.2 s (4.5 s) |
| 2,000,000 clauses of 3 literals, PyPy child, median of 3 (max) | 2.4 s (2.5 s) | 6.7 s (6.9 s) | 3.0 s (3.3 s) |
| 2,000,000 clauses of 5 literals (86.6 MB), CPython child, median of 2 (max) | 4.6 s (5.3 s) | 13.5 s (14.6 s) | 7.4 s (8.3 s) |

Measured on 2026-12-10 on the same laptop, Windows and Linux one after the
other, nothing else running. The Linux side is Ubuntu in WSL2 (kernel
6.18, 7 GB of memory given to the VM), with the repository cloned into the
WSL file system, not under `/mnt`. PyPy is 8.0.1 (Python 3.12.15) on both
sides; CPython is 3.13.14 on Windows and 3.14.4 in WSL2, as the parent and
the child. Median of 20 for the Sudoku, of 3 at the clause limit (max):

| Run | Windows, without | Windows, with | Windows, window | WSL2, without | WSL2, with | WSL2, window |
|---|---:|---:|---:|---:|---:|---:|
| 4x4 Sudoku, CPython child | 0.02 s (0.02 s) | 0.29 s (0.35 s) | 0.26 s (0.31 s) | 0.02 s (0.03 s) | 0.12 s (0.17 s) | 0.09 s (0.14 s) |
| 4x4 Sudoku, PyPy child | same run | 0.40 s (0.51 s) | 0.37 s (0.48 s) | same run | 0.31 s (0.50 s) | 0.28 s (0.46 s) |
| 2,000,000 clauses of 3 literals, CPython child | 2.3 s (2.4 s) | 6.8 s (7.2 s) | 3.7 s (3.8 s) | 2.5 s (2.8 s) | 7.1 s (7.1 s) | 4.1 s (4.2 s) |
| 2,000,000 clauses of 3 literals, PyPy child | same run | 6.2 s (6.3 s) | 3.0 s (3.3 s) | same run | 6.0 s (6.1 s) | 3.0 s (3.0 s) |

**The variables are no longer counted (F6, #139).** Until 2026-12-21,
`run_solver` counted the distinct variables of the formula at its start, so
a run with a child counted them twice. Nothing read that number: an encoded
problem keeps its own count. The tables above still include both counts.
Measured on 2026-12-21, one version after the other: Linux, 4 logical CPUs,
CPython 3.13.18 as the parent. The formula has 2,000,000 clauses of 3
literals; median of 3 (max), time to the first log line:

| Run | With the counts | Without |
|---|---:|---:|
| In-process | 1.63 s (1.76 s) | 0.00 s (0.00 s) |
| CPython 3.13.18 child | 4.21 s (4.26 s) | 1.52 s (1.59 s) |
| CPython child, window | 2.25 s (2.30 s) | 0.96 s (0.98 s) |
| PyPy 3.10.16 child | not measured | 1.57 s (1.58 s) |

What the numbers of the first two tables say:

- **About 0.3 s per run on Windows**, for a CPython child (0.32 s) and a
  PyPy child (0.35 s) alike. Almost all of it is starting the interpreter:
  `python -c pass` alone takes 0.3 s on this machine. A benchmark of many
  small cases pays it on every run, so on runs under a second the setting
  makes the total slower, before PyPy's own warm-up is counted.
- **About 0.1 s per run in WSL2 for a CPython child, 0.3 s for PyPy.** On
  the same laptop, a CPython child starts in a third of its Windows time
  (0.09 s window against 0.26 s). A PyPy child gains less (0.28 s against
  0.37 s), so PyPy's start-up is mostly its own, not the operating
  system's. An earlier figure of 0.05 s for a CPython 3.11 child came from
  a different Linux machine on 2026-10-19, before `scripts/child_cost.py`
  existed ([memory plan](../plans/done/memory-measurement.md)).
- **At the clause limit, the operating system does not matter.** The window
  is the same within 0.4 s on both sides: there, parsing the JSON and
  counting the variables cost the time, not starting the process.
- **Busy cores slow the start-up.** On 2026-12-06, on the same Windows
  machine with frontend tests running beside it, the script gave 0.54 s
  for a CPython child and 0.94 s for a PyPy child (median of 20).
- **About 5 s more per run at the clause limit, before #139.** Without the
  setting, `run_solver` spent its 2.6 s counting the variables. With it, the
  parent counted them too, then encoded the request (`json.dumps`, 0.9 s),
  and the child parsed it (`json.loads`, 1.4 s) and counted the variables
  again (2.5 s); the 54 MB through the pipe and the interpreter start add
  little on top. Each of these grows with the number of literals: 0.7 to 0.83 s of
  window per million literals.
- **`START_UP_SECONDS` stays at 60 s.** It is more than ten times the worst
  window at the clause limit, and the limit counts clauses, not literals: a
  DIMACS file with long clauses can carry many more. At the worst measured
  rate, 60 s covers about 70 million literals, 35 per clause at the limit. A
  value too low would end a healthy run as `TIMEOUT`; a high one only keeps
  a child that hangs before its first line, and that nobody cancels, that
  much longer. A PyPy child is no slower to reach its first line: its
  window at the limit is 3.0 s (3.3 s at most), shorter than CPython's,
  because PyPy parsed the JSON and counted the variables faster. Slower
  machines and busy cores (`workers` above 1) were not measured.

### What did not make the request faster

Two ways to make the child read its request faster were built and measured
on 2026-11-24 (same machine, CPython 3.13.14, PyPy 8.0.1 with Python
3.12.15), and both were dropped. The table above measures a different
thing (the child's whole start-up window) and is unchanged by them. Every
number below reads the same 2,000,000 clauses of three literals, one run at
a time, with nothing else running.

**The binary format (RUNNER-12).** Time to turn the request line back into
clause lists, one parse each, in a process that had just built the formula
and let it go. "Today" is what the child does (`json.loads` of the JSON
line); "packed" is the clause lengths and the literals as 4-byte integers in
base64, read with the `array` module:

| Interpreter, garbage collector | Today (JSON) | Packed | Packed against today |
|---|---:|---:|---:|
| CPython, collector on (as the child runs) | 1.21 s | 3.53 s | 2.9x slower |
| CPython, collector off | 0.77 s | 1.00 s | 1.3x slower |
| PyPy, collector on (as the child runs) | 1.32 s | 1.51 s | 1.1x slower |
| PyPy, collector off | 1.10 s | 1.31 s | 1.2x slower |

**The collector off while parsing (F12).** First the parse with what comes
right after it in a child (counting the variables, until #139) and a
solver-like burst of 1,000,000 new lists, in fresh processes laid out as the
child (its modules imported, the request read from stdin), the range of two runs; then
the child's whole window from `scripts/child_cost.py --big-runs 7`, median
of seven runs, the two versions run one right after the other:

| Measure | Today | Collector off during the parse | Difference |
|---|---:|---:|---:|
| CPython: parse, count, 1,000,000 lists | 3.76-3.96 s | 3.72-3.86 s | about 0.1 s |
| PyPy: parse, count, 1,000,000 lists | 2.03-2.08 s | 2.05-2.17 s | none |
| CPython: the child's window | 2.88 s | 2.84 s | 0.04 s |
| PyPy: the child's window | 2.36 s | 2.42 s | 0.06 s slower |

The same CPython measure with `gc.freeze()` right after the parse took
2.86-2.94 s, about 0.9 s less than today; PyPy has no `gc.freeze`.

- **A binary request format** ([RUNNER-12](../plans/done/pypy-solver-runner.md),
  dropped): the request shrinks from 53.6 MB to 42.7 MB, but most of the
  parse is building the 2,000,000 clause lists the solvers take, and both
  formats pay that. Reading the numbers with the `array` module is fast;
  slicing them into lists is not. The packed form was slower than
  `json.loads` on both interpreters, with the garbage collector on or off,
  and on CPython with the collector on it was three times slower. Encoding
  in the parent did not gain either (1.08 s against 0.91 s for
  `json.dumps`).
- **The collector off while parsing** ([F12](../reviews/findings.md),
  dropped): the parse gets 0.2 to 0.4 s faster, but the clause lists stay
  in the youngest generation and the first collection after the parse scans
  them all, so the time comes back. The child's window agreed: 2.84 s with
  the change and 2.88 s without on CPython, 2.42 s and 2.36 s on PyPy
  (`scripts/child_cost.py --big-runs 7`, alone, one run right after the
  other). The window moves from day to day on this machine: 4.2 s in the
  table above (2026-11-23), 3.6 s in a three-run baseline on 2026-11-24 and
  2.9 s in the seven-run pair later that day, with the same code. Compare
  windows only within one sitting.
- **`gc.freeze()` once the formula is built** does help CPython, mostly
  after the parse: every later full collection skips the formula's lists,
  so new lists are built three times faster. `run_solver` does it for
  every run, in-process and in the child
  ([the collector and big formulas](#the-garbage-collector-and-big-formulas)).

Of the about 5 s the child adds at the limit, about half is counting the
variables a second time, in the child ([F6](../reviews/findings.md)); most
of the rest is encoding and parsing the JSON (0.9 s and 1.4 s).

## Memory

Two numbers per run, from [the memory plan](../plans/done/memory-measurement.md);
how to switch them on and read them is in
[Benchmarking](benchmarking.md#measuring-memory).

**Why one run needs its own process.** Measured 2026-10-19 on CPython 3.11,
Linux, in the way the plan describes:

| Approach | What happened | Problem |
|---|---|---|
| Peak of the shared job process (`ru_maxrss`) | CDCL on 3-SAT n=200: 39 MB; after a Sudoku 16x16 run the peak stayed at 116 MB | only ever grows: every later row reports the biggest earlier case |
| The same run alone in a fresh child | baseline 17 MB, peak 21 MB | exact; starting a CPython child costs about 0.05 s on Linux, 0.3 s on Windows ([the solver child process](#the-solver-child-process)) |
| `tracemalloc` | the CDCL run took 25.6 s instead of 3.7 s | 7x slower, so times are lost; sees only Python objects |
| `ru_maxrss` in a child (Linux) | a child of a 316 MB process read 316 MB at start | the child inherits the parent's peak; `VmHWM` in `/proc/self/status` is the child's own |

So a run's peak is read in a child that runs only that run, from `VmHWM` on
Linux. A small case, then 300,000 clauses, then the small case again gave
the same small peak both times (within 5 MiB, `ChildMemoryTests`).

**What a run uses.** Measured 2026-12-02 with **Measure memory** on, one
worker and nothing else running, CPython 3.13.18 on Linux, 20 s limit, MiB:

| Instance | Solver | Status, time | Baseline | Peak | Peak stored literals |
|---|---|---|---|---|---|
| 3-SAT n=50, ratio 4.26 | CDCL | SAT, 0.00 s | 16.8 | 16.9 | 668 |
| 3-SAT n=200, ratio 4.26 | CDCL | SAT, 7.91 s | 17.0 | 21.7 | 89,971 |
| 3-SAT n=200, ratio 4.26 | DPLL | TIMEOUT, 20 s | 17.0 | 17.2 | 2,556 |
| 3-SAT n=200, ratio 4.26 | WalkSAT | SAT, 0.04 s | 17.0 | 17.3 | 2,556 |
| 20-Queens | CDCL | SAT, 0.11 s | 19.1 | 23.8 | 40,849 |
| 20-Queens | DPLL | SAT, 6.65 s | 19.1 | 21.6 | 25,480 |
| 20-Queens | WalkSAT | SAT, 0.02 s | 19.1 | 23.2 | 25,480 |

- The baseline (17 MiB here) is the interpreter and the imports: for small
  instances it is nearly all of the peak, so read "peak minus baseline" or
  quote the baseline.
- Stored literals show what the peak memory hides. DPLL and WalkSAT keep the
  formula (2,556 literals for n=200) and nothing else; CDCL's learned
  clauses took it to 89,971, about 35 times the formula. The same run's
  peak moved by only 4.7 MiB, so for comparing algorithms use stored
  literals, for "what does this need on a real machine" the peak.
- Counting stored literals did not change the searches: `scripts/solver_timings.py`
  gave the same conflicts on every case that finishes, before and after, and
  times within the run-to-run spread (Sudoku 25x25: 44.8 s and 53.2 s on the
  unchanged code, 52.9 s after).
- Compare peak memory only between runs on the same interpreter and machine;
  PyPy uses memory differently from CPython.

To repeat the table, run a benchmark of those cases with **Measure memory**
on and **Parallel cases** at 1, then read the `peak_memory_mb`,
`baseline_memory_mb` and `peak_stored_literals` columns of its CSV.

**Lighter clause objects (OPT-2, #150).** CDCL's `Clause` is a dataclass
with `slots=True`, so a clause has no attribute dictionary. Measured
2026-12-17 on CPython 3.13.18, Linux: a CDCL solve of 110-Queens
(2,194,280 clauses, `WIZSAT_MAX_CLAUSES=3000000`) peaked at 978 MB instead
of 1,080 MB, 9.4% lower, the same in two runs. The search did not change:
`scripts/solver_timings.py` gave the same conflicts, decisions and
propagations on every case. Times did not move beyond the run-to-run spread
(Sudoku 25x25: 25.54 s before, 25.55 s after). The plan's bar was 10% lower
memory or 3% faster; the owner accepted the change below it.

**One copy less of the formula (OPT-7, #154).** `add_clause()` in
`solvers/cdcl.py` now keeps the cleaned list from `normalise_formula` for an
input clause, instead of a `list(lits)` copy. A learned clause keeps its
copy. The caller's own list is unchanged and was still held for the whole
solve; OPT-10 (below) frees it in the solver child. Measured 2026-12-17 on a CDCL solve of
110-Queens (2,194,280 clauses, `WIZSAT_MAX_CLAUSES=3000000`), peak read with
`peak_memory_mb()` in a fresh process, two runs each:

| Interpreter | Peak before | Peak after | Change |
|---|---:|---:|---:|
| CPython 3.13.18, Linux | 978 MiB | 810 MiB | 17.2% lower |
| PyPy 7.3.15 (Python 3.9 level) | 1,342 MiB | 1,154 MiB | 14.0% lower |

The search did not change: conflicts (409), decisions (10,607) and
propagations (91,737) are the same on both interpreters, and the conflicts
column of `scripts/solver_timings.py` is the same on every case. Times stayed
within the run-to-run spread (Sudoku 25x25, three runs each: 20.8-23.1 s
before, 20.5-23.1 s after). The PyPy peak includes reading the formula from a
JSON file in the same process, as the child does from a pipe, but it did not
go through `solver_process.py`. This machine had no PyPy 3.10 (the solvers
need it, for `slots=True`), so the PyPy run used a throwaway harness with
PyPy 3.9 and a stand-in for `slots=True`. Repeat it under PyPy 3.10 when
one is at hand.

**The child hands the formula over (OPT-10, #525).** The solver child reads
the formula from its request, and nothing there reads it again: the job
process keeps its own copy to check the answer. So `serve()` in
`sat_core/solver_process.py` calls `run_solver(..., hand_over=True)`, and
CDCL lets go of each of the request's clauses as it reads it
(`_handed_over` in `solvers/cdcl.py`). The child holds the formula once:
every PyPy solve, and every CPython benchmark case with **Measure memory**
on. With **Simplify first** on, the child holds both formulas while it
simplifies, and frees the original before the solver starts. **Probing** also
holds a copy of the clauses with three or more literals while it runs.
**Elimination** holds a list of the clauses of each literal while it runs, and a
sorted copy of the clauses of one length at a time. It keeps some clauses of each
variable that it removes until the run ends: they give that variable its value in
the answer. A solve job on CPython runs the solver in the job process, which checks
the answer against its list after the solve, so it keeps both copies.

CPython frees a released clause at once. PyPy frees it only at a major
collection, which otherwise comes after the solver's copy has grown. So on
PyPy, CDCL runs a full collection after every 1,000,000 clauses it reads,
and one at the end (`HAND_OVER_COLLECT_EVERY`). On CPython it runs none:
they would only add to the solve's time. Measured 2026-12-17 on a CDCL solve
of 110-Queens (2,194,280 clauses, `WIZSAT_MAX_CLAUSES=3000000`) through
`run_solver` with `WIZSAT_SOLVER_PYTHON` set, peak from the child's
`peak_memory_mb` stat, the same in every run:

| Interpreter | Peak before | Peak after | Change | Solve time before / after |
|---|---:|---:|---:|---|
| CPython 3.13.18, Linux | 674 MiB | 456 MiB | 32% lower | 2.92-3.29 s / 2.78-3.52 s |
| PyPy 7.3.16 (Python 3.9 level) | 932 MiB | 725 MiB | 22% lower | 1.51-1.58 s / 1.66-1.79 s |

On PyPy, a collection every 500,000 clauses gave 671 MiB, but made the
solve 0.3-0.6 s slower; collecting only at the end gave 844 MiB. The
child's baseline (the formula parsed from JSON, before the solve) did not
change: 409 MiB on CPython, 526 MiB on PyPy. The search did not change:
conflicts (409), decisions (10,607) and propagations (91,737) are the same
on both interpreters, and so is the conflicts column of
`scripts/solver_timings.py` on every case. This machine had no PyPy 3.10,
so PyPy 3.9 ran the real child with two stand-ins in a `sitecustomize.py`:
it dropped `slots=True` and compiled every module with
`from __future__ import annotations`. Repeat it under PyPy 3.10 when one is
at hand.

**The cleaned pair lists are freed (#545).** `cdcl()` keeps an input clause
of two literals only as entries in `binary_watches`, but the list that
`normalise_formula` built for it stayed in `normalised` for the whole solve.
Now the setup loop sets the pair's slot in `normalised` to `None` as soon as
it has read the pair, and `del normalised` follows the loop. A test follows
the pair lists with weak references and checks that none is alive when the
search runs (`test_search_does_not_keep_the_cleaned_two_literal_lists`).
Measured 2026-12-18 on CPython 3.13.18, Linux, a CDCL solve of 110-Queens
(2,194,280 clauses, `WIZSAT_MAX_CLAUSES=3000000`), peak read with
`peak_memory_mb()` in a fresh process, two runs each:

| Call | Peak before | Peak after | Change |
|---|---:|---:|---:|
| `cdcl(clauses)` | 639.7 MiB | 608.1-608.4 MiB | 4.9% lower |
| `cdcl(clauses, options={"hand_over": True})`, as the solver child calls it | 454.7-454.9 MiB | 429.8-430.3 MiB | 5.5% lower |

Without the freeing in the setup loop, `del normalised` alone gave 635.3 MiB
(0.7% lower): the peak is reached inside the setup loop, where the pair
lists and the partner entries exist together. The plain call peaks higher
because the caller's own clause lists stay alive; `_handed_over` frees them
only with `hand_over`. The
search did not change: conflicts (409), decisions (10,607) and propagations
(91,737) are the same before and after, and so is the conflicts column of
`scripts/solver_timings.py` on every case.

## Two-literal clauses (OPT-3, #151)

CDCL keeps each input clause of two literals only as "the other literal" in
a list per literal, without a `Clause` object ([CDCL](../algorithms/cdcl.md#two-literal-clauses)).
Propagation forces the other literal directly, with no watch to move.
Measured 2026-12-17: Linux, Intel Xeon 2.3 GHz, CPython 3.13.18,
`scripts/solver_timings.py` and single CDCL runs, nothing else running.
"Before" is the code with OPT-7 (#154) already in:

| Instance | Before | After |
|---|---:|---:|
| Sudoku 16x16, 40% givens | 0.25 s | 0.23 s |
| Sudoku 25x25, 40% givens | 22.25 s, 22.97 s | 15.02 s, 14.85 s |
| 40-Queens | 0.22 s | 0.16 s |
| 60-Queens | 0.90 s | 0.54 s |
| 25-Queens | 0.056 s | 0.042 s |
| 110-Queens, peak memory | 810 MB | 640 MB (21% lower) |
| 110-Queens, time | 5.1 s, 5.1 s | 3.0 s, 3.1 s |
| 3-SAT n=250 ratio 4.26 | 41.2 s | 43.7 s |

110-Queens ran with `WIZSAT_MAX_CLAUSES=3000000`; its peak is `VmHWM` of a
fresh process. Random 3-SAT has no two-literal clauses, so it changes only
within the run-to-run spread. The conflict counts did not change on any
case, nor did the decisions and propagations of the Sudoku 25x25, 25-Queens
and 110-Queens runs. The search can still change on other formulas,
because implications come in a different order: on 18 of 300 random
formulas of two- and three-literal clauses the conflict counts differed.
The owner accepted that change of the search.

## DPLL: the scan skips satisfied clauses (OPT-9, #520)

DPLL's small-clause rule now starts its scan at the first clause that was
unsatisfied when the open decision above was made, not at clause 0
([DPLL](../algorithms/dpll.md#choosing-the-decision-variable)). The skipped
clauses are all satisfied, so the search is the same.

Measured on 2026-12-17: Linux, Intel Xeon 2.1 GHz, 4 cores, CPython
3.13.18, nothing else running. DPLL runs are the best of three;
`scripts/solver_timings.py` ran once before and once after:

| Instance | Before | After | Decisions, conflicts, propagations (both) |
|---|---:|---:|---|
| 25-Queens, DPLL | 2.11 s | 1.42 s (33% faster) | 7,271, 7,255, 239,421 |
| 3-SAT n=100 r=4.26 seed 1, DPLL | 0.137 s | 0.133 s | 2,566, 2,549, 67,299 |
| 3-SAT n=120 r=5.5 seed 4 (UNSAT), DPLL | 0.073 s | 0.071 s | 978, 979, 33,393 |
| 3-SAT n=200 r=4.26 seed 1, DPLL | 7.25 s | 7.31 s | 91,213, 91,191, 3,725,183 |

Random 3-SAT gains nothing: its scan was 2% of the run time. The 1% on
n=200 is inside the run-to-run spread. The conflicts column of
`scripts/solver_timings.py` did not change on any case.

## N-Queens diagonal clause order

N-Queens writes each diagonal as one at-most-one group
([encodings](../algorithms/encodings.md#n-queens)). The default `pairwise`
choice gives the same clauses as before, but the diagonal clauses come in a
different order. The order steers the solvers, so the CNF hash changed.

Measured on 2026-12-09: Linux, Intel Xeon 2.3 GHz, CPython 3.13.18, the
N-Queens cases of `scripts/solver_timings.py`, two runs each, nothing else
running:

| Instance | Before: time, conflicts | After: time, conflicts |
|---|---:|---:|
| 40-Queens | 0.27 s, 0.27 s; 220 | 0.26 s, 0.24 s; 220 |
| 60-Queens | 1.08 s, 1.17 s; 403 | 1.21 s, 1.09 s; 409 |
| 25-Queens, DPLL | 1.54 s, 1.53 s; 7,255 | 1.56 s, 1.51 s; 7,255 |

Only 60-Queens took a different path (6 more conflicts). The times stay
within the run-to-run spread.

## Blocker literals (OPT-1, tried, dropped)

A blocker is a second literal stored in each watch-list entry. When it is
true, propagation skips the clause without opening it
([CDCL](../algorithms/cdcl.md#blocker-literals-not-used)). OPT-1
([#149](https://github.com/Aziyck/SATsolver/issues/149)) built it and
dropped it: it stayed below its bar of 10% less time on 3-SAT n=250 and
Sudoku 25x25.

The task had to keep the same search. So each entry was a list
`[clause, blocker, partner]`, and the blocker was always the clause's other
watched literal. When a watch moved, the move also wrote the new blocker into
the partner entry. A deleted clause got blocker 0, a literal that is never
true. Conflicts, decisions and propagations were identical on every case of
`scripts/solver_timings.py`.

Measured on 2026-12-17: Linux cloud container, CPython 3.13, 300 s limit,
nothing else running:

| Instance | Before | After |
|---|---:|---:|
| 3-SAT n=250, `solver_timings.py` | 47.6 s | 56.5 s |
| 3-SAT n=250, `cdcl()` called directly, old and new alternating | 49.3 s, 48.7 s | 55.3 s, 64.5 s |
| Sudoku 25x25, `solver_timings.py` | 25.5 s | 25.9 s |
| Sudoku 25x25, `cdcl()` called directly, alternating | 29.6 s, 29.5 s | 25.6 s, 27.6 s |
| 3-SAT n=200, `cdcl()` directly, best of 3, two rounds | 3.21 s, 3.51 s | 3.12 s, 3.14 s |
| 60-Queens, `cdcl()` directly, best of 3, two rounds | 1.19 s, 1.34 s | 1.69 s, 1.89 s |

Sudoku 25x25 gained only when `cdcl()` was called directly. Through
`run_solver()`, which freezes the garbage collector on the input formula, it
did not gain.

Why it did not pay:

- On 3-SAT n=200, propagation made 7.1 million watch visits. The blocker
  skipped 46% of them, but 45% were moves, and each move now also wrote the
  partner's blocker. The saving and the new cost cancelled.
- On 60-Queens (352,880 clauses), the blocker skipped 89% of only 483,524
  visits. The two entry lists per clause cost more at setup, mostly in the
  garbage collector, which had more objects to scan. The new code took
  1.97 s with the collector on and 0.88 s with it off.
- A second version found a deleted clause by `entry[0] is None` instead of
  `clause.deleted`. It was not faster.

In C, a skip saves a memory read that often misses the cache. In CPython,
opening the clause object is cheap compared with the interpreter's own cost
per step, so the skip saves less.

### Out-of-date blockers (OPT-12, tried, dropped)

MiniSat's blocker is allowed to go out of date, so a move writes nothing in
the partner entry. That changes the search. OPT-12
([#527](https://github.com/Aziyck/SATsolver/issues/527)) built it as a
solver option, off by default, and dropped it: propagations per second went
down, not up by its bar of 10% on 3-SAT n=250 and Sudoku 25x25. 3-SAT n=250
also got slower.

The version that was measured:

- Two parallel lists per literal, `watches[i]` for the clauses and
  `blockers[i]` for the blockers, not a small list per entry.
- `add_clause()` gave each watch the other watched literal as its blocker.
- A true blocker skipped the entry without opening the clause. When
  `lits[0]` was true, the entry kept the clause and got `lits[0]` as its
  blocker. A move gave the new entry `lits[0]` and left the partner entry
  as it was.
- `cdcl()` chose one of two `propagate` functions at setup, so the option
  added no test to the loop. With the option off, every conflict count of
  `scripts/solver_timings.py` stayed the same. The agreement test
  (`tests.test_solver_agreement`) passed with the option on and off.

Measured on 2026-12-17: Linux cloud container with 4 cores, CPython 3.13,
`scripts/solver_timings.py` with a 300 s limit and a propagations column
added for this task, each run alone. The cases under 0.05 s and the DPLL
cases are left out:

| Instance | Option | Time | Conflicts | Propagations | Propagations per second |
|---|---|---:|---:|---:|---:|
| 3-SAT n=200 | off | 3.50 s | 13,417 | 656,374 | 187,402 |
| 3-SAT n=200 | on | 5.13 s | 18,470 | 909,261 | 177,327 |
| 3-SAT n=250 (UNSAT) | off | 43.96 s | 101,834 | 5,730,122 | 130,337 |
| 3-SAT n=250 (UNSAT) | on | 57.79 s | 127,267 | 7,172,180 | 124,100 |
| Sudoku 16x16 | off | 0.20 s | 16 | 5,395 | 26,330 |
| Sudoku 16x16 | on | 0.29 s | 16 | 5,395 | 18,408 |
| Sudoku 25x25 | off | 13.71 s | 40,804 | 3,185,051 | 232,308 |
| Sudoku 25x25 | on | 25.43 s | 71,201 | 5,615,469 | 220,801 |
| 40-Queens | off | 0.15 s | 220 | 14,821 | 96,498 |
| 40-Queens | on | 0.30 s | 568 | 26,111 | 87,882 |
| 60-Queens | off | 0.58 s | 409 | 41,965 | 71,861 |
| 60-Queens | on | 0.56 s | 393 | 39,075 | 69,614 |

The OPT-1 table above came from other runs of an older solver, so its
times do not compare with these: Sudoku 25x25 took 25.5 s there and 13.71 s
here. Compare the rows of one table only.

Propagations per second went down by 5% on 3-SAT n=250 and on Sudoku
25x25. The changed search needed 25% more conflicts on 3-SAT n=250 and 75%
more on Sudoku 25x25.

Why it did not pay, from a count of the watch visits:

| Instance | Option | Visits per propagation | Skipped by the blocker | Satisfied by `lits[0]` | Moves | Clauses opened per propagation | Moves per propagation |
|---|---|---:|---:|---:|---:|---:|---:|
| 3-SAT n=200 | off | 10.78 | - | 46% | 45% | 10.78 | 4.81 |
| 3-SAT n=200 | on | 12.64 | 51% | 4% | 38% | 6.25 | 4.76 |
| Sudoku 25x25 | off | 3.37 | - | 53% | 42% | 3.37 | 1.41 |
| Sudoku 25x25 | on | 3.77 | 51% | 5% | 39% | 1.86 | 1.49 |

- The blocker skipped half of the visits, and the clauses opened per
  propagation went down by 42-45%. But without the blocker, about half of
  the visits already ended at the test of `lits[0]`, and in CPython a skip
  costs nearly as much as that test.
- The moves per propagation stayed the same, and a move did more work:
  it also wrote the blocker list, so it changed two lists, not one.
- The visits per propagation went up by 12-17%.
- Deleted clauses that a true blocker hides stay in the watch lists until a
  visit opens them. After each cleanup, about as many of them stayed with the
  option on as off, and their count grew with the learned clauses, not
  without a bound. On 3-SAT n=250 at the last cleanup: 14,784 entries off,
  17,642 on, after a longer run.

## Learned-clause minimisation, the first try (OPT-5, #152, dropped)

This first try measured three formulas. SOLT-8 measured the same technique on
the comparison set and [kept it](#learned-clause-minimisation-solt-8-886).

MiniSat removes the literals of a learned clause that its other literals
imply. This was built as a CDCL option ([#152](https://github.com/Aziyck/SATsolver/issues/152),
commit `03e36c3`) and dropped: it stayed below its bar of 10% less time on
3-SAT n=250 (UNSAT).

Measured on 2026-12-17: Linux, CPython 3.13, `scripts/solver_timings.py`
with a 120 s limit, nothing else running:

| Instance | Option off: time, conflicts | Option on: time, conflicts |
|---|---:|---:|
| 3-SAT n=250 r=4.26 seed 2 (UNSAT), two runs | 54.52 s, 55.66 s; 101,834 | 53.72 s, 53.78 s; 98,920 |
| 3-SAT n=200 r=4.26 seed 1 (SAT) | 4.15 s; 13,417 | 5.95 s; 17,587 |
| Sudoku 25x25 40% seed 1 (SAT) | 27.21 s; 40,804 | 83.59 s; 94,622 |

The learned clauses of the n=250 run became 28% shorter (12.9 against 17.9
literals), but the run was only about 3% faster. On the satisfiable
instances the search took a different, longer path.

## The defaults of CDCL (solver-techniques)

The plan [solver-techniques](../plans/solver-techniques.md) measured four CDCL
techniques in turn on the comparison set, on CPython and PyPy. Each technique
ran on top of the options kept before it. Two are now on by default, one stays
off by default, and one was removed:

| Option (`CDCL_FIELDS`) | Old | New | Result |
|---|---|---|---|
| Target phases (`target_phases`) | off (new) | **on** | [kept](#target-phases-solt-6-884): 36% less total time on CPython, 45% on PyPy; Clique 14% slower on CPython |
| Rephasing (`rephase`) | off (new) | removed | [dropped](#rephasing-solt-7-885-tried-dropped): needed more conflicts |
| Minimise learned clauses (`minimise_learned`) | off (new) | **on** | [kept](#learned-clause-minimisation-solt-8-886): 17% less total time on CPython (Clique 37% less), flat on PyPy |
| Reason bumping (`bump_reasons`) | off (new) | **off** | [kept off](#reason-bumping-solt-9-887): 22% less total time on CPython, 10% on PyPy; N-Queens got many times slower |

- **Earlier tables on this page.** Every CDCL table above this section, and the
  `solver-optimisations` tables below, ran before `target_phases` and
  `minimise_learned` became on by default. To repeat those searches with
  `scripts/solver_timings.py`, pass `target_phases=false minimise_learned=false`.
- **Saved jobs and manifests.** On **Rerun** and **Edit**, an older CDCL job
  keeps `target_phases` and `minimise_learned` off (`with_recorded_options` in
  `sat_core/jobs.py`). Its search stays the same. An older manifest opened with
  **Import manifest** gets the new defaults for options it leaves out.
- **Combined before-and-after numbers.** The four sections below measure each
  option on top of the ones kept before it. The full run
  (`scripts/compare_solvers.py`) compares CDCL with the old and new defaults
  together against MiniSat and CaDiCaL.

## Target phases (SOLT-6, #884)

With target phases, a decision first tries the value from the longest
assignment without a conflict ([CDCL](../algorithms/cdcl.md#target-phases)).
The option is on by default. It missed one of its marks, and the owner kept it
for its shorter total time.

Measured on 2026-12-30: Linux cloud container with 4 cores, CPython 3.13.18
and PyPy 7.3.19 (Python 3.10.16), nothing else running, limit 120 s, commit `e8aef69`,
`python scripts/compare_solvers.py --option target_phases`. The two checks use
other shuffles of the same formulas. The brackets hold the 95% interval. This
is CPython, which decides:

| Family | Conflicts, check 1 | Conflicts, check 2 | Time of both checks, off | Time, on | Timeouts, off | Timeouts, on |
|---|---:|---:|---:|---:|---:|---:|
| Random 3-SAT, 200 variables (SAT) | -42% [-56, -23] | -26% [-46, +2] | 316 s | 204 s | 0 | 0 |
| Random 3-SAT, 150 variables (UNSAT) | +2% [-2, +6] | 0% [-3, +3] | 47 s | 49 s | 0 | 0 |
| Flat graph colouring | -4% [-25, +23] | +2% [-21, +31] | 32 s | 34 s | 0 | 0 |
| Logistics planning | -12% [-23, -1] | -11% [-21, 0] | 12 s | 12 s | 0 | 0 |
| Sudoku 25x25 | -78% [-88, -59] | -58% [-76, -28] | 2,617 s | 903 s | 14 of 40 | 1 of 40 |
| 3-colouring, 250 nodes | +5% [-4, +15] | +9% [-6, +26] | 277 s | 273 s | 0 | 0 |
| Clique of 6, 40 nodes | -7% [-18, +6] | +4% [-4, +12] | 1,272 s | 1,454 s | 0 | 0 |
| Hamiltonian path, 25 nodes | -24% [-47, +8] | -10% [-37, +29] | 166 s | 116 s | 0 | 0 |
| All | | | 4,740 s | 3,044 s | 14 | 1 |

A timeout counts as 120 s in the times. The conflicts are compared on the
pairs where both runs finished.

On PyPy, the conflicts are the same, apart from the Sudoku runs that finish
only there. The times of both checks:

| Family | Time, off | Time, on |
|---|---:|---:|
| Random 3-SAT, 200 variables (SAT) | 147 s | 113 s |
| Sudoku 25x25 | 881 s, 2 timeouts | 197 s |
| 3-colouring, 250 nodes | 103 s | 101 s |
| Clique of 6, 40 nodes | 257 s | 275 s |
| Hamiltonian path, 25 nodes | 83 s | 69 s |
| The three other families | 124 s | 124 s |
| All | 1,595 s | 879 s |

PyPy shows the same picture: 45% less time in total, and Clique 7% slower. The
time per conflict went up by 22.6%.

After this run, the copying of the target phases changed: the first version
copied the whole assignment each time. The search is the same. 1,729 of the
recorded runs, started again with the new version, gave the same answers,
conflicts, propagations and decisions.

| Mark, set before the measurement | Result | |
|---|---|---|
| at least 20% fewer conflicts on satisfiable random 3-SAT, in both checks | 42% and 26% fewer | met |
| no family clearly worse in both checks | none | met |
| at most 5% more time per conflict | 13.2% more | missed |

- **The new code is not the cause of the extra time.** A version that kept the
  target phases but did not use them made the same search as the option off.
  Its time changed by -0.7% on a Sudoku 25x25, -1.1% on Clique, +0.1% on
  satisfiable random 3-SAT and +0.5% on 3-colouring (best of 3).
- **Large, easy formulas stay cheap.** With 8,000 separate groups of three
  variables, the assignment grows a little at each of 8,000 conflicts. This run
  took 3.4 s with the option off and 3.6 s with it on. The first version needed
  7.2 s there.
- **The search itself changes.** On Sudoku, the solver made 17% more
  propagations per conflict. On Clique, a propagation took 11% longer. The
  learned clauses touched more decision levels in both families, so they were
  weaker.
- **Nearly all of the gain in total time is Sudoku.** Without it, the total is
  2,123 s with the option off and 2,141 s with it on.
- **Clique got slower**, by 13% and 16% in the two checks.
- **How it was decided.** The mark says to remove the option. The owner kept it
  on 2026-12-31, because the total time went down. The owner said during the
  measurement, after the first numbers, that the 5% alone would not decide.

### Every variable, as in CaDiCaL (#951, tried, dropped)

Our target phases hold the values of the variables in the longest assignment
only. For any other variable, a decision takes its last value, which keeps
changing. CaDiCaL saves the last value of every variable when the longest
assignment grows, and a variable that never had a value keeps its initial phase.
This was built as the temporary CDCL option `target_all` (commit `76183f0`) and
dropped: the total time went up, not down.

Measured on 2027-01-01: Linux cloud container with 4 cores, CPython 3.13.18,
nothing else running, limit 120 s, target phases on, `target_all` on against off
with `scripts/compare_solvers.py --option target_all --run-all`. This is the
first of the two checks. The script's own verdict uses another mark, so the
total of the check was added up from its rows. The brackets hold the 95%
interval:

| Family | Conflicts | Time, off | Time, on |
|---|---:|---:|---:|
| Random 3-SAT, 200 variables (SAT) | -10.6% [-35.0, +23.0] | 86 s | 79 s |
| Random 3-SAT, 150 variables (UNSAT) | -0.1% [-3.8, +3.7] | 22 s | 22 s |
| Flat graph colouring | +8.5% [-18.5, +44.4] | 13 s | 14 s |
| Logistics planning | -2.1% [-10.7, +7.3] | 5 s | 5 s |
| Sudoku 25x25 | +56.8% [+4.9, +134.2] | 191 s | 237 s |
| 3-colouring, 250 nodes | -0.3% [-7.6, +7.5] | 105 s | 103 s |
| Clique of 6, 40 nodes | +0.8% [-8.0, +10.5] | 530 s | 529 s |
| Hamiltonian path, 25 nodes | -4.2% [-30.1, +31.5] | 45 s | 59 s |
| All | | 995 s | 1,049 s |

No run reached the limit.

| Mark, set before the measurement | Result | |
|---|---|---|
| at least 10% less total time, in both checks | 5.4% more in the first check | missed |
| no family clearly worse in both checks | Sudoku was clearly worse in the first check | not decided |
| at most 10% more time on a large, easy formula | 1.91 s off and on (best of 5) | met, on a rebuilt formula (below) |

The first mark could no longer be met, so the run was stopped early in the
second check, after 915 of its 3,520 runs. By then, 17 of the 60 pairs of
satisfiable random 3-SAT were done: -24% conflicts [-61, +48], and 12 s against
15 s. PyPy was not measured in this run.

- **Sudoku is the main reason.** Its extra conflicts cost 47 of the 54 seconds.
  Without Sudoku, the total is 805 s off and 812 s on (+0.9%), so the other
  families show no gain either.
- **Hamiltonian path cost 15 more seconds**, and satisfiable random 3-SAT won 6
  back. On Hamiltonian path, the solver needed 16% more conflicts in total, and
  each took 15% longer. The -4.2% in the table is the mean of the pairs, where a
  short run counts as much as a long one.
- **The extra code is not the reason.** Over all families, the time per conflict
  stayed the same (+0.0%). The new version copied only the variables assigned
  since the last copy, or all of them when that was less work.
- **A screen on other shuffles was mixed.** It compares the conflicts alone, on
  PyPy, with 60 pairs per family and the shuffle seeds from 9000 on. It gave
  -28% [-54, +13] on Hamiltonian path, -17% [-32, +2] on Sudoku, -9% [-18, +1]
  on Clique, -9% [-31, +20] on flat graph colouring, -4% [-13, +6] on logistics
  planning, +1% [-3, +5] on unsatisfiable random 3-SAT, +12% [-4, +31] on
  3-colouring and +21% [-8, +58] on satisfiable random 3-SAT. Each interval
  includes zero. The first check did not confirm the gain on Sudoku: its
  interval there lies wholly above zero.
- **The large, easy formula** has 8,000 separate groups of three variables, each
  with the clauses (-a or -b or c) and (-a or -b or -c). Its longest assignment
  grows at each of its 8,000 conflicts. The formula of SOLT-6 above was not kept
  and took 3.6 s, so the two may differ.

## Rephasing (SOLT-7, #885, tried, dropped)

With rephasing, CDCL now and then restarts and replaces the saved phase of
every variable, and it forgets the target phases. The first time is after 1,000
conflicts, and each wait is 1,000 conflicts longer than the one before. The
steps are those of CaDiCaL 1.9.5 without its local search and its two search
modes: opposite of the initial phase, best, opposite of the saved phase, best, random, best, initial
phase, best. This was built as the CDCL option `rephase` (commit `024dc7b`) and
dropped: the search needed more conflicts, not fewer.

Measured on 2026-12-31: Linux cloud container with 4 cores, CPython 3.13.18,
nothing else running, limit 120 s, target phases on, `rephase` on against off
with `scripts/compare_solvers.py --option rephase`. This is the first of the
two checks. The brackets hold the 95% interval:

| Family | Conflicts | Time, off | Time, on |
|---|---:|---:|---:|
| Random 3-SAT, 200 variables (SAT) | +12.0% [-12.1, +42.8] | 76 s | 87 s |
| Random 3-SAT, 150 variables (UNSAT) | +1.9% [0.0, +3.7] | 20 s | 20 s |
| Flat graph colouring | -0.2% [-3.4, +3.0] | 11 s | 11 s |
| Logistics planning | 0.0% [0.0, 0.0] | 4 s | 4 s |
| Sudoku 25x25 | +111.3% [+25.9, +254.7] | 184 s | 377 s |
| 3-colouring, 250 nodes | +2.6% [+0.9, +4.3] | 86 s | 95 s |
| Clique of 6, 40 nodes | +6.6% [+3.9, +9.3] | 449 s | 489 s |
| Hamiltonian path, 25 nodes | -0.7% [-10.1, +9.7] | 43 s | 35 s |
| All | | 873 s | 1,118 s |

No run reached the limit. The mark asks for at least 20% fewer conflicts on the
same family in both checks. No family showed that in the first check, so the
owner stopped the run in the second one, after 1,048 of its 3,520 runs. PyPy
was not measured in this run.

- **Four families were clearly worse in the first check:** unsatisfiable random
  3-SAT, Sudoku, 3-colouring and Clique. The second check did not get far
  enough to confirm them. It finished satisfiable random 3-SAT, with +9.0%
  conflicts [-13.9, +37.9] and 93 s against 76 s.
- **The extra code is not the reason.** The time per conflict stayed nearly the
  same (+0.7% in the first check).
- **Logistics planning says nothing here.** None of its runs reached 1,000
  conflicts, so rephasing never started. On flat graph colouring, 10 of 60 did.

**Closer to CaDiCaL.** The source of CaDiCaL 1.9.5 differs from this version in
two points. Its best assignment is the longest one since the last "best" step,
not of the whole run. It also remembers the last value of every variable, not
only of those in the longest assignment, for the best and for the target phases.
A screen compared these versions by their conflicts alone, on PyPy, with four
runs at the same time. Conflicts do not depend on the interpreter or the load:
25 of the recorded runs, repeated on PyPy, gave the same conflicts and
propagations. The screen used the first ten formulas of each family with the
shuffle seeds from 9000 on, which the mark run does not use: 60 pairs per
family, all against `rephase` off. The code of these versions was not kept; they
are commit `024dc7b` with the two points above:

| Family | Best of the whole run | Best since the last "best" step | The same, every variable in best | As in CaDiCaL |
|---|---:|---:|---:|---:|
| Random 3-SAT, 200 variables (SAT) | +26% [+1, +55] | +25% [+1, +55] | +22% [0, +48] | +34% [-5, +90] |
| Random 3-SAT, 150 variables (UNSAT) | +6% [+4, +8] | +6% [+4, +8] | +6% [+4, +8] | +5% [+1, +10] |
| Flat graph colouring | -1% [-8, +7] | -1% [-8, +7] | -1% [-8, +7] | -8% [-30, +20] |
| Logistics planning | 0% [0, 0] | 0% [0, 0] | 0% [0, 0] | -4% [-13, +6] |
| Sudoku 25x25 | +59% [+25, +103] | +51% [+21, +89] | +62% [+28, +105] | +26% [+0.4, +58] |
| 3-colouring, 250 nodes | 0% [-1, +2] | 0% [-1, +2] | +1% [-1, +2] | +15% [-2, +34] |
| Clique of 6, 40 nodes | +4% [+1, +8] | +4% [+1, +8] | +5% [+1, +8] | -3% [-14, +8] |
| Hamiltonian path, 25 nodes | -17% [-28, -5] | -17% [-28, -5] | -17% [-28, -4] | -30% [-56, +13] |

- **No version met the mark.** None has a family with at least 20% fewer
  conflicts and the whole interval below zero. Hamiltonian path came closest,
  with 17% fewer, but the first check above did not show that gain. On Sudoku
  and on unsatisfiable random 3-SAT, every version has its whole interval above
  zero.
- **The last column mixes two changes.** There, the target phases cover every
  variable too. That change later failed
  [its own mark run](#every-variable-as-in-cadical-951-tried-dropped). In this
  screen, that change alone, without rephasing, gave -17% [-32, +2] on
  Sudoku, -28% [-54, +13] on Hamiltonian path and +21% [-8, +58] on satisfiable
  random 3-SAT. Compared with it, rephasing as in CaDiCaL needed more
  conflicts on Sudoku (+52% [+22, +89]), Clique (+6% [+4, +9]), unsatisfiable
  random 3-SAT (+4% [+2, +6]) and 3-colouring (+2% [+1, +3]).
- **Why it helped inside CaDiCaL is not known.** There it gave 36% fewer
  conflicts on Sudoku, on only 12 puzzles. The solver around it differs too,
  for example in its clause cleanup.

## Learned-clause minimisation (SOLT-8, #886)

With the CDCL option `minimise_learned`, a learned clause loses each literal
that its other literals imply ([CDCL](../algorithms/cdcl.md#minimising-the-learned-clause)).
The option is on by default: it passed its mark.

Measured on 2027-01-01: Linux cloud container with 4 cores, CPython 3.13.18 and
PyPy 7.3.19 (Python 3.10.16), nothing else running, limit 120 s, target phases
on, commit `f033e8f`, `python scripts/compare_solvers.py --option minimise_learned`.
The two checks use other shuffles of the same formulas. The brackets hold the
95% interval. This is CPython, which decides:

| Family | Time, check 1 | Time, check 2 | Conflicts, check 1 | Conflicts, check 2 | Time of both checks, off | Time, on |
|---|---:|---:|---:|---:|---:|---:|
| Random 3-SAT, 200 variables (SAT) | +15% [-20, +65] | -23% [-45, +8] | +10% [-19, +49] | -22% [-41, +3] | 175 s | 159 s |
| Random 3-SAT, 150 variables (UNSAT) | -6% [-10, -1] | -5% [-9, -2] | -8% [-11, -5] | -7% [-10, -4] | 45 s | 42 s |
| Flat graph colouring | +1% [-22, +30] | -2% [-22, +24] | -4% [-23, +20] | -7% [-24, +14] | 30 s | 28 s |
| Logistics planning | +2% [-3, +7] | +2% [-2, +7] | 0% [-9, +10] | -1% [-8, +6] | 10 s | 10 s |
| Sudoku 25x25 | +49% [-4, +129] | -34% [-57, +2] | +36% [-16, +120] | -47% [-69, -8] | 510 s | 573 s |
| 3-colouring, 250 nodes | 0% [-12, +12] | -7% [-17, +5] | -5% [-15, +6] | -10% [-20, 0] | 199 s | 181 s |
| Clique of 6, 40 nodes | -25% [-36, -12] | -38% [-42, -33] | -16% [-25, -5] | -27% [-31, -22] | 996 s | 632 s |
| Hamiltonian path, 25 nodes | -1% [-28, +36] | -1% [-29, +37] | -12% [-35, +19] | -10% [-34, +25] | 93 s | 81 s |
| All | | | | | 2,057 s | 1,705 s |

No run reached the limit.

| Mark, set before the measurement | Result | |
|---|---|---|
| at least 10% less time on at least one family, with the whole interval below zero, in both checks | Clique: 25% and 38% less | met |
| no family clearly worse in both checks | none, in either check | met |

**A third set of shuffles.** Sudoku changed sides between the two checks, so a
screen (`--screen`) compared the conflicts on new shuffles. It has 60 pairs per
family, also for Sudoku, where a check has 20. It decides nothing:

| Family | Conflicts |
|---|---:|
| Random 3-SAT, 200 variables (SAT) | +14% [-17, +55] |
| Random 3-SAT, 150 variables (UNSAT) | -8% [-11, -5] |
| Flat graph colouring | -6% [-25, +18] |
| Logistics planning | +3% [-5, +11] |
| Sudoku 25x25 | +1% [-20, +27] |
| 3-colouring, 250 nodes | -7% [-13, -1] |
| Clique of 6, 40 nodes | -26% [-29, -22] |
| Hamiltonian path, 25 nodes | -24% [-46, +8] |

- **Nearly all of the gain in total time is Clique.** Without it, the total is
  1,061 s with the option off and 1,073 s with it on. The gain of Clique comes
  from its 108 UNSAT pairs (993 s off, 629 s on). Its 12 SAT pairs are short and
  took 3 s in total, off and on.
- **UNSAT random 3-SAT gains a little, each time.** Its conflicts went down by 7%
  to 8% in both checks and in the screen. Inside CaDiCaL, the plan had measured
  10% fewer there.
- **Sudoku shows no clear change.** The same puzzles were 49% slower in one check
  and 34% faster in the other. The solver stops at the first solution, so one
  other decision can make a run much shorter or longer. These numbers do not
  say that the option should be off for Sudoku.
- **Why Clique.** Its learned clauses are long, so there is much to remove. In one
  formula of each family, the average went from 93 to 79 literals on Clique, from
  119 to 92 on Hamiltonian path, from 10.5 to 7.7 on UNSAT random 3-SAT, and from
  40 to 39 on Sudoku. On Clique, a propagation also took 14% less time.
- **The cost of the check** was 4% to 6% of the run time on most of these formulas,
  1% on logistics planning and 11% on Hamiltonian path.
- **The worst case is a long chain of implications.** The check forgets its
  results after each conflict, and it has no limit. A made-up formula has a chain
  of 20,000 two-literal clauses (x1 implies x2, x2 implies x3, ...) and 1,000
  groups that each meet both ends of it. It took 9.4 s with the option on and
  2.5 s with it off, with 1,000 conflicts in both. No family above shows this.

**On PyPy the option gains nothing in total.** Each of the 1,760 runs made the
same conflicts as on CPython, so only the speed differs:

| Family | Time, off | Time, on |
|---|---:|---:|
| Random 3-SAT, 200 variables (SAT) | 91 s | 92 s |
| Random 3-SAT, 150 variables (UNSAT) | 47 s | 51 s |
| Flat graph colouring | 34 s | 39 s |
| Logistics planning | 33 s | 33 s |
| Sudoku 25x25 | 149 s | 168 s |
| 3-colouring, 250 nodes | 87 s | 94 s |
| Clique of 6, 40 nodes | 226 s | 185 s |
| Hamiltonian path, 25 nodes | 62 s | 65 s |
| All | 728 s | 728 s |

- **The time per conflict went up by 13% on PyPy, and down by 5% on CPython.** So
  Clique still gains (18% less time), but the families with a small gain in
  conflicts lose it. Three families got slower in both checks, with the whole
  interval above zero. These are the two checks:
  - flat graph colouring: +17% [+6, +29] and +16% [+5, +28];
  - 3-colouring: +13% [+8, +18] and +12% [+7, +17];
  - UNSAT random 3-SAT: +7% [+4, +10] and +9% [+5, +12].
- **It is not only a start-up cost.** On 3-SAT with 250 variables, a conflict took
  14% longer after 8,000 conflicts and after 30,000 (best of 3).
- **The check takes a larger part of a run there:** 11% on the UNSAT random 3-SAT
  formula, against 6% on CPython. A likely second reason, not measured, is that
  PyPy reads a literal much faster, so a shorter clause saves less.

## Reason bumping (SOLT-9, #887)

With the CDCL option `bump_reasons`, VSIDS also raises the scores of the
variables up to two steps behind the learned clause
([CDCL](../algorithms/cdcl.md#reason-bumping)). The option is off by default. It
took 22% less time in total on the comparison set, but N-Queens, which is not in
that set, got many times slower.

Measured on 2027-01-01: Linux cloud container with 4 cores, CPython 3.13.18 and
PyPy 7.3.19 (Python 3.10.16), nothing else running, limit 120 s, target phases
and `minimise_learned` on, commit `08cda90`,
`python scripts/compare_solvers.py --option bump_reasons`. The two checks use
other shuffles of the same formulas. The brackets hold the 95% interval. This is
CPython, which decides:

| Family | Conflicts, check 1 | Conflicts, check 2 | Time, check 1 | Time, check 2 | Time of both checks, off | Time, on |
|---|---:|---:|---:|---:|---:|---:|
| Random 3-SAT, 200 variables (SAT) | -4% [-27, +28] | -6% [-32, +30] | -2% [-30, +37] | -5% [-35, +40] | 187 s | 173 s |
| Random 3-SAT, 150 variables (UNSAT) | -7% [-10, -4] | -6% [-9, -3] | -6% [-10, -2] | -5% [-9, -1] | 47 s | 44 s |
| Flat graph colouring | +15% [-13, +53] | -5% [-25, +20] | +30% [-4, +76] | +2% [-21, +33] | 33 s | 36 s |
| Logistics planning | -6% [-16, +4] | -4% [-16, +9] | -4% [-10, +2] | 0% [-8, +7] | 12 s | 12 s |
| Sudoku 25x25 | -7% [-45, +57] | +14% [-50, +160] | -1% [-38, +59] | +32% [-35, +165] | 840 s, 2 timeouts | 743 s |
| 3-colouring, 250 nodes | -18% [-26, -8] | -15% [-27, -1] | -11% [-21, -1] | -9% [-21, +6] | 215 s | 172 s |
| Clique of 6, 40 nodes | -38% [-43, -33] | -31% [-38, -23] | -41% [-47, -35] | -34% [-41, -26] | 830 s | 490 s |
| Hamiltonian path, 25 nodes | -38% [-59, -6] | -59% [-72, -41] | -16% [-43, +25] | -38% [-56, -14] | 101 s | 94 s |
| All | | | | | 2,265 s | 1,764 s |

A timeout counts as 120 s in the times of both checks. The changes compare the
pairs where both runs finished.

| Mark, set before the measurement | Result | |
|---|---|---|
| at least 20% fewer conflicts on at least one family, with the whole interval below zero, in both checks | Clique: 38% and 31% fewer; Hamiltonian path: 38% and 59% fewer | met |
| no family clearly worse in both checks | none of the eight, in either check | met |
| at most 5% more time per conflict | 6.0% more | missed |

**N-Queens gets many times slower.** It is not in the comparison set, because its
formula has no random part, so the marks above do not see it. These runs used the
default pairwise encoding and the same commit. The conflicts are the lowest and
the highest of five orders of each formula (the original one and four shuffles).
A run stopped after 15,000 conflicts:

| Size | Conflicts, off | Conflicts, on | Time on CPython, off | Time, on |
|---|---:|---:|---:|---:|
| 20 | 106 to 172 | 1,080 to 1,730 | 0.06 s | 0.87 s |
| 30 | 111 to 236 | 1,762 to 4,865 | | |
| 40 | 107 to 234 | 3,452 to 9,320 | 0.24 s | 22.1 s |
| 50 | 107 to 547 | 4,266 to over 15,000 | | |
| 60 | 219 to 510 | 4,709 to over 15,000 | 0.95 s | 47.3 s |

All 25 pairs needed more conflicts with the option on. The times are one run each,
of the original order. Four milder versions were tried on N-Queens, and two of
them also on Clique. None was good at both:

| Version | N-Queens | Clique |
|---|---|---|
| one step back instead of two | as bad, or worse | not tried |
| only while a conflict takes at most 20 decisions on average | no change | not tried |
| no step back through a two-literal clause | nearly as fast as off | most of the gain is gone |
| only for learned clauses of at most 30 literals | nearly as fast as off | the gain is gone |

**A third set of shuffles.** Before the run, a screen (`--screen`) compared the
conflicts on other shuffles, with 60 pairs per family, also for Sudoku. It
decides nothing:

| Family | Conflicts |
|---|---:|
| Random 3-SAT, 200 variables (SAT) | -9% [-31, +20] |
| Random 3-SAT, 150 variables (UNSAT) | -7% [-10, -3] |
| Flat graph colouring | -5% [-26, +23] |
| Logistics planning | -9% [-19, +1] |
| Sudoku 25x25 | -40% [-53, -25] |
| 3-colouring, 250 nodes | -5% [-19, +11] |
| Clique of 6, 40 nodes | -35% [-39, -30] |
| Hamiltonian path, 25 nodes | -44% [-61, -19] |

- **How it was decided.** The mark says to remove the option. The owner first kept
  it on by default on 2027-01-01, because the total time went down by 22%. Then
  the review of the change found the loss on N-Queens, and the owner kept the
  option but switched it off by default. So it stays a choice for each problem.
- **The gain is not only Clique.** Without it, the total is 1,435 s with the
  option off and 1,274 s with it on.
- **Part of the extra time is the new code.** In a small test (three formulas of
  each family, at most 6,000 conflicts each), it took 2% to 7% of the run time,
  and 20% on Hamiltonian path. Nearly all of it is the raising of the scores: a
  version that read the reasons with less work saved about 1 point or less.
- **The worst case is long clauses with long reasons.** The work has no limit. A
  made-up formula with 300 reasons of 301 literals each took 8.2 s with the
  option on and 5.9 s with it off (one run each), with 1,000 conflicts in both.
- **Sudoku needs more pairs.** The checks have 20 pairs there and disagree. The
  screen has 60 and shows a gain. The luck of one run is large on most families
  with a solution ([thesis plan](../report/thesis-plan.md#luck-on-formulas-with-a-solution)).

**On PyPy the option saves 10% of the total time.** The searches are the same as
on CPython, apart from two Sudoku runs that finish only there:

| Family | Time, off | Time, on |
|---|---:|---:|
| Random 3-SAT, 200 variables (SAT) | 125 s | 131 s |
| Random 3-SAT, 150 variables (UNSAT) | 61 s | 65 s |
| Flat graph colouring | 46 s | 54 s |
| Logistics planning | 39 s | 39 s |
| Sudoku 25x25 | 251 s | 226 s |
| 3-colouring, 250 nodes | 123 s | 114 s |
| Clique of 6, 40 nodes | 253 s | 180 s |
| Hamiltonian path, 25 nodes | 82 s | 71 s |
| All | 979 s | 880 s |

The time per conflict went up by 18.7% there. So UNSAT random 3-SAT got slower
in both checks, by 8% ([+5, +11] and [+4, +12]), although it needed fewer
conflicts. Flat graph colouring took 22% and 11% more time there ([+7, +40] and
[-1, +24]). On PyPy, the option pays where it saves many conflicts.

## The plan's total gain (solver-optimisations, OPT-8)

The plan [solver-optimisations](../plans/done/solver-optimisations.md)
closed on 2026-12-18. Its kept tasks were OPT-2 (slots), OPT-3
(two-literal clauses), OPT-7 and OPT-10 (fewer copies of the formula) and
OPT-9 (the DPLL scan). OPT-1, OPT-5 and OPT-12 were dropped, and OPT-6
profiled DPLL and WalkSAT.

Measured on 2026-12-18: Linux cloud container with 4 cores, CPython
3.13.18, `scripts/solver_timings.py` with a 300 s limit, nothing else
running. It ran once at commit `b1a21ab` (before the plan's first commit)
and once at `main` (`e77c7b9`). Both runs used the script of `main`, which
prints the propagations:

| Instance | Solver | Before | After | Propagations per second, before -> after |
|---|---|---:|---:|---:|
| 3-SAT n=150 ratio 4.26 | CDCL | 0.02 s | 0.02 s | 304,236 -> 333,017 |
| 3-SAT n=200 ratio 4.26 | CDCL | 3.89 s | 4.44 s | 168,774 -> 147,722 |
| 3-SAT n=250 ratio 4.26 (UNSAT) | CDCL | 53.11 s | 57.29 s | 107,889 -> 100,016 |
| 3-SAT n=120 ratio 5.5 (UNSAT) | CDCL | 0.02 s | 0.02 s | 320,527 -> 321,413 |
| Sudoku 16x16, 40% givens | CDCL | 0.35 s | 0.27 s | 15,252 -> 20,082 |
| Sudoku 25x25, 40% givens | CDCL | 29.54 s | 18.39 s | 107,828 -> 173,179 |
| 40-Queens | CDCL | 0.35 s | 0.27 s | 42,924 -> 55,818 |
| 60-Queens | CDCL | 1.92 s | 0.67 s | 21,804 -> 63,063 |
| 3-coloring G(60, d=4.5) (UNSAT) | CDCL | 0.01 s | 0.01 s | 314,224 -> 461,651 |
| 3-SAT n=100, CDCL DLIS | CDCL | 0.02 s | 0.01 s | 49,075 -> 64,270 |
| 3-SAT n=100 | DPLL | 0.16 s | 0.12 s | 410,963 -> 580,420 |
| 25-Queens | DPLL | 2.60 s | 1.40 s | 92,186 -> 170,450 |

The conflicts and the propagations are the same before and after on every
case, so the plan did not change these searches. OPT-3 can change the
search on other formulas ([Two-literal clauses](#two-literal-clauses-opt-3-151)).

- The structured formulas gained the most: Sudoku 25x25 is 38% faster,
  60-Queens 65% and 25-Queens with DPLL 46%. Their two-literal clauses no
  longer have watches (OPT-3), and DPLL skips satisfied clauses (OPT-9).
- Random 3-SAT has no two-literal clauses, so it gains nothing. The table
  shows it 8-14% slower, but run-to-run spread explains that. The two cases
  ran again, before and after taking turns, on the same day: n=200 took
  4.40-4.65 s before and 3.68-4.52 s after (three runs each), n=250 took
  55.38 s and 60.69 s before, 51.67 s and 54.17 s after.
- Memory: OPT-2, OPT-7 and OPT-3 took the peak of a CDCL solve of 110-Queens
  from 1,080 MB to 640 MB, 41% lower ([Memory](#memory) has each step). In the solver
  child, OPT-10 lowers the peak further. CDCL kept the literal lists of the
  two-literal clauses during the search until #545 freed them
  ([Memory](#memory)).

### A wider comparison

The same two commits ran 29 cases: the 12 above, more sizes, the other
problems (graph colouring, Hamiltonian path, clique, independent set) and
WalkSAT and ProbSAT as a control, which the plan did not change. Each run
had a fresh process, 120 s limit (300 s for 3-SAT n=250), nothing else
running, `WIZSAT_MAX_CLAUSES=3000000` for 110-Queens. Before and after took
turns, case by case. Measured on 2026-12-18, the same machine as above.

Memory is the peak (`VmHWM`) of that process, which also builds the
formula, so the formula itself is part of every peak; "after building"
is the peak just before the solve. Two "after" columns:

- **Solve job:** `run_solver()` with the caller keeping its formula, as a
  solve job on CPython does.
- **Solver child:** `run_solver(..., hand_over=True)`, as the solver child
  does since OPT-10 (a PyPy job, or a benchmark with **Measure memory** on).
  Before the plan, the child held the formula twice, so its "before" is the
  same as the solve job's.

"Change" is after against before: a negative number is faster or smaller.

#### Time and search

| Instance | Solver | Clauses | Status | Before | After | Change | Conflicts before / after | Propagations or flips, same? |
|---|---|---:|---|---:|---:|---:|---:|---|
| 3-SAT n=150 r=4.26 | CDCL | 639 | SAT | 0.02 s | 0.02 s | -20% | 169 | yes |
| 3-SAT n=200 r=4.26 | CDCL | 852 | SAT | 4.50 s | 3.83 s | -15% | 13,417 | yes |
| 3-SAT n=250 r=4.26 (UNSAT) | CDCL | 1,065 | UNSAT | 55.81 s | 51.06 s | -9% | 101,834 | yes |
| 3-SAT n=120 r=5.5 | CDCL | 660 | UNSAT | 0.02 s | 0.02 s | +10% | 172 | yes |
| Sudoku 16x16 40% | CDCL | 123,238 | SAT | 0.43 s | 0.27 s | -37% | 16 | yes |
| Sudoku 25x25 40% | CDCL | 750,875 | SAT | 28.40 s | 19.07 s | -33% | 40,804 | yes |
| 40-Queens | CDCL | 103,520 | SAT | 0.28 s | 0.17 s | -39% | 220 | yes |
| 60-Queens | CDCL | 352,880 | SAT | 1.26 s | 0.63 s | -50% | 409 | yes |
| 3-coloring G(60,d=4.5) | CDCL | 645 | UNSAT | 0.01 s | 0.00 s | -19% | 33 | yes |
| 3-SAT n=100, DLIS | CDCL | 426 | SAT | 0.01 s | 0.01 s | +12% | 25 | yes |
| 3-SAT n=100 | DPLL | 426 | SAT | 0.12 s | 0.10 s | -23% | 2,549 | yes |
| 25-Queens | DPLL | 24,825 | SAT | 1.87 s | 1.30 s | -31% | 7,255 | yes |
| Sudoku 9x9 (example) | CDCL | 11,775 | SAT | 0.02 s | 0.02 s | -33% | 0 | yes |
| Sudoku 25x25 30% seed 2 | CDCL | 750,813 | SAT | 7.74 s | 4.52 s | -42% | 7,719 | yes |
| 80-Queens | CDCL | 840,640 | SAT | 3.11 s | 1.32 s | -58% | 400 | yes |
| 110-Queens | CDCL | 2,194,280 | SAT | 7.61 s | 3.45 s | -55% | 409 | yes |
| 3-SAT n=300 planted | CDCL | 1,278 | SAT | 0.26 s | 0.26 s | -2% | 1,340 | yes |
| 3-SAT n=200 r=4.0 | CDCL | 800 | SAT | 0.25 s | 0.28 s | +12% | 1,490 | yes |
| 4-coloring G(150,d=6) | CDCL | 2,850 | SAT | 0.01 s | 0.01 s | -43% | 0 | yes |
| 3-coloring G(100,d=4.6) | CDCL | 1,090 | UNSAT | 0.03 s | 0.02 s | -38% | 129 | yes |
| Hamiltonian path G(14,d=4) | CDCL | 4,214 | SAT | 0.01 s | 0.01 s | -30% | 42 | yes |
| Clique k=6 G(40,d=12) | CDCL | 21,486 | UNSAT | 7.25 s | 5.95 s | -18% | 6,518 | yes |
| Independent set k=22 G(60,d=3) | CDCL | 96,382 | SAT | 0.17 s | 0.09 s | -50% | 0 | yes |
| 30-Queens | DPLL | 43,240 | TIMEOUT | 120.00 s | 120.00 s | 0% | 336,436 / 541,607 | no (12,431,280 / 19,665,742) |
| Sudoku 9x9 (example) | DPLL | 11,775 | SAT | 0.01 s | 0.01 s | -3% | 0 | yes |
| 3-SAT n=400 r=4.2 | WalkSAT | 1,680 | UNKNOWN | 3.34 s | 3.29 s | -2% | - | yes |
| 3-SAT n=400 r=4.2 | ProbSAT | 1,680 | UNKNOWN | 3.10 s | 3.26 s | +5% | - | yes |
| 100-Queens | WalkSAT | 1,646,800 | SAT | 4.30 s | 4.94 s | +15% | - | no (5,467 / 11,622) |

#### Memory, MiB

| Instance | Solver | Literals | After building the formula | Peak before | Peak after (solve job) | Change | Peak after (solver child, hand-over) | Change |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 3-SAT n=150 r=4.26 | CDCL | 1,917 | 19.8 | 19.6 | 19.8 | +1% | 17.9 | -8% |
| 3-SAT n=200 r=4.26 | CDCL | 2,556 | 17.7 | 21.7 | 21.3 | -2% | 21.2 | -2% |
| 3-SAT n=250 r=4.26 (UNSAT) | CDCL | 3,195 | 17.9 | 27.9 | 27.1 | -3% | 26.9 | -4% |
| 3-SAT n=120 r=5.5 | CDCL | 1,980 | 17.7 | 18.0 | 17.9 | 0% | 17.8 | -1% |
| Sudoku 16x16 40% | CDCL | 249,958 | 35.9 | 111.0 | 108.2 | -3% | 97.7 | -12% |
| Sudoku 25x25 40% | CDCL | 1,515,875 | 127.6 | 439.4 | 317.4 | -28% | 254.0 | -42% |
| 40-Queens | CDCL | 208,560 | 33.2 | 68.5 | 47.6 | -30% | 38.8 | -43% |
| 60-Queens | CDCL | 709,240 | 69.9 | 187.8 | 116.8 | -38% | 87.4 | -53% |
| 3-coloring G(60,d=4.5) | CDCL | 1,350 | 17.7 | 18.1 | 18.0 | -1% | 17.9 | -1% |
| 3-SAT n=100, DLIS | CDCL | 1,278 | 17.7 | 17.9 | 17.8 | 0% | 17.8 | -1% |
| 3-SAT n=100 | DPLL | 1,278 | 17.7 | 17.9 | 17.8 | 0% | - | - |
| 25-Queens | DPLL | 50,225 | 21.3 | 25.9 | 26.1 | 0% | - | - |
| Sudoku 9x9 (example) | CDCL | 24,087 | 19.3 | 24.1 | 22.7 | -6% | 21.8 | -9% |
| Sudoku 25x25 30% seed 2 | CDCL | 1,515,813 | 127.8 | 433.7 | 312.4 | -28% | 249.0 | -43% |
| 80-Queens | CDCL | 1,687,520 | 141.2 | 419.9 | 246.5 | -41% | 175.7 | -58% |
| 110-Queens | CDCL | 4,400,440 | 339.0 | 1,079.9 | 640.2 | -41% | 455.2 | -58% |
| 3-SAT n=300 planted | CDCL | 3,834 | 18.0 | 19.2 | 19.0 | -1% | 18.7 | -2% |
| 3-SAT n=200 r=4.0 | CDCL | 2,400 | 17.8 | 18.8 | 18.7 | -1% | 18.6 | -1% |
| 4-coloring G(150,d=6) | CDCL | 6,000 | 18.1 | 19.4 | 19.0 | -2% | 18.8 | -4% |
| 3-coloring G(100,d=4.6) | CDCL | 2,280 | 17.8 | 18.5 | 18.2 | -1% | 18.1 | -2% |
| Hamiltonian path G(14,d=4) | CDCL | 8,764 | 18.2 | 20.0 | 19.3 | -3% | 19.0 | -5% |
| Clique k=6 G(40,d=12) | CDCL | 43,200 | 20.9 | 33.4 | 28.8 | -14% | 26.9 | -19% |
| Independent set k=22 G(60,d=3) | CDCL | 194,040 | 31.9 | 63.7 | 44.7 | -30% | 36.7 | -42% |
| 30-Queens | DPLL | 87,320 | 24.4 | 32.1 | 32.1 | 0% | - | - |
| Sudoku 9x9 (example) | DPLL | 24,087 | 19.3 | 22.8 | 22.7 | 0% | - | - |
| 3-SAT n=400 r=4.2 | WalkSAT | 5,040 | 17.9 | 18.5 | 18.5 | 0% | - | - |
| 3-SAT n=400 r=4.2 | ProbSAT | 5,040 | 18.0 | 18.6 | 18.6 | 0% | - | - |
| 100-Queens | WalkSAT | 3,303,400 | 259.0 | 722.3 | 722.1 | 0% | - | - |

- The conflicts and the propagations are the same before and after on
  every case that finished, so no search changed.
- The formulas with many two-literal clauses gained the most, in time and
  memory: N-Queens, Sudoku, independent set and clique. 110-Queens took
  7.61 s and 1,080 MiB before, 3.45 s and 640 MiB after, and 455 MiB in the
  solver child.
- Random 3-SAT and the small graph formulas have no or few two-literal
  clauses: their time moved within the run-to-run spread (-15% to +12%), and
  their memory is mostly the interpreter (about 18 MiB).
- 30-Queens with DPLL timed out both times, but did 61% more conflicts in
  the same 120 s (OPT-9).
- WalkSAT and ProbSAT have no seed by default, so their flips differ from
  run to run on the same code (60-Queens, WalkSAT, two runs on `main`:
  2,043 and 2,784 flips). Their times and memory did not change.
- These runs are from before #545: CDCL still kept the literal lists of the
  two-literal clauses, so its peaks were higher than they are now.

## Ideas for later

- A benchmark of the clause encodings on large instances (`amo_encoding`,
  `set_encoding`). It shows whether the compact encodings shrink the solve
  time. [Comparing encodings](benchmarking.md#comparing-encodings) tells how
  to set it up.
- Clause weighting for local search (as in SAPS or PAWS), which helps on
  structured formulas: issue #414.
