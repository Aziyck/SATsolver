# CNF features

Every encoded instance, in a Solve job, an encode job or a benchmark case,
gets a **CNF hash** and a fixed set of cheap structural measures of its
formula, the **CNF features**. They are computed once, right after encoding
and before any solver runs, and stored once per distinct formula
([ADR 0011](../adr/0011-cnf-features-are-stored-once-per-formula.md)). This
page defines every field: what it counts, how, its unit and range, and why
it is worth having in a statistical analysis of solver performance.

The code is `sat_core/cnf_features.py`. Its catalogue, `CNF_FEATURE_SPECS`,
holds each field's key, label, unit, type, group and a one-line meaning; the Solve
page and the benchmark run drawer read labels, units and hover texts from
it. The type is `text`, `integer`, `number` or `boolean`, the four types of the
export's data dictionary: a `number` is a float even when its value is whole.
The browser formats a value by it, and the export reads it for `dictionary.json`.
`tests/test_cnf_features.py` checks that each computed value has the type of its
spec, and that this page has one entry per
catalogue key and works every field out by hand on small formulas.

Related notes: [encodings](encodings.md), [CDCL](cdcl.md),
[Benchmarking](../guide/benchmarking.md), [API](../guide/api.md)
(`GET /api/cnf-features/{sha256}`), the
[plan](../plans/done/cnf-features.md) that introduced them.

## Conventions

- `n` is the number of distinct variables that occur in some clause, `m`
  the number of clauses, `L` the number of literal occurrences.
- A **literal occurrence** is one literal in one clause. Nothing is
  normalised for the counting fields: a clause `(1 1 2)` has length 3 and
  contributes two occurrences of `1`. Duplicate clauses, tautologies such as
  `(1 -1)` and empty clauses are all kept and counted.
- The **Structure** fields read a clause by what it means instead: as the
  set of its literals, so `(1 1)` is a unit clause and `(1 1 2)` is binary.
- A field that cannot be computed (a share of zero clauses, the mean over no
  variables) is `null`, never 0. The empty formula (no clauses) is the main
  case: its counts are 0 and its shares, means and ratios `null`.
- Shares are in [0, 1]. "Population" standard deviation divides by the
  number of values, not by one less.
- Variables are those that occur. A DIMACS header may declare more; they
  are not counted (`cnf_max_variable` shows gaps in the numbering).

## The CNF hash

`cnf_sha256` is the SHA-256 of the formula's **canonical DIMACS text**
([ADR 0009](../adr/0009-cnf-hash-is-sha256-of-canonical-dimacs.md)),
written by `canonical_dimacs_lines` in `sat_core/dimacs.py`:

- each clause's literals sorted by variable, the negative literal before
  the positive one;
- the clauses sorted as integer sequences;
- the header `p cnf <largest variable> <clause count>`;
- one clause per line, literals separated by one space, ending in ` 0`, an
  empty clause as the line `0`; lines end in `\n`, ASCII, no comments.

Nothing else is normalised: duplicate clauses, duplicate literals and
tautologies stay, and variables are not renumbered. So the same clauses in
any order give the same hash, and changing one literal changes it. Two
formulas that differ only by a renaming of variables get different hashes;
detecting that is as hard as graph isomorphism and is not attempted. The
text is built from a sorted copy: the clauses the solvers receive, and their
order, are untouched.

## Version and errors

Every feature object also carries two bookkeeping keys, outside the
catalogue:

- `version`: an integer, now 1. It is raised whenever a field is added,
  removed or redefined, the hash rule included, so rows computed under
  different definitions can be told apart. A benchmark job records the
  version it computed as `cnf_features_version` in its result.
- `error`: `null`, or the message when the computation failed (for example
  `MemoryError: ...`) or was stopped by a cancel. Then every other field,
  `cnf_sha256` included, is `null`. A failure never changes a run: the
  solver runs exactly as without features.

## Identity

### `cnf_sha256`

