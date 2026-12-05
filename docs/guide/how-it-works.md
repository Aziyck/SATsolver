# How it works

This page is the long explanation behind [Architecture](architecture.md):
why the parts are split the way they are, what happens step by step, and
what each term means. Read [Architecture](architecture.md) first. It has the
diagrams of the parts, the layers, where each rule lives, the job statuses
and the database, and this page refers to them. The words with a fixed
meaning (case, run, row, registry, ...) are in the
[glossary](../../GLOSSARY.md).

How to read this page: the first two sections are the story. "What the big
picture hides" adds two details to the server's flow diagram in Architecture, and "One solve, start
to finish" follows one click through every part. Everything after that is
reference: each section explains one part and can be read on its own.

## What the big picture hides

Two things the flow diagram of the [big
picture](architecture.md#inside-the-server) shows but does not explain.

**Why there is a reader thread.** A job runs in its own process, and a
process cannot see another process's memory. The job cannot reach the
server's list of jobs, its database connection or the open WebSockets; all it
can do is put messages on its event queue, a pipe to the server. Something in
the server has to take them out. That is the reader thread, one per running
job, started by `JobManager._start`:

- it waits on the queue (`get` with a 0.25 s timeout). It does not poll the
  job: the job pushes an event whenever it has one, and the `get` returns at
  once. The timeout is how the reader notices that the process has exited:
  after a normal end as well as after a crash, the `get` times out, the
  process is no longer alive, and the reader drains what is left;
- it passes each event to `JobManager._apply`, which updates the job while
  holding the lock, saves what must survive a restart, and publishes the
  change. The rules live there, in manager code that happens to run on the
  reader thread: the next status (`next_status`), what is saved, and the
  limit of 60 log lines per second;
- when the process has exited and the queue is empty, it calls
  `JobManager._finalize` and ends.

Why not let the job write to the database and the WebSocket itself? Every
job would need its own connections, the server would no longer be the only
one changing the jobs it tracks, and a crashing solver could leave a record
half written. With the reader in between, a job process owns nothing but its
work: killing it loses the work in progress and nothing else.

**Who writes to SQLite.** The HTTP handlers insert the job (that is how it
gets its number) and save the status changes they make; the reader thread
saves the environment, the instance summary, the result and benchmark rows
as they arrive. At startup the manager loads the saved jobs back. A pasted or
dropped CNF text is in the job's folder (`inputs/`), or for a job saved
before that, in its stored request; the in-memory job keeps only its length,
and Edit and rerun read the text when they need it
(`JobManager.full_request`); the benchmark row view reads only its own row's
file.

## One solve, start to finish

What happens when the user opens `/solve/sudoku` and clicks **Solve**.

**Before the click.** When the app loads, `main.tsx` calls
`startLiveConnection()` (`api/live.ts`), which opens the WebSocket
`/api/ws`. The server answers with a `hello` message that lists every job.
The live channel is open before any job exists and stays open.

```mermaid
sequenceDiagram
    participant UI as Browser
    participant API as api.py
    participant M as JobManager
    participant R as reader thread (in JobManager)
    participant W as job process

    UI->>API: POST /api/jobs {kind, request}
    API->>API: validate_job (422 on bad input, blank seeds resolved)
    API->>M: submit
    M->>M: insert into SQLite, status "queued", publish
    API-->>UI: job summary
    M->>W: _schedule / _start when a slot is free: spawn, status "running"
    loop until the job ends
        W->>R: RunEvent (environment first, then log, progress, instance, result, row)
        R->>M: _apply: update the Job under the lock, persist
        M-->>UI: publish over the WebSocket
    end
    W->>R: done, error or cancelled
    W->>R: process exits
    R->>M: _finalize: final status, persist, publish
```

**Phase 1: the click (REST).**

1. `SolvePage.tsx` builds the request (problem, parameters, solver, options,
   timeout) and `useCreateJob()` (`api/queries.ts`) sends `POST /api/jobs`.
2. `create_job()` in `sat_web/api.py` runs `validate_job()`, which calls
   `parse_solve_request()` in `sat_core/jobs.py` (the one parser of a solve
   request: problem, solver, options, timeout, log level). A bad value is
   refused here with a 422 that names the field, which is where the red
   messages under the form come from. `solve_job()` calls the same parser
   when the job runs, so a script that runs a job without the API is refused
   the same things.
3. `JobManager.submit()` inserts the job into SQLite with status `queued`,
   writes any pasted formula to the job folder's `inputs/` (the stored
   request keeps its name, length and file name), creates the in-memory `Job`, publishes it, and calls `_schedule()`.
4. If fewer than `WIZSAT_MAX_JOBS` jobs are running, `_start()` creates the
   job folder and a queue, spawns the job process, sets the status to
   `running`, and starts the reader thread that waits on the queue.
5. The HTTP reply carries the job summary. The page puts `?job=7` in the
   URL, and `SolveResultPanel.tsx` calls `useJob(7)`, which fetches
   `GET /api/jobs/7` once and caches it under `["job", 7]`.

After this the page never asks again while the job runs.

**Phase 2: the solver works (WebSocket).**

6. In the job process, `run_job()` (`sat_core/jobs.py`) starts the
   watchdog, builds the run token and calls `execute_job()`. That sends the
   environment event and runs `solve_job()`, which encodes the Sudoku,
   writes `instance.cnf`, runs the solver, writes `model.txt`, and puts
   events on the queue as it goes: log lines, progress, the instance
   summary, the result. When it returns, `execute_job()` sends `done`.
