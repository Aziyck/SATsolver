# Chapter 3. Design and implementation of the SAT solver application

> English, updated version of `legacy/docs_ro/partea_aplicativa_baza.md`.
> The original described the Tkinter desktop app. This version describes the
> current web application (WizSAT 2.0), revised on 2026-12-19 as a first
> version for the thesis structure in [thesis-plan.md](thesis-plan.md).
> Figure placeholders are in square brackets; the matching screenshot list is
> in [screenshot-checklist.md](screenshot-checklist.md). `TODO` marks text
> the owner must still write or check.

This chapter describes the practical part of the project: an application for
generating, solving and comparing SAT instances. It follows the current
structure of the repository: the web server in `sat_web/`, the shared core in
`sat_core/`, the problem encoders in `problems/`, the solvers in `solvers/`
and the browser interface in `frontend/`.

Chapter 2 presents P vs NP, SAT, 3-SAT, polynomial reductions and the
families of SAT algorithms. This chapter shows how those concepts become a
concrete program: problems are encoded in CNF, the formulas are passed to
solvers, and the results are decoded, checked and shown to the user. The
experiments of chapters 4 to 6 all run in this application, so the chapter
also describes what makes a measurement repeatable.

## 3.1 Purpose and functional requirements

The application is an experimental environment for working with SAT formulas
and with classic problems reduced to SAT. The user can build problem
instances, inspect the generated CNF formula, choose an encoding and a
solver, and compare the behaviour of the algorithms on the same family of
instances.

Main features:

1. building SAT instances for Sudoku, N-Queens, graph coloring, Hamiltonian
   path, clique, independent set and random 3-SAT;
2. choosing the encoding of a problem: five at-most-one encodings and two
   set encodings;
3. entering or opening formulas in DIMACS/CNF format;
4. solving formulas with DPLL, CDCL, WalkSAT or ProbSAT, on CPython or on
   PyPy;
5. showing the raw SAT result and the decoded solution of the original
   problem, drawn on the problem itself;
6. verifying every answer twice: against the clauses and against the rules
   of the original problem;
7. computing a hash and 33 structural features of every encoded formula;
8. running benchmarks over parameter sweeps, with repeats, time limits,
   seeds, solver options, per-solver limit rules and, as an option, memory
   measurement and parallel workers;
9. charting benchmark results and exporting them: a CSV of runs, or an
   extended export with the formulas, their features, a data dictionary and
   a manifest that repeats the benchmark;
10. importing a manifest, so a colleague can repeat an experiment;
11. previewing graphs, boards and formulas before solving;
12. interactive visualisations of DPLL, CDCL and WalkSAT, and a map of the
    processes of the application itself.

[Figure 1: The main page of the application]

The application has four areas:

- **Solve**, for a single instance;
- **Benchmarks**, for systematic runs of many instances and solvers;
- **Jobs**, the history of everything that ran;
- **Learn**, the interactive visualisations, the notes on the algorithms,
  and the "How WizSAT runs" page.

## 3.2 General architecture

The application runs locally: a Python server does the computation and a
browser page provides the interface. The layers are separated so that the
interface contains no reduction or solver logic. Code imports only from the
layers below it, and the test `tests/test_layers.py` checks this rule.

| Area | Role |
|---|---|
| `frontend/` | React interface: forms, previews, result views, charts, job list |
| `sat_web/api.py` | HTTP API and WebSocket used by the interface |
| `sat_web/manager.py` | runs each job in its own process, relays live events, stores results |
| `sat_web/lifecycle.py` | the one rule that decides a job's status |
| `sat_web/store.py` | SQLite persistence of jobs, benchmark rows and CNF features |
| `sat_web/data_lock.py` | one server per data folder, so two servers never write the same database |
| `problems/` | one encoder per problem, registered as a `ProblemSpec` |
| `sat_core/params.py` | the declarative parameter schema shared by forms, validation and benchmarks |
| `sat_core/models.py` | the shared models `ProblemInstance`, `SolveResult`, `BenchmarkRow` |
| `sat_core/solver_registry.py` | the solver registry and the common entry point `run_solver` |
| `sat_core/solver_process.py` | one solver run in a child process, on CPython or PyPy |
| `sat_core/jobs.py` | the solve, encode, benchmark and export jobs executed in worker processes |
| `sat_core/runtime.py` | run events, progress, cancellation, timeout and skip |
| `sat_core/benchmark.py` | benchmark plans, limit rules and execution |
| `sat_core/parallel.py` | the optional pool of worker processes for a benchmark |
| `sat_core/cnf_features.py` | the CNF hash and the structural features of a formula |
| `sat_core/export.py` | the CSV of runs |
| `sat_core/dimacs.py` | DIMACS parsing and writing |
| `sat_core/verify.py`, `answers.py` | checking a model against the clauses, and the one rule for "verified" |
| `solvers/` | the DPLL, CDCL and WalkSAT/ProbSAT implementations |