**CNF hash.** The SHA-256 of the canonical DIMACS text, as 64 lowercase
hexadecimal characters (rule above). No unit.

Type: text.

Why: it is the join key between runs and formulas. Runs of the same formula
across solvers, repeats and benchmarks share it, so an analysis can group by
formula, and `sha256sum` of an exported CNF file equals the hash in its rows.

## Size

### `cnf_variables`

**Variables.** `n`, the number of distinct variables that occur in at least
one clause. Unit: variables. Range: integer, 0 or more.

Type: integer.

Why: the basic size of the search space (2^n assignments). Equal to the
row's `variables`.

### `cnf_max_variable`

**Largest variable.** The largest variable number used, 0 for a formula
without literals. No unit. Range: integer, at least `cnf_variables`.

Type: integer.

Why: when it is above `cnf_variables`, the numbering has gaps. Solvers that
size their arrays by it (CDCL does) pay memory for unused numbers, and it is
the number in the canonical header.

### `cnf_clauses`

**Clauses.** `m`, the number of clauses, duplicates and empty clauses
included. Unit: clauses. Range: integer, 0 or more.

Type: integer.

Why: the second size measure; propagation cost grows with it. Equal to the
row's `clauses`.

### `cnf_literals`

**Literal occurrences.** `L`, the total length of all clauses. Unit:
literals. Range: integer, 0 or more.

Type: integer.

Why: the size of the formula as a solver stores it; memory and the cost of
one pass over the clauses are proportional to it.

### `cnf_clause_variable_ratio`

**Clauses per variable.** `m / n`; `null` when `n` is 0. Unit:
clauses/variable. Range: 0 or more.

Type: number.

Why: the classic predictor of hardness for random formulas. For uniform
random 3-SAT, formulas are almost always satisfiable well below about 4.27
and almost always unsatisfiable above it, and the hardest instances sit near
that point [1, 2].

## Clause lengths

The length of a clause is its number of literal occurrences (duplicates
count). The shares below divide by `m` and are `null` for the empty formula.

### `cnf_clause_length_min`

**Shortest clause.** The fewest literals in a clause; 0 when an empty clause
is present. Unit: literals. Range: integer, 0 or more; `null` when `m` is 0.

Type: integer.

Why: 0 means the formula is trivially UNSAT; 1 means unit clauses that
propagation acts on at once.

### `cnf_clause_length_mean`

**Mean clause length.** `L / m`. Unit: literals. Range: 0 or more; `null`
when `m` is 0.

Type: number.

Why: separates mostly binary encodings (cheap propagation) from formulas of
long clauses (weak propagation, large learned clauses).

### `cnf_clause_length_max`

**Longest clause.** The most literals in a clause. Unit: literals. Range:
integer, 0 or more; `null` when `m` is 0.

Type: integer.

Why: one very long clause (an "at least one of" over many variables) is a
typical mark of an encoding, and it costs every pass that scans clauses.

### `cnf_unit_share`

**Unit clauses.** Clauses with exactly one literal, divided by `m`. Unit:
fraction. Range: [0, 1]; `null` when `m` is 0.

Type: number.

Why: unit clauses fix variables before any decision (see
`cnf_root_units`); fixed givens of a puzzle show up here. Part of the
clause-length features of SATzilla [3, 4].

### `cnf_binary_share`

**Binary clauses.** Clauses with exactly two literals, divided by `m`. Unit:
fraction. Range: [0, 1]; `null` when `m` is 0.

Type: number.

Why: 2-SAT is solvable in linear time [5], and binary clauses drive most of
the propagation in structured formulas (the "at most one" constraints of
Sudoku, N-Queens and colouring encodings) [3].

### `cnf_ternary_share`

**Ternary clauses.** Clauses with exactly three literals, divided by `m`.
Unit: fraction. Range: [0, 1]; `null` when `m` is 0.

Type: number.

Why: 1 for random 3-SAT; any other value says the formula is not a plain
3-CNF [3].

### `cnf_horn_share`

