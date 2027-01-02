# WalkSAT and ProbSAT: local search

WalkSAT and ProbSAT are local-search SAT solvers. They do not explore a
search tree like DPLL and CDCL. They hold one complete assignment (every
variable has a value) and keep changing it, one variable at a time, until
every clause is true.

| | DPLL / CDCL | WalkSAT / ProbSAT |
|---|---|---|
| State | a partial assignment plus a trail of decisions | a complete assignment |
| One step | decide, propagate, backtrack on a conflict | flip one variable |
| Can prove SAT | yes | yes: a model is a proof |
| Can prove UNSAT | yes | no: the answer is `UNKNOWN` |
| Strong on | structured formulas (Sudoku, graphs), UNSAT | large satisfiable random formulas |

Both solvers live in `solvers/walksat.py`. They share all the bookkeeping and
differ only in how they pick the variable to flip. The version that mixed the
two ideas (ProbSAT with a noise option and a make/break weight) is archived in
`legacy/walksat_original.py`.

Both use the [shared input normalisation](cdcl.md#cnf-in-one-paragraph)
before assigning compact variable numbers. An empty clause ends the run with
UNKNOWN.
Its options, seed and debug-line limit are parsed by the
[shared option helpers](cdcl.md#cnf-in-one-paragraph).

## The loop

```text
for try in 1 .. max_tries:
    give every variable a random value
    repeat max_flips times:
        if no clause is false: return SAT (the assignment is the model)
        pick a false clause C at random
        pick a variable x of C          <- WalkSAT and ProbSAT differ here
        flip x
    if no clause is false: return SAT    (the last flip can find the model too)
return UNKNOWN
```

Flipping any variable of a false clause makes that clause true. The catch is
that the flip can make other clauses false. Picking the variable well is the
whole algorithm.

Each try restarts from a fresh random assignment. That is a jump to another
part of the search space, not a backtrack: nothing is learned between tries.

## Make and break

Two numbers describe what a flip of `x` would do:

- **break(x)**: clauses that are true now and would become false. These are
  the clauses where `x` gives the only true literal.
- **make(x)**: clauses that are false now and would become true.

Classic WalkSAT and ProbSAT look only at break. Every variable of the chosen
false clause makes at least that clause, so make says little. Break says how
much damage the flip does.

## WalkSAT (SKC)

This is the variant of Selman, Kautz and Cohen (1994), the one the literature
calls WalkSAT:

1. If some variable of `C` has break 0, flip it. This is a **free move**: it
   fixes `C` and breaks nothing. With several, pick one at random.
2. Otherwise, with probability `noise`, flip a **random** variable of `C`.
3. Otherwise flip the variable with the **smallest break** (a greedy move;
   ties broken at random).

The noise is what gets the search out of local minima. A purely greedy search
keeps flipping the same few variables back and forth. The best noise on
random 3-SAT is about `0.567`, which is the default.

The stats count the three kinds of move: `free_flips`, `noise_flips` and
`greedy_flips`.

### Adaptive noise

With `adaptive_noise` on (the default since #969), WalkSAT starts from the configured noise and adjusts
it during the run. The rule is the one of Hoos (2002), with two changes. It
compares the number of false clauses with a stored number:

- **Progress:** as soon as fewer clauses are false, it lowers the noise by a
  tenth of its value: `noise = noise - 0.1 * noise`.
- **Stagnation:** after `stagnation_limit` flips without progress, it raises the
  noise by a fifth of the way to 1: `noise = noise + 0.2 * (1 - noise)`.

Progress and a rise both store the present number of false clauses as the new
number to compare with. So progress is not a new best of the run, which soon
becomes rare, and the noise can go below the configured value. Each try starts
again from the configured noise and compares with its own first assignment.

The two changes:

- **The first descent keeps the noise.** Until the first stagnation of a try,
  progress does not lower the noise. A large random formula makes thousands of
  steps of progress at the start of a try. They would take the noise to
  almost 0, and the try would end before it came back.
- **The limit also depends on the flips.** `stagnation_limit` is a sixth of the
  number of clauses, as in the paper, but at most `max_flips / 20`, and at least
  1. With the default flips, the second number decides from 300,000 clauses. A
  Sudoku 25x25 has 750,875: after a sixth of them, an eighth of the try would
  be gone before the first rise. A small `max_flips` also lowers the
  limit of a small formula: with 1,000 flips it is at most 50, and the noise
  then rises sooner than the paper says.

The constants are those of the original code. The paper prints the decrease as
`0.4 * noise`, but UBCSAT, a later solver of the same group, notes that this is
a misprint. `final_noise` reports where the noise ended. It is the value of
one moment, not the average of the run.

A structured formula often needs less noise than 0.567, and the option finds it
without a setting for each formula. With short tries of 100,000 flips, the fixed
noise was better on large random 3-SAT without a planted solution. With tries of
1,000,000 flips, adaptive noise solves those too
([measurements](../guide/performance.md#the-defaults-of-local-search-969)).
Turn the option off to run with one fixed noise.

## ProbSAT

ProbSAT (Balint and Schoening, 2012) drops the rules and the noise. It picks
**every** variable of `C` at random, with probability proportional to a
weight that falls steeply as break grows:

```text
P(x) = f(break(x)) / sum of f(break(y)) over the variables y of C

f(b) = (0.9 + b) ^ -cb     for clauses of length <= 3, cb = 2.06
f(b) = cb ^ -b             for longer clauses, cb = 3.0 (k=4), 3.7 (k=5),
                           5.1 (k=6), 5.4 or by the formula (k>=7)
```

`k` is the length of the longest clause in the formula. The constants are the
published defaults that the authors tuned on random k-SAT, except "by the formula".

**The `cb` of an encoded problem.** For k >= 7 the published value is 5.4. But the best
value for the problems of this app goes from about 3 to 20, so ProbSAT computes one (#980, a rule
of our own):

```text
                         2 * k
cb = -----------------------------------------------      at least 3, at most 20
     (1 + mixed short clauses) * (variables) ^ (1/6)
```

A mixed short clause has 2 or 3 literals and both signs, such as `(-x or y)`. The rule uses their number
for each variable. The reasons below are our explanation of what the measurements showed.

- **A longer clause raises `cb`.** ProbSAT picks one of `k` variables. With many bad
  ones to choose from, their weights add up, so each one must be smaller.
- **Mixed short clauses lower `cb`.** The compact encodings use them to tie each variable to helper
  variables. To move a queen, the search must first break some of these ties, and a greedy search does
  not. A `pairwise` encoding has none.
- **More variables lower `cb`**, but only a little: 64 times as many variables halve it.
  This part comes only from the measurements.
- **The exception:** when fewer than 90% of the clauses have exactly two literals, `cb` stays 5.4. The
  encodings of this app have 95% or more, also with *Implied clauses* on. Most planning and circuit
  formulas have fewer, and random 7-SAT, which the published value was tuned for, has none.
  **Elimination** makes some clauses longer, so a Sudoku gets 5.4 after that step.

| Formula | `k` | Variables | Mixed short clauses, for each variable | `cb` |
|---|---:|---:|---:|---:|
| Hamiltonian path, 25 nodes, `pairwise` | 25 | 625 | 0.0 | 17.1 |
| Sudoku 25x25, `pairwise` | 25 | 15,625 | 0.0 | 10 |
| The same after Basic simplifying | 13 | 2,783 | 0.0 | 6.9 |
| Sudoku 16x16, `pairwise` | 16 | 4,096 | 0.0 | 8.0 |
| 20-Queens, `pairwise` | 20 | 400 | 0.0 | 14.7 |
| 20-Queens, `sequential` | 20 | 1,878 | 1.5 | 4.5 |
| 20-Queens, `commander` | 20 | 1,042 | 1.8 | 4.5 |
| 20-Queens, `product` | 20 | 1,170 | 2.6 | 3.4 |
| 20-Queens, `binary` | 20 | 862 | 3.4 | 3.0 |

**Simplify first** changes these numbers, so the same problem can get another `cb` with
it. The rule gives one value for the whole formula, and it was chosen from a few
families: see the [measurements](../guide/performance.md#the-cb-of-probsat-follows-the-formula-980).

| break | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| f, 3-SAT (cb = 2.06) | 1.242 | 0.267 | 0.112 | 0.061 | 0.038 |
| f, 5-SAT (cb = 3.7) | 1.000 | 0.270 | 0.073 | 0.020 | 0.005 |

A variable with break 0 is about 4.6 times as likely as one with break 1
and 11 times as likely as one with break 2. Bad moves stay possible, which
is how ProbSAT escapes local minima without a separate noise parameter.

The advanced option **`cb`** overrides the constant. A higher cb is greedier,
because it punishes breaks harder. A lower cb is more random. Leave it blank
to use the defaults above. The stats report the `cb` and the `weight_function` at the
start of each try; only [adaptive cb](#adaptive-cb) changes the `cb` after that.

ProbSAT looks at the formula that it gets. With **Simplify first** and
**Elimination** on, that formula can have clauses that are longer than those of the
original. Then a 3-SAT formula gets the second function, `cb ^ -b`, and a `cb` that
you set becomes its base. Below 1 it would prefer the flips that break most
clauses. So check the `weight_function` in the stats when you set `cb` there.

### Adaptive cb

No fixed `cb` is best for every formula. With `adaptive_cb` on (the default is off),
ProbSAT tunes `cb` during the run. We found no published rule for this, so it uses
the rule of the [adaptive noise](#adaptive-noise), with the same meaning of progress
and the same quiet first descent:

- **Stagnation:** after `stagnation_limit` flips without progress, `cb` goes down, so
  the search is more random.
- **Progress:** as soon as fewer clauses are false, `cb` goes up, so the search is
  greedier.

The rule moves a randomness `r` between 0 and 1. Each try starts again at 0.5, which is the
configured `cb`:

```text
stagnation:  r = r + 0.04 * (1 - r)
progress:    r = r - 0.02 * r
cb           = start value * 4 ^ (1 - 2r)      from 4 times to a quarter of it
```

- **21 tables.** The weights of ProbSAT are a table for one `cb`. So `r` is rounded to
  one of 21 steps. The table of a step is made when the search first needs it, and
  kept: a table has one weight for each clause of the busiest variable.
- **The limit** is a 24th of the number of clauses, at most `max_flips / 20`, and at least 1.
- **Never below 1.** There `cb ^ -b` would prefer the flips that break most clauses. Only a
  `cb` that you set below 1 goes lower, to its own value.
- **Clauses of at most 3 literals keep the fixed `cb`.** No variant of the rule solved more
  there. The stats then show `adaptive_cb` as off.

`final_cb` reports where `cb` ended. See the
[measurements](../guide/performance.md#adaptive-cb-in-probsat-970).

### WalkSAT or ProbSAT?

On random 3-SAT the two are close; ProbSAT tends to win on very large random
instances near the threshold. On the structured encodings of this app,
the better one depends on the problem and the encoding. With the default settings, WalkSAT
solved a few more runs on Hamiltonian path with `pairwise`. ProbSAT solved as many or more with the other
encodings of Hamiltonian path, and more on N-Queens with `sequential`, and on Sudoku 25x25. See the numbers in
`docs/guide/performance.md` ([WalkSAT](../guide/performance.md#the-defaults-of-local-search-969),
[ProbSAT](../guide/performance.md#the-cb-of-probsat-follows-the-formula-980)).

## How a flip stays cheap

Recomputing break for every candidate on every flip would mean scanning
clauses again and again. The solver keeps it up to date instead. For every
clause `c`, `LocalSearchState` stores:

- `true_count[c]`: how many of its literals are true;
- `true_sum[c]`: the **sum of the variable numbers** of its true literals.

When `true_count[c] == 1`, `true_sum[c]` *is* the number of the one variable
that keeps `c` true. That variable is `c`'s **critical** variable: flipping it
would break `c`. So `breaks[v]` (the number of clauses where `v` is critical)
can be updated without looking at the other literals.

Flipping `x` touches only the clauses that contain `x`:

| Clause where `x`'s literal... | true_count goes | what changes |
|---|---|---|
| was true | 2 -> 1 | the remaining true variable (`true_sum`) becomes critical: its break +1 |
| was true | 1 -> 0 | `c` becomes false: add to the false list; `x` was critical: break(x) -1 |
| becomes true | 0 -> 1 | `c` becomes true: remove from the false list; `x` is now critical: break(x) +1 |
| becomes true | 1 -> 2 | the old critical variable (`true_sum - x`) is not alone any more: its break -1 |

Other counts (3 -> 2 and so on) change no break. The false clauses are kept
in a list with a position map, so picking a random false clause, adding one
and removing one are all O(1).

Two more details matter in Python:

- **Compact numbering.** The encoders use readable variable numbers
  (Sudoku's `10203` is "row 1, column 2, value 3"), so the highest number can be
  far above the variable count. The solver renumbers the variables 1..n for its
  arrays and maps the model back. Without this, saving a best assignment would
  copy a list sized by the highest number (over 90,000 entries for Sudoku)
  each time.
- **Cancel checks** every 1024 flips, not on every flip (see
  `docs/guide/performance.md`), and every 2048 clauses or variables while the solver
  prepares the formula or starts a try.

The result is about 120,000 to 300,000 flips per second, depending on clause
length and how many clauses each variable appears in.

## A worked example

Five clauses over four variables, starting from all variables false:

```text
C1 = (x1 or x2)        C4 = (not x2 or not x3)
C2 = (not x1 or x3)    C5 = (x3 or x4 or not x1)
C3 = (not x2 or not x4)
```

| Clause | true literals | true_count | true_sum | critical |
|---|---|---|---|---|
| C1 | none | 0 | 0 | false clause |
| C2 | not x1 | 1 | 1 | x1 |
| C3 | not x2, not x4 | 2 | 6 | - |
| C4 | not x2, not x3 | 2 | 5 | - |
| C5 | not x1 | 1 | 1 | x1 |

So break(x1) = 2 (C2 and C5), and break(x2) = break(x3) = break(x4) = 0. C1
is the only false clause, and its variables are x1 (break 2) and x2 (break 0).

- **WalkSAT**: x2 has break 0, a free move, so it flips x2 without looking at
  the noise.
- **ProbSAT**: weights f(2) = 0.112 and f(0) = 1.242, so it flips x2 with
  probability 1.242 / 1.354 = 92% and x1 with probability 8%.

Flipping x2 to true:

- C1: `x2` becomes true, count 0 -> 1. C1 is fixed and x2 is its critical
  variable: break(x2) = 1.
- C3: `not x2` becomes false, count 2 -> 1. `true_sum` drops from 6 to 4, so x4
  becomes critical: break(x4) = 1.
- C4: count 2 -> 1, `true_sum` 5 -> 3, so x3 becomes critical: break(x3) = 1.

No clause is false any more, so the assignment x1 = false, x2 = true,
x3 = false, x4 = false is a model. Only the three clauses that contain x2
were touched.

## Statuses and stopping

| Status | When |
|---|---|
| `SAT` | an assignment made every clause true (checked again by the app) |
| `UNKNOWN` | every try used all its flips (`termination_reason = budget_exhausted`) |
| `TIMEOUT` / `CANCELLED` | the time limit or the user stopped it |

`UNKNOWN` is never `UNSAT`. A run can still end as `UNSAT`: with **Simplify
first** on, simplifying can prove it before the search starts, and the log says
so. The default budget is 5 tries x 1,000,000 flips.
On an unsatisfiable formula, the solver spends the whole budget before it
says `UNKNOWN`. On the formulas that were measured, that took 3 to 21 seconds on
PyPy and 16 to 150 seconds on CPython
([times](../guide/performance.md#what-a-run-without-a-solution-costs)). In
benchmarks with UNSAT cases, a limit rule such as "cap WalkSAT at 1 s"
avoids that wait.

## Options

| Option | Solver | Default | Meaning |
|---|---|---|---|
| Max tries | both | 5 | random restarts |
| Max flips per try | both | 1,000,000 | flips before a try gives up |
| Noise | WalkSAT | 0.567 | probability of a random move when there is no free move |
| Adaptive noise | WalkSAT | on | tune the noise during the run |
| Break exponent cb (advanced) | ProbSAT | automatic | override the cb chosen from the formula |
| Adaptive cb | ProbSAT | off | tune cb during the run, for clauses of more than 3 literals |
| Random seed (advanced) | both | random | makes the run reproducible |

Every option has a reset button in the form once you change it. A job's
**Settings** tab shows the value each option had, its default, and what it
means.

## Statistics

| Stat | Meaning |
|---|---|
| `tries`, `flips` | tries started, flips over all tries |
| `best_unsatisfied` | fewest false clauses seen (0 when SAT) |
| `termination_reason` | `sat`, `budget_exhausted`, `timeout`, `cancelled`, `empty_clause` |
| `free_flips`, `noise_flips`, `greedy_flips` | WalkSAT's three kinds of move |
| `adaptive_noise`, `final_noise` | WalkSAT's noise control |
| `cb`, `weight_function` | ProbSAT's weight function at the start of each try |
| `adaptive_cb`, `final_cb` | whether ProbSAT tuned `cb`, and its last value |
| `stagnation_limit` | flips without progress before the adaptive noise or the adaptive `cb` makes the search more random |
| `flip_break_total`, `last_break` | sum of the break of every flip, and the last one |
| `peak_stored_literals` | literals of the formula after repeated literals and tautologies are dropped; local search learns nothing, so this is also its peak (compare CDCL's in [cdcl.md](cdcl.md#statistics)) |

The Python result also has `best_assignment` (the assignment with the fewest
false clauses), `restart_stats` (per try: best count, the flip where it was
reached, the final count) and `hard_clause_hits` (how often each clause was
picked). They are too large for the web stats table. A stopped run keeps
the best assignment and the hits of the tries it ran; a run stopped before
its first try has `best_assignment` None and no hits.

## Logs

- **Progress**: every `progress_interval` flips, a line with the try, the
  flips, the false clauses now and at best, the noise or `cb`, and the last break.
- **Debug**: every flip with its kind (`free`, `noise`, `greedy`, or the
  ProbSAT weight and its share of the clause total), and every change of the
  adaptive noise or the adaptive `cb`, capped at a few hundred lines in all. Debug output slows the
  solver down a lot.

## Python usage

```python
from solvers.walksat import walksat

clauses = [[1, 2], [-1, 3], [-2, -4], [-2, -3], [3, 4, -1]]
model, stats = walksat(
    clauses,
    return_stats=True,
    options={"selection_mode": "probsat", "random_seed": 7},
)
print(stats["status"], stats["flips"], model)
```

`options` takes `selection_mode` (`walksat` or `probsat`),
`max_tries`, `max_flips`, `noise`, `adaptive_noise`, `cb`, `adaptive_cb`, `random_seed`,
`mode` (`normal`, `periodic`, `debug`) and `progress_interval`. Through the app,
`sat_core.solver_registry.run_solver(clauses, "walksat", {...})` validates the
options first. It rejects options a solver does not have, such as `noise` for
ProbSAT.

## When to use them

- Large satisfiable random formulas: **Random 3-SAT** with **Planted SAT**
  and a few thousand variables. CDCL times out there, while WalkSAT and ProbSAT
  answer in well under a second.
- As a contrast in benchmarks: put them next to CDCL on the same cases and
  look at where each one wins.
- Not for UNSAT: with **Forced UNSAT** they can only return `UNKNOWN`.

## References

- B. Selman, H. Kautz, B. Cohen. *Noise strategies for improving local
  search.* AAAI 1994.
- H. H. Hoos. *An adaptive noise mechanism for WalkSAT.* AAAI 2002.
- A. Balint, U. Schoening. *Choosing probability distributions for stochastic
  local search and the role of make versus break.* SAT 2012.
