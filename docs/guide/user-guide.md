# User guide

WizSAT has four pages, listed in the left sidebar: **Solve**, **Benchmarks**,
**Jobs** and **Learn**. The **Jobs** button in the top bar opens a drawer with
the running and recent jobs from any page, and the moon/sun button switches
between light and dark mode. The green "Live" dot means the page is receiving
live updates from the server. The red "Reconnecting" dot means the live
updates are paused, and the page connects again by itself. If the dot stays
red, check that WizSAT is still running.

Start the app with `python -m sat_web` (see the [README](../../README.md)).

## Solve

### Choose a problem

The Solve page opens with one card per problem:

| Problem | Question it asks | Answer shown as |
|---|---|---|
| Sudoku | fill an n x n grid (n = 4, 9, 16, 25) | the completed board, givens in bold |
| N-Queens | place n non-attacking queens | the chessboard |
| Graph Coloring | color the nodes with k colors, neighbours differ | the colored graph |
| Hamiltonian Path | visit every node exactly once along edges | the graph with the path highlighted |
| Independent Set | find k nodes with no edge between them | the graph with the chosen nodes |
| Clique | find k nodes that are all connected | the graph with the chosen nodes and their edges |
| Random 3-SAT | a random formula with n variables and m = n x ratio clauses | the truth assignment |
| DIMACS / CNF | any CNF formula you paste or open | the truth assignment |

The small (i) next to a problem's title explains its encoding.

### Fill in the input

The **Input** card holds the problem's parameters. Hover or read the grey help
text under each field. A few special inputs:

- **Graphs** (graph coloring, Hamiltonian path, independent set, clique) come
  from one of four generators:
  - `G(n,p)`: every possible edge appears with probability p;
  - `G(n,m)`: exactly m edges, chosen at random;
  - `G(n,d)`: average degree d, which means m = round(n x d / 2) edges;
  - `Manual`: type edges as `1-2, 2-3, 3 4` (one per line also works), or
    click two nodes in the preview to add or remove the edge between them.
- **Seed**: the same parameters and seed always give the same graph, puzzle or
  formula. Leave it blank for a random one; the seed that was used is recorded
  with the job so the instance can be rebuilt. The dice button picks a seed.
  A very large seed keeps all its digits.
- **Sudoku**: type into the grid (arrow keys move, Backspace clears), paste a
  whole puzzle as digits with `0` or `.` for empty cells, or switch the source
  to *Generated* to get a random puzzle with a chosen percentage of givens.
  Cells that break a rule turn red before you solve.
- **At-most-one encoding** (Sudoku, N-Queens, Hamiltonian Path): how each "at most one of these" group
  becomes clauses. *Pairwise* forbids every pair and adds no helper
  variables. The other four add helper variables on large groups and need
  fewer clauses there (on 9x9, all of them except *Binary*). *Sequential* adds a chain of helper
  variables. *Commander* gives each part of 3 literals a commander variable.
  *Product* puts the literals in a grid, with a variable per row and per
  column. *Binary* spells the number of the true literal in helper bits.
  *Commander* writes a group of at most 5 literals pairwise, and *Product* a
  group of at most 6. So on a 4x4 Sudoku they give the clauses of
  *Pairwise*.
  Every choice gives the same solutions; the answer reads only the cell,
  square or position variables. The size badge counts the helper
  variables. A benchmark can sweep it, and a case label names any encoding other than *Pairwise*. See
  [encodings](../algorithms/encodings.md).