**Horn clauses.** Clauses with at most one positive literal, divided by `m`.
An empty clause and a clause of negative literals only are Horn. Unit:
fraction. Range: [0, 1]; `null` when `m` is 0.

Type: number.

Why: a formula of Horn clauses only is solvable in linear time by unit
propagation [6]; a high share hints that propagation will do much of the
work. One of the SATzilla features [3, 4].

## Polarity

For a variable `v`, `p(v)` is the number of occurrences of the literal `v`
and `q(v)` of `-v`.

### `cnf_positive_share`

**Positive literals.** Positive literal occurrences divided by `L`. Unit:
fraction. Range: [0, 1]; `null` when `L` is 0.

Type: number.

Why: a strong skew towards one sign makes "set everything false" (or true)
a good first guess, which decision heuristics and phase saving exploit. The
counterpart of SATzilla's positive/negative ratio [3].

### `cnf_pure_variables`

**Pure variables.** Variables with `p(v) = 0` or `q(v) = 0`, that is,
occurring with one sign only. Unit: variables. Range: integer, 0 to `n`.

Type: integer.

Why: a pure literal can be set true without losing any model, which removes
all its clauses (the pure literal rule of DPLL [7]).

### `cnf_pure_fixpoint_variables`

**Pure variables after elimination.** Set every pure literal true and
remove the clauses that contain it. That can make further literals pure;
repeat until no literal is pure. The field is the number of variables that
no longer occur in any remaining clause, whichever way they lost their
clauses. Unit: variables. Range: integer, from `cnf_pure_variables` to `n`.

Type: integer.

Why: measures how far the cheapest simplification alone shrinks the
formula. Equal to `n`, with no empty clause, means pure literal elimination
alone satisfies the formula.

### `cnf_polarity_balance_mean`

**Polarity balance, mean.** For each variable, its balance
`min(p, q) / max(p, q)`: 1 when both signs occur equally often, 0 when the
variable is pure. The field is the mean over the `n` variables. Unit: ratio.
Range: [0, 1]; `null` when `n` is 0.

Type: number.

Why: balanced variables give a decision heuristic no hint which value to
try, and random formulas are balanced while encodings usually are not. A
variable-level version of SATzilla's balance features [3].

### `cnf_polarity_balance_std`

**Polarity balance, std.** Population standard deviation of the
per-variable balance. Unit: ratio. Range: [0, 0.5]; `null` when `n` is 0.

Type: number.

Why: tells a formula of uniformly balanced variables from one that mixes
balanced and one-sided variables with the same mean.

### `cnf_polarity_balance_min`

**Polarity balance, min.** The lowest per-variable balance. Unit: ratio.
Range: [0, 1]; `null` when `n` is 0.

Type: number.

Why: 0 exactly when some variable is pure.

### `cnf_polarity_balance_max`

**Polarity balance, max.** The highest per-variable balance. Unit: ratio.
Range: [0, 1]; `null` when `n` is 0.

Type: number.

Why: below 1, no variable occurs equally often in both signs.

## Variable degree

The degree of a variable is `p(v) + q(v)`, the number of its literal
occurrences in either sign (duplicates inside a clause count). It is the
variable's degree in the variable-clause graph when no clause repeats a
literal.

### `cnf_degree_mean`

**Variable degree, mean.** `L / n`. Unit: occurrences. Range: at least 1;
`null` when `n` is 0.

Type: number.

Why: how many clauses a decision on a typical variable touches. For random
k-SAT it is `k * m / n` [3].

### `cnf_degree_std`

**Variable degree, std.** Population standard deviation of the degrees.
Unit: occurrences. Range: 0 or more; `null` when `n` is 0.

Type: number.

Why: near 0 for random formulas, where all variables look alike; large when
a few variables appear everywhere [3].

### `cnf_degree_max`

**Variable degree, max.** The highest degree. Unit: occurrences. Range:
integer, 1 or more; `null` when `n` is 0.

Type: integer.

