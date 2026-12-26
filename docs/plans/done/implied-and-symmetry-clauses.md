# Plan: implied and symmetry-breaking clauses

- **Written:** 2026-12-25
- **Status:** done (2026-12-26; ISC-1 to ISC-10)
- **Related:** idea #388 (this is its Part B),
  [encodings](encodings.md) (the plan that this one extends),
  [ADR 0014](../../adr/0014-an-encoding-is-an-option-of-its-problem.md)
  (an encoding is an option of its problem),
  [Encodings](../../algorithms/encodings.md),
  [Benchmarking](../../guide/benchmarking.md)
- **Issues:** #828

## Problem statement

The encodings plan lets a user say the same rule with other clauses. Two more
ways to change a formula are missing. An encoder can add **implied clauses**,
which follow from the rules and which a solver would otherwise have to
discover. It can also add **symmetry-breaking clauses**, which remove
solutions that are copies of each other, for example the same coloring with
two colors swapped. A third change goes the other way: Graph Coloring can
leave out clauses that it does not need. Today none of the three can be
tried, so the app cannot show whether they help a solver. The result needed:
a user turns each one on or off on the Solve page, and a benchmark compares
both values on the same instances, for every solver.

## Requirements

### MUST

*Fields*

1. Sudoku and N-Queens have a field `implied_clauses` ("Implied clauses")
   with the values `off` (default) and `on`.
2. Graph Coloring has a field `symmetry_breaking` ("Symmetry breaking") with
   the values `off` (default) and `on`, and a field `node_colors` ("Colors per
   node") with the values `exactly_one` (default) and `at_least_one`.
3. "What each value adds" below defines the clauses of each value.
4. With every new field at its default, each encoder gives the same clauses
   in the same order as before this plan. So the CNF hash does not change.
5. A request, job or preset without a field reads as its default.
6. Each field is sweepable. A benchmark segment with
   `"implied_clauses": "off, on"` makes one case per value, and the CSV has a
   column for the field. Each value that is not the default adds a part to the
   case label, so two cases never share a label. The labels of the defaults do
   not change.
7. The fields are independent of each other and of `amo_encoding`: every
   combination works.

*Explanations*

8. On the Solve page, each new field has an explanation in the tooltip next
   to its label. The text belongs to the problem and to the selected value.
   It says what the value adds or leaves out, and how many clauses.
9. In the benchmark builder, the explanation of a choice field stays visible
   when several values are selected. Today the count "2 values, one case each"
   replaces it. The builder then shows both.

*Correctness*

10. Every combination of values gives the same status as the defaults, on the
    fixed small instances of `tests/test_encodings.py`, for CDCL and DPLL. The
    instances include SAT and UNSAT ones.
11. On instances small enough to list every solution:
    - `implied_clauses` keeps the same set of models;
    - `node_colors` keeps the same set of decoded answers;
    - each answer with `symmetry_breaking` is also an answer without it, and
      each answer without it is a copy (by the symmetry in the table below) of
      an answer that is kept.
12. Each SAT answer passes the problem's own check. The `check` functions and
    the decoders do not change.
13. `estimate()` counts the clauses of the chosen values. The size guard and
    the preview therefore use the real size.

*Presets and docs*

14. There are six new presets with the label `encodings`: one for the complete
    solvers and one for local search, for each of Sudoku, N-Queens and Graph
    Coloring. "Presets" below gives their values.
15. `docs/algorithms/encodings.md` describes each value: its clauses, its size
    and why it is correct. `docs/guide/user-guide.md` and
    `docs/guide/benchmarking.md` describe the fields and the presets.
    `docs/guide/adding-a-problem.md` tells the author of a new problem when to
    offer the fields and which test tables to extend.

### NICE TO HAVE

Each one is a task of its own, and no other feature needs it. The owner drops
one by closing its issue as "not planned". Each reuses the field
`symmetry_breaking`, its explanation rule (MUST 8) and its tests (MUST 10 to 13).

1. **Hamiltonian Path:** a path and its reverse are copies.
2. **N-Queens:** a board and its left-right mirror are copies.
3. **Independent Set and Clique:** the k slots can hold the same nodes in any
   order. The field shows only with `set_encoding` = `slots`.

### MUST NOT

1. Change a solver.
2. Add a dependency.
3. Promise that a value is faster. The presets answer that question.

## Non-goals

- **A generator for Sudoku puzzles with exactly one solution.** Tempting,
  because generated puzzles can have thousands of solutions, which hides the
  effect of the implied clauses. It is a feature of its own: it must solve
  each puzzle again and again while it generates it. Idea #592 (count the
  solutions) is the closer home.
- **The smallest number of colors of a graph.** It is part of idea #592,
  together with the largest clique. Until then, a benchmark that sweeps
  `colors` over `"2..6"` shows where UNSAT turns into SAT.
- **Rotations and the other mirrors of N-Queens.** The left-right mirror needs
  only unit clauses. The others need clauses that compare whole boards.
- **Symmetry breaking for Sudoku.** The givens break the symmetry already.
- **Implied clauses for Hamiltonian Path.** It already has "each node has a
  position".