The overall flow:

```text
browser form
-> HTTP request to the local server
-> job in its own process
-> problem encoder (problems/*), with the chosen encoding
-> ProblemInstance (CNF clauses + decoder) and its CNF features
-> run_solver (sat_core/solver_registry.py), in-process or in a child process
-> solver (solvers/*)
-> SolveResult
-> decoder and checks of the problem
-> live events to the browser: display, benchmark table, export
```

The central model is `ProblemInstance` in `sat_core/models.py`. It holds the
instance name, the problem type, the list of CNF clauses, metadata and a
decoding function. Through this model Sudoku, N-Queens and Clique are handled
uniformly by the SAT solvers.

`SolveResult` normalises what a solver returns: status, time, solution,
statistics, number of clauses and variables, and an error message when the
solver failed. For benchmarks, `BenchmarkRow` also records the case and its
parameters, the repeat, the solver label, the expected answer, whether the
answer was verified, the solver statistics and the limit rule that applied.

Longer computations never run inside the web server's request handling.
Every solve, encoding, benchmark and export is a *job* executed in a separate
process: the solvers are CPU-bound pure Python, so processes use several
cores and can be stopped safely. The worker reports progress through events
that the server stores and forwards to the browser over a WebSocket, so the
page updates live and stays responsive. Cancellation is cooperative (the
solver stops at its next checkpoint), with a forced stop as a fallback.

A run has one of seven statuses, defined in `GLOSSARY.md`. `UNKNOWN` means
that no answer was found within the budget, and it is never shown or counted
as `UNSAT`.

A fuller description, with the threads, queues and locks of each process, is
in the [architecture guide](../guide/architecture.md) and in
[How it works](../guide/how-it-works.md).

[Figure 2: Architecture of the application]

## 3.3 Representing CNF formulas

A CNF formula is a list of clauses and each clause is a list of integer
literals:

```python
[[1, -2], [2, 3], [-1]]
```

The interpretation is the standard one:

- a positive literal `x` means variable `x` appears positively;
- a negative literal `-x` means the negation of `x`;
- a clause is satisfied when at least one literal is true;
- the formula is satisfied when every clause is satisfied.

DIMACS parsing and formatting live in `sat_core/dimacs.py`: `parse_dimacs`
reads text (with line-numbered errors and warnings for inaccurate headers),
`clauses_to_dimacs` produces text, and `save_dimacs` / `load_dimacs` work
with files. Files written by the application start with a
`c wizsat {...}` comment that records the problem and its parameters, so they
can be reopened as the original problem.

Example:

```text
c minimal example
p cnf 3 2
1 -2 0
2 3 0
```

The generated CNF of every job can be viewed in the **CNF** tab of the
result and downloaded as a `.cnf` file.

## 3.4 Encoding the problems in SAT

Each problem is a `ProblemSpec` subclass registered in `problems/`. It
declares its parameters, encodes validated parameters into a
`ProblemInstance`, decodes a model into an answer, and checks that answer
against the original problem. Encoders do not know about the interface or
the solvers. A detailed description of each encoding, with clause counts, is
in [docs/algorithms/encodings.md](../algorithms/encodings.md).

Variable numbers are readable: the number of a variable shows what it means
(for example `101` is "queen on row 1, column 1"). Helper variables that some
encodings add get numbers after the problem's own variables, so the decoder
of a problem never depends on the encoding (section 3.4.7).

### 3.4.1 Sudoku

`problems/sudoku.py`. The variable `sudoku_var(r, c, v) = r*10000 + c*100 + v`
means "row r, column c holds value v".

Clauses:

