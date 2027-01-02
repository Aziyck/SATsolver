# CDCL: Conflict-Driven Clause Learning

CDCL is the algorithm inside every modern complete SAT solver. It is
[DPLL](dpll.md) with three additions: when it hits a conflict it **learns a
clause** that explains it, it **backjumps** straight to the decision that
mattered, and it **chooses decisions** using what recent conflicts taught it.

This page follows `solvers/cdcl.py` from top to bottom. The section names
match the comments in the code.

Related notes: [DPLL](dpll.md), [WalkSAT](walksat.md),
[encodings](encodings.md), [solver performance](../guide/performance.md).

## CNF in one paragraph

A formula is a list of clauses; a clause is a list of literals; literal `x`
means "variable x is true" and `-x` means "x is false":

```python
[[1, -2], [2, 3], [-1]]      # (x1 or not x2) and (x2 or x3) and (not x1)
```

A clause is satisfied when one of its literals is true; the formula when all
clauses are.

All solvers use `solvers/formula.py` to remove zeros, repeated literals and
tautological clauses before search. The helper keeps the input order of the
surviving clauses and literals, collects all variables for the model, and
flags empty clauses. CDCL returns UNSAT for an empty clause and takes the
largest variable number from the sorted list when it allocates its arrays.

CDCL keeps the cleaned clauses from this helper as its input clauses, so the
caller's list is not needed once they are read. With the option `hand_over`,
CDCL lets go of each of the caller's clauses as it reads it and leaves the
list empty, so the formula is held once during the search. The solver child
(`sat_core/solver_process.py`) uses it: nothing there reads the formula
again. Every other caller gets its list back unchanged
([performance](../guide/performance.md#memory), OPT-10).

Each solver calls `search_starts()` between its setup and its search, which
turns Python's garbage collector on again
([performance](../guide/performance.md#the-garbage-collector-and-big-formulas), F14).

The same module parses the options all three solvers read: `positive_int`
and `flag` (a boolean option may be `true`, `1`, `yes`, `on` or `enabled`,
in any letter case), `make_rng` (a seeded `random.Random` unless the seed is
`None` or empty), `log_settings` (mode, progress interval, debug line limit)
and `DebugLog`, which prints at most the debug-line limit in debug mode.

## The main loop

```text
add every clause; assign the unit clauses
loop:
    conflict = propagate()                      # unit propagation
    if conflict:
        if no decision is open:  return UNSAT
        learned, level = analyse(conflict)      # First UIP, then minimised
        add learned clause
        backjump to level; assign learned[0]    # the clause is unit there
        maybe clean up learned clauses
        maybe restart
    else:
        var = next decision variable            # VSIDS heap by default
        if none left:  return SAT
        open a new decision level; assign var = target, saved or initial phase
```

Everything below explains one line of this loop.

In the code, `_read_options()` parses the search options (branching,
phase, restarts, clause cleanup) before the loop starts. `cdcl()` itself
reads the seed and the log settings. The nested function `on_conflict()`
holds the conflict branch, and it runs once per conflict. The parts that
run on every propagation step (`propagate`, `enqueue`, the heap) stay
closures inside `cdcl()`, because a class would add an attribute lookup to
each step.

## What the solver keeps in memory

| Name | Indexed by | Holds |
|---|---|---|
| `assignment` | variable | `True`, `False` or `None` |
| `val` | literal | `TRUE`, `FALSE` or `UNASSIGNED` for every literal, so "is this literal false?" is one list lookup |
| `levels` | variable | the decision level at which it was assigned |
| `reasons` | variable | the clause that forced it (`None` for a decision); for an input clause of two literals, its other literal |
| `trail` | time | every assigned literal, in order |
| `trail_lim` | level | where each decision level starts on the trail |
| `watches` | literal | the clauses currently watching that literal |
| `binary_watches` | literal | for each input clause of two literals that contains it, the other literal |
| `activity` | variable | VSIDS score |
| `heap` | rank | unassigned variables ordered by activity |
| `saved_phase` | variable | the last value the variable had |
| `target_phase` | variable | its value in the longest assignment without a conflict so far (`None` outside it) |

Literals are stored at index `max_var + literal`, so one list covers
`-max_var .. max_var`.

These lists are indexed by variable number. The encoders use sparse,
readable numbers, and a DIMACS file can name one variable 10,000,000, so
`cdcl()` first renumbers the variables 1..n in the same order when the
largest number is above the number of literals (`array_numbering` in
`solvers/formula.py`). Below that, the copy would cost more than the
longer arrays, so the numbers are kept. The search is the same either way,
because each heuristic breaks ties in the same order. The model and the
debug lines use the original numbers. DPLL does the same; WalkSAT always
renumbers.

**Decision levels.** Level 0 holds facts that follow from the formula alone
(unit clauses and what they force). Each decision opens a new level, and every
assignment it forces belongs to that level. The trail plus `trail_lim` let
the solver undo whole levels at once.

## Unit propagation with two watched literals

A clause is *unit* when every literal but one is false; the last one must
then be true. Checking every clause after every assignment would be far too
slow, so each clause **watches two of its literals**: `lits[0]` and
`lits[1]`. As long as both watched literals are not false, the clause cannot
be unit or conflicting, whatever happens to the others, so it can be ignored.

When literal `x` becomes true, `-x` becomes false, and `propagate()` visits
only the clauses in `watches[-x]`. For each one:

1. Swap so that the false literal is `lits[1]`.
2. If `lits[0]` is true, the clause is satisfied: keep watching, move on.
3. Look through `lits[2:]` for a literal that is not false. If there is one,
   swap it into position 1 and move the clause to that literal's watch list.
4. Otherwise every literal except `lits[0]` is false:
   - `lits[0]` unassigned: the clause is **unit**; assign `lits[0]` with this
     clause as its reason;
   - `lits[0]` false: **conflict**; return the clause.

Example: clause `(-1 or 2 or 3)` watches `-1` and `2`. Assigning `x1 = True`
makes `-1` false; the clause finds `3` not false and watches `3` instead.
If `x3` is also false, `2` is forced true.

Backtracking does not touch the watches at all: unassigning literals can
only make watched literals "not false" again, which keeps every clause
valid. This is why watched literals are much cheaper than DPLL's counters on
large formulas.

### Blocker literals (not used)

MiniSat adds one more step before step 1. Each entry of a watch list keeps
the clause and one other literal of that clause, the **blocker**. When the
blocker is true, the clause is satisfied, and propagation skips the entry
without opening the clause. In C, opening a clause often reads memory that
is not in the cache, so the skip saves real time.

A blocker can be any literal of its clause. MiniSat sets it to the other
watched literal and does not update it when that watch moves. A blocker that
is out of date is still safe: if it is true, the clause is still satisfied.
But it can skip a clause that `lits[0]` would not skip, or fail to skip one
that `lits[0]` would skip. So the watches move differently, and the
decisions and conflicts change.

This solver has no blockers. Step 2 above opens the clause and tests
`lits[0]`, which is the same test with an up-to-date blocker. Two versions
were measured, and both were dropped:

- **Up-to-date blocker** (OPT-1, [#149](https://github.com/Aziyck/SATsolver/issues/149),
  dropped): each move also updated the blocker in the other watch's entry,
  so the search stayed the same. The extra write cost as much as the skips
  saved. The numbers are in
  [Solver performance](../guide/performance.md#blocker-literals-opt-1-tried-dropped).
- **Out-of-date blocker, as in MiniSat** (OPT-12,
  [#527](https://github.com/Aziyck/SATsolver/issues/527), dropped): no extra
  write, but the search changes. As a solver option, it skipped half of the
  watch visits, but propagations per second went down by 5%. The numbers are in
  [Solver performance](../guide/performance.md#out-of-date-blockers-opt-12-tried-dropped).

## Two-literal clauses

Most clauses of the "at most one" encodings have two literals: N-Queens at
n=110 has 2,194,280 clauses, nearly all of them pairs. A clause `(a or b)`
needs no watch to move: when `a` becomes false, `b` is forced. So `cdcl()`
keeps each input clause of two literals only in `binary_watches`: `b` in
the list of `a`, and `a` in the list of `b`. Such a clause has no `Clause`
object and no literal list of its own.

For each false literal, `propagate()` visits its two-literal clauses first,
then the clauses in `watches`. A forced literal records the other, false
literal as its reason, an `int` instead of a clause. Conflict analysis reads
that one literal, because the forced literal itself is the one it resolves
away. A two-literal conflict is returned as the pair of its literals.

Learned clauses of two literals stay `Clause` objects in `watches`, so the
clean-up and the learned-clause statistics treat them as before.

The cleaned literal list of each input pair is freed as soon as the setup
loop has read it, so during the search a pair exists only as these two list
entries ([performance](../guide/performance.md#memory)).

This can change the search (OPT-3, #151). Implications are found in a
different order than when the pairs sat in `watches` with the other
clauses, so a conflict can be reached along a different path. On the
encodings of the app the conflict counts did not change, but on 18 of 300
random formulas of two- and three-literal clauses they did. So a benchmark
from before this change may not match one made after it
([performance](../guide/performance.md#two-literal-clauses-opt-3-151)).

## Conflict analysis: the First UIP

A conflict is a clause whose literals are all false. Some of those
assignments were decisions, most were forced. CDCL walks the **implication
graph** backwards: it replaces a forced literal by the reason clause that
forced it (a resolution step), and stops as soon as exactly one literal of
the current decision level remains. That literal is the **first unique
implication point** (UIP): one assignment at this level that by itself,
together with older assignments, leads to the conflict.

Example. Clauses:

```text
c1 = (-1 or 2)       c2 = (-1 or 3)      c3 = (-2 or -3 or 4)
c4 = (-4 or 5)       c5 = (-4 or -5 or -6)
```

Suppose the solver decided `x6 = True` at level 1 and `x1 = True` at level 2.
Propagation at level 2 gives `x2` (from c1), `x3` (c2), `x4` (c3), `x5` (c4),
and then c5 has every literal false: a conflict.

| Step | Clause | Level-2 literals in it |
|---|---|---|
| start | c5 = `(-4 or -5 or -6)` | `-4`, `-5` (two) |
| resolve with c4, the reason for `x5` | `(-4 or -6)` | `-4` (one: stop) |

The learned clause is `(-4 or -6)`: "x4 and x6 cannot both be true". Its
only level-2 literal is `-4`, the asserting literal.

### Minimising the learned clause

A learned clause can hold a literal that its other literals already imply.
With the option *Minimise learned clauses* on (the default), the solver
removes each such literal before it stores the clause, as MiniSat does.

Example. Clauses:

```text
c1 = (-1 or 5)            c2 = (-5 or 2)
c3 = (-3 or -1 or 4)      c4 = (-3 or -2 or -4)
```

The solver decides `x1 = True` at level 1; c1 and c2 force `x5` and `x2`. It
decides `x3 = True` at level 2; c3 forces `x4`, and c4 is a conflict. The
analysis learns `(-3 or -2 or -1)`. But `x2` is true only because of `x5`, and
`x5` only because of `x1`. So "x1 is true" already says that `x2` is true, and
`-2` adds nothing. The solver stores `(-3 or -1)`.

The check (`implied()`) follows the reasons of a literal back through the
implication graph. The literal goes when every path ends in a literal of the
clause or in a value of level 0. It stays when a path reaches a decision, or a
level that the clause does not have. Two rules keep the check cheap:

- The result for each variable on the way is kept for the rest of the conflict,
  so no variable is followed twice.
- A literal that is the only one of its level in the clause always stays, so it
  is not checked. The asserting literal is one of them.

Because of the second rule, the clause keeps all its levels: its LBD and the
level of the backjump do not change.

No clause is deleted here, and a shorter clause is stronger: it rules out more
assignments. Still, the run is not always shorter:

- **Less work.** A shorter clause is quicker to read and forces values sooner.
  This shows most on UNSAT formulas, where the solver must rule out everything.
- **Another path.** Other clauses lead to other decisions. On a satisfiable
  formula, the solver stops at the first solution, so luck can outweigh the
  saved work.

On CPython, the option took 37% less time in total on Clique, 6% less on UNSAT
random 3-SAT, and 17% less on the whole comparison set. On PyPy, it gained
nothing in total: Clique got faster, and most other families got slower. The
numbers are in
[Solver performance](../guide/performance.md#learned-clause-minimisation-solt-8-886).

## Backjumping

The learned clause is stored as `[asserting literal, highest-level other
literal, the rest...]`, here `[-4, -6]`. The solver jumps back to the highest
level among the *other* literals (level 1, where `x6` was decided). There,
`-6` is still false and `x4` is unassigned, so the learned clause is unit and
forces `x4 = False` immediately.

Two details make this work:

- Level 2 is skipped entirely, even though the conflict happened there. With
  more levels in between, all of them would be skipped too. This is
  *non-chronological* backtracking.
- The other watched literal is the one with the **highest level**. Then the
  clause keeps a correct watch if the solver later backtracks between the
  levels of its literals; with any other choice a later propagation could be
  missed.

The learned clause is permanent (unless clean-up removes it), so this
particular mistake is never made again in any part of the search.

## Choosing decisions: VSIDS and the heap

Every variable has an **activity** score, starting at its number of
occurrences. Each variable that takes part in a conflict analysis gets
`activity += increment`, and after every conflict the increment grows by
5% (`var_decay = 0.95`). Recent conflicts therefore weigh more than old ones
(this is VSIDS, from the Chaff solver). The next decision is the unassigned
variable with the highest activity.

Finding that variable by scanning all variables costs O(n) per decision. The
solver keeps the variables in a **binary max-heap** ordered by activity
instead (`heap_up`, `heap_down`, `heap_pop`): a decision pops the top
(O(log n)), a bump moves one variable up (O(log n)), and backtracking puts
unassigned variables back. The heap is lazy, as in MiniSat: assigned
variables may stay inside and are skipped when popped. When scores grow past
1e100 they are all scaled down by the same factor, which keeps the order.

### Reason bumping

The conflict analysis stops at the first UIP, so the variables that led to the
learned clause get nothing. With the option *Reason bumping* on (it is off by
default), `raise_reasons()` raises their scores too, as CaDiCaL does. It goes up to two
steps back from the learned clause, after the clause is minimised:

1. for each literal of the clause, the other literals of its reason;
2. the other literals of the reasons of those.

Example. The solver decides `x50 = True`, and each value forces the next one:

```text
x50 (decision) -> x9 -> x7 -> x5 -> x1 -> x20 -> conflict
```

The analysis learns `(-20)`. Without the option, only the variables from `x20`
to the conflict go up. With it, `x1` (one step behind `x20`) and `x5` (two
steps) go up as well. `x7`, `x9` and `x50` are further back and stay as they
are. The next decisions then go closer to the cause of the conflict.

- Each variable goes up once for each conflict, also when the analysis raised it
  already or several reasons contain it.
- A decision has no reason, so nothing is behind it. Values of level 0 are left
  out, because they never change.
- The work is done once per conflict, never in propagation.
- The option works only with VSIDS. The other heuristics do not read this score,
  and the app hides the option there.

**Switch it on for Clique, and leave it off for N-Queens.** On CPython, the option
took 41% less time in total on Clique, 20% less on 3-colouring, and 22% less on
the whole comparison set. On PyPy, it took 10% less time in total, and UNSAT
random 3-SAT got 8% slower. On CPython, 40-Queens needed 22 seconds instead of
0.2. That is why the option is off by default. The numbers are in
[Solver performance](../guide/performance.md#reason-bumping-solt-9-887).

Other branching options (for comparisons):

| Option | Rule | Cost per decision |
|---|---|---|
| VSIDS (default) | highest activity | O(log n), heap |
| Most frequent | most occurrences in the input (static) | O(log n), same heap with a fixed score |
| MOMS | most occurrences in the shortest unresolved clauses | scans every clause |
| DLIS | the literal that satisfies most unresolved clauses (also picks the value) | scans every clause |
| Random | a random unassigned variable (reproducible with a seed) | scans the variables |

MOMS and DLIS are classic DPLL-era heuristics. They look at the whole formula
at every decision, which is why they become slow on large instances; that
cost is part of what a comparison with VSIDS shows.

## Phases and phase saving

The value tried for a decision:

1. if the heuristic chose one (DLIS), that one;
2. otherwise, with *Target phases* on, the **target phase**: the value the
   variable had in the longest assignment without a conflict of this run;
3. otherwise the **saved phase**: the value the variable had the last time
   it was assigned;
4. for a variable never assigned, the **initial phase** option: *Positive
   first* (default), *Negative first*, *Polarity based* (the sign it has
   most often in the formula) or *Random*.

*Positive first* suits the app's encoders, where a positive literal is a
constructive choice (place a queen, give node v color c). Phase saving makes
the solver return to the part of the search space it was in before a
backjump or restart, instead of starting over.

### Target phases

Phase saving remembers the *last* value of each variable. Target phases
remember the values of the *longest* assignment that the run reached without
a conflict, which is where it came closest to a solution. The option is on by
default (*Target phases*, advanced). CaDiCaL has the same technique, but it
remembers the last value of the other variables too. That rule was tried here
and dropped
([numbers](../guide/performance.md#every-variable-as-in-cadical-951-tried-dropped)).

Example. A formula has 50 variables:

1. The solver gives 40 of them a value before it meets a conflict, with
   `x7 = True`. These 40 values become the target phases.
2. After a backjump, a learned clause forces `x7 = False`. The saved phase of
   `x7` is now `False`. The next conflict comes after 25 variables, so the
   target phases stay.
3. A restart frees `x7`, and the solver decides it again. Phase saving alone
   would try `False`. With target phases the solver tries `True`, and so it
   goes back towards the 40.
4. `x9` was not among the 40, so it has no target phase. The solver tries its
   saved phase.

An assignment of 41 variables without a conflict would replace all the target
phases. One with 40 would not.

At a conflict, every level below the current one was propagated without a
conflict. So `on_conflict()` compares the length of that part of the trail
with the longest one so far, and copies its values when it is longer. It
copies only the part after the first literal that differs from the last copy
(`target_shared`), so a trail that grows a little at each conflict stays cheap
on a large formula. Propagation does no extra work.

The option has no effect with *Random* as the initial phase or with DLIS,
because there the value is chosen in another way. The app hides it then.

Target phases help most where a solution exists but is hard to reach. On
CPython, the option took 65% less time on Sudoku 25x25, 35% less on satisfiable
random 3-SAT, and 36% less in total. Clique took 14% more time. On PyPy, the
option took 45% less time in total, and Clique took 7% more time. Switch the
option off to compare on Clique. The numbers are in
[Solver performance](../guide/performance.md#target-phases-solt-6-884).

CaDiCaL also replaces the saved phases now and then (**rephasing**). This was
measured here and dropped, because the search needed more conflicts:
[Solver performance](../guide/performance.md#rephasing-solt-7-885-tried-dropped).

## Restarts (Luby schedule)

A restart undoes every decision (back to level 0) but keeps the learned
clauses, the activities, and the target and saved phases. It lets the solver abandon a
bad early decision that backjumping would never revisit. With phase saving
it costs little, because the solver quickly rebuilds most of the old
assignment.

By default restarts follow the **Luby sequence** times 100 conflicts:

```text
restart after 100, 100, 200, 100, 100, 200, 400, 100, 100, 200, ... conflicts
```

Mostly short runs, with longer ones mixed in so hard proofs can still finish.
Options: turn restarts off, use a *Fixed* interval instead, or change the
unit (`restart_interval`).

## Cleaning up learned clauses

Every conflict adds a clause. Without clean-up the database grows
without bound, and every clause has to be visited by propagation, so the
solver gets slower and slower. The solver therefore deletes weak learned
clauses periodically, as Glucose does:

- **When**: after 2,000 conflicts, then after 2,300 more, 2,600 more, ...
  (each wait is 300 longer).
- **What is kept**: clauses that are currently the reason of an assignment
  (deleting those would break the implication graph), binary clauses, and
  **glue clauses** with LBD at most 2.
- **What is deleted**: half of the others, worst first: highest LBD, then
  longest, then least recently used.

**LBD** (literal block distance) is the number of different decision levels
among a clause's literals when it was learned. Low LBD means the clause
links few levels, and such clauses tend to keep propagating.

```text
literal levels 8, 8, 5, 2   ->   LBD 3
```

Deleted clauses are only flagged. `propagate()` drops a flagged clause from
a watch list the next time it meets it, so no watch list is ever rebuilt.

Options: switch the clean-up off, or set a *learned clause limit*; when the
learned database grows past it, it is cut to half of the limit.

## Stopping: cancel, skip and timeouts

The solver asks the cancel token whether to stop every 2,048 propagation
steps (`CHECK_EVERY`). Asking on every step used to cost about a third of the
run time; every 2,048 steps still means well under a millisecond between
checks. While the solver prepares
the formula, it asks every 2,048 clauses or variables. The answer can be `CANCELLED` (Stop), `SKIPPED` (Skip in a
benchmark) or `TIMEOUT`.

## Statistics

| Name | Meaning |
|---|---|
| decisions | variables chosen by the branching heuristic |
| conflicts | all-false clauses found (each produces one learned clause) |
| propagations | literals forced by unit clauses |
| learned_clauses | clauses learned in total |
| active_learned_clauses | learned clauses still in the database at the end |
| deleted_learned_clauses | learned clauses removed by clean-up |
| reductions | number of clean-ups |
| avg_lbd | average LBD of the learned clauses still kept |
| restarts | restarts performed |
| peak_stored_literals | most literals kept in clauses at once: the input clauses (after repeated literals and tautologies are dropped) plus the learned clauses kept at that moment |

`peak_stored_literals` is the solver's own memory measure: it does not depend
on Python, the interpreter or the machine, so it compares algorithms where
peak memory cannot. It changes only where a learned clause is added (after
conflict analysis) or deleted (in a clean-up), never in propagation, so it
costs nothing measurable. A deleted clause counts as gone at the clean-up,
although propagation drops it from its watch lists only when it next meets
it. A run without conflicts reports the input count, the same number DPLL and
WalkSAT report for the formula.

## Options

| In the app | `options` key | Default |
|---|---|---|
| Branching heuristic | `branching` | `VSIDS` |
| Initial phase | `initial_phase` | `Positive first` |
| Target phases (advanced) | `target_phases` | on |
| Restarts | `restarts` | on |
| Restart schedule (advanced) | `restart_strategy` | `luby` |
| Restart interval (advanced) | `restart_interval` | 100 conflicts |
| Clean up learned clauses (advanced) | `clause_deletion` | on |
| Learned clause limit (advanced) | `learned_clause_limit` | automatic |
| Minimise learned clauses (advanced) | `minimise_learned` | on |
| Reason bumping (advanced) | `bump_reasons` | off |
| Random seed (advanced) | `random_seed` | random |

The registry (`sat_core/solver_registry.py`) turns the app's options into
these keys.

## How to run it from Python

```python
from solvers.cdcl import cdcl
from sat_core.dimacs import load_dimacs

clauses = load_dimacs("input/examples/graph_coloring/gc_n10_p10_k2.cnf")
solution, stats = cdcl(clauses, return_stats=True)
print(stats["status"], stats["conflicts"])

# The same solver without restarts or clean-up, for comparison:
cdcl(clauses, return_stats=True, options={"restarts": False, "clause_deletion": False})
```

To see a solver work step by step in the app, solve a small formula with
*Log detail* set to *Debug*, open the job's full page, and read the log; the
[interactive CDCL visualisation](../visualisations/cdcl/index.html) shows the
implication graph on a small example.

Checks: `python -m unittest tests.test_cdcl tests.test_solver_agreement`
(the second compares twelve CDCL configurations and DPLL with brute force on
400 random formulas), and `python scripts/benchmark_cdcl.py` for a quick run
of every solver.