- **Finding such clauses in any CNF.** That is Part C of #388.

## Architecture and contracts

### What each value adds

n is the size of the grid or board, or the number of nodes. k is the number of
colors, or the target size of a set.

| Problem | Field and value | Clauses | Number |
|---|---|---|---|
| Sudoku | `implied_clauses` = `on` | each digit appears at least once in each row, column and box | 3n^2 more (243 for 9x9) |
| N-Queens | `implied_clauses` = `on` | each column has at least one queen | n more |
| Graph Coloring | `symmetry_breaking` = `on` | the nodes of one clique get the colors 1, 2, 3, ... as unit clauses | at most k more |
| Graph Coloring | `node_colors` = `at_least_one` | leaves out "at most one color" for each node | n k(k-1)/2 fewer |
| Hamiltonian Path (nice to have) | `symmetry_breaking` = `on` | node 1 is not in the positions after ceil(n/2) | floor(n/2) more |
| N-Queens (nice to have) | `symmetry_breaking` = `on` | the queen of row 1 is not in the columns after ceil(n/2) | floor(n/2) more |
| Independent Set, Clique (nice to have) | `symmetry_breaking` = `on` | slot s holds a smaller node number than slot s+1 | (k-1) n(n-1)/2 more |

Added clauses come after all the others. No value adds a variable.

**The clique.** A greedy search takes the nodes by falling degree, then by
rising number, and keeps each node that is adjacent to all the kept ones. The
same graph always gives the same clique. The clique need not be the largest
one. When it has more than k nodes, only the first k get a color. The formula
is then UNSAT, as it is without the field.

**Why each one is correct.**

- *Sudoku and N-Queens:* n cells hold n different digits, so each digit
  appears. n queens stand in n rows and no two share a column, so each column
  has one.
- *Colors:* the nodes of a clique all have different colors, and the names of
  the colors do not matter. So any coloring can be renamed until the clique
  has 1, 2, 3, ...
- *`at_least_one`:* a node with several colors can drop all but one, and no
  edge breaks. The decoder already takes the lowest color.
- *Path and mirror:* the reverse moves position i to n+1-i, and the mirror
  does the same to a column. One of the two copies is always in the first
  half. For odd n, both copies stay when the node or the queen is exactly in
  the middle.
- *Slots:* any set of k nodes can be sorted, and only the sorted order stays.

A throwaway script compared the answer sets of every row of the table with
the defaults on small random instances and found no difference from these
rules. The tests of MUST 10 and 11 repeat this in the repository.

### Fields

Each field is a `ParamField` of the kind `choice` with two values:

```python
ParamField("implied_clauses", "Implied clauses", "choice", default="off",
           choices=(Choice("off", "Off", "<text>"), Choice("on", "On", "<text>")),
           sweepable=True, help="<text>")
```

The Solve page already draws a short choice as a two-button control
(Off / On). The builder draws it as two chips, and both can be selected.
The labels of `node_colors` are "Exactly one" and "At least one".

What a user sees on each problem:

| Problem | Encoding fields today | New fields | New, nice to have |
|---|---|---|---|
| Sudoku | At-most-one encoding | Implied clauses | |
| N-Queens | At-most-one encoding | Implied clauses | Symmetry breaking |
| Graph Coloring | none | Symmetry breaking, Colors per node | |
| Hamiltonian Path | At-most-one encoding | | Symmetry breaking |
| Independent Set, Clique | Set encoding | | Symmetry breaking (with `slots`) |

The explanations are texts such as these. The tooltip shows the text of the
selected value.

| Field | Value | Text |
|---|---|---|
| Sudoku, Implied clauses | On | "Sudoku: also says that each digit appears at least once in every row, column and box. The solutions stay the same. 243 more clauses for 9x9." |
| N-Queens, Implied clauses | On | "N-Queens: also says that every column has a queen. The solutions stay the same. n more clauses." |
| Graph Coloring, Symmetry breaking | On | "Graph Coloring: gives fixed colors to nodes that are all joined to each other. It removes copies of a coloring with the colors swapped. At most k more clauses." |
| Graph Coloring, Colors per node | At least one | "Graph Coloring: leaves out the clauses that forbid two colors on a node. The answer uses the lowest color. k(k-1)/2 fewer clauses per node." |

`help` of the field holds the text that the builder shows. Each text names its
problem, because a benchmark with several problems shows one text per field:
that of the first problem, or of the first one that always shows the field.

### Presets

Each preset keeps the style of the existing `encodings_*` presets: a complete
one (CDCL and DPLL, 1 repeat) and a local one (WalkSAT and ProbSAT, 5
repeats), with a 30 s limit and the DPLL cap.

| Problem | Compared | Instances |
|---|---|---|
| Sudoku | `implied_clauses` off, on x `amo_encoding` pairwise, sequential | generated 9x9 and 16x16, several givens percentages |
| N-Queens | `implied_clauses` off, on x `amo_encoding` pairwise, sequential | several board sizes |
| Graph Coloring | `symmetry_breaking` off, on x `node_colors` exactly_one, at_least_one | G(n,d) with k = 3 and k = 5, with degrees near the point where such graphs stop being k-colorable, so that SAT and UNSAT both occur |