- **Implied clauses** (Sudoku, N-Queens): *On* adds clauses that the other
  clauses already force, so the solutions stay the same. Sudoku: each digit
  appears at least once in every row, column and box (3n^2 clauses, 243 for
  9x9). N-Queens: every column has a queen (n clauses). It adds no variables
  and works with every at-most-one encoding. *Off* is the default. A benchmark
  can sweep it, and a case label names *On* as `implied=on`. See the encodings
  of [Sudoku](../algorithms/encodings.md#implied-clauses-of-sudoku) and
  [N-Queens](../algorithms/encodings.md#implied-clauses-of-n-queens).
- **Symmetry breaking** (Graph Coloring): the same coloring with two colors
  swapped is another solution. *On* gives the colors 1, 2, 3, ... to nodes that
  are all joined to each other, at most k clauses. It removes such copies and
  keeps at least one of each, so SAT stays SAT and UNSAT stays UNSAT. The size
  badge counts the most clauses that *On* can add. *Off* is the default. A
  benchmark can sweep it, and a case label names *On* as `symmetry=on`. See
  [encodings](../algorithms/encodings.md#symmetry-breaking-of-graph-coloring).
- **Symmetry breaking** (N-Queens, Hamiltonian Path): a mirrored board, or a
  path read backwards, is another solution. *On* keeps the queen of row 1 in
  the left half of the board, or node 1 in the first half of the path. For odd
  n, the middle column or position stays allowed. It adds
  n/2 clauses, rounded down, keeps at least one copy of each solution and works
  with every at-most-one encoding. *Off* is the default. A benchmark can sweep
  it, and a case label names *On* as `symmetry=on`. See the encodings of
  [N-Queens](../algorithms/encodings.md#symmetry-breaking-of-n-queens) and
  [Hamiltonian Path](../algorithms/encodings.md#symmetry-breaking-of-hamiltonian-path).
- **Colors per node** (Graph Coloring): *At least one* leaves out the clauses
  that forbid two colors on a node, k(k-1)/2 for each node. The answer uses
  the lowest color of each node, so the same colorings are possible, but the
  solver may find a different one. The graph draws a node with several colors
  as a pie, and a line under it lists the first 20 of them with their colors.
  *Exactly one* is the default. A benchmark can sweep it, and a case label names *At least one* as
  `node_colors=at_least_one`. See
  [encodings](../algorithms/encodings.md#graph-coloring).
- **Set encoding** (Independent Set, Clique): how the k chosen nodes become
  clauses. *Slots* gives the set k slots, each holding one node, and repeats
  each edge rule for every pair of slots. *Counter* has one variable per
  node, a counter of helper variables that allows exactly k chosen nodes, and
  one clause per edge rule: an edge for Independent Set, a missing edge for
  Clique. Every choice gives the same solutions. The size badge
  counts the helper variables. A benchmark can sweep it, and a case label
  names *Counter* as `set=counter`. See
  encodings for [Independent Set](../algorithms/encodings.md#independent-set)
  and [Clique](../algorithms/encodings.md#clique).
- **Symmetry breaking** (Independent Set, Clique): the k slots can hold the same
  nodes in any order, and each order is another solution. *On* keeps only the
  rising order of the node numbers. It adds (k-1) n(n-1)/2 clauses, so 44,550
  for 100 nodes and k = 10. The page shows the field only with the set encoding
  *Slots*, because *Counter* has no such copies. *Off* is the default. A
  benchmark can sweep it, and a case label names *On* as `symmetry=on`. See
  [encodings](../algorithms/encodings.md#symmetry-breaking-of-the-slots).
- **DIMACS / CNF**: paste the text or press **Open .cnf file**. Parse errors
  name the line. A formula or file name with a broken character (half of a
  two-part Unicode character) is refused too. Files exported by WizSAT
  remember which problem they came from; after solving one, **Open as that
  problem** reloads its parameters.
  Variable numbers may be sparse: the solvers renumber them inside when
  that saves memory, and the answer and the debug lines use the file's
  numbers.

The browser keeps the form between visits. A large pasted or loaded formula
can be too large for the browser to keep. The page then shows "This formula
is too large to keep in the browser; it is lost when you leave the page."

The badge in the card header estimates the size of the CNF formula (variables
and clauses). Very large instances are refused before any work starts; the
limit is 2,000,000 clauses (`WIZSAT_MAX_CLAUSES`).

The **Input preview** tab on the right draws the graph, board or a sample of
the clauses as you type.

### Simplify the formula

The card **Simplify the formula**, above the solver, has the switch **Simplify
first**, off by default. It makes the formula smaller before the solver starts:
it applies forced values and drops clauses that are true anyway. It helps most
on problems with givens, such as Sudoku. The answer is still checked against the original formula. The time to
simplify counts in the run and in its time limit, and the statistics show it
apart, next to the number of variables and clauses that were left. Sometimes
simplifying alone decides the formula. The solver then does not start, and the
log says so.

When **Simplify first** is on, two more switches show, both on by default:
**Probing** and **Elimination**. Each adds a step after the first one, which the
log calls *basic*. With both on, the order is:

1. Basic.
2. Probing.
3. Basic again, only when Probing found a value.
4. Elimination.
5. Basic again, only when Elimination changed the formula.

The steps run in this order once. When a step decides the formula, the others do
not run. A switch that is off leaves out its step and the Basic after it.

**Probing** sets each value for a moment. When a value leads to a
contradiction, the opposite value must be true. So it finds more forced values,
but takes longer on big formulas.

- **What it tries:** true and false for every variable that is still in the
  formula. It leaves out a value that followed from another try without a
  contradiction, because that value cannot fail either. After each value that it
  fixes, an earlier try can fail, so it goes round again until no value fails.
- **When it stops early:** after 10 million steps, about 1 second on CPython. A
  step is one clause or one literal that it reads. The run goes on with what it
  found. The limit is not in seconds, so the same formula gives the same result
  on each computer.
- **What comes after it:** when Probing found a value, the first step (forced
  values, and variables that occur with one sign only) runs once more. Fewer
  clauses can leave more such variables. Probing itself does not run again.

**Elimination** removes a variable by combining its clauses. For example, `a`
is in two clauses, `(a or b)` and `(not a or c)`. When `a` is false, `b` must be
true, and when `a` is true, `c` must be true. So `(b or c)` can replace both
clauses, and `a` is gone.

- **What it tries:** every variable that is still in the formula, by variable
  number. It combines each clause that has the variable with each clause that has
  its opposite, and leaves out a combination that is always true. The variable
  goes only when there are at most as many combinations as clauses that they
  replace. So the number of clauses never grows.
- **What else it removes:** a clause that contains a smaller one, such as
  `(a or b or c)` next to `(a or b)`, and a clause that is there twice.
- **When it tries again:** a variable that stayed can go later, when its other
  clauses are gone. So Elimination goes round again until nothing changes.
- **When it stops early:** after 10 million steps, like Probing. Before it counts,
  it lists the whole formula once, which takes longer on a big formula. For
  example, 60-Queens (352,880 clauses) stops after about 2 seconds, when all 60
  variables that can go are gone. 100-Queens (1,646,800 clauses) stops after about
  2.5 seconds, with 29 of 100 gone. On two random formulas with 0.7 and 1 million
  clauses, Elimination took 5 seconds and removed nothing. A variable is always
  replaced completely or not at all, so the formula stays correct at the limit.
- **What it costs:** a combination can be longer than the clauses that it
  replaces. In 60-Queens, 60 variables go, but the formula has 1,109,200 literals
  after it and 709,240 before. Long clauses can slow down WalkSAT and ProbSAT,
  and also DPLL, probably because fewer values are forced. For example, DPLL
  proves in 0.08 seconds that a graph of 100 nodes has no 3-coloring. With
  Elimination on, it did not finish in 45 seconds. Turn the switch off when a
  solver gets slower. ProbSAT also chooses its weight function by the longest
  clause, so with Elimination on, a **cb** that you set can get
  [another meaning](../algorithms/walksat.md#probsat).
- **What comes after it:** the first step runs once more, as after Probing. It
  usually finds nothing, because Elimination also applies forced values. When
  Elimination stops at its limit, a forced value can be left for it.
- **How the answer gets the variable back:** the run keeps the clauses that need
  it. When the solver has an answer, each removed variable gets the value that
  makes its own clauses true.

It helps most when each variable is in few clauses. For example, a
3-coloring of 250 nodes with average degree 4.6 goes from 750 to 361 variables and
from 2,725 to 1,692 clauses in 0.04 seconds.

When something is left to solve, the log says how many variables and clauses
each step removed. It calls the first step *basic* and adds all its runs
together.

Each solver has its own default for **Simplify first**. The card shows the
default of the selected solver until you touch a switch. After that, your choice
stays when you change the solver. A switch that differs from the default of the
selected solver shows a back-arrow, and the card shows **Reset N changed
options** for all of them. Both bring the default back, and the switch follows
the solver again. **Edit** on a past job counts a switch as your choice only
when it differs from the default of the job's solver.

**Encode only** uses the switches as the card shows them. It has no solver of
its own, so **Edit** on such a job sets the switches for the selected solver.

In the benchmark builder, the switches are options of each solver in the list.

### Pick a solver

| Solver | Complete? | Good for |
|---|---|---|
| CDCL | yes, proves SAT and UNSAT | the default; learns from conflicts |
| DPLL | yes | the classic baseline; slower on hard formulas |
| WalkSAT | no, may answer UNKNOWN | large satisfiable formulas, especially random ones |
| ProbSAT | no, may answer UNKNOWN | like WalkSAT; often best on large random k-SAT |

Each solver shows its own options:

- CDCL: branching heuristic (VSIDS, most frequent, MOMS, DLIS, random),
  initial phase and restarts.
- WalkSAT and ProbSAT: tries and flips per try (5 x 1,000,000).
- WalkSAT also has noise (0.567) and adaptive noise (on by default). With adaptive
  noise on, the noise is only the value at the start of each try.
- ProbSAT also has adaptive cb (off by default). It tunes `cb` during the run
  ([when it helps](performance.md#adaptive-cb-in-probsat-970)).

**Advanced options** holds the rest:

- random seeds;
- for CDCL, target phases (on by default), the restart schedule (Luby or
  fixed) and interval, the learned-clause clean-up, the minimising of
  learned clauses (on by default), and reason bumping (off by default, only
  with VSIDS; it makes Clique faster and N-Queens much slower);
- for ProbSAT, the break exponent `cb`.

Most defaults are what the published solvers use. Some were measured on the
problems of this app, such as the tries and flips, and the rule that
gives ProbSAT a `cb` for a problem with long clauses. [CDCL](../algorithms/cdcl.md)
and [WalkSAT and ProbSAT](../algorithms/walksat.md) explain each option.

Once you change an option, a small **back-arrow** appears next to it. Its
tooltip shows the default, and clicking it puts the default back. **Reset N
changed options**, beside the solver's description, resets all of that
solver's options at once. The *Advanced options* button says how many hidden
options are changed.

**Time limit (s)** stops the solver after that many seconds (blank means no
limit). The limit starts with the solver (or with simplifying, when it is on),
not while the formula is encoded.
**Log detail** controls how much the solver writes to the log:
*Normal* (start and finish), *Progress* (periodic updates) or *Debug*
(every decision; slow on big formulas).

**Run with** chooses where the solver runs: *Python* (the default) or *PyPy*,
a faster Python that helps on runs of several seconds and hurts under about a
second. PyPy is offered, with its version, only when the server found it
(`PyPy` on `PATH`, or `WIZSAT_SOLVER_PYTHON`; see the
[README](../../README.md#running-the-solvers-under-pypy)); otherwise the
option is off and the text under it says how to install it. The choice is not
remembered: every visit starts on Python, and *Edit* on a past job brings back
the interpreter that job used.

### Solve or encode

- **Solve** builds the CNF and runs the solver.
- **Encode only** builds the CNF without solving, so you can inspect or
  download it. With **Simplify first** on, it simplifies the CNF too.

Both buttons sit in the bar with the problem's title, which stays at the
top while you scroll. **Ctrl+Enter** (Cmd+Enter on a Mac) solves from any
field. The bar also shows the size of the CNF formula.

On a wide window the preview and result column stays on screen while the
form scrolls. When the result is taller than the window, that column
scrolls on its own. On a phone the result comes after the form, and the
page scrolls down to it when you press Solve.

To keep the form short, the explanation of each option is behind the small
(i) next to its name: hover over it to read it. The benchmark builder shows
the explanations under the fields instead.

Both run in the background as a *job* (labelled J1, J2, ...). You can keep
working, start other jobs or leave the page; up to one job per CPU core runs
at a time and the rest queue.

**Full page** on the result opens the job on its own page (`/jobs/<id>`),
like a benchmark: the same tabs, full width, with a large log that streams
while the solver runs. It opens on the **Log** tab while the job is running
and switches to the answer when it finishes. Set *Log detail* to *Progress*
or *Debug* to watch the solver's work there. The Jobs page and the Jobs
drawer open solves on this page too.

### Read the result

The **Result** tab shows:

- the **answer** (SAT, UNSAT, UNKNOWN, TIMEOUT, ...), the time of the run
  (the solver, and simplifying when it was on) and the solver. When the run
  simplified the formula, the time names its share: "2.10 s, of which 400.0 ms
  simplifying";
- **Verified** when the model satisfies every clause *and* the decoded answer
  passes the problem's own checks (for example, no two queens attack). A red
  alert appears if a check fails or if the answer contradicts a known expected
  result (planted SAT formulas, forced UNSAT formulas, N-Queens for n = 2, 3);
- four tabs:
  - **Answer**: the solution drawn on the problem, plus facts about the
    instance (sizes, density, seed, encoding time). Below them,
    **CNF features**, closed until you click it, lists the structural
    measures of the formula (clause lengths, polarity, variable degree,
    components, ...), each with its unit; hover a name for its meaning, and
    [CNF features](../algorithms/cnf-features.md) (also on the Learn page)
    defines every one. If the
    computation failed, one line says so instead, with its error (for a
    simplified formula, the error is in the log) while the
    job is still on screen (a finished job reopened later keeps only the
    fact that they were not computed); if the server could not store them,
    one line says so once the job has finished. A job saved by an older version
    has no such section. When the formula was simplified, the facts also show
    how many variables and clauses were left, and **CNF features** is in the
    **CNF** tab;
  - **CNF**: the DIMACS text, paged, with a download button. When the formula
    was simplified, the tab has two parts, each with its text, its download
    and its **CNF features**. **Simplified** opens first: it is the formula
    that the solver gets. A table shows the original size, what each step
    removed and the size that is left. **Original** is the formula of the
    encoder. When simplifying alone decided the formula, the Simplified part
    says **Nothing left to solve**. The formula there has no clauses (SAT) or
    only the empty clause (UNSAT).

    After a solve, the Simplified part comes after the answer, and the job runs
    until it is there. This time does not count in the run. It is short for most
    formulas. For one with more than a million clauses it can take a minute,
    mainly on PyPy, because the job simplifies once more for the page. **Stop** ends
    it: the job is cancelled, with its answer and without the Simplified part. A
    run that you stopped, that timed out while it was simplifying or that ended
    as ERROR has no Simplified part either;
  - **Settings**: every option the solver ran with, one row each. A row
    shows what the option means, the value used and the default. Changed
    options are marked. The time limit and log detail are listed too.
    Below the table, **Machine** names the Python, operating system,
    processor, cores, memory and WizSAT version the job ran on, or says it
    was not recorded (a job saved by an older version). The version line
    adds the git commit when the project is a git checkout, and "with
    uncommitted changes" when the code differed from that commit. A fact the
    computer would not give reads "unknown". The computer's name is not
    recorded. A job shows the block as soon as its worker starts, also on a
    page that was open before.
  - **Statistics**: decisions, conflicts, propagations, learned clauses,
    restarts (CDCL/DPLL) or tries, flips, free/random/greedy flips, best
    number of unsatisfied clauses (WalkSAT/ProbSAT). Hover a name for a
    one-line explanation. A solve job also shows **Peak memory** and
    **Memory before the solver**, in MiB (1 MiB = 1,048,576 bytes): the most
    memory the process that ran the solver used, the formula and the
    interpreter included (a few MiB even for a trivial run), and the same
    peak once the formula was ready and the solver had not started. Their
    difference is the share of the solver, and of simplifying when it was
    on. A job on Python also keeps the simplified formula for the **CNF** tab
    during the search, and its peak includes that copy. That process is the job's own, or,
    for a job run on PyPy, the solver child of the run; benchmark runs on
    PyPy show both in the run drawer too. A computer that cannot report
    memory shows neither; the rows are absent, never 0.
  - **Log**: the solver log. The log shows the last lines; **Load full log**
    loads every kept line. New lines of a running job still appear after it.
    A fast job streams only some of its lines, and a line says how many it
    held back; load the full log again to see them.
    The same line stands for lines logged while the page had no connection.
    When the load fails, a red line under the button gives the reason.

Buttons on the result: **Edit** loads the job's parameters back into the
form, **Rerun** runs exactly the same job again (a job saved by an older
version drops solver options that no longer exist), the bin deletes it.
A CDCL job from before *Target phases* or *Minimise learned clauses* existed
shows that option as off, and Edit and Rerun keep it off, because the job ran
without it. The import of an older manifest does not know this: there a missing
option gets its default. In the same way, a ProbSAT job from before *Adaptive cb* existed
shows it as off and keeps it off. An older ProbSAT job or benchmark with a blank `cb`
can also make another search on Rerun and Edit. When the longest clause has 7 literals or
more, a blank `cb` now follows the formula (#980), and before it was 5.4 or 10. To repeat the old search,
set `cb` to the value that the statistics of the old run show. In a benchmark one `cb`
counts for every case, so run cases with different values apart.
**Download the model** saves the assignment as DIMACS `v` lines. A pasted or
dropped formula is kept in the job's folder (`output/jobs/<id>/inputs/`), so
Edit and Rerun give it back exactly; if that folder is deleted by hand, they
say the formula file is missing.

What the statuses mean:

| Status | Meaning |
|---|---|
| SAT | a satisfying assignment was found (and checked) |
| UNSAT | it is proven that no assignment exists: by a complete solver, or by simplifying before the search. So WalkSAT and ProbSAT can show it too, with **Simplify first** on |
| UNKNOWN | an incomplete solver (WalkSAT, ProbSAT) gave up; this is **not** a proof of UNSAT |
| TIMEOUT | the time limit was reached |
| CANCELLED | you cancelled the job |
| SKIPPED | a benchmark rule or you skipped this run |
| ERROR | the solver failed; the message says why |

**Recent runs** below the result lists earlier jobs for the same problem.

## Benchmarks

A benchmark runs many cases (parameter combinations) with one or more solvers
and collects one row per solver run.

### Start from a preset

The Benchmarks page lists presets with their size. **Use this preset** fills
the builder, where you can change anything before starting.

To start several presets as they are, tick them and press **Run selected**. A
click on a preset label, such as `encodings`, ticks every preset with that
label, and a second click unticks them. The dialog asks for:

- **Tag** (required). All the benchmarks get it. After a click on a preset
  label, the field holds that label, or the next free name (`encodings 2`) when
  a benchmark has it already. When you type a tag in use, the dialog says how
  many benchmarks have it, and the new ones join them.
- **Run with** and **Parallel cases**, one choice for all of them. They start
  at Python and 1.

Benchmarks with a tag run one after another. Another job that runs at the same
time disturbs their times. When the server refuses one benchmark, none starts:
the dialog stays open, names it and keeps your ticks. After **Start**, the
fields stay locked until the server answers.

| Preset | What it shows |
|---|---|
| Random 3-SAT A: Planted SAT | all solvers on satisfiable formulas, n = 50..300, four densities (350 cases) |
| Random 3-SAT B: Forced UNSAT | CDCL vs DPLL proving UNSAT (100 cases) |
| Random 3-SAT C: Mixed SAT/UNSAT | ratio 4.25, 30%/50%/70% satisfiable, seeds 1..30 (270 cases) |
| Random 3-SAT phase transition | SAT share and time against the ratio, 3 to 6 |
| CDCL branching heuristics | VSIDS, MOMS, DLIS and random on the same formulas, 5 repeats (50 cases) |
| Graph suite: Clique vs Independent Set | both problems on the same random graphs |
| 3-coloring threshold | 3-colorability of G(n,d) graphs as the average degree grows |
| Colors per node: exactly one vs at least one | the same colorable graphs with both values; nodes with several colors are drawn as pies (20 cases) |
| Sudoku sizes | generated puzzles of growing size, CDCL vs DPLL |
| Encodings, N-Queens, Sudoku, Hamiltonian Path, Clique and Independent Set | each encoding with complete solvers or local search, on the same instances |
| Encodings, N-Queens and Sudoku implied clauses | **Implied clauses** off and on, with two at-most-one encodings |
| Encodings, Graph Coloring | **Symmetry breaking** and both values of **Colors per node**, for 3 and 5 colors |

The [benchmarking guide](benchmarking.md) describes each preset exactly.

### Import manifest

The "Import manifest" button on the Benchmarks page reads a `manifest.json`
file: one from an extended export, or one written by hand. The browser reads
the file and sends its content to the server, which checks it and starts
nothing.

The page then lists the benchmarks of the file, each with its label. Under a
label, "Dropped settings" names each setting that this copy of WizSAT no
longer knows, for example `solvers.1.options.noise`. It also names each choice
that a setting no longer offers, with the old value, for example
`solvers.0.options.branching=old_name`: that setting gets its default. A
benchmark saved with PyPy opens with Python on a computer without PyPy. Its
entry says "PyPy was not found on this server", and the note in the builder
says it too. A benchmark with more
**Parallel cases** than this computer has CPU cores opens with the number of
cores, and "Dropped settings" names the old number, for example `workers=64`.
A benchmark that cannot
run here shows its reason in red. The reason is an unknown solver or problem,
or a value that is out of range. The other
benchmarks of the file stay usable.

A file that is not JSON, a file without a `benchmarks` list and a file from a
newer WizSAT show one message above the list, and the page lists nothing. For
a newer file the message says to update WizSAT.

A benchmark that is not blocked has an "Open in builder" button. It opens the
builder filled with the cleaned settings of that benchmark. The benchmark's
own title becomes the name; a benchmark without a title gets its label. When
you have changed the form, the builder first asks "Replace the benchmark you
are building with <name>?". "Keep my benchmark" keeps your form, and
"Replace" opens the import. A form that you have not changed is replaced
without a question. Above the form, a note says "Imported from <label>" and names each
dropped setting, so you can check them before you start. You can change every
setting. A setting the file leaves out gets the server's default: a file without
`timeout` opens with the default time limit, and `"timeout": null` opens with
none. The benchmark you start records where it came from (see "Results").

The list stays on the Benchmarks page. The "Benchmarks" button of the builder
brings you back to it for the next benchmark. Loading a preset or "Reset the
form" removes the note, because the form is then no longer that benchmark.
Loading another file, or reloading the page, clears the list.

To start several benchmarks of the file as they are, tick them and press
**Run selected** above the list. **Select all** ticks every benchmark that is
not blocked. The dialog is the one for [presets](#start-from-a-preset), with
these differences:

- **Tag** starts empty.
- **Run with** starts at the interpreter of the file, and one choice holds for
  all of them. A file whose benchmarks ran on different interpreters, and that
  names none, starts at Python. When that is PyPy and the
  server has none, it starts at Python and says so. The dialog also shows an
  interpreter that does not exist, such as `"PyPy"`, and says that it was not
  used.
- **Parallel cases** starts empty, "as in the file": each benchmark keeps its
  own number. A number replaces all of them. A benchmark with more parallel
  cases than this computer has CPU cores runs with the number of cores, and the
  dialog says so.

### Build your own

1. **Name** (optional) and **Problem**. Select several graph problems to run
   them on exactly the same graphs (a graph suite). **Tag** (optional) puts
   the benchmark in a group. The field lists the tags in use and accepts a new
   one: one line of 1 to 60 characters. Capital letters count, so "Encodings"
   and "encodings" are two tags. The benchmarks of one tag have one
   interpreter; a start that would mix them is refused. **Load a preset**
   keeps the tag you typed; "Use this preset" on the Benchmarks page starts
   without one.
2. **Parameters**: every field that can vary accepts a list or a range:
   - `10, 20, 30` (commas, semicolons or spaces);
   - `1..20` (whole numbers from 1 to 20);
   - `0.1..0.5:0.1` or `3..6:0.25` (start..stop:step);
   - choices (such as the 3-SAT formula mode) are multi-selects. With
     several values selected, a line under the choices says how many.
     A field's explanation, when it has one, stays above that line.

   The cases are all combinations of the values. **Add another parameter
   grid** adds a second, independent grid (for example small n with many
   seeds and large n with few); the plan is the union of the grids.
3. **Simplify the formula**: tick one or more values, from *Off* to *Basic +
   Probing + Elimination*, and *Best for each solver*, which takes the default of
   each solver. Each has an explanation, and
   [Simplify the formula](#simplify-the-formula) describes the steps. Every solver
   runs once for each ticked value, so the Plan panel counts more runs, and lists
   labels such as "CDCL, basic + probing". When *Best for each solver* equals another
   ticked value, that solver runs once for both. Only *Off* is ticked at first, and one
   value always stays ticked. The solvers below do not show these switches again.
   A benchmark from before this section can have other switches for each solver.
   Opened here, it ticks every value that one of its solvers had, so check the
   number of runs. Two entries that differed in the switches only become one.
   See [Benchmarking](benchmarking.md#comparing-with-and-without-simplifying).
4. **Solvers**: add one or more. Every case runs with every solver on the same
   CNF. Add the same solver twice with different options (for example CDCL
   with VSIDS and with DLIS) and give each a label to compare settings. A
   label or a benchmark name with half of a two-part Unicode character is
   refused, and its field turns red. The
   same reset buttons as on the Solve page put options back to their
   defaults.
5. **Run settings**:
   - **Repeats**: runs of each instance per solver. A repeat runs the same instance with a new
     solver seed (CDCL, WalkSAT, ProbSAT). DPLL, and CDCL with its default
     options, search the same way each time. For more instances, use a wider
     seed range in the grid.
   - **Time limit (s)**: per run; blank means none.
   - **Seed**: used for cases whose grid has no seed, and to derive the solver
     seed of each CDCL, WalkSAT or ProbSAT entry whose **Random seed** is
     blank. Such an entry says "from the benchmark seed", here and on the
     **Setup** tab of the results. The Setup tab of a benchmark from before
     runs had a solver seed says "random".
   - **Log detail**: as on the Solve page.
   - **Run with**: *Python* or *PyPy*, as on the Solve page, for the whole
     benchmark: one interpreter for every solver, so the comparison stays about
     the algorithms. The Setup tab of the results shows which one ran. A copy
     of a past benchmark keeps its interpreter; a new one starts on Python.
   - **Measure memory** (off by default): every run starts in its own
     process, which reports its peak memory (MiB) and the memory it had
     before the solver started. A run's own number needs a process of its own,
     so this costs about 0.05 s per run on Linux and 0.3 s on Windows
     ([performance](performance.md#the-solver-child-process)): nothing for
     long runs, hours on a benchmark of 200,000 tiny ones. Off, runs have no memory numbers, never 0.
     When on, the Plan panel says so and the Setup tab shows it. See
     [Benchmarking](benchmarking.md#measuring-memory), and
     [performance](performance.md#memory) for what runs measured.
   - **Parallel cases**: how many cases to solve at the same time (1 to the
     number of CPU cores). 1 gives the cleanest timings; more finishes sooner
     but makes individual times noisier. See
     [Benchmarking](benchmarking.md#parallel-runs).
6. **Limit rules** cap the time of a solver, or skip it, once formulas reach a
   size:
   *cap DPLL at 10 s when variables >= 200* is there by default, because DPLL
   gets very slow on large formulas. Change the solver (or *Any solver*), the
   action, the variable threshold and the seconds, or remove the rule.

The **Plan** panel on the right updates as you type: the number of solver
runs, cases x solvers (x simplify values, when several are ticked), the largest formula, the limits that apply and the
first cases. Fields with errors turn red. Press **Start benchmark**. Big plans
are fine: results stream in, and you can leave the page.

The browser keeps the form between visits. A form with a large pasted or
loaded formula can be too large for the browser to keep. The builder then
shows "This benchmark is too large to keep in the browser; it is lost when
you leave the page." A reload then opens an empty form, never an older one.

**Save as manifest**, at the top of the builder, downloads the form as a
`manifest.json` file with one benchmark, and starts nothing. The button is
greyed out while a field has an error, and its tooltip then says why. It
is also greyed out for a moment after each change, until the server has
checked the changed form ("Checking the form..."). The
name of the form becomes the label of the benchmark. A form without a name, or
with a name of only spaces, gets the label "Benchmark". Send the
file to a colleague, or keep it. "Import manifest" on the Benchmarks page lists
the benchmark, and "Open in builder" fills the form with the saved settings.
A form that came from an import does not keep the origin line in the file:
the file is a new benchmark. The file does not hold the tag: type it again
after "Open in builder".

### While it runs

The results page fills in live. **Skip case** marks the run in progress as
SKIPPED and moves on (useful when one hard case hangs; with parallel cases it
skips every case running at that moment); **Stop** cancels the whole
benchmark and keeps the rows so far.

At most one benchmark with a tag runs at a time. Another tagged one waits,
and its page says so. Benchmarks without a tag and other jobs do not wait for
it. The builder's **Tag** field gives one benchmark a tag, and **Run selected**
starts several [presets](#start-from-a-preset) or
[imported benchmarks](#import-manifest) with one tag.

"Your benchmarks" on the Benchmarks page has one section for each tag, and one
for the benchmarks without a tag. A tag's section shows how many of its
benchmarks are done, such as "3 of 8 done". Its buttons act on the whole
group:

- **Stop all** cancels every waiting benchmark of the tag and stops the running
  one.
- **Rerun unfinished** runs again each failed, cancelled or interrupted
  benchmark of the tag, as **Rerun** does. When the server refuses one, none
  starts, and the section shows the message.
- **Export** opens the results page of the first done benchmark of the tag,
  with the other done ones chosen under
  [Compare with other benchmarks](#results). The page names each benchmark of
  the tag that it left out, with its status. Then you can change the choice.
  Both downloads under the page's **Export** button cover the chosen
  benchmarks. With no done benchmark, the tag's **Export** is greyed out.

The results page shows the tag of a queued or running benchmark, and you cannot
change it until the benchmark ends.

### Results

- **Tiles**: runs done, SAT, UNSAT, no answer (UNKNOWN + TIMEOUT), skipped and
  errors, and the run time of all runs together (the solver, and simplifying
  when it was on).
- **Suspicious runs** alert: rows whose answer failed verification or
  contradicts the known expected answer. The Runs tab can filter to them.
- **Compare with other benchmarks**: pick earlier benchmarks to show their
  rows next to these ones, in the charts and the table (each benchmark is
  labelled by its job, such as J4). When the rows hold more than one
  problem, for example when one of the benchmarks is a graph suite, the
  problem becomes a chart parameter and the Runs table shows a Problem
  column. A compared benchmark that is deleted leaves the comparison.
- **Charts** tab:
  - **X axis**: any parameter that varies, or **each case**. **each case** gives one
    position for each case label, so the repeats of an instance share one position;
  - **Split into panels by**: a second parameter, one small chart per value;
  - **Measure**: time, or any statistic the catalog marks for charts
    (decisions, conflicts, propagations, learned clauses, flips, final noise, cb,
    stored literals, simplifying time and peak memory today; final noise has values only for
    WalkSAT, and cb only for ProbSAT; simplifying time has values only for
    runs that simplified the formula; peak memory is in MiB and has values only for a
    benchmark run with **Measure memory**, so in the others its points are
    empty and its table view says "not measured");
  - **Summary**: median, mean, minimum or maximum over the runs that share an
    x value;
  - **Log scale** for measures that span orders of magnitude.

  Below the line chart, **Answers by ...** shows the share of each status per
  x value for one solver (the phase transition is easy to see here). Every
  chart has a **Table view** with the same numbers and a download button for
  the image.
- **Runs** tab: every run, sortable by any column (one column per charted
  statistic, including **Peak memory**, **Stored literals** and **Simplifying
  time**; a run without a memory number shows "not measured", and one that did not
  simplify shows "-", never 0), with search, status and solver
  filters. The **#** column numbers the cases. With more than one repeat, it
  shows the instance and the repeat: 1.2 is instance 1, repeat 2, which runs
  the same formula as 1.1. A line above the table and a hover over the number
  say so.
  Drag the right edge of a column header to resize the column
  (or focus the edge and press the arrow keys). Text that does not fit ends
  in "...", and the full header shows on hover. The browser keeps the widths.
  Double-click an edge to put every column back to its default width.
  A blue **information icon** next to the answer marks an **incomplete run**:
  its row lacks information that the other runs have. Hover over the icon
  for the list: the error message of an `ERROR` run, "no CNF features" when
  the formula has no hash, or the name of a statistic that other runs of the
  same solver in the same benchmark have ("no statistics" when the run has
  none, as when a time limit stops it at once). A run that ended while
  simplifying lacks no statistics, because its solver did not start. A `SKIPPED` or `CANCELLED` run is
  never marked. The detail panel shows the same list. Charts and the CSV
  export leave out what a run lacks.
  Click a row (or press Enter on it) for details: parameters, the
  **Solver seed** of a run that has one (the line that starts the run in the
  **Log** tab names it too),
  the **CNF features** of the case's formula (as on the Solve page; a run
  of a benchmark from before the features has none), statistics, the solver's settings for that run
  (**Random seed** is the seed the run used), checks, and buttons to
  **Open in Solve** (rebuilds that exact instance on the Solve page) or
  **Download CNF**. For a run that simplified the formula, the details also show
  the number of variables and clauses after simplifying, or that nothing was left
  to solve. The CNF features are then those of the original formula, and a line
  above the table says so. There are two downloads: **Download original CNF** and
  **Download simplified CNF**. The server makes the simplified formula again, so the
  second button shows that it is loading for a moment. When the formula has another size than the
  one that ran, because another version of WizSAT made it, a yellow box says so
  and only the original can be downloaded. Below the buttons, the **Answer** box draws the run's
  solution on its problem, in the same view as the Solve page (a colored
  graph, a Sudoku grid, queens on a board, chosen vertices or a path). A
  SAT run whose answer is not stored shows the **Input** instead, with a
  line that says so: WizSAT keeps no answer longer than 16,000 characters,
  and a benchmark from before answers were stored has none. A Graph Coloring
  answer that is too long only with its pies is kept without them. A graph with
  too many vertices or edges is not drawn.
  A row made under the old repeat rule (a repeat above 1, from before runs had
  a solver seed) cannot be rebuilt. The **Answer** box says so, and **Open in
  Solve** is greyed out. A click on **Download CNF** shows the same message
  below the buttons. The same happens to each row that the server cannot
  rebuild, for example when its formula file is missing.
- **Setup** tab: what the benchmark ran with. It lists the problem, repeats,
  the values of **Simplify the formula** when the benchmark has them,
  time limit, parallel workers, whether memory was measured, seed, the limit rules, the **Machine** it ran
  on (Python, operating system, processor, cores, memory, WizSAT version and
  commit; the same facts fill the machine columns of the CSV), and a settings
  table for each solver (value used, default, changed options marked).
- **Log** tab: the benchmark log.

A benchmark opened from an imported manifest shows one line under its title:
"Imported from <label> (J<id>, export of <date>)", then "dropped: ..." with
the settings the import removed, when there are any. A part the manifest did
not give (the job number or the date) is left out. A benchmark that was not
imported shows no such line, and neither does a copy made with **Edit as
new**: the copy is a new benchmark.

Under the title, the **Tag** field sets or changes the tag of a finished
benchmark: type it and press **Save tag**. To remove the tag, empty the field
and save. When the server refuses the change, its message shows under the
field.

Header buttons: **Rerun** (same request again; the tag, if there is one, moves
to the new benchmark), **Edit as new** (open the request in the builder, with
the same tag in the **Tag** field), **Export**, and delete. A click on **Export** shows
two buttons. A second click on **Export**, or a click anywhere else on the
page, hides them.

- **Benchmark CSV** downloads all rows as one CSV file. With comparisons it
  includes the compared benchmarks too.
- **Extended export** opens a dialog for one zip of chosen files, made for
  statistical analysis ([Benchmarking](benchmarking.md#extended-export)). With
  comparisons the zip covers all the compared benchmarks. The button is greyed
  out, with a tooltip that says why, when the benchmark is queued or running,
  or ran before the CNF features were computed. With comparisons, the tooltip
  names the benchmark that blocks it.

The dialog lists the files of the zip. Each file shows its name, underlined:
hover it to see what the file holds. It also shows the estimated size of the
file, before the zip compresses it. A checkbox adds or removes `instances.csv`,
the dictionary (`dictionary.json` and `README.md`, one checkbox) and the CNF
files (`cnf/`, unchecked at first). `runs.csv` and `manifest.json` have no
checkbox, as they are always in the zip. **Total** follows the boxes. The CNF
files are the large ones: the dialog shows their size before you choose them.

**Start export** starts an export job. The dialog then shows the job's
progress bar (cases done of cases total) and a **Stop** button. When the job is
done, the browser downloads the zip. You can close the dialog while the export
runs: the job goes on, and its page in the [Jobs](#jobs) tab keeps the zip.
When the CNF files were chosen, some cases can get no CNF file: the rebuilt
formula did not match the stored one, or the case could not be rebuilt. The
dialog shows how many cases, and the manifest lists them, with the error of
each case that could not be rebuilt.

When a done export has the same benchmarks, the same files, the same data and
the current export format, **Start export** downloads its zip and starts no
job: the dialog says which job it was. The line **Earlier exports of this
choice** lists these jobs. The benchmarks' rows or their CNF features can change
after the export was made. **Start export** then makes a new one, and the old
one gets an *outdated* badge. An export in another export
format is not reused either, and it has the badge already. The export format
changes when a new version of WizSAT adds or changes a column or a file.

## Jobs

Every solve, encoding, benchmark and export, newest first, with status,
result, duration and start time. A job set to run on PyPy carries a *PyPy* badge,
here and in the Jobs drawer; the *Machine* block of the job says which
interpreter really ran it. A benchmark with a tag shows it as a badge, here,
in the Jobs drawer and on the Benchmarks page. Filter by kind, or search by job
number, title or tag; click a row to
open it: benchmarks on their results page, solves, encodings and exports on
their job page. **Delete finished** removes the finished jobs that the list
shows, and their files. The number on the button counts them: with
**Exports** chosen and a search that leaves one finished export, it removes
that export and its zip, and no other. Running jobs can be cancelled from the Jobs drawer.

The page of an export job shows the benchmarks it came from, as links to their
results. A benchmark deleted since then shows as *deleted*, and a done export
is then *outdated*. The page also shows the files chosen (the files in the zip,
once it is done), the runs and cases it holds, its progress and its log.
**Download zip** downloads the zip of a done export. An *outdated* badge means
that the benchmarks' rows, their CNF features or the export format changed
after the export was made. The server sets it when a source benchmark is
deleted, or when the same export is started again and finds changed data. An
export in another export format has the badge from the first start of the new
WizSAT. **Rerun** makes the same export again, from the same
benchmarks and files, and opens it. Rerun is greyed out when a source benchmark
was deleted. Delete removes the job and its zip. The export runs on the server,
so you can close the browser while it runs and find the zip on its page later.

Job numbers are never reused while jobs exist: delete J12, and the next job
is still J13. That way a link, a CSV export or a note that says "J12" can
never end up meaning a different run. Once every job is deleted, **Restart
numbering** makes the next job J1 again. Old exports and notes that mention
job numbers will then match the new jobs with those numbers. To keep the old
runs and still start at J1, start the app with a fresh data folder instead
(`WIZSAT_DATA_DIR=output/thesis-final python -m sat_web`).

Deleting a job does not make `output/wizsat.db` smaller by itself: the file
keeps the freed space for later jobs. **Restart numbering** gives it back to
the disk, so the file shrinks to what is left. To shrink it at another time,
for example after deleting a few large jobs, stop the app and run
`python scripts/compact_db.py`. It prints the size before and after, keeps
every remaining job, and refuses while the app is running.

Jobs and benchmark rows are stored in `output/wizsat.db` (SQLite) and job
files (the CNF and the model) in `output/jobs/<id>/`. They survive restarts;
jobs that were running when the server stopped are marked *interrupted*.
Only WizSAT can open the database while it runs. To look at it with another
program, stop WizSAT first, and close that program before you start WizSAT again.

## Learn

- **Interactive**: step-by-step visualisations of DPLL, CDCL (implication
  graph, conflict analysis, learned clauses) and WalkSAT, on small formulas.
- **Notes**: the DPLL, CDCL and WalkSAT/ProbSAT documents from
  `docs/algorithms/`.
- **How WizSAT runs**: a map of the processes, their threads, the stores and
  the channels between them, on a canvas you pan and zoom. Hover a part or a
  line to follow it, click to keep it; rest the pointer on a part to read
  what it is and why it is there. Drag cards to move them, rows to
  reorder them and a line's middle sideways to move it off another; the
  layout is kept in your browser, and "Reset layout" restores it. Switch off
  "Helper threads" for the overview: each process shows its main thread and
  its stores, and the lines of the hidden threads become one line per pair
  of processes. Pick a scenario in the header to play it: each scenario
  draws only the parts it uses, and each step says what happens and, for a
  design decision, why ("Why this way?"). A "New in this step" card explains
  each part on the first step that involves it. The functions and files of a
  step are under "In the code", at the bottom of the panel; it starts
  closed, and once you open or close it, it stays so for every step and
  scenario. The theme
  button in the header switches the page between light and dark. It shares
  its choice with the theme button of the main app; with no choice saved,
  the page follows the system setting. Step
  with the arrow keys, play or pause with the space bar; the address
  (`#/solve-cpython/12`) names a scenario and a step, so a moment can be
  linked. The "What if" scenarios (no pipe threads, no `JobManager.lock`)
  show the process they concern twice on their page, as built and without,
  and play both step for step; the broken copy ends with a red badge that
  names the failure, and a short explanation under it. The full picture
  shows a benchmark whose runs each go to a solver child: on PyPy, or with
  **Measure memory** on. The page is part of the app at `/processes/`; the
  Learn page opens it in its own tab, and it wants a screen of at least
  1366 x 768.

## Files you can import and export

| File | Where |
|---|---|
| `.cnf` (DIMACS) | open on DIMACS / CNF; download from any job's CNF tab or a benchmark row |
| model (`v` lines) | download from a SAT result |
| CSV | benchmark results, one row per solver run, each with the machine it ran on ([columns](benchmarking.md#csv-columns)) |
| PNG | download button on each chart |

DIMACS files exported by WizSAT start with a `c wizsat {...}` comment that
records the problem and its parameters. Other tools ignore comments, so the
files stay standard.

## If a page shows an error

The Solve page and the benchmark builder remember unsent form values in your
browser, and each browser keeps its own copy. If a page shows "This page hit
an error" every time, a remembered form may no longer fit the current
version. **Clear saved forms and reload** forgets those form values only:
your jobs and benchmarks are stored by the server and stay.