1. each cell has at least one value;
2. each cell has at most one value;
3. no value appears twice in the same row;
4. no value appears twice in the same column;
5. no value appears twice in the same box;
6. the givens are unit clauses.

Rules 2 to 5 are at-most-one groups, written in the chosen at-most-one
encoding. The decoder turns the model into a grid of numbers. Sizes 4, 9, 16
and 25 are supported. Puzzles are typed into an editable grid (conflicting
cells are highlighted) or generated from a random valid grid with a chosen
percentage of givens. A generated puzzle can have many solutions.

[Figure 3: Sudoku input and the generated CNF]

### 3.4.2 N-Queens

`problems/n_queens.py`. The variable `readable_pair_var(row, col, n)` means
"a queen stands on (row, col)", for example `101` for (1, 1) on a 4x4 board.

Clauses:

1. at least one queen in every row;
2. at most one queen in every row;
3. at most one queen in every column;
4. at most one queen on every diagonal.

Rules 2 to 4 use the chosen at-most-one encoding. The decoder returns the
queen positions, drawn on a chessboard.

### 3.4.3 Graph coloring

`problems/graph_coloring.py`, with the graph inputs shared by all graph
problems in `problems/graph.py`. Graphs can be:

- typed as a list of edges (or edited by clicking in the preview);
- random `G(n,p)`, each edge with probability p;
- random `G(n,m)`, exactly m edges;
- random `G(n,d)`, average degree d, converted to `m = round(n*d/2)`.

The variable `color_var(node, color, colors)` means "node has color", for
example `color_var(2, 3, 10) = 203`. When the second part exceeds 99 the
width grows automatically: `color_var(2, 101, 101) = 2101`.

Clauses:

1. each node has at least one color;
2. each node has at most one color;
3. adjacent nodes do not share a color.

Rule 2 is always pairwise. The field `node_colors` can leave it out: a node may
then get several colors, and the answer uses the lowest. The decoder produces a
mapping node -> color, drawn as a colored graph.

[Figure 4: Graph preview for graph coloring]

### 3.4.4 Hamiltonian path

`problems/hamiltonian_path.py`. The variable `readable_pair_var(position,
node, n)` means "node is at this position of the path".

Clauses:

1. every position holds at least one node;
2. no position holds two nodes;
3. every node appears at least once;
4. no node appears at two positions;
5. consecutive positions cannot hold nodes without an edge between them.

Rules 2 and 4 use the chosen at-most-one encoding. The decoder returns the
nodes in path order, highlighted on the graph.

### 3.4.5 Clique and independent set

`problems/clique.py` and `problems/independent_set.py` look for a selection
of k nodes. The field `set_encoding` chooses how the selection is written.

With `slots` (the default), k slots each hold one node. The variable
`readable_pair_var(slot, node, n)` means "node fills this slot", and the
clauses require:

1. each slot holds a node;
2. no slot holds two nodes;
3. no node is used in two slots;
4. the problem's own condition:
   - for clique, every two selected nodes are adjacent;
   - for independent set, no two selected nodes are adjacent.

With `counter`, one variable per node says "this node is chosen", and a
sequential counter allows exactly k chosen nodes. The problem's condition is
then one clause per pair of nodes, instead of one per pair of slots. The
`counter` encoding also removes the k! symmetric orders in which the slots
can hold the same set.

Both problems run on typed or random graphs. In a benchmark they can be run
together on exactly the same graphs (a graph suite).

### 3.4.6 Random 3-SAT

`problems/random_3sat.py` generates formulas with n variables and
`m = round(n * ratio)` clauses of three distinct variables:

- **Random**: plain random clauses; the answer is not known in advance;
- **Planted SAT**: a hidden assignment is drawn first and only clauses it
  satisfies are kept, so the formula is satisfiable;
- **Forced UNSAT**: all 8 sign combinations over three variables are added,
  an unsatisfiable core, so the formula is unsatisfiable;
- **Mixed**: planted with a chosen probability, forced otherwise.

The metadata records the number of variables and clauses, the ratio, the
seed and the mode. The generator is useful for experiments because it gives
unstructured formulas and, through the ratio, direct control over
difficulty.

### 3.4.7 Choosable encodings