7. The reader thread passes each event to `_apply()`, which updates the
   `Job` under the lock. The instance summary and the result are saved to
   SQLite and published at once; progress is throttled (see
   [Live updates](#live-updates)).
8. `applyEvents()` in `live.ts` patches `["job", 7]` for each event. The
   panel re-renders every time: the progress text changes, the instance size
   appears, the badge turns to **done**, and the solved board is drawn.

**Phase 3: the end.** The process exits. The reader thread notices, drains
what is left in the queue and calls `_finalize()`, which records the final
status and the end time, saves the log tail, and publishes once more. Then
`_schedule()` runs again, so a waiting job can take the free slot.

One subtle point: in step 5 the fetch of job 7 is in flight while events for
job 7 may already be arriving. How the two are reconciled is explained under
[Consistency between REST and WebSocket](#consistency-between-rest-and-websocket).

## What the layer rule buys

The layers and their diagram are in [Architecture](architecture.md#layers).

- A solver can be tested with a hand-written CNF and nothing else. It uses
  only `sat_core.runtime`, for events and cancellation.
- A problem does not know which solver will run it.
- A command-line script or a notebook can use `problems` and `sat_core`
  directly, without the server.

Inside the engine, `benchmark.py` and `parallel.py` use each other (the pool
workers call `run_case()` from `benchmark.py`). Those imports are written
inside functions so that neither module needs the other while it loads.

## Registries instead of switch statements

A **registry** is a dictionary from a key to an object that describes one
thing completely. There are two:

- `problems/base.py` keeps a registry of `ProblemSpec` objects, filled by
  the decorator `@register_problem`. A spec declares its parameters as
  `ParamField`s and implements `encode`, `decode`, `check`, `estimate`,
  `describe`, `visual` and `preview`.
- `sat_core/solver_registry.py` keeps `SolverSpec` objects: a key, whether
  the solver is complete, typed option fields, and a runner function.

The rest of the code never names a problem or a solver. It asks:
`get_problem(key)`, `get_solver(name)`, `all_problems()`, `all_solvers()`.

The title names the design this avoids. Without registries, every place
that handles "which problem is this?" would hold a chain like this one:

```python
if problem == "sudoku":
    clauses = encode_sudoku(params)
elif problem == "n_queens":
    clauses = encode_queens(params)
```

The chain would be repeated for encoding, decoding, checking, benchmarks,
CSV export and the forms, and a new problem would mean finding and editing
every copy. With a registry each of those places is two lines that never
change:

```python
spec = get_problem(request["problem"])
instance = spec.build(params)
```

Everything about Sudoku lives in `problems/sudoku.py`.

`GET /api/catalog` sends both registries, and the list of solver statistics
(`STAT_SPECS` in `sat_core/solver_registry.py`, which also decides the CSV
columns and the log summary), to the browser. The frontend builds forms and
the benchmark builder from the field declarations, so adding a problem or solver option needs no frontend change
unless the answer needs a new kind of drawing. See
[Adding a problem or solver](adding-a-problem.md).

Registration happens when the module is imported. `problems/__init__.py`
imports every problem module only so that its `@register_problem` runs. A
new problem file that is not imported there raises no error; the problem is
simply missing from the catalog.

## The parameter schema

A **parameter** is one input of a problem or a solver: the Sudoku size, the
share of givens, a solver's restart strategy. The **schema** is the list of
`ParamField` objects that describes those inputs: name, kind, default,
range, choices, and when the field applies. It is written once, in Python,
and both sides use it:

```mermaid
flowchart TD
    spec["ProblemSpec / SolverSpec<br/>a list of ParamField"]
    back["sat_core/params.py<br/>parse_params, expand_params:<br/>check and clean the values"]
    front["components/fields/ParamForm.tsx<br/>draws the form:<br/>which inputs, labels, limits"]

    spec -- "in the backend" --> back
    spec -- "GET /api/catalog" --> front
```

Sudoku's fields, simplified:

| Name | Kind | Default | Notes |
|---|---|---|---|
| `source` | choice | `manual` | "Enter a puzzle" or "Generate" |
| `size` | int | 9 | a fixed list of sizes; sweepable |
| `grid` | sudoku_grid | an example puzzle | shown if `source` is `manual` |
| `givens` | float | 40 | 0 to 100, unit `%`; sweepable; shown if `source` is `generated` |
| `seed` | seed | 1 | optional; sweepable; shown if `source` is `generated` |

The frontend half is under [Frontend](#frontend). The backend half is
`sat_core/params.py`, shared by solve forms, solver options and benchmarks:

- `parse_params(fields, raw)` checks one set of values. It coerces raw JSON
  values to the declared kinds (`"9"` becomes `9`), applies defaults and
  ranges, and raises one `ParamError` that collects every field error.
  Invalid values are replaced by the default while checking, so later
  cross-field checks still run and the user sees all messages at once.
- `expand_params(fields, raw, allow_sweep=True)` is the benchmark version. A
  sweepable field may hold a list or a range string (`"9, 16"`,
  `"20..60:20"`), and the function returns the cartesian product: two sizes
  and three givens values make six cases. `parse_params` is the same
  function with sweeps not allowed, so exactly one case comes back.
- Field visibility (`show_if`) is respected throughout. A hidden field does
  not multiply the cases: with `source = manual`, a sweep over `givens`
  is ignored. Hidden fields are also not stored with the job, not shown in
  labels and not exported.

The errors shown while the user types come from the same code: the form
sends its values to `POST /api/problems/{key}/preview`, and the server
checks them with `parse_params`.

`show_if` is evaluated in three places: `sat_core/params.py`, `isVisible`
in `frontend/src/lib/params.ts`, and `isVisibleSweep` in
`frontend/src/lib/benchmark.ts` (the version that understands sweeps). A
change to the rule must be made in all three. One set of cases,
`tests/fixtures/show_if_cases.json`, is run on both sides
(`tests/test_show_if_agreement.py`, `frontend/src/lib/visibility.test.ts`)
and must give the same visible fields. The sides agree for direct
conditions only: a field that depends on a field that is itself conditional
would be shown differently, so `check_field_order` refuses such a field
when its problem or solver is registered.

## Jobs

Solving, encoding and benchmarks always run as a **job** in its own process,
however small the input. The decision is by kind of work, not by measured
time: these are the operations that can take minutes. Quick requests (the
catalog, the preview, a benchmark plan, validation) are answered by the
server process directly, on a worker thread.

| Kind | Body (`sat_core/jobs.py`) | Produces |
|---|---|---|
| `generate` | build the instance, compute its CNF features | instance event (with the features), `instance.cnf` |
| `solve` | build, compute the CNF features, run the solver, judge the answer (`sat_core/answers.py`) | instance (with the features) and result events, `instance.cnf`, `model.txt` |
| `benchmark` | expand the plan; per case, encode, compute the CNF features once, run every solver | a result event with `cnf_features_version`, one `cnf_features` event per case, one row event per run |

Before the body runs, `execute_job` sends one environment event: the machine
and software the worker runs on (`run_environment()` in
`sat_core/environment.py`). It is sent first, before the request is checked,
so a job that fails still records where it ran. The interpreter and git
facts come from the worker, so they name the interpreter that ran the job
and the code it imported. For a solve or benchmark job whose request says
`"interpreter": "pypy"`, the solvers run under PyPy instead, so the worker asks
it once for its name and version (`interpreter_facts()`, one short process
start per job) and records those. The choice cannot change while a job
runs, so one answer covers every run of the job, pool workers included. An
interpreter that does not answer within 15 seconds is recorded as `unknown`,
never as the worker's own. A generate job runs no solver and records the
worker's interpreter. The OS, CPU and RAM facts do not change while the
server runs: `JobManager` reads them once with `machine_facts()` and passes
them to `run_job`, so a fresh worker does not read them again
([ADR 0004](../adr/0004-where-the-run-environment-is-read.md)).

The payload of an instance event is an `InstanceSummary` and that of a result
event a `SolveOutcome` (`sat_core/models.py`): frozen dataclasses, turned into
the JSON dict by one `to_dict()` each, so the field list is written once in
Python. A new field goes there and in `frontend/src/api/types.ts`
(`InstanceInfo`, `SolveResult`) and `docs/guide/api.md`.
`tests/test_wire_samples.py` keeps the first two together: it records a real
job summary, a solve and a benchmark job detail (with the instance, result and environment) and a benchmark row in
`frontend/src/api/wireSamples.ts`, each declared `satisfies` its type, so the
test fails when a Python payload changes and `npm run typecheck` fails when a
type misses a field or has none that the payload sends. Values typed `any` or
`Record<string, unknown>` (`decoded`, `visual`, `params`, `options`) are not
looked into. After a deliberate change, re-record with
`WIZSAT_RECORD_GOLDEN=1`.

Why processes and not threads:

- **The GIL.** CPython has a global interpreter lock: only one thread per
  process runs Python code at a time. Threads help with waiting (network,
  disk) but not with computing, and the solvers are pure Python that
  computes. Four solver threads would share one core. Separate processes
  each have their own interpreter and really run in parallel. Threads still
  take turns: CPython switches between them about every 5 ms
  (`sys.getswitchinterval()`) and whenever one waits on I/O, so a switch can
  fall between any two steps of a function. That is why the server's
  threads need a lock even with the GIL ([Locks and threads](#locks-and-threads)).
- **Stopping.** Python cannot safely kill a thread from outside, but it can
  terminate a process. A solver that ignores a Stop can still be ended.
- **Crashes.** A worker that dies is reported as a failed job; the server
  keeps running.

Each job gets a `spawn`ed process: a fresh interpreter that imports what it
needs.

The processes at one busy moment (a snapshot, not three scenarios):

```mermaid
flowchart TD
    server["python -m sat_web<br/>HTTP, WebSocket, JobManager, SQLite"]
    j7["job process J7, a solve<br/>run_job -> solve_job"]
    j8["job process J8, a benchmark<br/>run_job -> benchmark_job -> run_benchmark"]
    pool["pool workers 1 .. N<br/>one case at a time each"]

    server -- spawn --> j7
    server -- spawn --> j8
    j8 -- "only with workers > 1" --> pool
```

A solve is always one process. A benchmark with `workers` at 1 (the default)
runs its cases one after another inside its own job process. With
`workers` above 1 it starts a **pool**: a fixed group of worker processes,
created once, that are handed one case after another. They are processes and not
threads for the same GIL reason, and a pool is used because starting a
process is expensive, so N processes are reused for all the cases.

### Every process and its threads

The page "How WizSAT runs" draws this layout as a map and plays it as an
animation, scenario by scenario: `/processes/` in the running app, opened
from the Learn page (its code is `frontend/src/processes/`, its scenarios
`frontend/src/processes/scenarios.ts`). It shows the same processes, threads,
queues, pipes, flags, stores and `JobManager.lock` as this section, step by
step, with the function and file of each step.

The rule behind the layout: **processes compute, threads wait.** Work that
uses the CPU, or that must be killable, gets a process. A thread is started
only to wait on something (a queue, a pipe, a parent, a timer) so that the
waiting does not hold up anything else. None of these threads runs a
solver, so the GIL costs them nothing: they sleep almost all the time.

| Process | Lives | Its threads besides the main one | What they wait on |
|---|---|---|---|
| server (`python -m sat_web`) | while the server runs | one reader thread per running job (`job-N`); a timer thread per Stop; the pool threads of slow endpoints | the job's event queue; `CANCEL_GRACE_SECONDS`; requests |
| job process (one per job) | one job | `parent-watchdog`; the queue's feeder thread; with `workers` > 1, `benchmark-mirror` | the server ending; events to send; Stop and Skip to pass on |
| pool worker (`workers` > 1) | one benchmark | `parent-watchdog` | the job process ending |
| solver child (PyPy jobs, and benchmarks with Measure memory) | one run | `stdin-lifeline` | its stdin reaching its end |

The process that starts a solver child (the job process, or a pool worker)
adds three threads for that run: one writes the request to the child's
stdin, two read its stdout and stderr
([why three](#why-every-pipe-has-its-own-thread)).

Each process talks only to the processes it started. The server never sees
a pool worker or a solver child: the job process turns their rows and lines
into ordinary events and sends them up its own queue.

The **event queue** is one `multiprocessing.Queue` per job, made in
`JobManager._start`, not one shared by all jobs. It is three things: an
operating-system pipe; a small lock, so that two writers cannot mix their
bytes; and a hidden feeder thread on the sending side that pickles each
event and pushes it into the pipe. The job's code only calls `put()`. The
server end is read by that job's `job-N` thread. `JobManager.lock` never
crosses into another process: it lives in the server, and the only things
shared between processes are pipes and the two flags of
[Talking to a running job](#talking-to-a-running-job).

The solver child is used only when it is needed, because it costs about
0.05 s per run to start an interpreter and to send the formula through the
pipe (`scripts/child_cost.py`): invisible for one solve, hours on a benchmark
of 200,000 tiny runs. In the job process a run is a function call.

### Talking to a running job

The browser never talks to a job directly; it talks to the server, and the
server has three ways to reach a job process, and the job one way back. All of them are set up when
the process starts:

| Direction | How | What it carries |
|---|---|---|
| server to job | the process's start arguments | the validated request, including its timeout |
| server to job | the cancel flag (`multiprocessing.Event`) | Stop |
| server to job | the skip flag (`multiprocessing.Event`) | Skip case, for benchmarks |
| job to server | the event queue, read by the reader thread | everything else: logs, progress, instance, result, rows, the end |

There is nothing else. A running job cannot be given new parameters, and the
server never asks a job anything; it only raises a flag and waits for events.
A Stop from the browser travels `POST /api/jobs/{id}/cancel`, its handler on
the event-loop thread, `JobManager.cancel` (which marks a running job `cancelling` under
the lock), and then the cancel flag. It does not pass through the reader thread.

Flags and the lock solve different problems. A flag is one bit that one side
sets and the other reads; a bit cannot be half written, so it needs no lock,
and it can only say "stop". The lock protects changes made of several steps
(status, result and revision together) to objects that several threads of
the server share ([Locks and threads](#locks-and-threads)).

### Stop, Skip and timeouts

Inside the job process, the two flags and the run's deadline are read
through one object, the **run token** (`RunToken` in `sat_core/runtime.py`).
`execute_job` makes it from the flags; `run_solver` gives each run a child
token with that run's deadline, whose parent is the job's token. Code never
reads a flag on its own. It calls `stop_requested(token)`, which checks
everything at once: the cancel flag, the deadline (the time since the run
started against its timeout), the skip flag, and the same for the parent
token. When the answer is yes, `cancellation_status(token)` names the reason,
in this order: `TIMEOUT`, `CANCELLED`, `SKIPPED`.

When the token is asked:

| Where | When |
|---|---|
| every solver | once before it starts |
| CDCL (`solvers/cdcl.py`) | every 2,048 clauses while loading the formula, and every 2,048 steps of propagation and of the main search loop |
| DPLL (`solvers/dpll.py`) | every 2,048 steps of propagation |
| WalkSAT, ProbSAT (`solvers/walksat.py`) | at the start of every try, and every 1,024 steps while flipping |
| CNF features (`sat_core/cnf_features.py`), in solve and encode jobs | between its passes (Stop only); a stopped computation returns its `error`, and the job then ends `cancelled` |
| solve job (`sat_core/jobs.py`) | once between encoding and solving (Stop only; the deadline belongs to the run) |
| benchmark (`sat_core/benchmark.py`) | before each case (Stop), and before each solver entry (Stop and Skip) |

Why every few thousand steps and not every step (`CHECK_EVERY` in each
solver): asking reads a shared flag and the clock. Asking on every step of CDCL's propagation cost about a third of the
run time (the comment at `CHECK_EVERY` in `solvers/cdcl.py`); every 2,048
steps is still well under a millisecond between checks.

Encoders (`problems/`) never ask. A Stop that arrives while a large instance
is being encoded is noticed when the encoding ends, or, if the process is
still alive three seconds after the Stop (`CANCEL_GRACE_SECONDS` in
`sat_web/manager.py`), the manager terminates the process. The same
fallback covers any code that never reaches a check.

What each one does:

- **Stop** sets the cancel flag. The solver returns `CANCELLED` at its next
  check, the job body returns, and the job ends `cancelled`, or `done` if
  its work was already finished ([Statuses](#statuses)).
- **Skip case** (benchmarks) sets the skip flag. The run in progress ends
  `SKIPPED`, the case's remaining solver entries are recorded as `SKIPPED`
  without running, and the flag is cleared (`clear_skip`) before the next
  case. In a parallel benchmark the pool sees Skip through a counter instead
  of a flag ([Parallel benchmark runs](#parallel-benchmark-runs)).
- **A timeout** is not a flag. It is a deadline the token computes from the
  moment the run started; nobody has to set anything. A benchmark gives each
  run its own deadline, which a limit rule can lower.

Where a run's time comes from: each solver reads the clock
(`time.perf_counter()`) when it starts and when it ends and reports the
difference as `elapsed`; `run_solver` times the call itself only for a
solver that reports none. Log lines play no part. In a solver child the
same `run_solver` runs inside the child, so the time is the same number,
without the child's start or the pipe. The one exception is a child the
parent has to kill (Stop, Skip, or still running past its deadline): it
cannot report, so the parent measures from the child's first log line, when
the child's own clock had started, to the kill. The deadline itself is
always the child's, on its own clock.

### Daemons and the watchdog

In Python's `multiprocessing`, a process marked `daemon=True` is killed
automatically when its parent exits and, because of that, is not allowed to
start child processes. (This is narrower than the Unix meaning of the word,
a background service.) A benchmark job must be able to start a pool, so job
processes are not daemons, and they lose the automatic "die with the
parent". Two things replace it:

- On a normal shutdown, `JobManager.shutdown()` stops the jobs.
- After a crash nobody runs `shutdown()`. So every job process and every
  pool worker runs a small watchdog thread (`exit_when_parent_dies` in
  `sat_core/parallel.py`). The child watches its own parent: the thread
  waits on the parent process, and when the parent is gone it ends its own
  process with `os._exit`. The parent does not kill anything. After a server
  crash the jobs exit within about a second, and then each pool worker sees
  that its parent, the job, is gone and exits too.

  The thread does not poll a pid. `multiprocessing.parent_process()` gives a
  handle to an operating-system object that becomes ready when the parent
  ends (the parent's process handle on Windows, a pipe the parent holds on
  POSIX), and `parent.join(1.0)` waits on it in a loop.
- In a job that runs on PyPy (`"interpreter": "pypy"`), each run is a child process that
  `subprocess` starts (`sat_core/solver_process.py`), outside
  `multiprocessing`. Its stdin is its lifeline
  ([ADR 0006](../adr/0006-the-solver-child-ends-with-its-stdin.md)): the
  parent sends the request as one line and keeps the pipe open until the run
  is over. The operating system closes a process's pipes however it ends, so
  when the parent is ended without killing the child first (the manager's
  force stop or `shutdown()` terminating a job, or a pool worker leaving
  through its watchdog), the child reads the end of its stdin and exits
  (`exit_when_stdin_closes`). This works the same on every platform, and
  through a launcher that starts the real interpreter as its own child (a
  venv's `python.exe` on Windows). The parent watchdog above cannot serve
  here: the child is not started by `multiprocessing`, so it has no
  `parent_process()`, and a launcher in between would make it watch the
  launcher instead of the job (the alternatives are in the ADR).

  The parent and the child talk JSON over the child's standard pipes. The
  parent writes the request (clauses, solver, options, log level, timeout)
  as one line on stdin; the child writes one line per log message on stdout,
  then one result line (status, model, statistics, error, elapsed), and
  exits. stderr carries only error text, which the parent reads on its own
  thread and quotes when a run ends without a result. The lines are built and
  checked in `sat_core/solver_protocol.py` (`log_message`, `result_message`,
  `parse_line`), apart from the processes: the parent accepts a line only
  through `parse_line`, which rejects anything that is not JSON, has an
  unknown type, lacks a result field, or carries a model with a status other
  than SAT, and turns the model's string keys back into ints. A rejected line
  kills the child and the run ends as `ERROR`, unless a stop was already
  requested: then the run ends with the stop's status. The processes, pipes and
  threads are in `sat_core/solver_process.py`, whose docstring tells how the
  two fit.

The watchdog itself is a daemon *thread*, a third use of the word: a thread
that does not keep its process alive.

A watchdog is a thread of its own, so it does not depend on the solver's
checks (those serve Stop and the deadline, [above](#stop-skip-and-timeouts)).
It can still be late, or be the wrong tool:

- **A long C call holds the GIL.** No thread switch happens inside one call
  into C, such as sorting a huge list, so the watchdog runs when the call
  returns. A pure-Python solver loop gives way every 5 ms.
- **Before the lifeline starts.** The child reads its request line first
  and starts `stdin-lifeline` after it (`main` in
  `sat_core/solver_process.py`). A parent that dies while sending the
  request leaves `readline` at the end of the input; the JSON fails and the
  child exits anyway.
- **Another holder of the pipe.** The end of stdin comes only when every
  holder of its write end has closed it. `Popen` passes a child only its own
  pipes, so the parent is the only holder; the lifeline rests on that.
- **A solver that never asks the token.** The watchdogs still work, but Stop
  and the deadline do not. The fallbacks: a solver child is killed by its
  parent on Stop, or `KILL_MARGIN_SECONDS` (1 s) after its deadline; a solver
  in the job process is ended with its process `CANCEL_GRACE_SECONDS` (3 s)
  after a Stop.

The timer of that last fallback lives in the server. If the server itself
dies, the timer goes with it, and the watchdogs take over: the job process
exits within a second, then its pool workers, and a solver child when its
stdin closes. The next start marks the job `interrupted`.

#### Why every pipe has its own thread

A pipe has a small buffer in the operating system (a few KB up to 64 KB). A
process that writes into a full pipe stops until someone reads. With one
thread in the parent this can stop both sides for good:

1. The parent writes a 30 MB formula into the child's stdin. The buffer
   fills, and the parent waits for the child to read.
2. The child writes a long traceback to stderr, which nobody reads. That
   buffer fills, and the child waits too.

Each now waits for the other. So `run_in_child` starts a writer thread for
stdin and a reader thread for each of stdout and stderr before anything else;
each can wait alone. The main thread takes lines from an in-memory queue
with a short timeout (`POLL_SECONDS`), so between lines it can still check
Stop and the deadline. The reader threads decode with `errors="replace"`: a
reader that died on a bad byte would leave its pipe unread and the child
blocked.

This is a different problem from the one `JobManager.lock` solves. A lock
keeps threads of one process from changing the same data at once; a pipe
carries data between processes and blocks when it is full. Both can end in
two parties waiting for each other, which is why the lock is never held
while waiting on a process.

### Locks and threads

Several threads in the server touch the same `Job` objects:

- the event loop, the server's main thread. It runs the job endpoints
  (create, `GET /api/jobs/7`, cancel, skip) and publishes throttled
  summaries;
- pool threads, which run the slow endpoints (validation, reading rows,
  delete, clear) through `run_in_threadpool`, up to 40 at once by default;
- one reader thread per running job, which applies its events;
- a timer thread per Stop, which ends the process if it is still alive
  after `CANCEL_GRACE_SECONDS`. It checks the process and writes its log
  line under the lock, and terminates the process after releasing it.

`JobManager.lock` makes them take turns: a thread takes the lock, reads or
changes the jobs, and releases it. "Under the lock" on this page means
exactly that. Without it, a Stop and a `done` event arriving together could
interleave and leave a finished job marked as cancelled. The GIL does not
prevent this: it lets one thread run at a time, but a switch can come
between any two steps, for example after the reader thread has read the
status and before it writes the new one, while the cancel handler changes
the status in between. The lock is
re-entrant (`threading.RLock`), because methods that hold it call other
methods that take it again.

The store has a second lock of its own (see [Persistence](#persistence)).
The manager calls the store while holding its lock; the store never calls
the manager. The order is always "manager, then store", so the two locks
cannot deadlock.

### Statuses

The status a job can have, and what moves it on, is drawn under
[Statuses](architecture.md#statuses) in Architecture. The rule is the pure
function `next_status` in `sat_web/lifecycle.py`, and
`tests/test_lifecycle.py` checks it against a table of every arrow.
The manager (`sat_web/manager.py`) assigns `job.status` in one place,
`JobManager._transition`, which asks `next_status`; every other part of the
manager reports what happened (a slot is free, a Stop, an event, the process
ended) and never picks a status itself. A happening on a finished job changes
nothing, so a late `error` event cannot turn a `done` job into `failed`.
To add a status or an arrow: change the table, the diagram and `next_status`
together. The tests catch a table that differs from `next_status`; nothing
checks the diagram, so keep it in step by hand.

- `running -> failed` has three causes: the job sent an error event, the
  process ended without sending any final event, or the process could not
  be started.
- `cancelling -> done` is a matter of timing: the Stop came after the work
  was finished. A job body returns whether it did all its work, and
  `execute_job` (`sat_core/jobs.py`) sends `done` or `cancelled` from that,
  not from the cancel flag. A solve that has its result, an encode that has
  its instance and its CNF features, or a benchmark that has every row ends
  `done`; a solve or an encode stopped before or during its CNF features, a
  solve whose solver returned `CANCELLED`, or a benchmark with rows missing,
  ends `cancelled`.
- `interrupted` is reached by two routes. On a normal shutdown the manager
  marks the jobs it stops. After a crash, the next start finds jobs saved as
  `queued` or `running` (a Stop is not saved, so a `cancelling` job is
  found as `running`) and marks them. A job that was still
  waiting in the queue is not started again; it has to be rerun.

How Stop, Skip and timeouts reach a running solver is under
[Stop, Skip and timeouts](#stop-skip-and-timeouts).

### Parallel benchmark runs

With `"workers": N` (N > 1) the benchmark job stops solving and becomes a
coordinator (`sat_core/parallel.py`): it starts the pool, hands out cases
and passes the results on.

```mermaid
sequenceDiagram
    participant M as JobManager
    participant C as benchmark job (coordinator)
    participant P as pool workers 1 .. N

    C->>P: start a ProcessPoolExecutor with N spawned workers
    P->>P: each rebuilds the plan from the normalized request once
    loop until every case has run, or Stop
        C->>P: submit the next case by index (at most 2N queued)
        P->>P: run_case(): encode once, run every solver on that CNF
        P-->>C: the case's rows and log lines
        C->>M: forward them as ordinary row and log events
    end
```

The last arrow is the usual path: the coordinator puts the events on the
job's queue and the job's reader thread applies them. To the server a
parallel benchmark looks like a sequential one.

- `parse_request` is deterministic, so every process agrees on the cases.
  That is why the coordinator can send a bare number: "case 17" means the
  same case in every worker, and no parameters or clauses have to cross the
  process boundary. A formula can be tens of MB, more costly to send than to
  build again, and the encoding is then spread over the workers too. A
  worker checks the case's label against its own plan and fails loudly if
  they differ.
- At most 2N cases wait in the queue. That is enough to keep every worker
  busy, and a Stop does not leave a long queue behind.
- `run_case()` is the same function the sequential loop uses.
- Row indices are `case index x number of solver entries + position of the
  entry`. With three solver entries, the second entry of case 5 is row
  5 x 3 + 1 = 16, whenever it finishes. So the rows equal those of a
  sequential run whatever order cases finish in.

Stop and Skip reach the workers through shared objects that a small thread
in the coordinator keeps in sync with the job's token: Stop sets a shared
event; Skip increments a shared counter. A worker remembers the counter when
it starts a case, and a changed counter means "skip this case". A counter
needs no reset, which a flag would: reset too early and a running case
misses it, too late and the next cases are skipped as well. So Skip affects
exactly the cases running when it is pressed, never later ones.

### Persistence

`sat_web/store.py` keeps jobs, benchmark rows and CNF features in SQLite, a database in a
single file (`output/wizsat.db`) that the server process reads and writes
directly.

The three tables and what each column holds are under
[The database](architecture.md#the-database) in Architecture. This section
explains how the store works.

The database runs in **WAL mode** (write-ahead logging): changes are
appended to a side file, `wizsat.db-wal`, and copied into the main file
from time to time. Appending is fast, which suits many small writes, and
another program (the `sqlite3` shell, a notebook) can read the database
while the server runs. Two practical consequences: do not delete the `-wal`
and `-shm` files while the server runs, and a copy of the `.db` file alone,
taken while it runs, may miss the newest changes.

There is **one shared connection behind a lock**. A `sqlite3` connection
normally belongs to the thread that created it, and the server has many
threads. The store opens one connection with that check turned off and
takes its own lock around every statement, so one thread at a time uses the
database. Inside the server the lock, not WAL, decides who goes next.

A CNF features entry is written by reading the stored entry and then
writing, and the rule between the two (keep it, unless it holds an error
and the new one does not) must not be split by another writer. The store
runs both in one `BEGIN IMMEDIATE` transaction under its lock: the lock
orders the server's threads, and the transaction a second server opened on
the same file. The primary key `(sha256, version)` makes a second entry
impossible either way.

**The file does not shrink when jobs are deleted.** SQLite keeps the
space of deleted data inside the file as free pages, reused by later writes.
Compacting (`VACUUM`, the function `vacuum` in `store.py`) rewrites the file
without them; it changes only the layout, never what is stored. It runs in
two places:

- `JobManager.reset_numbering`, after the job list is empty and
  `numbering_reset` is published, through `Store.compact`. It runs under the
  store's own lock, outside `JobManager.lock`; every other store call waits
  for it, and so does any thread that holds `JobManager.lock` meanwhile. On
  an empty job list this is short, since only CNF features are left. In WAL
  mode the rewritten pages go to the `-wal` file first; a
  `wal_checkpoint(TRUNCATE)` copies them back, truncates the main file and
  empties the `-wal` file. It is best effort: a failure (a full disk, or a
  second program holding the file open so the checkpoint cannot finish) is
  logged, and the numbering stays reset. With nothing to free it does
  nothing.
- `scripts/compact_db.py`, for any other time, with the server stopped. It
  takes an exclusive lock first. Every connection in WAL mode, the server's
  included, keeps a shared lock on the file while it is open, so the lock is
  refused while a server runs, and the script stops before changing
  anything. It keeps the lock until it is done, so a server started
  meanwhile cannot open the file.

On startup, jobs saved as `queued` or `running` are marked `interrupted`
(a `cancelling` job is saved as `running`) (see [Statuses](#statuses)).

The tables are created with `CREATE TABLE IF NOT EXISTS`, which leaves a
table from an older version as it is. A column added later is listed only in
`ADDED_COLUMNS` in `store.py` (and `COLUMNS`, which the store may write),
not in `CREATE TABLE`. When the store opens the file, it adds each missing
one with `ALTER TABLE`. A new database takes the same path, so the
migration runs on every start and cannot drift from the schema of a fresh
file. The jobs of the older version read `NULL` there. There is no other
migration: a column is only ever added, never renamed or removed.

## Live updates

The worker never talks to the browser. Events flow:

1. the worker puts `RunEvent`s on its queue;
2. the manager's reader thread applies each event to the in-memory `Job`
   (under `JobManager.lock`). The environment, the instance summary, the
   result and benchmark rows are written to SQLite at once; log lines are
   saved when the job ends. The environment is not part of the summary, but
   it is published as its own `environment` event: a page opened while the
   job was queued fetched the detail before the worker reported it and never
   fetches it again. CNF features a job sends (a `cnf_features` event, or
   `cnf_features` inside an `instance` event) go to the
   `cnf_features` table, one entry per formula; the job's own `instance`
   keeps only the hash, and only the live `instance` event carries the
   features. A failed write of the features is logged in the job and the job
   goes on. Every message is handed to the asyncio loop with
   `call_soon_threadsafe`, because the WebSocket side belongs to the loop's
   own thread and the reader is a different one;
3. each WebSocket subscriber (one per open tab) has a bounded queue of
   20,000 messages; the socket sends batches of up to 500. A client that
   falls too far behind has its queue replaced by a single `resync`, and
   `live.ts` answers that by refetching everything.

The WebSocket handler waits for a disconnect alongside its event sender.
When either side sees a close, the handler cancels the other side and drops
the subscription. An idle socket can therefore close immediately, whether
the browser disconnects or the server shuts down.

Throttling keeps a chatty solver from flooding the browser: progress changes
only mark the job dirty and a flusher publishes dirty summaries every 0.2 s;
log lines are capped at 60 per second per job (the rest are counted and kept
in the job's log).

### Consistency between REST and WebSocket

HTTP and the WebSocket are two separate channels, so the order in which
things arrive says nothing about the order in which they happened. A page
usually fetches a job over HTTP while events for it stream in, and the HTTP
reply may describe an older state than an event that already arrived:

```mermaid
sequenceDiagram
    participant P as page
    participant L as live.ts
    participant A as api.py
    participant M as JobManager

    P->>A: GET the job (fetch in flight)
    A->>M: snapshot under the lock: rev 11
    M-->>L: WebSocket: summary rev 12, a result event
    L->>L: keep rev 12, record the result as pending
    A-->>P: reply with the rev 11 snapshot
    P->>L: mergeJobSnapshot
    L-->>P: rev 12 summary wins, the pending result is merged in
```

Two mechanisms make the result correct regardless of order:

- **`rev`**: every published job summary (status, progress, times, error)
  carries a revision number that the manager increments under its lock.
  HTTP snapshots are also taken under the lock. The client keeps whichever
  copy has the higher `rev`.
- **Pending merge**: `rev` covers only the summary. The instance, the
  result and the rows are not part of it, and they arrive as events that
  patch the cached job. During the first fetch there is no cached job to
  patch, so those events would be dropped, and the reply, taken before they
  existed, would leave the page waiting for a result that never comes. So
  while a fetch of a job or its rows is in flight, `live.ts` also records
  incoming `environment`, `instance`, `result` and `row` events for that job and merges
  them into the reply when it arrives. Nothing is delayed; this happens in
  the browser, only during the fetch. Rows are merged by index, so a row
  that arrives twice is stored once. The merge only happens for fetches
  wrapped in `trackFetch`, so every fetch of `["rows", id]` goes through
  `rowsOptions(id)` (`api/queries.ts`): `useRows` and the runs compared on
  the results page alike.

Logs use neither. Live lines are appended in arrival order, and a fetched
log replaces the live one only when it is longer.

## Frontend

**The frame.** `main.tsx` wraps the app in providers, each of which makes
one thing available to every component inside it: the Mantine theme, the
notifications, the React Query client, and the router. It also starts the
live connection once. The query client is created with
`refetchOnWindowFocus: false`, because the WebSocket already keeps the data
current, and `retry: 1`, because on a local server a failed request is
usually a real error.

- **Data**: TanStack Query caches what is fetched from the server, under
  keys: `["catalog"]`, `["job", id]`, `["rows", id]`, and for single
  requests `["preview", ...]`, `["plan", ...]`, `["case", ...]` and
  `["cnf", ...]`. `live.ts` patches the job and row caches from WebSocket
  events. It keeps two things in a small zustand store instead: the list of
  all jobs, which arrives complete in the `hello` message and never needs a
  fetch, and the streamed log lines, which arrive too often to rewrite a
  cached object for each one.
- **Forms**: `components/fields/ParamForm.tsx` renders any field list: it
  keeps the fields that `show_if` allows and picks a widget by the field's
  kind. The same values feed `POST /api/problems/{key}/preview` for the
  live preview, the size estimate and the field errors. The request is
  debounced: it is sent once the user has stopped typing for 350 ms. Inside
  a `CompactHelp` provider (the Solve page) the form shows help as tooltips
  and puts short numeric fields two per row.
- **Defaults and settings**: `lib/params.ts` compares values with field
  defaults (`isDefaultValue`, `changedFields`) and prints them readably
  (`displayValue`: choice labels, On/Off, units). `ParamForm` uses them for
  the reset buttons; `components/SolverSettingsTable.tsx` for the Settings
  tab of a solve job, the Setup tab of a benchmark
  (`components/BenchmarkSetup.tsx`) and the run drawer. Statistics get their
  labels and explanations from the catalog's `stats` (`useStatSpecs()`,
  `statLabel` and `statHelp` in `lib/format.ts`); a key the catalog lacks is
  shown under its own name. The chart measures (`chartMetrics` in
  `lib/stats.ts`) and the sortable statistic columns of the Runs table are
  the catalog entries with `chart: true`; only time (`TIME_METRIC`) is built
  in.
- **Answers**: `components/views/ProblemViews.tsx` picks a renderer by the
  problem's `result_view`:

  | `result_view` | Drawing | Problems |
  |---|---|---|
  | `sudoku` | the board with givens and solution | Sudoku |
  | `queens` | a chessboard | N-Queens |
  | `graph` | the graph (Cytoscape) with its coloring, selected set or path | the graph problems |
  | `assignment` | a grid of true/false values | Random 3-SAT, DIMACS input |

  Each draws the problem (`visual`) and, once the job has a result, the
  answer (`decoded`). A graph with too many edges is described in a sentence
  instead of drawn. This is the one place a new problem may need frontend
  work: a new kind of drawing is a new entry here and in `RESULT_VIEWS`
  (`problems/base.py`).
- **Benchmarks**: the builder edits a **draft**, which may be incomplete
  while the user types (numbers as text, empty labels, fields that do not
  apply). `lib/benchmark.ts` converts between the draft and the benchmark
  request the API accepts, in both directions, so an existing benchmark can
  be opened in the builder. `mergeRuns` in the same file combines the rows of
  a benchmark and of the runs compared with it for the results page: each row
  gets its `run_label` and the `job_id` it came from (the run drawer rebuilds
  a case from that id), and the problem (graph suites) and the run (when
  comparing) become chartable parameters. `lib/stats.ts` holds the logic of the results
  page, so it can be tested without rendering it: it aggregates rows for the
  charts (ECharts), `defaultAxes` picks the default x axis and panel split
  for the parameters that vary, `sortRows` and `filterRows` order and narrow
  the Runs table, and `isSuspicious` flags a run whose model failed
  verification or whose SAT or UNSAT answer contradicts the expected status.
- **Routing**: `/` (redirects to `/solve`), `/solve`, `/solve/:problem`,
  `/benchmarks`, `/benchmarks/new`, `/benchmarks/:id`, `/jobs`, `/jobs/:id`
  (a solve or encode job on its own page; benchmarks redirect to their
  results page), `/learn`, `/learn/:topic`, and a "Page not found" for
  anything else. The Python server returns `index.html` for any non-API
  path, so deep links work.
- **Tests**: vitest runs in jsdom. Pure helpers are tested directly
  (`lib/<module>.test.ts` beside `lib/<module>.ts`; shared fixtures such as
  `field()` and `row()` live in `test/`); a component test renders through `renderWithApp()`
  (`test/render.tsx`), which supplies the Mantine theme, a router and a
  fresh React Query client, a small version of the frame above. Server data
  is stubbed by seeding that client (`queryData: [[["job", 7], job]]`);
  seeded data never goes stale. There is no server: `test/setup.ts` fails a
  test that calls `fetch` and names the URL, so a query the test forgot to
  seed shows up. `test/fields.ts` builds parameter fields for fixtures.
  `test/setup.ts` also adds the browser APIs jsdom lacks (`matchMedia`,
  `ResizeObserver`) and unmounts after each test.

## Serving

`python -m sat_web` (`sat_web/__main__.py`) is the launcher. In order, it:

1. rebuilds the frontend when its sources (`SOURCE_PATHS`: each entry
   page, `index.html` and `processes/`, and the config files `vite build`
   reads), or the notes in
   `docs/algorithms/` that the Learn pages are built from, are newer than
   `frontend/dist`. Without Node.js the server still starts, and the page
   explains how to build the interface;
2. picks a free port, 8000 or the next free one up to 8019;
3. opens the browser;
4. runs Uvicorn, the program that listens on the port and hands each
   connection to the app, with the app factory `sat_web.api:create_app`. A
   factory is a function that builds a new app: tests get a fresh app with
   their own settings, and `--dev` can rebuild it after every change.

Ctrl+C starts Uvicorn's graceful shutdown. Uvicorn asks connections to close
and waits for pending requests to finish. The app's lifespan then calls
`JobManager.shutdown()` and closes SQLite. The launcher prints
`[wizsat] Stopped.` when Uvicorn exits.

The app serves:

| Path | Content |
|---|---|
| `/api/...` | REST endpoints and the WebSocket |
| `/docs` | FastAPI's interactive list of the endpoints |
| `/assets/...` | the built frontend bundle (`frontend/dist/assets/`) |
| `/media/...` | the repository's `assets/` folder (logo, problem pictures) |
| `/visualisations/...` | `docs/visualisations/` (the standalone HTML visualisers) |
| `/processes/` | the process map page, a second entry of the frontend build (`frontend/processes/`, code in `frontend/src/processes/`); a folder of `frontend/dist`, so the catch-all row below serves its `index.html` |
| anything else | a file from `frontend/dist` if one matches, the `index.html` of a folder of `frontend/dist` if one matches (a folder asked for without its trailing `/` is redirected to it first), else `index.html` (client-side routes) |

Mind the names: the URL `/assets` is the frontend bundle, and the folder
`assets/` is served as `/media`.

The last row is what makes deep links work: `/jobs/7` is a React route, not
a file, so the server answers with `index.html` and the router in the
browser shows the right page. Two exceptions: an unknown path under `/api/`
gets a 404, so a mistyped API call fails as an error and not as a web page,
and a path that would resolve outside `frontend/dist` is never served as a
file.

In development two servers run. `npm run dev` serves the frontend with hot
reload and proxies `/api` (the WebSocket included), `/media` and
`/visualisations` to the Python server, started with
`python -m sat_web --dev`. The proxy targets a fixed address
(`http://127.0.0.1:8000`, or `WIZSAT_BACKEND`), which is why `--dev` exits
when its port is busy instead of moving to the next one.

## Limits and safety

- The server binds to `127.0.0.1` by default, an address only programs on
  the same machine can reach. There is no authentication because nothing is
  exposed to the network. With `--host`, anyone who can reach the port can
  run and delete jobs: the checks below guard against web pages, and they
  are not a password.
- A page on another website can still make the user's browser send requests
  to `127.0.0.1`, so the middleware `LocalOnlyGuard` (`sat_web/api.py`) makes
  three checks in front of every route, static files and the WebSocket
  included, and adds two headers to every reply.
  - It answers 403 when an `Origin` header names a host that is not allowed.
    A script on another site can send a POST or open a WebSocket to the
    server; the browser adds `Origin` to those, and the script cannot change
    it. Requests without `Origin` (curl, scripts, same-origin page loads)
    pass.
  - It answers 400 when the `Host` header is not an allowed name, which
    stops DNS rebinding: a hostile site changes its own name to resolve to
    127.0.0.1, so that its page and the server look like one site to the
    browser. The request then still carries the hostile name in `Host`.
  - It answers 403 to a request under `/api` whose `Sec-Fetch-Site` header
    is `cross-site`. A browser sends no `Origin` when another site loads a
    URL as an image or a frame, but it does send this header, and a page
    cannot change it. The pages themselves are not checked, so a link from
    another site still opens the app; curl sends no `Sec-Fetch-Site`.
    Browsers send the header only to `localhost`, `127.0.0.1` and https
    sites, so a server reached under `--host` by a plain-http LAN name does
    not get this check: another site can still load its GET routes as
    images (it cannot read the answer, and framing stays forbidden). This
    is accepted, like the rest of `--host` use (finding A26).
  - Every reply (except the bare 500 of an unhandled error, which is sent
    outside the middleware) carries `Content-Security-Policy: frame-ancestors 'self'`
    and `X-Frame-Options: SAMEORIGIN`, so only the app itself may show its
    pages in a frame (the Learn page frames the DPLL, CDCL and WalkSAT pages under `/visualisations/`). Another
    site cannot lay the app under a transparent overlay and steer the
    user's clicks onto Cancel or Delete.

  The allowed names are `Settings.allowed_hosts`: `localhost`, `127.0.0.1`
  and `[::1]`, plus the names in `WIZSAT_ALLOWED_HOSTS`, compared exactly
  (lower case, any port). "Any port" lets the Vite dev server on another
  port use the API; it also means every page served from `localhost` is
  trusted. The launcher adds its `--host` value to that variable, and a
  value that is not a plain name or address stops the start. The reasons are
  in [ADR 0002](../adr/0002-origin-and-host-checks.md); the last two checks
  come from audit item A13.
- Size limits refuse a request before it can exhaust memory:

  | Limit | Defined in | Bounds |
  |---|---|---|
  | `MAX_CLAUSES` (2,000,000, `WIZSAT_MAX_CLAUSES`) | `problems/base.py` | the estimated size of one instance |
  | `MAX_BENCHMARK_RUNS` (200,000) | `sat_core/benchmark.py` | the runs of one benchmark |
  | `MAX_CASES` (100,000) | `sat_core/params.py` | the cases one parameter grid expands to |
  | `MAX_SWEEP_VALUES` (10,000) | `sat_core/params.py` | the values of one sweep |

  `MAX_CLAUSES` is compared with the problem's `estimate()`, which computes
  the size from the parameters without building the formula, so an oversized
  instance is refused before any encoding starts. It is checked twice: the
  preview reports `too_large` and the page disables Solve, and the server
  refuses the job anyway, because a request need not come from the page.
- Downloads are restricted to `instance.cnf` and `model.txt` inside a job's
  own folder: the endpoint accepts exactly those two names. Static files are
  served only from their directories.
