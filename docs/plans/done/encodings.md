# Plan: choosable encodings per problem

- **Written:** 2026-12-08
- **Status:** done (2026-12-09; ENC-1 to ENC-8, and #395)
- **Related:** [ADR 0014](../../adr/0014-an-encoding-is-an-option-of-its-problem.md)
  (an encoding is an option of its problem),
  [encodings](../../algorithms/encodings.md),
  [Adding a problem](../../guide/adding-a-problem.md),
  [Benchmarking](../../guide/benchmarking.md),
  [CNF features](cnf-features.md) (the CNF hash tells encodings apart)
- **Issues:** #379

Related future plans, separate from this one: a preprocessor that rewrites
any CNF before solving, and a pattern library that detects constraint shapes
in any CNF and adds the clauses they imply.

## Problem statement

Every problem has one fixed encoding. Each "at most one" group is written as
pairwise "not both" clauses, and Independent Set and Clique use k slots of n
nodes. The literature has other encodings with the same meaning and a
different clause shape: fewer clauses, helper variables, less symmetry. The
app cannot show whether these help the solvers, because a user cannot choose
them. The result needed: a user chooses the encoding of a problem in the form,
and a benchmark sweeps it like any other parameter. The rows then compare
encodings on the same instances, for every solver.

## Requirements

### MUST

1. Sudoku, N-Queens and Hamiltonian Path have a parameter field
   `amo_encoding` ("At-most-one encoding") with the choices `pairwise`,
   `sequential`, `commander`, `product` and `binary`. It applies to every
   at-most-one group of the problem: in Sudoku the cell, row, column and box
   groups; in N-Queens the rows, columns and diagonals; in Hamiltonian Path the
   positions and the nodes.
2. Independent Set and Clique have a parameter field `set_encoding` ("Set
   encoding") with the choices `slots` and `counter`. `counter` uses one
   variable per node and a sequential counter that allows exactly k chosen
   nodes.
3. The default of each field is today's encoding (`pairwise`, `slots`). With
   the default, an encoder produces the same set of clauses as before this
   plan, compared after sorting. The clause order may change, so the CNF hash
   and the conflict counts may change too. If they change, the task runs
   `scripts/solver_timings.py` once and updates `docs/guide/performance.md`.
4. A request, job or preset without the field reads as the default. Old
   stored jobs and rows need not stay comparable with new ones: the app is in
   development.
5. Both fields are sweepable: a benchmark segment with
   `"amo_encoding": "pairwise, sequential"` makes one case per value, and the
   CSV export has a column for the field.
6. The encodings live once, in `problems/encoding.py`. Each problem calls them
   and has no copy of their clauses.
7. Helper variables are numbered after the highest readable variable number of
   the instance. The readable numbers do not change with the encoding.
8. Every choice of every field gives the same status (SAT or UNSAT) as the
   default, on a fixed set of small instances, for CDCL and DPLL. On instances
   small enough to enumerate, the models projected onto the readable variables
   are the same set for every choice.
9. A SAT answer decodes from the readable variables only, and the problem's
   own check passes for every choice. The `check` functions do not change.
10. `estimate()` returns the variables and clauses of the chosen encoding, so
    the size guard (`MAX_CLAUSES`) and the preview use the real size of each
    choice. A test compares the estimate with the built instance for each
    choice.
11. `docs/guide/adding-a-problem.md`, step "Design the encoding", tells the
    author of a new problem to pick from the shared encodings in
    `problems/encoding.py`, or to add a new one there when none fits.
12. `docs/algorithms/encodings.md` describes each encoding: its clauses, its
    helper variables and its size.

### SHOULD

1. The help text of each choice says in one line what it does (for example
   "n-1 helper variables, about 3n clauses").
2. Every choice stays offered for every instance. A group of at most 2
   literals is written pairwise, whatever the choice, and the docs say so.

### MUST NOT

1. Change the set of clauses of the default choice.
2. Change a problem's `check`, its result view or its decoded answer shape.
3. Add a runtime or dev dependency.
4. Touch the solvers.

## Non-goals

- **Redundant and symmetry-breaking clauses.** They are in the extension
  section below, as separate on/off fields of a later plan.
- **Graph Coloring in `amo_encoding`.** Its at-most-one groups are one per
  node, with only k colours (usually 3 to 5), so the other encodings gain
  nothing over pairwise. Also, these clauses are optional for correctness: a
  node with two colours could drop one. The extension lists a field to leave
  them out.
- **Totalizer and sorting-network counters.** Tempting for Independent Set and
  Clique, but one counter is enough to show the effect of removing the slots.
  A later item can add them as more choices of `set_encoding`.
- **An edge-based Hamiltonian Path encoding.** It needs extra clauses against
  separate loops, and it is a different model, not a different clause shape.
- **A preprocessor or a pattern library.** These are the related future plans
  named in the header.

## Architecture and contracts

### Fields

| Problem | Field | Choices (default first) |
|---|---|---|
| Sudoku, N-Queens, Hamiltonian Path | `amo_encoding` | `pairwise`, `sequential`, `commander`, `product`, `binary` |
| Independent Set, Clique | `set_encoding` | `slots`, `counter` |

Two field names, not one shared `encoding`. A custom benchmark can hold a
Hamiltonian Path segment and a Clique segment. With one name, its CSV column
`encoding` would mix values of two different meanings (`sequential` and
`counter`), and a sweep copied from one segment to the other would be invalid.
With two names, each value is valid wherever its field exists, and each CSV
column has one meaning.

### Shared encodings (`problems/encoding.py`)

One function per at-most-one encoding, with one signature. The caller passes
a group of literals and a counter for helper variables; the function returns
the clauses.

```python
def at_most_one(literals: list[int], encoding: str, helpers: HelperVars) -> list[list[int]]
def exactly_k(literals: list[int], k: int, helpers: HelperVars) -> list[list[int]]  # sequential counter
```

`HelperVars` hands out the next free variable number, starting above the
instance's highest readable number. The existing `pairwise_at_most_one` keeps
its output, so the default gives the same set of clauses (MUST 3).

### Data

- The field values are stored in a job's request and a row's `params`, like
  every parameter. No schema change.
- A different encoding gives a different CNF, so a different CNF hash and its
  own CNF features entry.
- `size_variables` counts distinct variables, helper variables included. A
  limit rule can therefore cap or skip one encoding of a case and not another.

## Main flow and failures

1. The user opens Sudoku, Solve page. The form shows `amo_encoding` from the
   field description, with `pairwise` selected.
2. The user selects `sequential`. The preview asks for the estimate, which
   counts the helper variables and the sequential clauses.
3. The user starts the job. `build()` validates, checks the size and encodes.
   The encoder passes each group to `at_most_one(..., "sequential", helpers)`.
4. The solver runs on the CNF. On SAT, the decoder reads the readable
   variables only and ignores the helper variables.
5. The problem's check passes. **Success point:** the job shows a verified
   answer, and its row has `amo_encoding = sequential`.

Failure paths:

- **Too large.** The estimate of the chosen encoding is above `MAX_CLAUSES`.
  The form shows the size error before any job starts, as for any parameter.
- **A wrong encoding that loses models.** The solver answers UNSAT where the
  default answers SAT. The check cannot see this, because there is no answer
  to check. MUST 8 catches it in the tests: the agreement test across choices
  fails, and the item is not done.
- **A wrong encoding that allows too much.** The solver finds a model whose
  readable part breaks a rule (two queens in one row). The problem's check
  fails, the answer is not verified, and the job shows the check's message.
- **A helper number collides with a readable number.** Two meanings share a
  variable, and answers go wrong silently. MUST 7 has its own test: every
  helper number is above every readable number of the instance.
- **An old job or preset.** It has no field. Parsing fills the default
  (MUST 4), so it rebuilds the same set of clauses, maybe in another order.

## Solutions and decision

**A. A field on each problem (chosen).** Each problem that has a choice gets
a `ParamField` with its own choices. Forms, validation, sweeps and CSV columns
come from the field, as for every parameter.

**B. Each encoding as its own problem.** "Sudoku (sequential)" and the others
would be separate registered problems.

**C. One encoding setting on the job**, next to the interpreter, applied to
every problem.

The deciding reason: only A lets one benchmark sweep the encoding on the same
instances, with the answers in one column. B splits one question into many
problem cards and cannot sweep. C offers choices that do not exist for a
problem (`counter` for Sudoku), and a benchmark with several problems would
need a rule per problem. ADR 0014 records the decision.

**Downside of A:** each problem's encoder and `estimate()` gain one branch per
choice, and each new choice touches every problem that offers it.

### Considered and rejected

- **One field name `encoding` for all problems.** Rejected: in a benchmark
  with several problems, one CSV column would mix two meanings (see "Fields").
- **Helper variables numbered from 1,000,000.** Rejected: `run_solver`
  renumbers formulas whose numbers are above 1,000,000 and mostly unused, so
  the readable numbers would be renumbered too.
- **"At least k" instead of "exactly k" in the counter.** Smaller, but the
  decoded set could then have more than k nodes, and the checks would change.
  MUST NOT 2 keeps them.

## Quality targets

| Measure | Target | Condition |
|---|---|---|
| Clauses of the default choice, sorted | unchanged | the instances of the agreement test, before and after |
| Conflict counts and times in `scripts/solver_timings.py` | recorded in `docs/guide/performance.md` when they change | default choice, `workers` 1, run alone |
| Estimate of each choice | equal to the built instance, or above it by at most 5% | the instances of the agreement test |

This plan makes no speed claim. Which encoding is faster is the question the
benchmarks answer after it.

## Extension: redundant and symmetry-breaking clauses (not in this plan)

Listed so this plan leaves room for them. They are orthogonal to
`amo_encoding`: a benchmark should compare, for example, the extended Sudoku
clauses with `sequential`. So each one becomes a separate on/off field later,
not a choice of `amo_encoding`.

| Addition | What it adds | Evidence so far |
|---|---|---|
| Sudoku extended encoding | "each digit at least once per row, column and box": 243 clauses for 9x9, which propagation cannot derive | A quick test on generated 9x9 puzzles (seed 1): at 30% givens, CDCL went from 32 decisions / 13 conflicts to 14 / 2; little effect at 20% and 40%. The generated puzzles have many solutions (7 to 140,000+), which hides the effect; expect more on 16x16 or unique-solution puzzles |
| Graph Coloring symmetry breaking | fix the colours of a clique, or give node 1 colour 1 | none yet; expected on UNSAT instances |
| N-Queens "each column has a queen" | n clauses; today only rows have an at-least-one clause | none yet |
| Graph Coloring without at-most-one clauses | leaves out the pairwise clauses per node; the decoder picks one colour (the lowest) when a node has several | none yet; benchmark with and without |

Hamiltonian Path already has "each node has a position", so it needs nothing
here.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| The exact clause and variable counts of each encoding | `estimate()` and the docs need them | to confirm: a colleague researches them; the tests of MUST 10 check them against the built CNF | no |
| A later pattern-library preprocessor detects "exactly one" groups from pairwise clauses | it does not see the groups of `sequential`, `commander`, `product` or `binary` | note it in that plan; it can detect each encoding's shape, or read the group from the problem | no |
| Clause order changes the search | a refactor onto the shared functions changes the default's conflict counts and times | allowed (MUST 3): the sorted clauses are compared, and `docs/guide/performance.md` gets the new numbers | no |
| Limit rules count helper variables | the same case can be capped for one encoding and not another | say it in `docs/guide/benchmarking.md`; a user sets the rule per solver as today | no |
| Old rows have no column value for the new field | a CSV that mixes old and new rows has empty cells | the export leaves them empty; the docs say empty means the default | no |
| Correctness of each encoding (no lost models, no extra models) | a wrong encoding gives wrong UNSAT answers | MUST 8 tests it; a proof per encoding is a question for the thesis partner | no |
| The first task sets the pattern (the shared functions and their first problem) | each later problem copies a mistake in it | the first task is rated hard (pattern-setting trigger), and the other problems are blocked by it | no |
| Local search with helper variables | WalkSAT and ProbSAT can get worse on encodings with helper variables | an expected result for the benchmarks, not a defect | no |