The same constraint can be written as CNF in several ways. The ways differ in
the number of clauses, the number of helper variables and how much unit
propagation can derive. An encoding is an option of its problem
([ADR 0014](../adr/0014-an-encoding-is-an-option-of-its-problem.md)): a
field of the form, which a benchmark can sweep like any other parameter. The
rows then compare the encodings on the same instances, for every solver.

Sudoku, N-Queens and Hamiltonian Path have the field `amo_encoding`
("At-most-one encoding"). It applies to every at-most-one group of the
problem. For a group of k literals:

| Encoding | Helper variables | Clauses | Source |
|---|---|---|---|
| `pairwise` (default) | 0 | k(k-1)/2 | the direct encoding |
| `sequential` | k-1 | 3k-4 | Sinz 2005 |
| `commander` | about k/2 | under 3k | Klieber and Kwon 2007, groups of 3 |
| `product` | 2 sqrt(k) to 4 sqrt(k) | under 3k | Chen 2010 |
| `binary` | ceil(log2 k) | k ceil(log2 k) | Frisch et al. 2005 |

Clique and Independent Set have the field `set_encoding`, with `slots` and
`counter` (section 3.4.5).

The `HelperVars` class in `problems/encoding.py` numbers the helper
variables after the problem's own variables. So the problem's variables keep
the same numbers whatever the encoding, and the decoder reads only them. The
CNF hash (section 3.5) tells the encodings of one instance apart.

Two more fields add clauses. Both are off by default:

- `implied_clauses` (Sudoku, N-Queens) adds rules that follow from the problem,
  for example that every column has a queen. The solutions stay the same.
- `symmetry_breaking` (every problem but Sudoku, Random 3-SAT and DIMACS input)
  removes copies of a solution, for example a mirrored board.

## 3.5 CNF features

Every encoded formula gets a **CNF hash** and a fixed set of 33 **CNF
features**, in solve jobs, encode jobs and benchmarks. The hash is the
SHA-256 of a canonical DIMACS text
([ADR 0009](../adr/0009-cnf-hash-is-sha256-of-canonical-dimacs.md)), so two
runs on the same formula can be found even across benchmarks. The features
are stored once per distinct formula
([ADR 0011](../adr/0011-cnf-features-are-stored-once-per-formula.md)).

The catalogue `CNF_FEATURE_SPECS` in `sat_core/cnf_features.py` defines each
feature once: its name, unit, group and meaning. The interface, the export
and the data dictionary read it from there. The groups are:

| Group | Examples |
|---|---|
| Size | variables, clauses, literal occurrences, clauses per variable |
| Clause lengths | shortest, mean and longest clause; shares of unit, binary, ternary and Horn clauses |
| Polarity | share of positive literals, pure variables, polarity balance |
| Variable degree | mean, deviation, maximum and Gini coefficient of the occurrences |
| Structure | connected components, variables fixed by unit propagation, conflict by unit propagation, implication classes, equivalent variables |
| Random 3-SAT | distance to the 3-SAT threshold |
| Regularity | compression ratio of the formula text |

The features are cheap: their cost grows about linearly with the size of the
formula, and their time is recorded. They serve two purposes in the thesis:
they explain why one instance is harder than another of the same size, and
they are the input of the selector in chapter 6. The full catalogue is in
[docs/algorithms/cnf-features.md](../algorithms/cnf-features.md).

## 3.6 The solvers

Solvers are registered in `sat_core/solver_registry.py` with typed options:

| Key | Solver | Complete |
|---|---|---|
| `cdcl` | CDCL | yes |
| `dpll` | DPLL | yes |
| `walksat` | WalkSAT | no |
| `probsat` | ProbSAT | no |

All of them take a list of clauses and return a solution `dict[int, bool]` or
`None`, plus statistics. `run_solver` applies the time limit, turns solver
failures into an `ERROR` status with a readable message, and normalises the
result.

The solvers stay plain Python, with no compiled extension
([ADR 0018](../adr/0018-the-solvers-stay-plain-python.md)). They can be read
and changed like the rest of the code, and PyPy runs them unchanged
(section 3.6.5).

### 3.6.1 DPLL

`solvers/dpll.py`. A complete solver: if the formula is satisfiable it finds
a model, otherwise it proves unsatisfiability by exhausting the search tree.

Main steps:

