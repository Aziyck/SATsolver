# Encodings: from problems to CNF

Every problem in WizSAT is solved the same way: it is **reduced** to a
boolean formula in conjunctive normal form (CNF), a SAT solver looks for a
satisfying assignment, and the assignment is **decoded** back into an answer
(a filled Sudoku, a coloring, a path). The formula is satisfiable exactly when
the original instance has a solution, and the reduction takes polynomial
time. These are concrete examples of the polynomial reductions behind
NP-completeness.

This page describes each encoding as implemented in `problems/`. Sizes are
the ones `estimate()` reports.

Some problems let the user choose how a part of the formula is written, or
add clauses to it, or leave out clauses that it does not need. The choice is
a field of the problem:

| Problem | Field | Choices |
|---|---|---|
| Sudoku, N-Queens, Hamiltonian Path | `amo_encoding` ([at-most-one encodings](#at-most-one-encodings)) | `pairwise` (default), `sequential`, `commander`, `product`, `binary` |
| Sudoku, N-Queens | `implied_clauses` (implied clauses of [Sudoku](#implied-clauses-of-sudoku) and [N-Queens](#implied-clauses-of-n-queens)) | `off` (default), `on` |
| Independent Set, Clique | `set_encoding` ([set encodings](#set-encodings)) | `slots` (default), `counter` |
| Graph Coloring, N-Queens, Hamiltonian Path | `symmetry_breaking` (symmetry breaking of [Graph Coloring](#symmetry-breaking-of-graph-coloring), [N-Queens](#symmetry-breaking-of-n-queens) and [Hamiltonian Path](#symmetry-breaking-of-hamiltonian-path)) | `off` (default), `on` |
| Independent Set, Clique, only with `set_encoding` = `slots` | `symmetry_breaking` ([symmetry breaking of the slots](#symmetry-breaking-of-the-slots)) | `off` (default), `on` |
| Graph Coloring | `node_colors` ([colors per node](#graph-coloring)) | `exactly_one` (default), `at_least_one` |
| Random 3-SAT, DIMACS input | none | one fixed encoding |

Every choice of a field gives the same answers, except `symmetry_breaking`: it
removes copies of an answer and keeps at least one of them.

## CNF in a nutshell

A formula is a list of clauses; a clause is a list of literals; a literal is
a variable number, negative when negated. In Python and in DIMACS files:

```text
(x1 or not x2) and (x2 or x3) and (not x1)        [[1, -2], [2, 3], [-1]]

p cnf 3 3
1 -2 0
2 3 0
-1 0
```

A clause is satisfied when at least one of its literals is true; the formula
is satisfied when all clauses are. Checking an assignment takes one pass over
the clauses (`sat_core/verify.py`), but finding one is the hard part: that
gap between *verifying* and *searching* is the heart of P vs NP.

## Three reusable patterns

Almost every encoding below is built from the same constraints over a group
of variables `x1..xk`:

| Pattern | Clauses | Count |
|---|---|---|
| **at least one** | `x1 or x2 or ... or xk` | 1 |
| **at most one** (pairwise) | `not xi or not xj` for every pair i < j | k(k-1)/2 |
| **exactly one** | at least one + at most one | 1 + k(k-1)/2 |

The pairwise at-most-one is the simplest encoding and adds no helper
variables, at the cost of a quadratic number of binary clauses. Binary
clauses are cheap for unit propagation, so it is the default.

## At-most-one encodings

A problem that offers the field `amo_encoding` ("At-most-one encoding") writes
every at-most-one group in the chosen encoding. Today Sudoku, N-Queens and
Hamiltonian Path offer it. The encodings live once, in the table
`AMO_ENCODINGS` in `problems/encoding.py`: each entry has its form choice, its
clauses and its size. `at_most_one(literals, encoding, helpers)` gives the
clauses, `at_most_one_size(k, encoding)` the counts that `estimate()` uses,
and `amo_encoding_field()` the field. A new encoding is one more entry.

| Encoding | Helper variables | Clauses | k = 9 (helpers, clauses) | k = 25 | k = 50 |
|---|---|---|---|---|---|
| `pairwise` (default) | 0 | k(k-1)/2 | 0, 36 | 0, 300 | 0, 1225 |
| `sequential` | k-1 | 3k-4 | 8, 23 | 24, 71 | 49, 146 |
| `commander` | about k/2 | under 3k | 3, 21 | 11, 69 | 25, 145 |
| `product` | 2 sqrt(k) to 4 sqrt(k) | under 3k | 6, 24 | 10, 70 | 27, 142 |
| `binary` | ceil(log2 k) | k ceil(log2 k) | 4, 36 | 5, 125 | 6, 300 |

The `commander` and `product` rows have exact counts, which `at_most_one_size`
computes by following the recursion; the formulas show only how they grow.

- **pairwise**: `not xi or not xj` for every pair i < j.
- **sequential** (sequential counter, Sinz 2005): helper `si` means "one of
  `x1..xi` is true". The clauses are `not x1 or s1`, then for 1 < i < k
  `not xi or si`, `not s(i-1) or si` and `not xi or not s(i-1)`, and last
  `not xk or not s(k-1)`. A second true literal meets a set `s` and fails.

- **commander** (Klieber and Kwon 2007): cut the group into parts of 3
  literals. Each part of 2 or 3 literals gets a commander variable `c`, with
  the clauses `not xi or c` for each literal of the part and the pairwise
  clauses of the part. A part of one literal is its own commander. The
  commanders are an at-most-one group of their own, written the same way
  until at most 5 remain, which are written pairwise. Two true literals in one
  part break its pairwise clause; in two parts they set two commanders, which
  break the next level. Only "literal implies commander" is written, so a
  commander may be true while its part is empty. That does not change the
  models of the readable variables. Helper variables: k/3 + k/9 + ..., about
  k/2. Clauses: 6 per full part plus the next level, under 3k.
- **product** (Chen 2010): put the literals in a grid with q = ceil(sqrt k)
  columns and ceil(k/q) rows, numbered along the rows. Helper `ri` stands for
  row i and `cj` for column j. The clauses are `not x or r(row of x)` and
  `not x or c(column of x)` for each literal. The row variables and the column
  variables are each an at-most-one group of their own, written with the
  product encoding until at most 6 remain, which are written pairwise. Two
  true literals differ in their row or in their column, so they set two row
  variables or two column variables. Helper variables: rows + columns, plus
  those of the two smaller groups: 2 sqrt(k) when the smaller groups are
  pairwise (k = 25: 10), up to about 4 sqrt(k) when they recurse (k = 50:
  27). Clauses: 2k plus those of the two smaller groups, under 3k.
- **binary** (Frisch and others 2005): number the literals 0 to k-1. The
  helpers are b = ceil(log2 k) bits `b1..bb`. For literal number i and each
  bit j, the clause is `not x or bj` when bit j of i is 1 and `not x or not
  bj` when it is 0. Two different numbers differ in one bit, so two true
  literals would need that bit both true and false. Helper variables: b.
  Clauses: k b. It has the fewest helper variables. Against `pairwise`, it
  has as many clauses for k = 7 and k = 9, and fewer for k = 8 and for k = 10
  and more.

A group of at most 2 literals is always written pairwise, whatever the choice:
one clause, with no helper variables, beats every other encoding. `commander`
writes a group of at most 5 pairwise, and `product` a group of at most 6, also
inside their recursion. Up to these sizes, pairwise has no more clauses than
their own form, and it has no helper variables (`COMMANDER_PAIRWISE_UP_TO` and
`PRODUCT_PAIRWISE_UP_TO`). For example, on a group of 4, `product` would write
4 helpers and 10 clauses against 6 pairwise. So a 4x4 Sudoku with `commander`
or `product` gets the clauses of `pairwise`. `sequential` and `binary` write
it in their own way.

**Helper variables** are numbered by `HelperVars`, one after the other,
starting right after the highest readable number of the instance (for a
9x9 Sudoku, after 90909). So the readable numbers are the same for every
choice, and a decoder that reads them ignores the helpers. Every choice has
the same solutions on the readable variables; `tests/test_encodings.py`
checks it for each problem that offers the field.

## Exactly k: the sequential counter

`exactly_k(literals, k, helpers)` in `problems/encoding.py` allows exactly k
of n literals to be true. It extends the sequential counter of Sinz (2005)
from "at most k" to "exactly k". Independent Set and Clique use it for
their `counter` choice. `exactly_k_size(n, k)` gives the counts for `estimate()`.

- Helper `r(i, j)`, for 1 <= j <= min(i, k), means "at least j of `x1..xi`
  are true". A register with j > i is always false and gets no variable.
- Up: `not xi or r(i,1)`; `not xi or not r(i-1,j-1) or r(i,j)`;
  `not r(i-1,j) or r(i,j)`. A true literal or an earlier register sets the
  register.
- Down: `not r(i,j) or xi or r(i-1,j)`, and for j > 1
  `not r(i,j) or r(i-1,j-1) or r(i-1,j)`. A register is true only when the
  count reaches j.
- At most k: `not xi or not r(i-1,k)`, for each i > k.
- At least k: the unit clause `r(n,k)`.

The clauses fix every register both ways, so each allowed assignment of the
literals has exactly one assignment of the helpers. For k = 0 the counter is
n unit clauses `not xi`.

Size: H = n k - k(k-1)/2 helper variables and 4H - 2k + 1 clauses. For n = 20
and k = 5: 90 helpers and 351 clauses.

"At least k" alone would need fewer clauses, but the decoded set could then
have more than k nodes, and each problem's check would have to change.

## Set encodings

A problem that offers the field `set_encoding` ("Set encoding") chooses how
its k chosen nodes become clauses. Today Independent Set and Clique offer it.
`set_encoding_field()` in `problems/independent_set.py` builds the field for
both problems.

| Encoding | Variables a decoder reads | Helper variables | Clauses per forbidden pair of nodes |
|---|---|---|---|
| `slots` (default) | `x(s, v)`: slot s holds node v, n k of them | 0 | k^2 (Independent Set) or k(k-1) (Clique) |
| `counter` | one per node, numbers 1..n | n k - k(k-1)/2 | 1 |

- **slots**: each of the k slots holds exactly one node, and no node fills
  two slots. A forbidden pair of nodes is repeated for every pair of slots.
- **counter**: [`exactly_k`](#exactly-k-the-sequential-counter) allows
  exactly k chosen nodes. A forbidden pair of nodes is one clause.

Unlike the at-most-one choices, the two choices read different variables.
Both give the same decoded sets of nodes. The sections on
[Independent Set](#independent-set) and [Clique](#clique) give the exact
sizes.

## Readable variable numbers

Variables are numbered so that a DIMACS file can be read by eye
(`problems/encoding.py`):

- `sudoku_var(r, c, v) = r*10000 + c*100 + v`: `10203` is "row 1, column 2
  holds 3";
- `readable_pair_var(a, b, max_b) = a*100 + b`, with more digits for b when
  `max_b >= 100`: `color_var(2, 3, 10) = 203` is "node 2 has color 3", and
  `readable_pair_var(2, 101, 101) = 2101`.

The numbers are sparse (a 9x9 Sudoku uses 729 variables with numbers up to
90909). The solvers do not care; the CNF header counts the largest number.

## Sudoku

`problems/sudoku.py`, n x n with n in {4, 9, 16, 25} and boxes of
sqrt(n) x sqrt(n).

- Variable `x(r, c, v)`: cell (r, c) holds value v.
- Each cell holds **exactly one** value.
- Each value appears **at most once** in every row, every column and every
  box. (Together with "every cell has a value" this forces each value to
  appear exactly once per unit.)
- Each given is a **unit clause** `x(r, c, v)`.

The at-most-one groups are the 4 n^2 groups of n literals: each cell, and
each value in each row, column and box. They are written in the
[at-most-one encoding](#at-most-one-encodings) chosen by `amo_encoding`.

Size with `pairwise`: n^3 variables; n^2 + 4 n^2 C(n,2) + givens clauses.
For 9x9 that is 729 variables and 11,745 clauses plus the givens. With
`sequential`: n^3 + 4 n^2 (n-1) variables and n^2 + 4 n^2 (3n-4) + givens
clauses; for 9x9, 3,321 variables and 7,533 clauses plus the givens.

Decoding reads, for every cell, the value whose variable is true. The check
verifies the rows, columns, boxes and that the givens were kept.

Generated puzzles start from a random valid grid (a shuffled canonical
solution) and keep a chosen percentage of cells; they are always
satisfiable, though not necessarily with a unique solution.

### Implied clauses of Sudoku

With `implied_clauses` = `on`, each value also appears **at least once** in
every row, every column and every box. For the value v and the row r, the
clause is `x(r, 1, v) or x(r, 2, v) or ... or x(r, n, v)`. Columns and boxes
have the same form.

- **Size:** 3 n^2 more clauses of n literals (243 for 9x9), and no new
  variable. The number is the same for every `amo_encoding`.
- **Order:** they come after all the other clauses, so the formula starts with
  the clauses of `off`.
- **Why it is correct:** a row has n cells, each cell holds a value, and no
  value appears twice. So the n cells hold n different values, which are all
  the values. The same holds for a column and a box. The added clauses
  therefore follow from the others, and the solutions stay the same.

They let unit propagation find a value that has only one cell left in a row,
column or box. Without them, a solver finds that only by search.

## N-Queens

`problems/n_queens.py`, an n x n board.

- Variable `x(r, c)`: a queen stands on (r, c).
- Each row has **at least one** queen and **at most one** queen.
- Each column has **at most one** queen (n queens in n rows then fill every
  column exactly once).
- Each diagonal, in both directions, has **at most one** queen.

The at-most-one groups are the n rows and the n columns, n literals each,
and the 4n - 6 diagonals of 2 or more cells. A diagonal of length k is a
group of k literals; each direction has two diagonals of each length 2 to
n-1 and one of length n. The groups are written in the
[at-most-one encoding](#at-most-one-encodings) chosen by `amo_encoding`.

Size with `pairwise`: n^2 variables; n + 2 n C(n,2) + (pairs of cells
sharing a diagonal) clauses, about 5n^3/3 for large n. With `sequential`, a
group of k literals adds k-1 helper variables and 3k-4 clauses, so the
clauses grow as about 10n^2 instead of n^3. For 8x8, `pairwise` gives 64
variables and 736 clauses, and `sequential` 270 variables and 592 clauses.
For 40x40, `pairwise` gives 1,600 variables and 103,520 clauses, and
`sequential` 7,758 variables and 18,288 clauses. The expected answer is UNSAT for n = 2 and
n = 3 and SAT otherwise, which benchmarks use as a correctness check.

### Implied clauses of N-Queens

With `implied_clauses` = `on`, each column also has **at least one** queen. For
the column c, the clause is `x(1, c) or x(2, c) or ... or x(n, c)`.

- **Size:** n more clauses of n literals, and no new variable. The number is
  the same for every `amo_encoding`.
- **Order:** they come after the clauses of the rules, so the formula starts
  with the clauses of `off`. Only the symmetry-breaking clauses come later.
- **Why it is correct:** each of the n rows has a queen, and no two queens
  share a column. So the n queens stand in n different columns, which are all
  the columns.

They let unit propagation place a queen in a column that has only one free cell.

### Symmetry breaking of N-Queens

A board and its left-right mirror are two solutions. With `symmetry_breaking`
= `on`, the queen of row 1 is not in the columns after ceil(n/2). The clauses
are the unit clauses `not x(1, c)` for each such column c.

- **Size:** n/2 more clauses, rounded down, and no new variable. The number is
  the same for every `amo_encoding`.
- **Order:** they come after all the other clauses, also after the implied
  clauses.
- **Why it is correct:** the mirror moves the queen in column c to column
  n+1-c, and no two queens start to attack each other. So a solution with the
  queen of row 1 in the right half has a mirror with it in the left half. For
  odd n, both boards stay when that queen is in the middle column.

## Graph coloring

`problems/graph_coloring.py`: can the nodes be colored with k colors so that
neighbours differ?

- Variable `x(v, c)`: node v has color c (`color_var(v, c, k)`).
- Each node has **at least one** color.
- With `node_colors` = `exactly_one` (the default), each node has **at most
  one** color.
- For every edge (u, v) and every color c: `not x(u,c) or not x(v,c)`.

Size: n k variables; n + n C(k,2) + |E| k clauses with `exactly_one`.

`at_least_one` leaves out the "at most one color" clauses: n k(k-1)/2 fewer
clauses, and no new variable. The other clauses keep their order.

- **Why it is correct:** a node with several colors can drop all but one, and
  no edge clause breaks. So the graph has a coloring exactly when the formula
  is satisfiable.
- **Answer:** the decoder takes the lowest color of each node. The set of
  decoded colorings is the same for both values. `extra_colors` lists every
  color of each node that has two or more.

Example: for edge (1, 2) and color 3 the clause is `-103 -203 0`.

### Symmetry breaking of Graph Coloring

The names of the colors do not matter: the same coloring with two colors
swapped is another solution. With `symmetry_breaking` = `on`, the nodes of one
**clique** (nodes that are all adjacent to each other) get the colors
1, 2, 3, ... The clauses are the unit clauses `x(v1, 1)`, `x(v2, 2)`,
`x(v3, 3)` and so on.

- **The clique:** `greedy_clique` takes the nodes by falling degree, then by
  rising number. It keeps each node that is adjacent to all the kept ones. The
  same graph always gives the same clique, which is not always the largest one.
- **Size:** one more clause for each node of the clique, at most k, and no new
  variable. The size of the clique is known only once the graph is built, so
  `estimate()` counts min(k, n) clauses.
- **Order:** they come after all the other clauses, so the formula starts with
  the clauses of `off`.
- **Why it is correct:** in any coloring, the nodes of a clique all have
  different colors. So the colors can be renamed until the clique has
  1, 2, 3, ..., and no edge breaks. Each coloring is therefore a renamed copy
  of one that is kept.
- **A clique with more than k nodes:** only its first k nodes get a color. The
  formula is UNSAT, as it is with `off`.
- **With `node_colors` = `at_least_one`:** the decoder takes the lowest color
  of a node, and that is still the fixed one. The node with color c is adjacent
  to the nodes with the colors 1 to c-1, so it cannot have a lower color.

With k colors and a clique of m nodes (m at most k), one coloring out of every
k!/(k-m)! stays: 8 of the 48 colorings of a path of 5 nodes with 3 colors.

## Hamiltonian path

`problems/hamiltonian_path.py`: is there a path that visits every node
exactly once?

- Variable `x(i, v)`: position i of the path holds node v.
- Each position holds **exactly one** node.
- Each node appears at **exactly one** position.
- For every position i < n and every ordered pair (u, v) of distinct,
  **non-adjacent** nodes: `not x(i,u) or not x(i+1,v)`.

The at-most-one groups are the 2n groups of n literals: each position, and
each node. They are written in the
[at-most-one encoding](#at-most-one-encodings) chosen by `amo_encoding`.
Helper variables are numbered after `x(n, n)`; the decoder reads only the
`x(i, v)` variables.

Size with `pairwise`: n^2 variables; 2 (n + n C(n,2)) + (n-1)(n(n-1) - 2|E|)
clauses. Sparse graphs have many non-edges, so this grows like n^4 in the
worst case; the size guard refuses instances that would be too large.
Another encoding adds 2n h helper variables and replaces the 2n C(n,2)
pairwise clauses with 2n c clauses, where (h, c) is its size for a group of
n in the table above. The non-edge clauses do not change, so on sparse
graphs the gain is small.

### Symmetry breaking of Hamiltonian Path

A path read backwards is also a path. With `symmetry_breaking` = `on`, node 1
is not in the positions after ceil(n/2). The clauses are the unit clauses
`not x(i, 1)` for each such position i.

- **Size:** n/2 more clauses, rounded down, and no new variable. The number is
  the same for every `amo_encoding`.
- **Order:** they come after all the other clauses.
- **Why it is correct:** the reverse moves position i to position n+1-i, and
  the graph is undirected, so the reverse is also a path. A path with node 1 in
  the second half has a reverse with it in the first half. For odd n, both
  paths stay when node 1 is in the middle position.

## Independent set

`problems/independent_set.py`: are there k nodes with no edge between any
two of them? The field `set_encoding` ("Set encoding") chooses between two
encodings with the same solutions. A request without it reads as `slots`.

**`slots`** (the default):

- Variable `x(s, v)`: slot s (1..k) of the set holds node v.
- Each slot holds **exactly one** node; each node fills **at most one** slot.
  The slots turn "at least k nodes" into "exactly k distinct nodes", which is
  equivalent for this decision problem.
- For every edge (u, v) and every pair of slots (s, t): `not x(s,u) or not
  x(t,v)`.

Size: n k variables; k + k C(n,2) + n C(k,2) + |E| k^2 clauses.

**`counter`**:

- Variable `v`: node v is chosen (numbers 1..n).
- [`exactly_k`](#exactly-k-the-sequential-counter) allows exactly k chosen
  nodes. Its helper variables come after n.
- For every edge (u, v): `not u or not v`.

Size: n + H variables, with H = n k - k(k-1)/2; 4H - 2k + 1 + |E| clauses.
The slots repeat each edge k^2 times and each node k times; the counter
writes each once. The answer reads only the node variables.

### Symmetry breaking of the slots

The k slots can hold the same nodes in any order, so with `slots` each set
is k! solutions. With `symmetry_breaking` = `on`, slot s holds a smaller node
number than slot s+1. The clauses are `not x(s, u) or not x(s+1, v)` for each
slot s below k and each pair of nodes with u > v.

- **Size:** (k-1) n(n-1)/2 more clauses of 2 literals, and no new variable.
  This is 44,550 for 100 nodes and k = 10.
- **Order:** they come after all the other clauses.
- **Why it is correct:** any set of k nodes can be sorted, and only the sorted
  order stays. So exactly one of the k! solutions of each set is left.
- **With `counter`:** each set is one solution already. The field is hidden
  there and reads as `off`.

## Clique

`problems/clique.py`: are there k nodes that are all pairwise adjacent?
It offers the same field `set_encoding` as Independent Set, with the same
two choices. A request without it reads as `slots`.

**`slots`** (the default): the slots of Independent Set, with the edge rule
reversed. For every pair of **non-adjacent** nodes (u, v) and every pair of
distinct slots (s, t): `not x(s,u) or not x(t,v)`. The field
`symmetry_breaking` adds the same clauses as for Independent Set
([symmetry breaking of the slots](#symmetry-breaking-of-the-slots)).

Size: n k variables; k + k C(n,2) + n C(k,2) + |non-edges| k(k-1) clauses.

**`counter`**: one variable per node (numbers 1..n),
[`exactly_k`](#exactly-k-the-sequential-counter) with its helpers after n,
and `not u or not v` for every pair of non-adjacent nodes (u, v).

Size: n + H variables, with H = n k - k(k-1)/2; 4H - 2k + 1 + |non-edges|
clauses. A dense graph has few non-edges, so the counter is then mostly the
cost of `exactly_k`.

Clique in G and independent set in the complement of G are the same
question, which the graph suite preset makes visible: dense graphs have
k-cliques and no independent k-sets, sparse ones the reverse.

## Random 3-SAT

`problems/random_3sat.py`: n variables, m = round(n x ratio) clauses, each
over three distinct variables with random signs.

| Mode | How it is built | Answer |
|---|---|---|
| Random | clauses drawn uniformly | unknown in advance |
| Planted SAT | draw a hidden assignment, keep only clauses it satisfies | SAT |
| Forced UNSAT | add the 8 sign patterns over 3 random variables, then random clauses | UNSAT |
| Mixed | planted with probability "SAT share", forced UNSAT otherwise | known per formula |

The eight clauses `(+-a or +-b or +-c)` forbid every assignment of a, b, c,
so a forced formula is unsatisfiable whatever the other clauses are.

For plain random formulas the **ratio** decides the difficulty. Below about
4.26 clauses per variable almost all formulas are satisfiable and easy;
above it almost all are unsatisfiable and, far enough above, easy to refute;
near 4.26 the probability of satisfiability drops sharply and solvers work
hardest. The *phase transition* preset shows both effects.

Generation is deterministic for a given (n, m, mode, SAT share, seed).

## DIMACS input

`problems/dimacs_input.py` takes any CNF in DIMACS format and solves it as
is; the answer is the assignment. The parser (`sat_core/dimacs.py`) accepts
comments anywhere, clauses spread over several lines, a missing header, and
a header whose counts are wrong (with a warning), and reports errors with line
numbers.

Files written by WizSAT start with

```text
c wizsat {"problem": "graph_coloring", "params": {...}}
```

so the app can reopen them as the problem they came from. Other SAT tools
ignore comment lines.

## Graphs for the graph problems

The four graph problems share their inputs (`problems/graph.py`):

| Mode | Graph | Parameters |
|---|---|---|
| `G(n,p)` | each of the C(n,2) possible edges independently with probability p (Erdos-Renyi) | n, p |
| `G(n,m)` | exactly m edges chosen uniformly (capped at C(n,2), the complete graph) | n, m |
| `G(n,d)` | `G(n,m)` with m = round(n d / 2), since the degrees of a graph sum to 2m | n, average degree d |
| Manual | the edges you type, such as `1-2, 2-3` | n, edges |

Random graphs depend only on the graph fields and the seed, so in a graph
suite every problem sees the same graph.

## Verification

After a solver answers SAT, two independent checks run:

1. `sat_core/verify.check_assignment` evaluates every clause under the model;
2. the problem's `check()` validates the decoded answer against the original
   instance (for example "no two queens attack", "adjacent nodes have
   different colors").

The first catches solver bugs, the second catches encoding bugs. A result is
shown as **Verified** only when both pass.