A pilot run picks the sizes, by the rule in
[Benchmarking](../../guide/benchmarking.md#encoding-presets-fourteen-presets-preset-label-encodings):
the slowest solver reaches the limit on some cases but not on all. The
colors can be swapped in 6 ways for k = 3 and in 120 ways for k = 5, so k = 5
gives symmetry breaking more to remove.

## Main flow and failures

1. The user opens Graph Coloring on the Solve page. The form shows Symmetry
   breaking (Off) and Colors per node (Exactly one).
2. The user selects On. The tooltip says what On adds, and the preview shows
   the new estimate.
3. The user starts the job. The encoder builds the graph, finds the clique and
   adds its unit clauses after the other clauses.
4. The solver answers SAT, and the decoder reads the colors as before.
5. The problem's check passes. **Success point:** the job shows a verified
   coloring, and its parameters have `symmetry_breaking` = `on`.

Failure paths:

- **A rule removes too much.** The solver answers UNSAT for an instance that
  has a solution. There is no answer to check. The app flags the UNSAT only
  where the problem knows its status in advance (generated Sudoku, N-Queens),
  and a graph problem shows it as a normal result. The tests of MUST 10 and 11
  are the protection: they fail, and the task is not done.
- **A rule leaves out too much.** The decoded answer breaks a rule. The
  problem's check fails, and the job shows the answer as not verified, with
  the check's message.
- **The formula is too large.** The estimate of the chosen values is above
  `MAX_CLAUSES`. The form shows the size error before a job starts, as today.
- **The user stops the job during the clique search.** An encoder never asks
  whether to stop. As today, the job stops when the encoding ends, or the
  manager ends the process. The search is one pass over the nodes, so it
  delays the stop little.
- **A value is not valid** (`"implied_clauses": "maybe"`). The server refuses
  the request with the field's name and the valid values.

## Solutions and decision

**A. One choice field per addition, on the problem (chosen).** The encoder
knows the problem and adds the clauses. Forms, validation, sweeps and CSV
columns come from the field. This follows ADR 0014.

**B. A detector that works on any CNF** (Part C of #388). It finds the shapes
of the constraints in the finished formula and adds the clauses that they
imply. It would also work for an uploaded formula, and no encoder changes. It
costs a search for cliques in the graph of "not both" clauses. It does not see
the groups of `sequential` and the other compact encodings. It cannot find the
clique colors or the slot order without a general search for symmetries.

The deciding reason: only A gives every addition of this plan, with every
`amo_encoding`. A also gives B its test later: on a plain Sudoku, B must find
exactly the clauses of `implied_clauses`.

**Downside of A:** an uploaded CNF gets nothing, and each encoder and its
`estimate()` get one more branch per field.

### Considered and rejected

- **A real switch (`bool`).** Rejected: the benchmark builder draws one
  switch with one position, so a user cannot select both values. The server
  also does not split the text `"off, on"` for a switch. A choice looks like a
  switch on the Solve page and needs no new input.
- **More values of `amo_encoding`.** Rejected: the additions could then not be
  combined with each at-most-one encoding.
- **"Node 1 gets color 1"** instead of a clique. Rejected: it is a clique of
  one node, so it removes fewer copies.
- **The word "redundant clauses".** Rejected for "implied clause", which says
  why the clause is allowed.

## Quality targets

| Measure | Target | Condition |
|---|---|---|
| Clauses of the defaults | the same clauses in the same order | the instances of `tests/test_encodings.py`, before and after |
| Estimate of each combination | equal to the built formula, or above it by at most 5% or k clauses, whichever is larger | the same instances. The size of the clique is known only after the graph is built, so `estimate()` counts min(k, n) unit clauses |

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| A symmetry rule is wrong for a rare instance | a false UNSAT that the app does not show as wrong | MUST 10 and 11, with graphs of 1 node, without edges, with a clique larger than k, and with k = 1 | no |
| Two symmetry rules on one problem can be correct alone and wrong together | a false UNSAT | no problem in this plan has two. A later one needs its own proof and its own test | no |
| Sudoku with many solutions hides the effect | the preset shows no difference | use 16x16 and several givens percentages, and say it in the guide | no |
| Symmetry breaking can make local search slower, because fewer solutions are left | WalkSAT and ProbSAT get worse | an expected result, not a defect. The local presets show it | no |
| Runs with `off` and `on` get other derived solver seeds, because the field is a case parameter ([ADR 0023](../../adr/0023-only-changed-parameters-count-in-a-derived-seed.md)) | single local-search runs are not comparable one to one | the same as for `amo_encoding` today: compare over the 5 repeats | no |
| A benchmark with several problems shows only the first problem's explanation of a shared field | the text describes another problem | each text names its problem. The Solve page is always right | no |
| The first field sets the pattern (choices, explanation, label, tests) for the others | each later task copies a mistake in it | the task that adds `implied_clauses` is rated hard, and the other fields are blocked by it | no |
| An optional task stays open for long | the plan's closing task waits for it | the owner closes it as "not planned" or moves it to an idea | no |