1. unit propagation, with two counters per clause (true and false literals);
2. detection of conflicts (clauses with every literal false);
3. choice of an unassigned variable;
4. trying `True` and `False`;
5. chronological backtracking when a branch fails, with an explicit decision
   stack.

The variable is chosen with a small-clause heuristic (`choose_variable`):
variables from the shortest clauses are preferred, because short clauses are
the most constrained.

The solver is iterative and never copies the formula, so it is not limited by
Python's recursion depth. An earlier recursive version, which made the same
decisions, is kept in `legacy/dpll_recursive.py`.

Statistics: decisions, propagations, conflicts, maximum depth and time. DPLL
has no options in the interface.

### 3.6.2 CDCL

`solvers/cdcl.py`. Extends DPLL with clause learning and non-chronological
backjumping:

- the `Clause` class, with metadata for learned clauses;
- watched literals for fast propagation;
- a trail with decision levels;
- First-UIP conflict analysis;
- learned clauses scored by LBD; clauses with an LBD of 2 or less ("glue
  clauses") are never deleted;
- periodic deletion of weak learned clauses;
- a binary heap for VSIDS decisions;
- phase saving, target phases and Luby restarts;
- minimising of the learned clauses.

Options exposed in the interface:

- branching heuristic: VSIDS, most frequent, MOMS, DLIS, random;
- initial phase: positive first, negative first, polarity based, random;
- restarts (Luby schedule or a fixed interval, on by default);
- target phases (on by default): a decision first tries the value from the
  longest assignment without a conflict so far;
- automatic learned-clause clean-up, or a fixed limit;
- minimising of learned clauses (on by default): a learned clause loses each
  literal that its other literals imply;
- reason bumping (off by default): VSIDS also raises the scores of the variables
  just behind the learned clause. It makes Clique faster and N-Queens much
  slower;
- a seed for reproducible random choices.

The options are declared as typed fields in the solver registry and passed to
`cdcl()` by its runner.

### 3.6.3 WalkSAT

`solvers/walksat.py`. Incomplete: it can quickly find a solution of a
satisfiable formula, but it cannot prove unsatisfiability. When the search
budget is exhausted the status is `UNKNOWN`.

Starting from a random complete assignment, it repeats:

1. pick an unsatisfied clause at random;
2. pick a variable from that clause: one with break 0 if there is one (a
   free move), otherwise a random one with probability `noise`, otherwise one
   with the smallest break (the SKC variant of Selman, Kautz and Cohen);
3. flip it;
4. update the unsatisfied clauses and the break counts incrementally;
5. stop at SAT, timeout, cancellation, or when the budget runs out.

The break of a variable is the number of true clauses that would become false
if it were flipped. `LocalSearchState` keeps it up to date: for every clause
it stores the number of true literals and the sum of their variable numbers,
and when only one literal is true that sum names the variable that keeps the
clause true. A flip only touches the clauses that contain the flipped
variable.

Options: `max_tries` (random restarts, default 5), `max_flips` (per try,
default 1,000,000), `noise` (default 0.567), `adaptive_noise` (on by default:
raise the noise when the search stagnates, lower it on progress) and a seed.
With adaptive noise, `noise` is only the value at the start of each try. The rule is the
one of Hoos (2002) with two changes of our own, which
[walksat.md](../algorithms/walksat.md#adaptive-noise) explains.

Statistics: tries, flips, best number of unsatisfied clauses, the number of
free, random and greedy flips, final noise and the reason for stopping.

### 3.6.4 ProbSAT

ProbSAT (Balint and Schoening, 2012) is registered as its own solver; it
shares the implementation and the incremental break counts with WalkSAT
(`selection_mode="probsat"`). It has no noise parameter: every variable of
the chosen clause is drawn with probability proportional to a weight that
falls steeply with its break:

```text
f(break) = (0.9 + break) ^ -2.06      3-SAT
f(break) = cb ^ -break                longer clauses, cb = 3.0 .. 20
```

The search stays stochastic: bad moves remain possible, which is how ProbSAT
escapes local minima. The published values of `cb` depend only on the length of the
longest clause: 3.0, 3.7 and 5.1 for 4, 5 and 6 literals, and 5.4 from 7 literals on.
For encoded problems with long clauses we made a rule of our own:

```text
cb = 2 * longest clause / ((1 + mixed short clauses) * (variables) ^ (1/6))      from 3 to 20
```

A mixed short clause has 2 or 3 literals and both signs, such as `(-x or y)`, and the rule
uses their number for each variable. A longer clause offers more flips to choose from, so
the choice has to be greedier. The mixed clauses tie the helper variables of the compact
encodings to the other variables. The search must break some of these ties to move, so it has
to be less greedy. The rule applies when the longest clause has 7 literals or more and at least 90% of the clauses have
exactly two. Other formulas keep the published value. An advanced option overrides `cb`.

The rule was chosen on formulas apart from those that measured it. With one try of 1,000,000
flips, it solves 917 of 1,090 runs, and the rule before it (10 for large `pairwise` formulas,
else 5.4) solved 833. With the default budget the numbers are 1,019 and 974. N-Queens with the
`commander` encoding loses: with the default budget, 156 of 160 runs instead of 160.

The option `adaptive_cb` (off by default) tunes `cb` during the run. We found no published
rule for this, so it is our own, made from the rule of the adaptive noise: flips without progress
lower `cb`, which makes the search more random, and progress raises it. Each try starts again from
the configured `cb`. The option does nothing when no clause has more than 3 literals.
On top of the rule above it solves only about 1% more runs with one try, and fewer on Sudoku 25x25, so
it is not the default.

### 3.6.5 Where a solver runs: CPython or PyPy

A job can run its solvers on CPython, in the job's own process, or on PyPy,
in a child process. The Solve form and the benchmark builder have the switch
**Run with: Python | PyPy**. The choice belongs to the whole job, so every
solver of a benchmark runs on the same interpreter and the comparison stays
about the algorithms
([ADR 0007](../adr/0007-each-job-chooses-its-interpreter.md)).

PyPy runs the solvers unchanged and is about three times faster on runs
that take seconds. It is slower on very short runs, because its JIT compiler
needs time to warm up. The server itself stays on CPython.

The parent and the child exchange JSON lines over pipes
(`sat_core/solver_protocol.py`). The child ends when its standard input
closes, so a child never outlives the process that started it, even when
that process is killed
([ADR 0006](../adr/0006-the-solver-child-ends-with-its-stdin.md)).

TODO (after #139 and #140): one sentence on how the time of a run in the
child is measured.

### Technical notes

- All four solvers are available in the Solve page, in benchmarks and in the
  API.
- WalkSAT and ProbSAT never prove unsatisfiability; `UNKNOWN` only means no
  model was found within the budget.
- Every SAT answer is checked: the model against all clauses
  (`sat_core/verify.py`) and the decoded answer against the problem's own
  rules (`sat_core/answers.py`).
- The search was made faster without changing its answers. Each speed change
  kept the same decisions and conflicts, or was measured on its own
  ([performance guide](../guide/performance.md)).

## 3.7 The interface and how it is used

The interface is a web page served by the local Python server. The **Solve**
page handles one instance:

1. the user chooses a problem from a gallery;
2. fills in the parameters and the encoding (the preview shows the graph,
   board or clauses and the estimated size of the CNF);
3. chooses a solver and its options, the interpreter, a time limit and the
   log detail;
4. presses **Solve** (or **Encode only** to just build the CNF);
5. inspects the answer drawn on the problem, the verification badge, the
   CNF, its features, the statistics and the log.

[Figure 5: The Solve flow]

For graph problems the graph is drawn before and after solving; nodes can be
dragged, and in manual mode edges can be added or removed by clicking.
DIMACS formulas can be pasted or opened from a file.

The **Benchmarks** page runs series of experiments. The user starts from a
preset, imports a manifest, or builds a benchmark: selects a problem (or
several graph problems), gives lists or ranges for the parameters
(`50, 100`, `1..30`, `3..6:0.25`), adds solvers (the same solver can be added
several times with different options), and sets repeats, the time limit, the
seed and limit rules. A live plan shows the number of runs before starting.
Results stream in; they are shown as line charts with a chosen x axis and
optional panels per parameter, a chart of SAT/UNSAT/UNKNOWN shares, table
views, and a sortable table of runs.

[Figure 6: Benchmark results with charts and the run table]

Every solve, encoding, benchmark and export is a job with its own entry on
the **Jobs** page. Jobs can be cancelled, rerun, edited as new, or deleted,
and they survive restarts of the application.

The **Learn** page has the interactive visualisations of DPLL, CDCL and
WalkSAT, the notes on the algorithms, and the "How WizSAT runs" page. That
page draws the processes, threads, stores and channels of the application,
and plays scenarios step by step, such as a solve on PyPy or the server
dying during a job. Each step says what happens and, for a design decision,
why ([ADR 0012](../adr/0012-the-process-visualiser-is-a-react-flow-page.md)).

[Figure 7: The "How WizSAT runs" page during a scenario]

## 3.8 Benchmarks, data and repeatability

Benchmarks are implemented in `sat_core/benchmark.py` and are generic: any
registered problem can be swept over any of its sweepable parameters, the
encoding fields included, and several graph problems can share the same
graphs. Each case is encoded once, and every solver runs on that same CNF.

Presets (`sat_core/presets.py`) reproduce the experiments of the report:

- Random 3-SAT A: planted SAT;
- Random 3-SAT B: forced UNSAT;
- Random 3-SAT C: mixed SAT/UNSAT;
- the random 3-SAT phase transition;
- CDCL branching heuristics;
- a graph suite (clique vs independent set);
- the 3-coloring threshold;
- graph coloring with and without the rule of one color per node;
- Sudoku sizes;
- the encodings of chapter 4: every encoding, and the implied clauses and
  symmetry breaking, for the complete solvers and for local search apart;
- simplifying on Sudoku.

What a benchmark records, beyond the time and the status:

- **Solver statistics:** decisions, conflicts, propagations, flips and the
  other counters of each solver. They do not depend on the machine.
- **Memory**, as an option: the peak memory of each run, measured in a
  child process that ran only that run. A process's peak only grows, so a
  shared process would give every later run the peak of an earlier big one.
- **The run environment:** the operating system, the CPU, the memory and the
  interpreter, read in the process that runs the solver
  ([ADR 0004](../adr/0004-where-the-run-environment-is-read.md)). Two
  benchmarks from different machines are never compared by accident.
- **The CNF hash and features** of each formula (section 3.5).

Parallel workers (`"workers"` above 1) run several cases at once. They give
the same rows as a sequential run, but the times are noisier, because the
runs compete for the CPU and its caches. The thesis timings use one worker.

**Export and import.** Next to the CSV of runs, an extended export is a zip
built by an export job
([ADR 0010](../adr/0010-an-export-is-a-job.md)). It holds the runs, one row
per distinct formula with its features, the formulas, a data dictionary, and
a `manifest.json` with the full request of each benchmark. The export says
when its source rows have changed since. The **Import manifest** button opens
each benchmark of a manifest in the builder, filled in and editable.
Settings that this copy of WizSAT no longer knows are dropped with a visible
note ([ADR 0015](../adr/0015-the-server-cleans-an-imported-manifest.md)).
So an experiment of the thesis can be repeated on another machine from one
file.

Recommended method:

1. fix the set of problems, encodings and parameters;
2. run the same instances with several solvers;
3. use seeds so that generation is reproducible;
4. use the same time limit for all solvers, and state the limit rules;
5. repeat each configuration of a local-search solver several times;
6. run timings alone, with one worker, on PyPy;
7. keep the extended export of every benchmark behind a figure;
8. report the status and the solver statistics as well as the time.

WalkSAT and ProbSAT must be interpreted differently from DPLL and CDCL:
DPLL and CDCL are complete, WalkSAT and ProbSAT are not, so `UNKNOWN` is not
the same as `UNSAT`. By default DPLL is capped at 10 seconds on formulas with
200 variables or more, because without clause learning it can take far
longer than the other solvers; the cap can be changed or removed in the
interface.

Details: [benchmark-plan.md](benchmark-plan.md),
[random-3sat-benchmark-plan.md](random-3sat-benchmark-plan.md), the
[benchmarking guide](../guide/benchmarking.md) and the rules for every
experiment in [thesis-plan.md](thesis-plan.md#rules-for-every-experiment).
The results themselves are in chapters 4 to 6.

## 3.9 Engineering process and quality

TODO: check the numbers on the day the chapter is finished.

The application is built so that a change cannot silently break a result.
The main measures:

- **Tests.** About 950 Python tests (`tests/`, standard `unittest`), among
  them tests that start real worker processes through the API. The frontend
  has component and unit tests (vitest) and end-to-end tests that drive a
  real browser against the real server (Playwright).
- **Solver agreement.** The four solvers must agree on SAT and UNSAT for the
  same formulas, and every SAT model is checked against the clauses and the
  problem.
- **Continuous integration.** Every pull request runs the linter and the
  Python tests on Ubuntu (Python 3.10 and 3.13) and Windows (3.12), the
  solver tests under PyPy, the frontend checks and the end-to-end tests
  (`.github/workflows/ci.yml`).
- **Architecture rules in code.** The layer rule is a test
  (`tests/test_layers.py`). Each parameter has one description, a
  `ParamField`, from which the forms, the validation, the sweeps and the CSV
  columns are made.
- **Decisions on record.** 18 architecture decision records (`docs/adr/`)
  say what was chosen, over which alternative, and why.
- **Plans and items.** Larger features start as a design document
  (`docs/plans/`) that is reviewed before work starts. The work is then
  split into items, each a GitHub issue with a "done when" that is turned
  into a failing test first. By 2026-12-19, 246 issues were closed and 311
  pull requests merged.
- **Audits.** The code was audited twice (October and December 2026), and
  each finding became an item (`docs/reviews/`).
- **Performance work without changing answers.** Every speed change kept the
  same decisions and conflicts on a fixed set of instances
  (`scripts/solver_timings.py`), or was measured on its own.

## 3.10 Development with AI coding agents

TODO: the owner writes this section in the form the university asks for.
Points to state:

- which parts the owner designed and decided, and which parts agents
  implemented;
- the workflow: the agents work one item at a time from a reviewed plan.
  Each item states its difficulty, which sets the model, and a review in a
  fresh context checks every medium or hard item before it closes
  ([ADR 0001](../adr/0001-agent-workflow.md),
  [ADR 0005](../adr/0005-one-item-skill-model-by-difficulty.md));
- how the results were checked: the tests, CI, the audits and the solver
  agreement tests above;
- that the experiments, their interpretation and the thesis text are the
  owner's work.

## 3.11 Limitations and future work

Current limitations:

1. the solvers are pure Python, so they are much slower than solvers written
   in C. The thesis reports solver counters next to times, uses PyPy, and
   checks one trend with a C solver;
2. DPLL uses a fixed heuristic and has no options in the interface;
3. WalkSAT and ProbSAT cannot prove `UNSAT`;
4. graph coloring has no choice of at-most-one encoding;
5. the Sudoku generator gives puzzles with many solutions, which hides the
   effect of extended encodings;
6. results on random formulas depend on the seed and must be read
   statistically.

Since the first version, several earlier directions have been implemented:
formal checks of decoded answers, dedicated phase-transition experiments,
the visualisations inside the application, memory measurement, choosable
encodings, implied clauses and symmetry breaking, CNF features, PyPy as a choice
per job, the extended export, the manifest import, and a SAT preprocessor
(*Simplify first*: forced values, pure literals, failed literals and bounded
variable elimination).

Future work, beyond chapters 4 to 6:

1. more steps for the SAT preprocessor, such as self-subsumption (#924);
2. a pattern library that finds constraint shapes in any CNF and adds the
   clauses they imply (#388, part C);
3. totalizer and sorting-network counters for the set encodings (#413);
4. more expensive features, such as community structure (#408);
5. more of Karp's 21 problems (#427);
6. an explicit `3-SAT -> Clique` reduction, to connect the code with the
   NP-completeness proofs.

## 3.12 Conclusions

The application turns the theory of SAT and polynomial reductions into a
practical tool. Different problems are expressed in the common CNF
representation, in a choice of encodings, and solved by solvers from
different paradigms: DPLL as the classic complete algorithm, CDCL as the
modern variant with conflict-driven learning, and WalkSAT/ProbSAT as
incomplete local search.

Because the interface, encoders, shared models, solvers and benchmarks are
separated, and problems and solvers are declared in registries, new problems
or solvers can be added without touching the rest. Because every run records
its formula, its environment and its settings, and a manifest repeats a
benchmark, the experiments of the following chapters can be checked and
repeated.