Why: a variable in a large share of the clauses is a natural first
decision, and a hub that heuristics such as VSIDS find quickly.

### `cnf_degree_gini`

**Variable degree, Gini.** The Gini coefficient [8] of the degrees. With
the degrees sorted ascending, `x_1 <= ... <= x_n`, summing to `L`:

```text
G = (2 * sum(i * x_i for i = 1..n) - (n + 1) * L) / (n * L)
```

Unit: ratio. Range: [0, 1 - 1/n]: 0 when every variable has the same
degree, towards 1 when a few variables carry most occurrences; `null` when
`n` is 0.

Type: number.

Why: one scale-free number for how uneven the degrees are. Industrial
formulas have heavy-tailed (power-law-like) degree distributions, random
ones do not, and solvers behave differently on the two [9].

## Structure

### `cnf_components`

**Connected components.** The connected components of the variable graph,
in which two variables are joined when some clause holds both. Unit:
components. Range: integer, 0 to `n`.

Type: integer.

Why: separate components are independent subproblems; the formula is
satisfiable exactly when each of them is. More than 1 usually means a
generator glued unrelated parts, or a variable occurs only in unit clauses.

### `cnf_largest_component_share`

**Largest component.** Variables in the largest component divided by `n`.
Unit: fraction. Range: (0, 1]; `null` when `n` is 0.

Type: number.

Why: 1 means one connected problem. A small share means the solver works
on many small problems, which a solver that does not split the formula
handles less well than their sizes suggest.

### `cnf_root_units`

**Variables fixed by unit propagation.** Run unit propagation with no
decisions: every unit clause sets its literal true, which may turn other
clauses into units, until nothing changes. The field is the number of
variables it fixes, the unit clauses' own variables included; 0 when there
is no unit clause; `null` when propagation meets a conflict (which variables
were fixed before the conflict depends on clause order, and the features
must not). Unit: variables. Range: integer, 0 to `n`, or `null`.

Type: integer.

Why: these variables are decided before the search starts; `n` minus this
count is the part left for search. A cheap version of SATzilla's
unit-propagation probing [3, 4].

### `cnf_root_conflict`

**Conflict by unit propagation.** `true` when unit propagation with no
decisions falsifies a clause, including when the formula contains an empty
clause or two opposite unit clauses. No unit. Range: `true` or `false`
(`null` only with `error`).

Type: boolean.

Why: `true` proves the formula UNSAT without search; every complete solver
answers at once. `false` proves nothing.

### `cnf_implication_sccs`

**Implication classes.** Build the binary implication graph: each binary
clause `(a b)` gives the edges `-a -> b` and `-b -> a`. Its strongly
connected components [10] of two or more literals are classes of literals
that imply each other, so they take the same value in every model. The
graph is symmetric under negating every literal, so each such component has
a mirror image (its literals negated); a component and its mirror count
once. Unit: classes. Range: integer, 0 or more.

Type: integer.

Why: each class can be replaced by one literal without changing
satisfiability, which preprocessors do (equivalent literal substitution
[11]). A class that holds both `x` and `-x` (its own mirror image) proves
the binary clauses, and so the formula, UNSAT [5].

### `cnf_equivalent_variables`

**Equivalent variables.** Variables that lie in an implication class
together with a different variable: each is equal to that variable, or to
its negation, in every model. Unit: variables. Range: integer, 0 to `n`.

Type: integer.

Why: counts the variables that equivalent literal substitution would
remove, so the formula's effective size is smaller by up to this many [11].
Encodings with channelling constraints score high; random formulas near 0.

## Random 3-SAT

### `cnf_threshold_ratio`

**Distance to the 3-SAT threshold.** `cnf_clause_variable_ratio / 4.267`
for an instance of the Random 3-SAT problem (`random_3sat`), `null` for
every other problem. 4.267 is the satisfiability threshold of uniform random
3-SAT predicted by statistical physics [2]. Unit: ratio. Range: 0 or more,
or `null`.

