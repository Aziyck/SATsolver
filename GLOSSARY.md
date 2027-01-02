# Glossary

The words this project uses, each with one meaning. Use them the same way in
code, docs, plans and commit messages. Longer explanations live in the linked
documents; this file only pins the meaning.

## SAT basics

| Term | Meaning |
|---|---|
| variable | A yes/no unknown, written as a positive integer. |
| literal | A variable or its negation: `5` means "x5 is true", `-5` means "x5 is false". |
| clause | A list of literals; it is satisfied when at least one of them is true. |
| CNF | A formula as a list of clauses that must all be satisfied. The only input the solvers take. |
| unit clause | A clause with one literal, which therefore must be true. |
| empty clause | A clause with no literals. It can never be satisfied, so the formula is UNSAT. |
| tautology | A clause containing a literal and its negation. Always true; the solvers drop it. |
| assignment | A value for some (partial) or all (complete) variables. |
| model | A complete assignment that satisfies every clause. Proof that the formula is SAT. |
| DIMACS | The standard text format for CNF (`p cnf <vars> <clauses>`, clauses ending in `0`). See `sat_core/dimacs.py`. |
| encoding | Turning a problem (a Sudoku, a graph question) into CNF. See [encodings](docs/algorithms/encodings.md). |
| decoding | Turning a model back into the problem's answer (a grid, a coloring). |
| readable variable numbers | The encoders' numbering where the digits spell the meaning (`10203` = row 1, column 2, value 3). Sparse on purpose. |
| at-most-one encoding | The clauses that allow at most one true literal in a group: pairwise, sequential counter, commander, product or binary. Chosen per problem with `amo_encoding`. See [encodings](docs/algorithms/encodings.md). |
| helper variable | A variable an encoding adds that is not part of the answer. Numbered after the readable variables; the decoder ignores it. |
| implied clause | A clause an encoding adds that follows from the other clauses. The solutions stay the same. Not "redundant clause". |
| symmetry-breaking clause | A clause an encoding adds to remove solutions that are copies of a solution that stays, such as a coloring with two colors swapped. SAT stays SAT and UNSAT stays UNSAT. |
| simplifying (preprocessing) | Making a formula smaller before the search, without changing whether it is SAT. A setting of the solver, not an encoding. See [ADR 0032](docs/adr/0032-simplifying-is-a-setting-of-the-solver.md). |
| simplified formula | The formula after simplifying: what the solver gets. The *original* formula is the one from the encoder; its CNF hash names the case. |
| pure literal | A literal whose negation does not occur in the formula. It can be set to true. |
| probing | Setting one literal for a try and propagating. A conflict proves the opposite value. |
| variable elimination | Replacing all clauses of a variable by their combinations, so that the variable is gone. |

## Answers

| Term | Meaning |
|---|---|
| SAT | A model was found. |
| UNSAT | It is proven that no model exists: by a complete solver, or by simplifying before the search. |
| UNKNOWN | An incomplete solver gave up. Says nothing about satisfiability; never treat it as UNSAT. |
| TIMEOUT | The time limit ended the run. |
| CANCELLED | The user stopped the job. |
| SKIPPED | A limit rule or the user skipped this run. |
| ERROR | The solver or the encoder failed; the message is in `error`. |
| status | One of the seven values above, for one run. (A job has its own statuses: queued, running, cancelling, done, failed, cancelled, interrupted.) |
| verified | The model satisfies every clause and the decoded answer passes the problem's own check. |
| expected status | The answer known by construction (planted SAT, forced UNSAT). A different solver answer is flagged. |
| complete solver | Can prove both SAT and UNSAT: DPLL, CDCL. |
| incomplete solver | Can only find models: WalkSAT, ProbSAT. Its failure is UNKNOWN. Its run can still end as UNSAT when simplifying decided the formula before the search. |

## The app