Type: number.

Why: puts formulas of different sizes on one axis where 1 is the
phase transition: below it formulas are mostly satisfiable and easy, near
it hardest, above it mostly unsatisfiable [1].

**Only meaningful for uniform random 3-SAT.** The field is computed for
every mode of the Random 3-SAT problem, but the threshold applies to the
uniform mode only. Planted SAT formulas are satisfiable by construction at
any ratio, and forced UNSAT formulas contain an unsatisfiable core, so for
them the satisfiability and hardness curves are shifted and 1 is not the
transition. Compare their values only within the same mode.

## Regularity

### `cnf_compression_ratio`

**Compression ratio.** The zlib-compressed size of the canonical DIMACS
text divided by its size, at zlib level 1 (chosen for speed; values are
comparable only between formulas compressed at the same level).
Unit: ratio. Range: above 0, usually below 1 (a very short text can
compress to slightly more than its size).

Type: number.

Why: an informal, cheap measure of regularity: structured encodings repeat
the same clause patterns and compress well (low ratio), random formulas do
not. There is no standard reference for it as a SAT feature; treat it as an
exploratory variable.

## Bookkeeping

### `cnf_seconds`

**Time to compute.** Wall-clock seconds spent computing all the features of
this formula. Unit: s. Range: 0 or more.

Type: number.

Why: it shows what the features cost. It is never part of a run's `elapsed`
and never counts against a run's time limit. It is the one field that
differs between two computations of the same formula; it describes the
computation, not the formula.

## Not computed: Tier 2 features

These are well-known but costlier features, left out of version 1. Each
would be opt-in, computed once per distinct hash, with a time budget whose
overrun is recorded as skipped.

| Feature | What it tells |
|---|---|
| Clustering coefficient of the variable-incidence graph | local structure |
| Community structure: modularity Q and community count | the best-known structural predictor of CDCL difficulty on industrial formulas [12] |
| Treewidth upper bound (min-degree or min-fill heuristic) | tractability by decomposition |
| Failed-literal probing: share of failed literals | how strong propagation is |
| Probing runs: short CDCL and WalkSAT runs (conflicts per second, learned clause length, LBD, best unsatisfied count) | SATzilla-style hardness signals [3, 4] |

## References

1. D. Mitchell, B. Selman, H. Levesque. Hard and easy distributions of SAT
   problems. AAAI 1992.
2. M. Mezard, G. Parisi, R. Zecchina. Analytic and algorithmic solution of
   random satisfiability problems. Science 297, 2002.
3. E. Nudelman, K. Leyton-Brown, H. Hoos, A. Devkar, Y. Shoham.
   Understanding random SAT: beyond the clauses-to-variables ratio. CP 2004.
4. L. Xu, F. Hutter, H. Hoos, K. Leyton-Brown. SATzilla: portfolio-based
   algorithm selection for SAT. Journal of Artificial Intelligence Research
   32, 2008.
5. B. Aspvall, M. Plass, R. Tarjan. A linear-time algorithm for testing the
   truth of certain quantified boolean formulas. Information Processing
   Letters 8(3), 1979.
6. W. Dowling, J. Gallier. Linear-time algorithms for testing the
   satisfiability of propositional Horn formulae. Journal of Logic
   Programming 1(3), 1984.
7. M. Davis, G. Logemann, D. Loveland. A machine program for theorem
   proving. Communications of the ACM 5(7), 1962.
8. C. Gini. Variabilita e mutabilita. 1912.
9. C. Ansotegui, M. L. Bonet, J. Levy. On the structure of industrial SAT
   instances. CP 2009.
10. R. Tarjan. Depth-first search and linear graph algorithms. SIAM Journal
    on Computing 1(2), 1972.
11. R. Brafman. A simplifier for propositional formulas with many binary
    clauses. IJCAI 2001.
12. C. Ansotegui, J. Giraldez-Cru, J. Levy. The community structure of SAT
    formulas. SAT 2012.