| Term | Meaning |
|---|---|
| problem | A registered `ProblemSpec`: its parameters, encoder, decoder and check (Sudoku, N-Queens, ...). |
| parameter field | One `ParamField` of a problem or solver: the single description used for validation, forms, sweeps and CSV. |
| instance | One concrete CNF built from a problem and its parameters (`ProblemInstance`). |
| solver | A registered `SolverSpec`: `cdcl`, `dpll`, `walksat`, `probsat`. |
| solver options | The values of a solver's parameter fields for one run. |
| reference solver | A solver from outside WizSAT that ours are compared with, such as MiniSat or CaDiCaL. Only a script runs it; the app does not list it. Not a "solver" in the sense above. See [ADR 0031](docs/adr/0031-reference-solvers-stay-in-a-script.md). |
| registry | The table, keyed by name, of everything of one kind the app knows: problems (`problems/base.py`, filled by `@register_problem`) and solvers (`sat_core/solver_registry.py`). Code looks a thing up by its key instead of branching on names. Filled when the module is imported. |
| job | One unit of work the server runs in its own process: a solve, an encode (kind `generate`) or a benchmark. Shown as J1, J2, ... |
| happening | One of the nine things that can change a job's status (`slot_free`, `stop`, `process_exited`, ...), the arrows of the status diagram in [architecture](docs/guide/architecture.md#statuses). Not a `RunEvent`: the job's `done`, `error` and `cancelled` events are three of the happenings, the others come from the manager, the user or the process. See `sat_web/lifecycle.py`. |
| job id | The number in J12. Not reused while any job exists. |
| daemon | Python's meaning, not the Unix one. A daemon process is killed when its parent exits and may not start child processes; a daemon thread does not keep its process alive. Job processes are not daemons. See [how it works](docs/guide/how-it-works.md#daemons-and-the-watchdog). |
| process | A running program with its own memory and its own Python interpreter. The browser, the server and each job are separate processes; two processes share nothing unless something is built for it (a queue, a flag). A process can be stopped from outside. See [how it works](docs/guide/how-it-works.md#jobs). |
| thread | One line of work inside a process. The threads of a process share its memory, so they can read and change the same objects, which is why the server needs a lock. Python runs one thread's Python code at a time (the GIL), so threads help with waiting, not with computing in parallel. |
| event loop | The one server thread that runs many small waiting tasks by switching between them whenever one is waiting: every open WebSocket, the regular publishing of job summaries, and the HTTP handlers of the job endpoints, which hand slow work to a pool of worker threads. Started by Uvicorn. |
| reader thread | The server thread, one per running job, that takes that job's events off its event queue and applies them to the job (`JobManager._reader`). See [how it works](docs/guide/how-it-works.md#what-the-big-picture-hides). |
| run token | The object a job and its solvers ask whether to stop (`RunToken`, `sat_core/runtime.py`). It reads the cancel flag, the time of the last Skip and the run's deadline at once. See [how it works](docs/guide/how-it-works.md#stop-skip-and-timeouts). |
| seed | The number that makes a random instance or a random solver choice reproducible. |
| planted SAT | A random formula built around a hidden model, so it is satisfiable by construction. |
| forced UNSAT | A random formula with a small contradictory core added, so it is unsatisfiable by construction. |
| preview | The picture and size estimate shown while the form is edited, before any job. |
| estimate | The CNF size computed from the parameters without building the formula. Used for the size guard. |
| CNF features | Measures of an instance's formula (size, clause lengths, polarity, variable degree, structure), computed once when it is encoded. Not the encoder's `metadata`. Every field is defined in [CNF features](docs/algorithms/cnf-features.md). |
| canonical DIMACS | The DIMACS text of a formula with literals sorted inside each clause and the clauses sorted; nothing else changed. See [ADR 0009](docs/adr/0009-cnf-hash-is-sha256-of-canonical-dimacs.md). |
| CNF hash | `cnf_sha256`: the SHA-256 of the canonical DIMACS text. Equal hashes mean the same clauses. |

## Benchmarks

| Term | Meaning |
|---|---|
| benchmark | A job that runs several solvers on many instances and records one row per run. |
| segment | One parameter grid of a benchmark request. A benchmark is the union of its segments. |
| sweep | A list or range for one field (`"50, 100"`, `"1..10"`), expanded into one value per case. |
| case | One instance of the benchmark: a problem, concrete parameter values and a repeat number. Encoded once. |
| repeat | Running the same instance again with a new solver seed. More instances come from a wider seed range, not from repeats. See [ADR 0019](docs/adr/0019-a-repeat-keeps-its-instance.md). |
| solver seed | The random seed one run of a solver used, stored on its row as `solver_seed`. Repeat 1 uses the seed of the solver entry, and later repeats derive one from it. An entry without a seed gets one derived from the benchmark seed, the problem, the repeat number and the case parameters that differ from their default. A loaded formula counts by its text, not by its file name. See [ADR 0023](docs/adr/0023-only-changed-parameters-count-in-a-derived-seed.md). `null` for a solver without the `random_seed` option, for a skipped run and for a case whose encoding failed. |
| solver entry | One line of the benchmark's solver list: a solver, its options and a label. The same solver may appear twice. When several simplify values are ticked, each line gives one entry per value, and one for two values that are the same setting for that solver. |
| run | One solver entry on one case. Every solver entry of a case gets the same CNF. |
| row | The stored result of one run. Row index = case index x number of solver entries + position of the entry. |
| limit rule | "For this solver, from this many variables on: cap the time, or skip." Skip wins over cap; the smallest cap applies. |
| `size_variables` | The size a limit rule compares against: n for Random 3-SAT, the header count for DIMACS, else the number of distinct variables. |
| preset | A ready-made benchmark request. |
| preset label | A word on a preset that sorts the preset list, such as "encodings". A preset can have several. Not a tag: a started benchmark does not keep it. |
| tag | One optional name on a benchmark, given by the user. At most one tagged benchmark runs at a time. |
| tag group | The benchmarks that have the same tag. They all use the same interpreter, and they are exported together. Not a graph suite, which is one benchmark. |
| comparison set | The fixed list of formulas on which solver techniques and reference solvers are measured. Each run uses a shuffled copy: variables renamed, clauses reordered. Not a benchmark: a script runs it. |
| pass mark run | The runs that decide whether a CDCL technique stays: its option off and on, on the same shuffled formulas of the comparison set. It has two *checks*, each with other shuffles. |
| screen | A filter before a pass mark run: the option off and on, compared by conflicts alone, in minutes. It gives no verdict and may only reject a clear failure. |
| workers | How many cases a benchmark solves at the same time (default 1). Changes the measured times and the order in which rows arrive, never which rows exist, their indices or their answers. |
| graph suite | Several graph problems in one benchmark, run on the same graphs. |
| extended export | One zip of one or more benchmarks for analysis: the runs, one row per distinct formula, a data dictionary, a manifest of how it was made, and optionally the formulas. The plain export is the runs CSV alone. |
| export job | The job (kind `export`) that builds an extended export. It reads a snapshot of the source rows that the server wrote into its folder, is listed with the other jobs and keeps the zip. |
| manifest | The `manifest.json` of an extended export: how it was made, and the full request of each benchmark. A minimal one, written by hand, holds only `format_version` and the benchmarks' labels and requests. |
| import | Opening the benchmarks of a manifest in the builder, with the settings this app no longer knows dropped and listed, and a setting this computer cannot use replaced and listed. The new benchmark keeps its origin in `imported_from`. The benchmarks of a manifest can also start as a group, without the builder. |
| outdated export | A done extended export whose source rows or their CNF features changed after it was made, whose source benchmark was deleted, or whose zip has another export format than the current one. An outdated export is never reused: the same export starts a new job. |

## Search solvers (DPLL, CDCL)

Details: [DPLL](docs/algorithms/dpll.md), [CDCL](docs/algorithms/cdcl.md).

| Term | Meaning |
|---|---|
| decision | A guess: the solver picks an unassigned variable and a value. |
| propagation | An assignment forced by a clause that has one unassigned literal left and no true one (unit propagation). |
| conflict | A clause whose literals are all false under the current assignment. |
| trail | The list of assigned literals in the order they were assigned. |
| decision level | How many decisions are open when a literal is assigned. Level 0 holds facts that need no guess. |
| backtracking | DPLL's reaction to a conflict: undo the latest decision and try its other value. |
| backjump | CDCL's reaction: undo several levels at once, back to where the learned clause forces a literal. |
| reason | The clause that forced a propagated literal. Decisions have none. |
| implication graph | Literals linked to the reasons that forced them. Conflict analysis walks it backwards. |
| learned clause | A clause CDCL derives from a conflict. It follows from the formula and blocks the same mistake. |
| first UIP | The point where conflict analysis stops: the learned clause has exactly one literal from the current level. |
| minimising (a learned clause) | Removing each literal of a learned clause that its other literals imply. No clause is deleted. |
| asserting literal | That one literal. After the backjump the learned clause forces it. |
| watched literals | Two literals per clause that propagation tracks; a clause is visited only when one of them becomes false. |
| blocker | A literal of the clause kept in a watch-list entry; when it is true, propagation skips the clause without opening it. CDCL here has none (OPT-1 and OPT-12 dropped). |
| branching heuristic | How the decision variable is chosen: VSIDS, most frequent, MOMS, DLIS, random. |
| VSIDS / activity | A score per variable, raised when it takes part in a conflict; the highest unassigned score is decided next. |
| reason bumping | After a conflict, VSIDS also raises the scores of the variables up to two steps behind the learned clause: those in the reasons of its literals, and in the reasons of those. |
| phase | The value tried first for a decision variable. Phase saving reuses the value it had last. |
| target phase | The value a variable had in the longest assignment without a conflict that the run has reached. With target phases on, a decision tries it before the saved phase. |
| restart | Dropping every decision while keeping learned clauses, scores and saved phases. |
| Luby sequence | The restart schedule 1, 1, 2, 1, 1, 2, 4, ... multiplied by the restart interval. |
| LBD | Literal block distance: the number of different decision levels in a learned clause when it was learned. Lower is better. |
| glue clause | A learned clause with LBD of at most 2. Never deleted by the automatic clean-up. |
| clean-up (reduction) | Deleting the weaker half of the learned clauses to keep propagation fast. |
| locked clause | A learned clause that is currently the reason of an assignment. It cannot be deleted. |

## Local search (WalkSAT, ProbSAT)

Details: [WalkSAT and ProbSAT](docs/algorithms/walksat.md).

| Term | Meaning |
|---|---|
| flip | Changing the value of one variable in the complete assignment. |
| try | One run from a fresh random assignment, at most "max flips" flips long. |
| budget | Max tries x max flips. Using it up gives UNKNOWN. |
| break | For a variable: how many satisfied clauses its flip would make false. |
| make | For a variable: how many false clauses its flip would satisfy. |
| critical variable | The one variable that keeps a clause true. Its flip breaks that clause. |
| free move | Flipping a variable with break 0. WalkSAT always takes one when it exists. |
| noise | WalkSAT's probability of flipping a random variable of the clause when there is no free move. |
| adaptive noise | WalkSAT's option, on by default, that tunes the noise during the run. Too many flips without progress raise it. After that, progress (fewer false clauses than at the last progress or rise) lowers it. |
| cb | The constant in ProbSAT's weight function; a higher value avoids breaks more strongly. |
| mixed short clause | A clause of 2 or 3 literals with a positive and a negative literal, such as (-x or y). ProbSAT's default cb is lower when a formula has many of them. Not the same as the implication graph of CDCL. |
| adaptive cb | ProbSAT's option, off by default, that tunes cb during the run when a clause has more than 3 literals. Too many flips without progress lower it. Progress (as for adaptive noise) raises it. |

## Workflow

Details: [docs/plans/README.md](docs/plans/README.md).

| Term | Meaning |
|---|---|
| item | One unit of work as a GitHub issue, about one commit; its type is `fix` or `feature`. An item migrated from the files keeps its old ID (A3, OPT-1) at the start of its title. |
| finding | A problem noticed in the existing code (a bug, a risk, a clean-up). When it is filed, its issue has type `fix`. |
| filing bar | What a finding must meet before a session files it: normal use meets it, or it damages data, gives a wrong result or is a security hole (`docs/plans/README.md`, "Statuses and closing an item"). |
| related follow-up | A new finding whose fix needs the same files as the current item, or continues the same change. The owner may add it to the same pull request ([Statuses and closing an item](docs/plans/README.md#statuses-and-closing-an-item)). |
| fix / feature | The two types of item. A `fix` changes existing code that is wrong or worse than it should be and starts from a reproduction or the code; a `feature` is a task of a plan and starts from the design. |
| plan | The engineering design doc of a feature (`docs/plans/`); its tasks are issues. It is a draft (only on its pull request branch), accepted (on `main`, `Issues: none yet`), in progress (`Issues: #N`) or done (in `docs/plans/done/`). |
| closing task | The last task of every plan, `<PREFIX>-<n>. Close the plan`, and of every audit, `A<n>. Close the audit`: blocked by every other task, rated hard. It checks the reviewer on a change with known defects, reviews the whole plan or audit at level `high`, tests its tests with mutants, files what clears the filing bar, and closes the plan or audit and its parent issue (`docs/plans/CLOSING.md`, "Closing a plan" and "Closing an audit"). |
| mutant | A copy of the code with one small bug that `scripts/mutation_sample.py` makes on purpose. It is killed when a test fails, and it survives when all tests pass (with `--quick`: all test files that import its module). A run past the time limit also counts as killed (`TIMEOUT` in the output). A survivor is a missing test, or a change that cannot alter behaviour. |
| parent issue | The issue that groups the items of one plan or one audit as sub-issues and links its file. |
| status of an item | open, waiting (blocked or needs decision), in progress (claimed), done (closed as completed) or dropped (closed as not planned). Not the same as a run's status. |
| review | A check of a change before it merges: the `reviewer` agent's on a diff, the owner's on a design doc pull request. |
| audit | A deliberate pass over the whole repository; it produces issues (`docs/reviews/` keeps the 2026-10-16 one). |
| done when | The observable behaviour that proves an item is finished. The agent turns it into a test first. |
| visible change | A change to a file that draws the app's pages, by the rule at the top of `scripts/check_pull_request.py`. Changed text counts: a label, a hint or a narration line. Its pull request needs before and after screenshots, or a `No visible change: <reason>` line when the page shows nothing different. |
| difficulty | easy, medium or hard: how much can go wrong, which decides the model and the review an item gets. |
| blocked | An issue with an open `blocked by` dependency. |
| needs decision | An issue with the `needs-decision` label: an open choice only the owner can make. Work on the item stops there. |
| claim | The `in progress` label on an issue, with a comment that names the session and its branch. Other sessions neither pick nor suggest a claimed item (`docs/plans/README.md`, "Claims"). A plan "in progress" is something else: a plan that has its issues. |
| ADR | Architecture decision record: a short, numbered, never-edited note of one decision and its reasons (`docs/adr/`). |
