# How it works

This page is the long explanation behind [Architecture](architecture.md). It
tells why the parts are split as they are, what happens step by step, and
what each term means.

Read [Architecture](architecture.md) first. It has the diagrams of the parts
and the layers, where each rule lives, the job statuses and the database.
This page refers to those diagrams. The [glossary](../../GLOSSARY.md) gives
the words with a fixed meaning (case, run, row, registry, ...).

The first two sections tell the story. "What the big picture hides" adds two
details to the server's flow diagram in Architecture. "One solve, start to
finish" follows one click through every part. The sections after them are
reference: each one explains one part, and you can read it alone.

## What the big picture hides

The flow diagram of the [big picture](architecture.md#inside-the-server)
shows two things that it does not explain.

**Why there is a reader thread.** A job runs in its own process, and a
process cannot see the memory of another process. So the job cannot reach the
server's list of jobs, its database connection or the open WebSockets. The
job can only put messages on its event queue, which is a pipe to the server.
Something in the server must take the messages out. That is the reader
thread. `JobManager._start` starts one reader thread for each running job.
The reader thread does three things:

- It waits on the queue (`get` with a timeout of 0.25 s). It does not poll
  the job: the job puts an event on the queue when it has one, and the `get`
  returns at once. After a normal end or a crash, the pipe ends: the reader
  gets the events that are left, and the next `get` raises an error. The
  reader then waits until the process has exited. After a `done` or `error`
  event, it waits at most 3 s ([Locks and threads](#locks-and-threads)).
  The timeout is a second way
  to notice the exit: the `get` finds nothing, and the process is no longer
  alive.
- It gives each event to `JobManager._apply`. This method updates the job
  while it holds the lock, saves what must survive a restart, and publishes
  the change. The rules are in this manager code, and the reader thread only
  runs it. The rules are the next status (`next_status`), what is saved, and
  the limit of 60 log lines per second.
- When the process has exited and the queue is empty, it calls
  `JobManager._finalize` and ends.

Why does the job not write to the database and the WebSocket itself? Then
every job would need its own connections. The server would no longer be the
only part that changes the jobs it tracks. And a solver that crashes could
leave a record half written. With the reader thread between them, a job
process owns nothing but its work. If something kills the process, only the
work in progress is lost.

**Who writes to SQLite.** The HTTP handlers insert the job, which gives the
job its number. They also save the status changes that they make. The reader
thread saves the environment, the instance summary, the result and the
benchmark rows when they arrive. At startup, the manager loads the saved jobs
again.

A pasted or dropped CNF text is in the job's folder (`inputs/`). A job saved
before the `inputs/` folder existed keeps the text in its stored request. The
in-memory job keeps only the length of the text. Edit and rerun read the
text when they need it (`JobManager.full_request`). The benchmark row view
reads only the file of its own row.

## One solve, start to finish

This section follows what happens when the user opens `/solve/sudoku` and
clicks **Solve**.

**Before the click.** When the app loads, `main.tsx` calls
`startLiveConnection()` (`api/live.ts`). This function opens the WebSocket
`/api/ws`. The server answers with a `hello` message that lists every job.
The live channel opens before any job exists, and it stays open.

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

1. `SolvePage.tsx` builds the request: problem, parameters, solver, options
   and timeout. `useCreateJob()` (`api/queries.ts`) sends it as
   `POST /api/jobs`.
2. `create_job()` in `sat_web/api.py` runs `validate_job()`. This calls
   `parse_solve_request()` in `sat_core/jobs.py`, the one parser of a solve
   request (problem, solver, options, timeout, log level). The parser
   refuses a bad value with a 422 that names the field. The red messages
   under the form come from this answer. `solve_job()` calls the same parser
   when the job runs. So a script that runs a job without the API gets the
   same refusals.
3. `JobManager.submit()` inserts the job into SQLite with status `queued`.
   It runs on a pool thread, so a slow disk does not stop the event loop.
   The stored request keeps the name, the length and the file name of any
   pasted formula. Then `submit()` writes the pasted formula to `inputs/` in
   the job folder, or to the database when the folder has no room. When both
   writes fail, it deletes the record and the folder, and no job is made.
   Only after that does it create the in-memory `Job` and list it in
   `JobManager.jobs`, so no other thread can start the job too early.
   `reset_numbering` deletes every job folder, so it refuses while a submit
   is on its way (`unlisted_submits`). A benchmark with a tag is checked
   twice: before the insert, so a refused start uses up no job number, and
   again under the lock that lists the job. The second check settles two
   starts at the same moment. At the end, `submit()` publishes the job and
   calls `_schedule()`.
4. If fewer than `WIZSAT_MAX_JOBS` jobs are running, `_start()` creates the
   job folder and an event queue, and spawns the job process. It sets the
   status to `running` and starts the reader thread, which waits on the event
   queue. A tagged benchmark can also wait for another one (see
   [The queue](#the-queue)).
5. The HTTP reply carries the job summary. The page puts `?job=7` in the
   URL. `SolveResultPanel.tsx` calls `useJob(7)`, which fetches
   `GET /api/jobs/7` once and caches the job under `["job", 7]`.

After this step, the page does not ask the server again while the job runs.

**Phase 2: the solver works (WebSocket).**

6. In the job process, `run_job()` (`sat_core/jobs.py`) starts the
   watchdog, makes the run token and calls `execute_job()`.
   `execute_job()` sends the environment event and runs `solve_job()`.
   `solve_job()` encodes the Sudoku, writes `instance.cnf`, runs the solver
   and writes `model.txt`. While it works, it puts events on the queue: log
   lines, progress, the instance summary and the result. When it returns,
   `execute_job()` sends `done`.
7. The reader thread gives each event to `_apply()`, which updates the `Job`
   under the lock. The manager saves the instance summary and the result to
   SQLite and publishes them at once. It throttles the progress (see
   [Live updates](#live-updates)).
8. `applyEvents()` in `live.ts` patches `["job", 7]` for each event. The
   panel renders again each time: the progress text changes, the instance
   size appears, the badge changes to **done**, and the solved board
   appears.

**Phase 3: the end.** The process exits, and its pipe ends. The reader thread
reads the events that are left, up to that end, and calls `_finalize()`.
`_finalize()` records the final status and the end time, saves the log tail,
and publishes the job one more time. Then `_schedule()` runs again, so a
waiting job can take the free slot (see [The queue](#the-queue)).

One detail needs care. In step 5, the fetch of job 7 is still in flight, and
events for job 7 can already arrive.
[Consistency between REST and WebSocket](#consistency-between-rest-and-websocket)
tells how the page reconciles the two.

## What the layer rule buys

[Architecture](architecture.md#layers) gives the layers and their diagram.
The layer rule gives three benefits:

- You can test a solver with a hand-written CNF and nothing else. A solver
  uses only `sat_core.runtime`, for events, cancellation and the
  end of its setup (`search_starts()`).
- A problem does not know which solver will run it.
- A command-line script or a notebook can use `problems` and `sat_core`
  directly, without the server.

Inside the engine, `benchmark.py` and `parallel.py` import each other: the
pool workers call `run_case()` from `benchmark.py`. These imports are inside
functions, so neither module needs the other while it loads.

## Registries instead of switch statements

A **registry** is a dictionary from a key to an object that fully describes
one thing. There are two registries:

- `problems/base.py` keeps a registry of `ProblemSpec` objects. The
  decorator `@register_problem` fills it. A spec declares its parameters as
  `ParamField`s, and it implements `encode`, `decode`, `check`, `estimate`,
  `describe`, `visual` and `preview`.
- `sat_core/solver_registry.py` keeps `SolverSpec` objects. Each one has a
  key, a flag that tells if the solver is complete, typed option fields and
  a runner function.

The rest of the code never names a problem or a solver. It calls
`get_problem(key)`, `get_solver(name)`, `all_problems()` or `all_solvers()`.

The section title names the design that registries prevent. Without
registries, each place that asks "which problem is this?" would hold a chain
like this one:

```python
if problem == "sudoku":
    clauses = encode_sudoku(params)
elif problem == "n_queens":
    clauses = encode_queens(params)
```

The chain would repeat for encoding, decoding, checks, benchmarks, CSV
export and the forms. To add a problem, you would have to find and edit
every copy. With a registry, each of those places has two lines that never
change:

```python
spec = get_problem(request["problem"])
instance = spec.build(params)
```

Everything about Sudoku is in `problems/sudoku.py`.

`GET /api/catalog` sends both registries to the browser. It also sends the
list of solver statistics (`STAT_SPECS` in `sat_core/solver_registry.py`),
which also sets the CSV columns and the log summary. The frontend makes the
forms and the benchmark builder from the field declarations. So a new
problem or solver option needs no frontend change, unless the answer needs a
new kind of drawing. See [Adding a problem or solver](adding-a-problem.md).

Registration happens when Python imports the module. `problems/__init__.py`
imports every problem module only to run its `@register_problem`. If a new
problem file is not imported there, no error occurs: the problem is only
missing from the catalog.

## The parameter schema

A **parameter** is one input of a problem or a solver. Examples are the
Sudoku size, the share of givens and the restart strategy of a solver. The
**schema** is the list of `ParamField` objects that describes these inputs:
name, kind, default, range, choices, and when the field applies. The schema
is written once, in Python, and both sides use it:

```mermaid
flowchart TD
    spec["ProblemSpec / SolverSpec<br/>a list of ParamField"]
    back["sat_core/params.py<br/>parse_params, expand_params:<br/>check and clean the values"]
    front["components/fields/ParamForm.tsx<br/>draws the form:<br/>which inputs, labels, limits"]

    spec -- "in the backend" --> back
    spec -- "GET /api/catalog" --> front
```

The fields of Sudoku, simplified:

| Name | Kind | Default | Notes |
|---|---|---|---|
| `source` | choice | `manual` | "Enter a puzzle" or "Generate" |
| `size` | int | 9 | a fixed list of sizes; sweepable |
| `grid` | sudoku_grid | an example puzzle | shown if `source` is `manual` |
| `givens` | float | 40 | 0 to 100, unit `%`; sweepable; shown if `source` is `generated` |
| `seed` | seed | 1 | optional; sweepable; shown if `source` is `generated` |

A field can name a `group`, the fields that belong together. There are two:

- `graph`: the fields that describe a graph (`problems/graph.py`). A benchmark
  uses them to build the same graph for several graph problems.
- `simplify`: the switches that make the formula smaller before the solver
  starts. There are three, **Simplify first**, **Probing** and **Elimination**
  (`SIMPLIFY_FIELD`, `PROBING_FIELD` and `ELIMINATION_FIELD` in
  `sat_core/solver_registry.py`). The last two show only when Simplify first is
  on. No solver declares them: `register_solver` puts them
  before the fields of every solver, with that solver's own defaults (`simplify` and `simplify_setting` of its `SolverSpec`). The
  Solve page draws the group as a card of its own above the solver, and the
  settings tables as a section of their own (`lib/simplify.ts`). A benchmark has
  its own form of them: the field `simplify` of the request
  (`SIMPLIFY_VALUES_FIELD`), whose values each stand for a setting of the three
  switches; `best` stands for the defaults of each solver. `parse_request` makes one solver entry
  per solver and value, or one for two values that are equal for that solver, and the
  rows of such a benchmark store their options (`solver_options`).

[Frontend](#frontend) describes the frontend half. The backend half is
`sat_core/params.py`. Solve forms, solver options and benchmarks all use it:

- `parse_params(fields, raw)` checks one set of values. It converts raw JSON
  values to the declared kinds (`"9"` becomes `9`), and it applies defaults
  and ranges. It raises one `ParamError` that collects every field error.
  During the check, the function puts the default in place of an invalid
  value. Thus the later checks that compare fields still run, and the user
  sees all messages at once.
- `expand_params(fields, raw, allow_sweep=True)` is the benchmark version. A
  sweepable field can hold a list or a range string (`"9, 16"`,
  `"20..60:20"`). The function returns the cartesian product: two sizes and
  three givens values make six cases. `parse_params` is the same function
  with sweeps not allowed, so it returns exactly one set of values.
- All this code obeys field visibility (`show_if`). A hidden field does not
  multiply the cases: with `source = manual`, the function ignores a sweep
  over `givens`. Hidden fields are also not stored with the job, not shown
  in labels and not exported.

The errors that the user sees while typing come from the same code. The form
sends its values to `POST /api/problems/{key}/preview`, and the server
checks them with `parse_params`.

Three places evaluate `show_if`: `sat_core/params.py`, `isVisible` in
`frontend/src/lib/params.ts`, and `isVisibleSweep` in
`frontend/src/lib/benchmark.ts` (the version that understands sweeps). A
change to the rule must go into all three. Both sides check one shared set
of examples, `tests/fixtures/show_if_cases.json`
(`tests/test_show_if_agreement.py`, `frontend/src/lib/visibility.test.ts`).
Both sides must find the same visible fields.

A benchmark of several graph problems has one form field per name
(`unionFields` in `frontend/src/lib/benchmark.ts`). When one problem always
shows the field and another has a condition on it, the form always shows it.
The server still applies the condition to each problem on its own.

The two sides agree only for direct conditions. They would show a field
differently if it depends on a field that has a condition of its own. So
`check_field_order` refuses such a field when its problem or solver is
registered.

Two places parse a sweep list or range such as `"1..30"`:
`parse_number_list` in `sat_core/params.py` and `parseNumberList` in
`frontend/src/lib/params.ts`. Both sides check one shared set of examples,
`tests/fixtures/number_list_cases.json`
(`tests/test_number_list_agreement.py`, `frontend/src/lib/params.test.ts`).
A change to the grammar or to the limit of 10,000 values must go into both.

## Jobs

Solving, encoding, benchmarks and exports always run as a **job** in its own process,
however small the input is. The kind of work decides this, not the measured
time: these are the operations that can take minutes. The server process
answers quick requests itself, on one of its pool threads: the catalog, the
preview, a benchmark plan, validation.

| Kind | Body (`sat_core/jobs.py`) | Produces |
|---|---|---|
| `generate` | build the instance, compute its CNF features | instance event (with the features), `instance.cnf`; with Simplify first on, a second instance event and `instance.simplified.cnf` |
| `solve` | build, compute the CNF features, run the solver, judge the answer (`sat_core/answers.py`) | instance (with the features) and result events, `instance.cnf`, `model.txt`; with Simplify first on, a second instance event after the result, and `instance.simplified.cnf` |
| `benchmark` | expand the plan; per case, encode, compute the CNF features once, run every solver | a result event with `cnf_features_version`, one `cnf_features` event per case, one row event per run |
| `export` | read `snapshot.jsonl`, which the server wrote into the job's folder when the export was submitted (the source rows and their CNF feature entries); write the zip, rebuilding each case when CNF files are chosen; delete the snapshot | progress by case, a result event with the fingerprint and the count of mismatched cases, `export.zip` |

With **Simplify first** on, an encode or solve job also shows the simplified
formula (`_send_simplified` in `sat_core/jobs.py`). It computes the CNF features
of that formula, writes `instance.simplified.cnf` and sends the features. Then it
sends the instance event again, now with `simplified` (a `SimplifiedSummary`).
The features go first, so the server has them when the page gets their hash.
The file has no `c wizsat` header: opened again, it must not pass for the
formula of the problem.

A solve job does this after its result event, so none of it counts in the run.
When the solver ran in the job process, `run_solver` has given the job the
simplified formula (`on_simplified`). The solver then works on its own copy, as it
does for the original formula, so **Peak memory** counts both. When it ran in the
PyPy child, the job
simplifies once more. The result is the same, because `simplify` gives the same
formula on CPython and on PyPy. A run that did not get past simplifying (a
timeout, for example) or that was stopped shows the original only.

The run is complete when its result is saved (`Job.answered` in `sat_web/job.py`).
A Stop during this work still ends the job `cancelled`: the answer stays, and the
simplified formula is missing. When the job process ends early for another reason
(it was killed, or the server shut down), the job ends `done`. An error, such as a full disk,
is one line in the log, in the job process and in the server.

An export is submitted in a different order from the other kinds. The server
first writes the snapshot to a temporary file in the jobs folder and takes its
fingerprint. When a done export of the same benchmarks, files, fingerprint and
export format version exists, the server deletes the file and answers with that
job. Otherwise it creates the job and moves the file into the job's folder. A
matched export so uses up no job number. The next start deletes a temporary
file that a crash left. The server reads the rows in batches and writes them
one by one, so a very large benchmark does not fill its memory
(`_write_snapshot` in `sat_web/export_snapshot.py`).

Before the body runs, `execute_job` sends one environment event. This event
records the machine and the software that the job process runs on
(`run_environment()` in `sat_core/environment.py`). It goes first, before
the request is checked, so a job that fails still records where it ran. The
job process supplies the interpreter and git facts. So these facts name the
interpreter that ran the job and the code that it imported.

For a solve or benchmark job whose request says `"interpreter": "pypy"`, the
solvers run under PyPy instead. So the job process asks PyPy once for its
name and version, and records those facts (`interpreter_facts()`, one short
process start for each job). The choice cannot change while a job runs. So
one answer covers every run of the job, also the runs in pool workers. If
the interpreter does not answer within 15 seconds, the job records it as
`unknown`, never as the interpreter of the job process. An encode job (kind
`generate`) runs no solver, so it records the interpreter of the job process.

The OS, CPU and RAM facts do not change while the server runs. `JobManager`
reads them once with `machine_facts()` and gives them to `run_job`. So a new
job process does not read them again
([ADR 0004](../adr/0004-where-the-run-environment-is-read.md)).

The payload of an instance event is an `InstanceSummary`, and the payload of
a result event is a `SolveOutcome` (`sat_core/models.py`). Both are frozen
dataclasses. Each one has one `to_dict()` that makes the JSON dict, so the
field list is written once in Python. A new field goes there, in
`frontend/src/api/types.ts` (`InstanceInfo`, `SolveResult`) and in
`docs/guide/api.md`.

`tests/test_wire_samples.py` keeps the Python payloads and
`frontend/src/api/types.ts` in step. It records real payloads in
`frontend/src/api/wireSamples.ts`. These payloads are a job summary, a solve
and a benchmark job detail (with the instance, result and environment), and
a benchmark row.
Each sample is declared `satisfies` its type. So the test fails when a
Python payload changes. And `npm run typecheck` fails when a type lacks a
field that the payload sends, or has a field that the payload lacks. The
check does not look into values typed `any` or `Record<string, unknown>`
(`decoded`, `visual`, `params`, `options`). After a deliberate change, record
the samples again with `WIZSAT_RECORD_GOLDEN=1`.

Jobs use processes and not threads, for three reasons:

- **The GIL.** CPython has a global interpreter lock: only one thread of a
  process runs Python code at a time. Threads help with waiting (network,
  disk), but not with computing, and the solvers are pure Python that
  computes. Four solver threads would share one core. Separate processes
  each have their own interpreter, so they really run in parallel.

  Threads still take turns. CPython switches between them about every 5 ms
  (`sys.getswitchinterval()`), and whenever one thread waits on I/O. So a
  switch can come between any two steps of a function. That is why the
  server's threads need a lock, even with the GIL
  ([Locks and threads](#locks-and-threads)).
- **Stopping.** Python cannot safely kill a thread from outside, but it can
  terminate a process. So the server can end a solver that ignores a Stop.
- **Crashes.** If a job process dies, the server reports a failed job and
  keeps running.

Each job gets a `spawn`ed process: a new interpreter that imports what it
needs.

The diagram shows the processes at one busy moment. It is one snapshot, not
three scenarios:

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
runs its cases one after another in its own job process. With `workers`
above 1, it starts a **pool**: a fixed group of worker processes. The job
makes the pool once and gives the pool workers one case after another. They
are processes and not threads for the same reason, the GIL. The job uses a
pool because it is expensive to start a process: N processes serve all the
cases.

### Every process and its threads

The page "How WizSAT runs" draws this layout as a map, and plays it as an
animation, one scenario at a time. In the running app, the page is at
`/processes/`, and the Learn page opens it. Its code is in
`frontend/src/processes/`, and its scenarios are in
`frontend/src/processes/scenarios.ts`. The page shows the same processes,
threads, queues, pipes, flags, stores and `JobManager.lock` as this section.
It goes step by step, and gives the function and file of each step.

The rule behind the layout is: **processes compute, threads wait.** Work
that uses the CPU, or that must be killable, gets a process. A thread starts
only to wait on something (a queue, a pipe, a parent, a timer), so that the
wait does not hold up anything else. None of these threads runs a solver, so
the GIL costs them nothing: they sleep almost all the time.

| Process | Lives | Its threads besides the main one | What they wait on |
|---|---|---|---|
| server (`python -m sat_web`) | while the server runs | one reader thread per running job (`job-N`); a timer thread per Stop; at most one start retry timer; the pool threads of slow endpoints; one console writer | the job's event queue; `CANCEL_GRACE_SECONDS`; `START_RETRY_SECONDS`; requests; the console |
| job process (one per job) | one job | `parent-watchdog`; the queue's feeder thread; with `workers` > 1, `benchmark-mirror` | the server ending; events to send; Stop to pass on |
| pool worker (`workers` > 1) | one benchmark | `parent-watchdog` | the job process ending |
| solver child (PyPy jobs, and benchmarks with Measure memory) | one run | `stdin-lifeline` | its stdin reaching its end |

The process that starts a solver child (the job process or a pool worker)
adds three threads for that run. One thread writes the request to the
child's stdin, and two threads read its stdout and stderr
([why three](#why-every-pipe-has-its-own-thread)).

Each process talks only to the processes that it started. The server never
sees a pool worker or a solver child. The job process turns their rows and
lines into ordinary events, and sends them up its own queue.

The **event queue** is one `multiprocessing.Queue` for each job, which
`JobManager._start` makes. The jobs do not share a queue. The queue has
three parts. The first part is an operating-system pipe. The second part is
a small lock, so that two writers cannot mix their bytes. The third part is
a hidden feeder thread on the sending side, which pickles each event and
pushes it into the pipe.

The code of the job only calls `put()`. On the server side, the `job-N`
thread of that job reads the queue. The server closes its own copy of the
pipe's write end as soon as the job process runs. So the pipe ends when the
job process ends, even in the middle of an event. `JobManager.lock` never crosses into
another process: it lives in the server. The only things that processes
share are pipes, the cancel flag and the skip time of
[Talking to a running job](#talking-to-a-running-job).

The job uses a solver child only when it needs one. A child costs time on
every run, to start an interpreter and to send the formula through the
pipe. A CPython child costs about 0.05 s on Linux and 0.3 s on Windows; a
PyPy child costs 0.3 s on Windows
([performance](performance.md#the-solver-child-process)). For one solve,
nobody notices this cost. For a benchmark of 200,000 tiny runs, it adds
hours. In the job process, a run
is a function call.

### Talking to a running job

The browser never talks to a job directly: it talks to the server. The
server has three ways to reach a job process, and the job has one way back.
The server sets up all of them when it starts the process:

| Direction | How | What it carries |
|---|---|---|
| server to job | the process's start arguments | the validated request, including its timeout |
| server to job | the cancel flag (`multiprocessing.Event`) | Stop |
| server to job | the skip time (one shared number, `multiprocessing.Value`) | the time of the last press of Skip case, for benchmarks |
| job to server | the event queue, read by the reader thread | everything else: logs, progress, instance, result, rows, the end |

There is nothing else. Nobody can give a running job new parameters. The
server never asks a job anything: it only raises the flag or writes the skip
time, and waits for events.

A Stop from the browser goes through these steps: `POST /api/jobs/{id}/cancel`,
its handler on the event-loop thread, `JobManager.cancel`, and then the
cancel flag. `JobManager.cancel` marks a running job `cancelling` under the
lock. The Stop does not go through the reader thread.

The shared values and the lock solve different problems. The flag is one bit
and the skip time is one number of 8 bytes. One side writes them and the other
side reads them, and neither can be half written, so they need no lock. The lock protects changes of several
steps (status, result and revision together) to objects that several server
threads share ([Locks and threads](#locks-and-threads)).

### Stop, Skip and timeouts

Inside the job process, code reads the cancel flag, the skip time and the
deadline of the run through one object, the **run token** (`RunToken` in
`sat_core/runtime.py`). `run_job` makes the token from the flag and the time.
`run_solver` gives each run a child token with the deadline of that run. The
parent of the child token is the token of the job, or in a benchmark the token
of the case.

Code never reads the flag alone. It calls `stop_requested(token)`, which
checks everything at once: the cancel flag and the deadline, also those of the
parent token, and the skip time. The deadline check compares the time since
the token was made with its timeout. `run_solver` makes the token just
before the run starts. So the time limit covers simplifying (when it is on) and
the solver, and a run
that ends as `TIMEOUT` reports an `elapsed` that is not shorter than its
limit, apart from the moment between the two clocks. When the answer is yes,
`cancellation_status(token)` names the reason, in this order: `TIMEOUT`,
`CANCELLED`, `SKIPPED`.

The table shows where and when code asks the token:

| Where | When |
|---|---|
| every solver | once before it starts |
| CDCL (`solvers/cdcl.py`) | every 2,048 clauses or variables while it prepares the formula, and every 2,048 steps of propagation and of the main search loop |
| DPLL (`solvers/dpll.py`) | every 2,048 clauses or variables while it prepares the formula, and every 2,048 steps of propagation |
| WalkSAT, ProbSAT (`solvers/walksat.py`) | every 2,048 clauses or variables while it prepares the formula and while it starts a try, at the start of every try, and every 1,024 steps while flipping |
| `simplify` (`solvers/preprocess.py`), when Simplify first is on | once before it starts, and after every 2,048 clauses and literals that it reads; it raises `CancellationError`, and `run_solver` turns that into the status of the stop |
| CNF features (`sat_core/cnf_features.py`), in solve and encode jobs | between its passes (Stop only); a stopped computation returns its `error`, and the job then ends `cancelled` |
| solve job (`sat_core/jobs.py`) | once between encoding and solving (Stop only; the deadline belongs to the run) |
| benchmark (`sat_core/benchmark.py`) | before each case (Stop), and before each solver entry (Stop and Skip) |

The solvers ask every few thousand steps, not on every step (`CHECK_EVERY`
in each solver, and `until_stopped` in `solvers/formula.py` for the passes
over the whole formula). Each question reads the shared flag, the skip time and the clock. When CDCL
asked on every step of its propagation, the checks took about a third of the
run time. The comment at `CHECK_EVERY` in `solvers/cdcl.py` gives this
number. With a
check every 2,048 steps, the time between two checks is still well under a
millisecond.

Encoders (`problems/`) never ask. A Stop that arrives during the encoding of
a large instance takes effect in one of two ways. Either the job notices the
Stop when the encoding ends, or the manager terminates the process. The
manager does this if the process is still alive three seconds after the
Stop (`CANCEL_GRACE_SECONDS` in `sat_web/manager.py`). The same fallback
covers any code that never reaches a check.

What each of the three does:

- **Stop** sets the cancel flag. The solver returns `CANCELLED` at its next
  check, and the job body returns. The job ends `cancelled`, or `done` if
  its work was already finished ([Statuses](#statuses)).
- **Skip case** (benchmarks) writes the time of the press into the skip time
  (`JobManager.skip`). Each case notes the time when it starts
  (`RunToken.for_case`), and a case that started before the press is skipped.
  The run in progress ends `SKIPPED`. The remaining solver entries of the case
  do not run, and the benchmark records them as `SKIPPED`. A later case starts
  after the press, so nothing has to reset the time. A Skip before the first
  case starts skips nothing.
- **A timeout** is not a flag. It is a deadline that the token calculates
  from the start of the run, so nobody has to set anything. A benchmark
  gives each run its own deadline, and a limit rule can make it shorter.

The time of a run comes from the solver. Each solver reads the clock
(`time.perf_counter()`) when it starts and when it ends, and reports the
difference as `elapsed`. `run_solver` times the call itself only for a
solver that reports no time. With **Simplify first** on, `run_solver` measures
the time to simplify and to turn the model back, reports it as
`simplify_seconds`, and adds it to the time of the solver. When simplifying
decides the formula or is stopped, it is the whole time of the run. That time
includes sending the one log line about simplifying. Other log lines have no part in it. In a solver
child, the same `run_solver` runs inside the child. So the time is the same
number, without the start of the child or the pipe.

There is one exception: a child that the parent must kill (Stop, Skip, or
still running after its deadline). This child cannot report, so the parent
measures the time itself. It measures from the first log line of the child,
when the clock of the child had started, to the kill. The deadline itself is
always the deadline of the child, on the clock of the child.

### Daemons and the watchdog

In Python's `multiprocessing`, a process marked `daemon=True` is killed
automatically when its parent exits. For that reason, it may not start child
processes. (This meaning is narrower than the Unix meaning of the word, a
background service.) A benchmark job must be able to start a pool, so job
processes are not daemons. Thus they lose the automatic "die with the
parent". Three things replace it:

- On a normal shutdown, `JobManager.shutdown()` stops the jobs, also when a
  write to the database fails.
- After a crash, nothing runs `shutdown()`. So every job process and every
  pool worker runs a small watchdog thread (`exit_when_parent_dies` in
  `sat_core/parallel.py`). The child watches its own parent. The thread
  waits on the parent process, and when the parent is gone, the thread ends
  its own process with `os._exit`. The parent does not kill anything. After
  a server crash, the jobs exit within about a second. Then each pool worker
  sees that its parent, the job, is gone, and it exits too.

  The thread does not poll a pid. `multiprocessing.parent_process()` gives a
  handle to an operating-system object that becomes ready when the parent
  ends. On Windows, this object is the process handle of the parent. On
  POSIX, it is a pipe that the parent holds. `parent.join(1.0)` waits on the
  object in a loop.
- In a job that runs on PyPy (`"interpreter": "pypy"`), each run is a child
  process that `subprocess` starts (`sat_core/solver_process.py`), outside
  `multiprocessing`. The stdin of the child is its lifeline
  ([ADR 0006](../adr/0006-the-solver-child-ends-with-its-stdin.md)). The
  parent sends the request as one line, and keeps the pipe open until the
  run is over. The operating system closes the pipes of a process, however
  the process ends.

  So if the parent ends without killing the child first, the child reads the
  end of its stdin and exits (`exit_when_stdin_closes`). This happens when
  the manager's force stop or `shutdown()` terminates a job, or when a pool
  worker leaves through its watchdog. It works the same on every platform. It
  also works through a launcher that starts the real interpreter as its own
  child (the `python.exe` of a venv on Windows).

  The parent watchdog above cannot do this job. `multiprocessing` does not
  start the child, so the child has no `parent_process()`. Also, a launcher
  between them would make the child watch the launcher instead of the job.
  The ADR gives the alternatives.

The watchdog itself is a daemon *thread*. This is a third use of the word: a
thread that does not keep its process alive.

A watchdog is a separate thread, so it does not depend on the checks of the
solver. Those checks serve Stop and the deadline
([above](#stop-skip-and-timeouts)). But a watchdog can still be late, or be
the wrong tool:

- **A long C call holds the GIL.** No thread switch happens inside one call
  into C, for example a sort of a huge list. So the watchdog runs when the
  call returns. A pure-Python solver loop gives way every 5 ms.
- **Before the lifeline starts.** The child reads its request line first,
  and starts `stdin-lifeline` after it (`main` in
  `sat_core/solver_process.py`). If a parent dies while it sends the
  request, `readline` stops at the end of the input. The JSON then fails,
  and the child exits anyway.
- **Another holder of the pipe.** The end of stdin comes only when every
  holder of its write end has closed it. `Popen` gives a child only its own
  pipes, so the parent is the only holder. The lifeline depends on that.
- **A solver that never asks the token.** The watchdogs still work, but Stop
  and the deadline do not. There are two fallbacks. The parent kills a
  solver child on Stop, or `KILL_MARGIN_SECONDS` (4 s) after its deadline. On
  Windows it then also ends every process under the child, because the
  `python.exe` of a venv is only a launcher
  ([ADR 0033](../adr/0033-a-killed-launcher-takes-its-interpreter-along.md)). A
  solver in the job process ends with its process, `CANCEL_GRACE_SECONDS`
  (3 s) after a Stop.

The timer of that last fallback lives in the server. If the server itself
dies, the timer dies with it, and the watchdogs take over. The job process
exits within a second, and then its pool workers exit. A solver child exits
when its stdin closes. At the next start, the manager marks the job
`interrupted`.

```text
server (sat_web)                 parent dies
     |                              |
  job process -- parent.join() ----+--> os._exit(1) (within ~1 s)
     |
     +-- pool worker -- parent.join() --> os._exit(1) (within ~1 s)
     |        |
     |        +-- solver child -- stdin EOF --> os._exit(1) (immediate)
     |
     +-- solver child (workers = 1) -- stdin EOF --> os._exit(1) (immediate)
```

All of this process handling stays our own code on the standard library
([ADR 0024](../adr/0024-the-process-handling-is-our-own.md)).
Process libraries such as Pebble or `psutil` do not remove the orphan
problem when a parent dies, and Celery needs a separate message broker.
Moving subprocess handling to `asyncio` or `anyio` does not simplify it
either. The solver child must stay dependency-free so it can run under
PyPy ([ADR 0018](../adr/0018-the-solvers-stay-plain-python.md)). On the
server side, the operating system rules (orphans and the Windows launcher
of [ADR 0033](../adr/0033-a-killed-launcher-takes-its-interpreter-along.md))
stay the same.

#### What the solver child and its parent say

The parent and the solver child talk JSON over the standard pipes of the
child. The parent writes the request (clauses, solver, options, log level,
timeout) as one line on stdin. The child writes one line on stdout for each
log message, then one result line (status, model, statistics, error,
elapsed), and exits. The stderr pipe carries only error text. The parent
reads stderr on its own thread. When a run ends without a result, the parent
writes the end of stderr to the server's console. The run's error names the
interpreter by its file name and says that the output is in the console:
a traceback names files by their full path, which names the user.

`sat_core/solver_protocol.py` builds and checks the lines (`log_message`,
`result_message`, `parse_line`), apart from the processes. The parent
accepts a line only through `parse_line`. This function rejects a line
that is not JSON, has an unknown type, lacks a result field, or carries a
model with a status other than SAT. It also turns the string keys of the
model back into ints. When `parse_line` rejects a line, the parent kills
the child, and the run ends as `ERROR`. But if a stop was already
requested, the run ends with the status of the stop. The processes, pipes
and threads are in `sat_core/solver_process.py`, and its docstring tells
how the two parts fit.

#### Why every pipe has its own thread

A pipe has a small buffer in the operating system (a few KB up to 64 KB). A
process that writes into a full pipe stops until another process reads.
With one thread in the parent, this can stop both sides permanently:

1. The parent writes a 30 MB formula into the stdin of the child. The buffer
   fills, and the parent waits for the child to read.
2. The child writes a long traceback to stderr, and nobody reads it. That
   buffer fills, and the child waits too.

Now each side waits for the other. So `run_in_child` starts a writer thread
for stdin, and a reader thread for each of stdout and stderr, before it does
anything else. Each thread can wait alone. The main thread takes lines from
an in-memory queue with a short timeout (`POLL_SECONDS`). So between lines,
it can still check Stop and the deadline. The reader threads decode with
`errors="replace"`. A reader that stopped on a bad byte would leave its pipe
unread and the child blocked.

This problem is different from the problem that `JobManager.lock` solves. A
lock keeps the threads of one process from changing the same data at the
same time. A pipe carries data between processes, and it blocks when it is
full. Both can end with two parties that wait for each other. That is why no
thread holds the lock while it waits on a process.

### Locks and threads

Several threads in the server use the same `Job` objects:

- The event loop, which is the main thread of the server. It runs the job
  endpoints (`GET /api/jobs/7`, cancel, skip), and it publishes the
  throttled summaries.
- The pool threads. They run the slow endpoints (validation, submit, the start,
  Stop and Rerun of a tag group, reading rows, delete, clear, a tag change)
  through `run_in_threadpool`, by default up to 40 at the same time. A submit
  can outlive the shutdown of the server.
  `_schedule()` then starts no worker, and the next start shows the job as
  interrupted.
- One reader thread for each running job, which applies the events of that
  job. A job gets its end time only when its process has ended, and Stop does
  nothing on a finished job. So the reader terminates a process that still
  runs `CANCEL_GRACE_SECONDS` (3 s) after a `done` or `error` event. The
  results are already saved then.
- One timer thread for each Stop. It ends the process if the process is
  still alive after `CANCEL_GRACE_SECONDS`. It checks the job and the process
  and writes its log line under the lock. It terminates the process after it
  releases the lock.
  - The reader waits at most 2 s for the process when it can read no more
    events. A worker can still run after that, for example when its last
    event was cut off. The job then ends while its worker runs. The timer
    still terminates that worker, but it writes no log line: the log is
    saved, so a later line would show live but not after a reload.
  - When the timer thread cannot start (no thread to spare), Stop ends the
    process at once.
  - The timer reads the process sentinel and does not call `is_alive()`. The
    sentinel shows that the process exited, and it does not reap the process.
    `is_alive()` reaps it, and two threads that reap the same process at once
    can make it report a dead process as alive.
- At most one start retry timer, after a worker process or its reader thread
  could not start. It calls `_schedule()` under the lock after
  `START_RETRY_SECONDS`, because with no job running, no job end would start
  the queued jobs. When the timer thread cannot start either, the event loop
  waits and makes the call. No retry is planned while the server stops.

`JobManager.lock` makes these threads take turns. A thread takes the lock,
reads or changes the jobs, and releases the lock. On this page, "under the
lock" means exactly that.

Without the lock, a Stop and a `done` event that arrive together could
interleave, and leave a finished job marked as cancelled. The GIL does not
prevent this. It lets one thread run at a time, but a switch can come
between any two steps. For example, the reader thread reads the status.
Then the cancel handler changes the status. Then the reader thread writes
its new status over that change. The lock is re-entrant (`threading.RLock`),
because methods that hold it call other methods that take it again.

One more thread, the console writer, uses no `Job` and no lock. It writes the
log lines of the server's own code (`sat_web`) to the console
(`console_writer` in `sat_web/api.py`). The other threads only put a line in
its queue. A console can stop taking output, for example while text is
selected in a Windows console window. Then only this thread waits. The end of
the server waits until every line is written.

Two kinds of lines do not go through this thread. Uvicorn writes the
traceback of an unhandled error in a request on the event loop. A job process
writes the stderr of a failed solver child itself. Such a line still waits
for the console, and the event loop or that job waits with it.

The store has a second lock of its own (see [Persistence](#persistence)).
The manager calls the store while it holds its own lock, but the store never
calls the manager. The order is always "manager, then store", so the two
locks cannot deadlock.

### The queue

`JobManager._schedule()` starts the queued jobs. It runs after each submit (once
for a whole tag group), after the end of each job, and after a failed start (the start retry timer).
It goes through the queued jobs by job number, and starts each one while fewer
than `WIZSAT_MAX_JOBS` jobs are running or cancelling.

Tagged benchmarks have one more rule
([ADR 0020](../adr/0020-a-tag-orders-its-benchmarks.md)). At most one of them
runs at a time, whatever its tag, so that they do not disturb each other's
times:

- While a tagged benchmark runs, `_schedule()` passes over the other tagged
  ones and goes on to the jobs behind them. A benchmark that is passed over
  stays `queued` and takes no slot.
- Untagged jobs do not follow this rule. They can run beside a tagged
  benchmark.
- When a tagged benchmark ends, in any status, the next one by job number
  starts, if a slot is free.
- A tagged benchmark counts as running, and keeps its slot, until the server
  has recorded its end in `_finalize()` (`JobManager._tagged`). Its status is
  `done` or `failed` a moment before that, while the job process still exits.
  So the next one never starts before the end time of the one before it. This
  also holds when the user removes the tag or deletes the job in that moment.
  With all slots taken, an untagged job waits for that recorded end too.
- A worker that hangs on exit does not hold back the others for good: the
  reader thread terminates it, as for every job
  ([Locks and threads](#locks-and-threads)).

`POST /api/benchmarks/group` starts a whole tag group, all of it or nothing.
The server first validates every request. `JobManager.submit_group()` then
saves every job, and lists them together under one hold of the lock. No job of
the group can start before that, so when a write fails, the server deletes the
records and the folders that this call made. The tag is saved last, in one
statement for all of them. If the server stops during the call, the next start
shows the jobs that were already saved as interrupted. They can be without
their tag.

`POST /api/benchmarks/group/stop` stops a whole tag group.
`JobManager.stop_group()` calls `cancel()` for each active benchmark of the tag,
under one hold of the lock. Between two of them, the reader thread of the
running one waits for the lock. So it cannot record the end, and the queue
cannot start the next benchmark of the tag. The database gets each cancelled
benchmark at once. If the server dies during the call, the next start shows the
others as interrupted, and none goes on.

A Rerun of a finished tagged benchmark moves the tag to the new job. The new job
is saved without a tag first. When it is listed, `Store.tag_jobs()` gives it the
tag and removes the tag of the old one in one database transaction. When a write
fails, the new job is deleted and the old one keeps its tag. The manager checks
under the same hold of the lock that the old job still has the tag. When another
request took it since the Rerun began, the Rerun is refused.

`POST /api/benchmarks/group/rerun` does the same for every failed, cancelled or
interrupted benchmark of a tag, all of them or none. It is also refused while a
benchmark of the tag is `cancelling`, because that one would be left out.

### Statuses

[Statuses](architecture.md#statuses) in Architecture draws the statuses
that a job can have, and what moves a job from one status to the next. The
rule is the pure function `next_status` in `sat_web/lifecycle.py`.
`tests/test_lifecycle.py` checks it against a table of every arrow.

The manager (`sat_web/manager.py`) sets `job.status` in one place only:
`JobManager._transition`, which asks `next_status`. Every other part of the
manager reports what happened (a slot is free, a Stop, an event, the
process ended), and never picks a status itself. A happening on a finished
job changes nothing. So a late `error` event cannot change a `done` job to
`failed`.

To add a status or an arrow, change the table, the diagram and
`next_status` together. The tests find a table that differs from
`next_status`. Nothing checks the diagram, so keep it in step by hand.

- `running -> failed` has four causes:
  - The job sent an error event.
  - The process ended without a final event, before a solve job had its result.
  - The server could not record an event of the job (see below).
  - The manager could not start the process or its reader thread.
- When only the reader thread fails to start, the manager ends the process
  that already runs. When the start fails, the job log gets the error
  and "Job failed.", and the store keeps that log. The failed job takes no
  slot. The scheduling pass stops after it, so a short shortage (no free file
  descriptors or threads) fails one job, not every queued job. The next
  queued job starts when another job ends, when a new job is submitted, or
  when the start retry timer fires (`START_RETRY_SECONDS`, 5 s). During a long
  shortage, one more job fails at each retry.
- When the reader thread cannot record an event, usually because a write to
  the database fails (a full disk), the results have a gap. So the reader
  applies an error event with the reason, ends the job process, and finishes
  the job as usual. The next queued job starts.
- When the write of a job's end fails too, the job's log and the server's
  console say so, and the queue goes on (`JobManager._persist_end`). A normal
  shutdown tries the write once more. The console names each job that
  was not saved. The database still has an unsaved job as active, also after
  a crash. So the next start of the server shows it as `interrupted`. A Stop
  on a queued job ends it the same way.
- `queued -> failed`: the manager could not make the job folder, the
  queue, the cancel flag or the skip time, so the job never ran. It is logged
  and saved as a failed start.
- The error event's message becomes the job's `error` and a log line.
  `error_text` (`sat_core/jobs.py`) names a file by its file name, not by its
  path, because clients on the network read it. The manager writes the
  event's traceback, with the full paths, to the server's console.
- `cancelling -> done` depends on timing: the Stop came after the work was
  finished. A job body returns whether it did all its work. `execute_job`
  (`sat_core/jobs.py`) sends `done` or `cancelled` from that answer, not
  from the cancel flag.

  These jobs end `done`: a solve that has its result, an encode that has its
  instance and its CNF features (both also with the simplified formula, when
  Simplify first is on), and a benchmark that has every row. These
  jobs end `cancelled`: a solve or an encode stopped before or during its
  CNF features, a solve whose solver returned `CANCELLED`, a solve or an encode
  stopped before its simplified formula was ready, and a benchmark
  with rows missing.
- `interrupted` has two routes. On a normal shutdown, the manager marks the
  jobs that it stops, except a solve job that has its result. After a crash, the next start finds the jobs saved as
  `queued` or `running`, and marks them. (The server does not save a Stop,
  so it finds a `cancelling` job as `running`.) A job that was still
  waiting in the queue does not start again: you must rerun it.

[Stop, Skip and timeouts](#stop-skip-and-timeouts) tells how Stop, Skip and
timeouts reach a running solver.

### Parallel benchmark runs

With `"workers": N` (N > 1), the benchmark job stops solving and becomes a
coordinator (`sat_core/parallel.py`). It starts the pool, hands out cases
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

The last arrow is the usual path. The coordinator puts the events on the
queue of the job, and the reader thread of the job applies them. To the
server, a parallel benchmark looks like a sequential benchmark.

- `parse_request` is deterministic, so every process agrees on the cases.
  That is why the coordinator can send a bare number: "case 17" means the
  same case in every pool worker. No parameters or clauses have to cross the
  process boundary. A formula can be tens of MB, and it costs more to send
  it than to build it again. Also, this spreads the encoding over the pool
  workers. A pool worker compares the label of the case with its own plan,
  and it fails loudly if they differ.
- At most 2N cases wait in the queue. That is enough to keep every pool
  worker busy, and a Stop does not leave a long queue behind.
- `run_case()` is the same function that the sequential loop uses.
- Row indices are `case index x number of solver entries + position of the
  entry`. With several values of `simplify`, each solver counts as one entry per
  different setting. With three solver entries, the second entry of case 5 is row
  5 x 3 + 1 = 16, whenever it finishes. So the rows equal the rows of a
  sequential benchmark, in whatever order the cases finish.

Stop and Skip reach the pool workers through shared objects. Stop sets a
shared event: a small thread in the coordinator copies it from the token of
the job. Skip needs no such copy. The pool workers read the skip time that the
server writes, and compare it with the start of their own case.

A flag would not do for Skip, because it does not say when the user pressed.
A pool worker that looks late would skip the case that it runs by then. A flag
also needs a reset. If the reset came too early, a running case would miss
the Skip. If it came too late, the next cases would be skipped as well.

The two times come from different processes. They can be compared because
`time.perf_counter()` is one clock for all processes of the machine, on
Windows, Linux and macOS (`test_every_process_reads_the_same_clock` in
`tests/test_runtime.py`).

So Skip affects exactly the cases that are running when the server gets the
request, and never later ones. One gap is left: the way of the request from
the browser to the server, usually a few milliseconds. When a case ends in
that moment, the case that starts next is skipped in its place. A busy server
makes the gap longer.

### Persistence

`sat_web/store.py` keeps jobs, benchmark rows and CNF features in SQLite.
SQLite is a database in a single file (`output/wizsat.db`), which the server
process reads and writes directly.

[The database](architecture.md#the-database) in Architecture gives the
three tables and what each column holds. This section explains how the
store works.

The database runs in **WAL mode** (write-ahead logging). SQLite appends
changes to a side file, `wizsat.db-wal`, and copies them into the main file
from time to time. Appending is fast, which suits many small writes. This has
two practical results. Do not delete the `-wal` file while the server runs.
And do not copy the files while the server runs: the copy can miss the newest
changes, or be damaged.

**Only the server can use the file while it runs.** The store opens it in the
exclusive locking mode of SQLite, and keeps the lock until it closes
([ADR 0027](../adr/0027-the-server-alone-opens-the-database.md)). Another
program (the `sqlite3` shell, a notebook) gets "database is locked", also for
a read. So no other program can make the server wait for the database. To look
at the data, stop the server first.
When another program has read the database and still has it open, the server
cannot start. The console then says to close that program.

There is **one shared connection behind a lock**. Usually, a `sqlite3`
connection belongs to the thread that made it, and the server has many
threads. The store opens one connection with that check turned off, and
takes its own lock around every statement. So only one thread at a time
uses the database. Inside the server, the lock decides which thread goes
next, not WAL.

To write a CNF features entry, the store reads the stored entry and then
writes. A rule decides between the two entries: keep the stored entry,
unless it holds an error and the new entry does not. No other writer may
come between the read and the write. So the store runs both under its lock,
which orders the threads of the server. The primary key `(sha256, version)`
makes a second entry impossible.

**The file does not shrink when jobs are deleted.** SQLite keeps the space
of deleted data inside the file as free pages, and later writes use them
again. Compacting (`VACUUM`, the function `vacuum` in `store.py`) writes the
file again without these pages. It changes only the layout, never what is
stored. Compacting runs in two places:

- `JobManager.reset_numbering` calls it through `Store.compact`, after the
  job list is empty and `numbering_reset` is published. It runs under the
  store's own lock, outside `JobManager.lock`. Every other store call waits
  for it, and so does any thread that holds `JobManager.lock` meanwhile. On
  an empty job list this is short, because only CNF features are left.

  In WAL mode, the pages that compacting writes go to the `-wal` file first.
  A `wal_checkpoint(TRUNCATE)` copies them back, truncates the main file and
  empties the `-wal` file. Compacting is best effort. A failure goes to the
  log, and the numbering stays reset. An example of a failure is a full
  disk. When there is nothing to free, compacting does nothing.
- `scripts/compact_db.py` compacts at any other time, with the server
  stopped. The script takes an exclusive lock first. The server keeps its own
  lock on the file while it runs. So SQLite refuses the exclusive lock while a server
  runs, and the script stops before it changes anything. The script keeps
  the lock until it is done, so a server that starts meanwhile cannot open
  the file.

**The server keeps no benchmark rows in memory.** The reader thread saves
each row in the store when it arrives, and the `Job` keeps only the number
of rows. Each request for the rows (the Results page, the CSV, the export
dialog) reads them from the store and does not keep them. This is the same
for a running and for a finished benchmark. So a 10,000-run benchmark costs
no memory for its rows until a page asks for them.

**Rows are read in batches.** `Store.row_texts` reads `ROW_BATCH` (1,000)
rows at a time and gives the store's lock back between two batches. So a new
row of a running benchmark is saved during the read. `GET
/api/jobs/{id}/rows` sends the stored JSON text to the browser batch by
batch and does not parse it (`JobManager.rows_reply`, [ADR
0021](../adr/0021-the-rows-reply-is-the-stored-text.md)). So a very large
benchmark does not hold up other requests.

The CSV download needs the values, so it parses the rows, but only one batch
at a time (`JobManager.csv_reply`). It reads the rows twice. The header has
one column for each parameter of any row, so the first read collects the
parameters (`stored_params` in `sat_web/store.py`). The second read makes the
lines and sends them batch by batch. Both reads run in the endpoint thread
pool, not on the event loop.

The size estimate of the export dialog also goes through the rows one batch
at a time (`export_estimate` in `sat_web/export_snapshot.py`). It keeps the
place of each row, the size of each formula and the parameter names, not the
rows. Then it chooses its sample and reads only those rows again, at most 200
for `runs.csv` and 200 for `instances.csv`. The sample is chosen after the read, because
`instances.csv` has one line per distinct formula, and their number is known
only then.

When a benchmark is deleted during a read, the request fails. It never gives
a part of the rows as if they were all. A CSV request answers 404 during the
first read. During the second read the connection ends early, and the browser
shows a failed download. An estimate answers 422 and names the deleted
benchmark.

A parallel benchmark stores its rows out of order. So a read during such a
run can miss a row that arrives after the read has passed its index. The
Results page gets that row from the WebSocket when it is connected during
the read. A CSV of a running benchmark ends at the last row that its first
read met. A row that a parallel run stores before that point between the two
reads is left out when it has a parameter without a column.

The CNF viewer pages a big `instance.cnf` (or `instance.simplified.cnf`) through an index of line starts
(`CnfLineIndex` in `sat_web/api.py`). The index keeps the files that were
paged most recently, at most `CNF_INDEX_FILES` (4). Another file is indexed
again on its next page.

On startup, the manager marks the jobs saved as `queued` or `running` as
`interrupted` (see [Statuses](#statuses)). A `cancelling` job is saved as
`running`. When that write fails (a full disk), the server logs the error and
starts all the same, so the user can delete jobs to free space.

A delete removes the job, its rows and the outdated marks it causes in one
transaction, before the job leaves the list. When the transaction fails, the
job stays listed, and the user can delete it again. SQLite needs some free
space to delete. So when the disk is full, the server removes the folder of
the finished job first, and tries the transaction once more.

The store makes the tables with `CREATE TABLE IF NOT EXISTS`, which leaves a
table from an older version as it is. A column added later is listed only
in `ADDED_COLUMNS` in `store.py`, not in `CREATE TABLE`. It is also in
`COLUMNS`, the list of columns that the store may write. When the store
opens the file, it adds each missing column with `ALTER TABLE`. When the
disk is full, the store logs the error,
the server starts without the column, and the next start tries again.

A new database takes the same path. So the migration runs on every start,
and it cannot drift from the schema of a new file. The jobs of the older
version read `NULL` in the new column. There is no other migration: the
store only adds a column, and never renames or removes one.

## Live updates

The job process never talks to the browser. The events go this way:

1. The job process puts `RunEvent`s on its queue.
2. The reader thread of the manager applies each event to the in-memory
   `Job` (under `JobManager.lock`). The manager writes the environment, the
   instance summary, the result and the benchmark rows to SQLite at once. It
   saves the log lines when the job ends.

   The environment is not part of the summary, but the manager publishes it
   as its own `environment` event. A page that opened while the job was
   queued fetched the detail before the job process reported the
   environment. While its WebSocket stays connected, that page does not
   fetch the detail again.

   The CNF features that a job sends go to the `cnf_features` table, one
   entry for each formula. A job sends them in a `cnf_features` event, or as
   `cnf_features` inside an `instance` event. The `instance` of the job
   keeps only the hash, and only the live `instance` event carries the
   features. If the write of the features fails, the manager logs the
   failure in the job, and the job continues.

   The manager hands every message to the asyncio loop with
   `call_soon_threadsafe`. The WebSocket side belongs to the thread of the
   loop, and the reader is a different thread.
3. Each WebSocket subscriber (one for each open tab) has a bounded queue of
   20,000 messages. The socket sends batches of up to 500 messages. If a
   client falls too far behind, the server replaces its queue with a single
   `resync`. `live.ts` answers it with a new connection: the `hello` of
   that connection gives the full job list again, and the cached job
   details are fetched again. The first `resync` reconnects at once. Another
   one can come before a connection has lasted five minutes. The tab then
   waits before it reconnects: 1 s, then 2 s, 4 s, and at most 8 s. During
   the wait it has no connection, and the page header shows "Reconnecting".
   After a connection of five minutes, the next `resync` reconnects at once
   again.

The WebSocket handler waits for a disconnect next to its event sender. When
either side sees a close, the handler cancels the other side and drops the
subscription. Thus an idle socket can close immediately, when the browser
disconnects or when the server shuts down.

Throttling keeps a chatty solver from flooding the browser. A progress
change only marks the job dirty, and a flusher publishes the dirty summaries
every 0.2 s. The manager publishes at most 60 log lines per second for each
job. It counts the other lines and keeps them in the log of the job. The
next line in a later second publishes a notice with that count. The end of
a job always publishes the notice and its final line, such as `Job done.`.

### Consistency between REST and WebSocket

HTTP and the WebSocket are two separate channels. So the order in which
things arrive tells nothing about the order in which they happened. A page
usually fetches a job over HTTP while events for that job stream in. The HTTP
reply can describe an older state than an event that already arrived:

```mermaid
sequenceDiagram
    participant C as React Query cache
    participant L as live.ts
    participant A as api.py
    participant M as JobManager

    C->>A: GET the job (fetch in flight)
    A->>M: snapshot under the lock: rev 11
    M-->>L: WebSocket: summary rev 12, a result event
    L->>L: keep rev 12, stash the result
    A-->>C: reply with the rev 11 snapshot
    C->>L: cache event: the fetch succeeded
    L-->>C: rev 12 summary wins, the stashed result is merged in
```

Two mechanisms make the result correct in any order:

- **`rev`**: every published job summary (status, progress, times, error)
  carries a revision number, which the manager increments under its lock.
  The manager also takes HTTP snapshots under the lock. The client keeps the
  copy with the higher `rev`.
- **Stash and merge**: `rev` covers only the summary. The instance, the
  result and the rows are not part of the summary. They arrive as events
  that patch the cached job. During the first fetch, there is no cached job
  to patch, so these events would be lost. The reply, taken before the
  events existed, would then leave the page waiting for a result that never
  comes.

  So while a fetch of a job or its rows is in flight, `live.ts` also stashes
  the incoming `environment`, `instance`, `result` and `row` events for that
  job. It merges them into the reply when the reply arrives. Nothing is
  delayed: this happens in the browser, only during the fetch. An
  event's environment, instance or result wins over the one in the reply. If
  the reply is newer, the event of its change is still to come. If the
  connection was lost meanwhile, the next `hello` fetches the job again. For rows, the
  merge uses the row index, so a row that arrives twice is stored once.

  The React Query cache decides when to stash and when to merge
  ([ADR 0026](../adr/0026-the-query-cache-owns-the-in-flight-event-stash.md)).
  `applyEvents()` stashes an event only while the cache reports the query
  `["job", id]` or `["rows", id]` as fetching. `watchQueryCache()` listens
  to the cache and merges the stash into each reply. So a query function
  only fetches, and no caller can forget the merge. Each request starts
  with an empty stash, also when React Query retries. So a failed or
  cancelled request leaves nothing for the next reply. The stash belongs to one query in the cache, so it goes when a
  delete or a numbering restart removes that query.

  The stash holds only what arrives after the WebSocket has connected. On a
  page that has just opened, the first fetch can start before that. A change
  between the read and the connection then comes neither with the reply nor
  as an event. React Query does not restart a first fetch, so the `hello`
  marks the stash of each request in flight. When the reply of a marked
  request arrives, `watchQueryCache()` fetches the job or the rows once more
  when something can be missing. While the job is active, that is always the
  case: log lines and some events come without a new `rev`, and a row stored
  later can hide a missing one from the count. For a finished job, the reply
  must have the newest `rev`. For finished rows, the list must have
  `row_count` rows.

  `fetchQuery()` and `ensureQueryData()` return the raw reply; only the
  cache holds the merged one. Read a job or its rows with `useQuery` or
  `useQueries`, as every page does.

A deleted job stays deleted in the browser. `live.ts` records the id of each
`deleted` event and of each delete this browser made. A later `job` event
or `log` event for that id is ignored, and a fetch of its detail or rows
fails at once without a request. The record starts again when the WebSocket connects
(the server then sends its full list), when the connection is lost, and when
the numbering restarts. A tab learns of a restart from the `numbering_reset`
event. A tab without a connection gets no event, so the reply to its own
"Restart numbering" does the same work there. A connect and a restart
also drop the stored live lines. A reconnect keeps the lines of a job
that is still active (queued, running or cancelling) and has the same
`created_at`: a restored job is never active, so its numbers still hold.
When a fetched log starts after a gap in the stored lines, `seedLogs` puts
a notice of the missing lines in the gap. On the server, `publish_job`
publishes only a job that is still in the job list, so no summary follows
a `deleted` event.
`_log` keeps a line of a deleted job but does not publish it.

Logs use neither mechanism, because each line has a number. `live.ts` adds
live lines in the order they arrive. `watchQueryCache()` passes the lines of
each job reply to `seedLogs`, which merges them with the live lines by number.
A notice of held-back lines has the number of the last line it stands for. The
page can already have some of those lines, from a job reply or the full log.
`linesAfter` (`frontend/src/lib/logLines.ts`) then counts only the others.
It also puts a notice before a line that follows a gap in the numbers.

## Frontend

**The frame.** `main.tsx` wraps the app in providers. Each provider makes
one thing available to every component inside it: the Mantine theme, the
notifications, the React Query client and the router. `main.tsx` also
starts the live connection once. `createQueryClient()` in `api/queries.ts`
makes the query client. It has
`refetchOnWindowFocus: false`, because the WebSocket already keeps the data
current. It has `retry: 1`, because on a local server a failed request is
usually a real error. Its queries and mutations have `networkMode: "always"`:
the server is usually on this machine, so a browser that reports "offline" must
not pause a request. It keeps `refetchOnReconnect: true`, which `"always"`
would turn off, for a server on another computer (`--host`).

- **Data**: TanStack Query caches what the page fetches from the server,
  under keys: `["catalog"]`, `["job", id]`, `["rows", id]`, and for single
  requests `["preview", ...]`, `["plan", ...]`, `["case", ...]` and
  `["cnf", ...]`. `live.ts` patches the job and row caches from WebSocket
  events. It keeps two things in a small zustand store instead. The first
  is the list of all jobs, which arrives complete in the `hello` message and
  never needs a fetch. The second is the streamed log lines, which arrive
  too often to write a cached object again for each one.
- **Forms**: `components/fields/ParamForm.tsx` renders any field list. It
  keeps the fields that `show_if` allows, and picks a widget by the kind of
  the field. The same values go to `POST /api/problems/{key}/preview` for
  the live preview, the size estimate and the field errors. The request is
  debounced: the page sends it when the user has stopped typing for 350 ms.
  Inside a `CompactHelp` provider (the Solve page), the form shows help as
  tooltips. It also puts short numeric fields side by side, two on a line.
- **Defaults and settings**: `lib/params.ts` compares values with field
  defaults (`isDefaultValue`, `changedFields`). It also prints them in a
  readable form (`displayValue`: choice labels, On/Off, units). `ParamForm`
  uses these functions for the reset buttons.
  `components/SolverSettingsTable.tsx` uses them for the Settings tab of a
  solve job, the Setup tab of a benchmark (`components/BenchmarkSetup.tsx`)
  and the run drawer.

  Statistics get their labels and explanations from the `stats` of the
  catalog (`useStatSpecs()`, `statLabel` and `statHelp` in `lib/format.ts`).
  A key that the catalog does not have shows under its own name. The chart
  measures (`chartMetrics` in `lib/stats.ts`) and the sortable statistic
  columns of the Runs table are the catalog entries with `chart: true`. Only
  time (`TIME_METRIC`) is built in.
- **Formulas**: `components/CnfTab.tsx` is the CNF tab of a solve or encode
  job. When the instance has `simplified`, it shows two parts: the simplified
  formula first, and the original. `CnfViewer` reads the lines of one version,
  and `CnfFeaturesSection` reads the features by the hash of that version.
  `lib/simplify.ts` holds the logic: the switches of a request
  (`sentSwitches`), the size table (`sizeRows`) and the texts. The run drawer of a
  benchmark (`components/BenchmarkRowDrawer.tsx`) asks the server for the simplified
  formula of the run in a request of its own. Simplifying again can take seconds,
  and the answer shows meanwhile.
- **Answers**: `components/views/ProblemViews.tsx` picks a renderer by the
  `result_view` of the problem:

  | `result_view` | Drawing | Problems |
  |---|---|---|
  | `sudoku` | the board with givens and solution | Sudoku |
  | `queens` | a chessboard | N-Queens |
  | `graph` | the graph (Cytoscape) with its coloring, selected set or path | the graph problems |
  | `assignment` | a grid of true/false values | Random 3-SAT, DIMACS input |

  Each renderer draws the problem (`visual`). When the job has a result, it
  also draws the answer (`decoded`). If a graph has too many edges, the
  renderer describes it in a sentence and does not draw it. This is the one
  place where a new problem can need frontend work. A new kind of drawing is
  a new entry here and in `RESULT_VIEWS` (`problems/base.py`).
- **Benchmarks**: the builder edits a **draft**. A draft can be incomplete
  while the user types: numbers as text, empty labels, fields that do not
  apply. `lib/benchmark.ts` converts between the draft and the benchmark
  request that the API accepts, in both directions. So the builder can open
  an existing benchmark.

  `mergeBenchmarks`, in the same file, combines the rows of a benchmark and
  of the benchmarks compared with it, for the results page. Each row gets its
  `benchmark_label` and the `job_id` that it came from. The run drawer builds a
  case again from that id. The problem (graph suites) and the compared
  benchmark (when comparing) become parameters that a chart can use.

  `lib/stats.ts` holds the logic of the results page, so tests can check it
  without rendering the page. It aggregates rows for the charts (ECharts).
  `defaultAxes` picks the default x axis and panel split for the parameters
  that vary. `sortRows` and `filterRows` order and narrow the Runs table.
  `isSuspicious` flags a run whose model failed verification, or whose SAT
  or UNSAT answer contradicts the expected status.
- **Routing**: the routes are `/` (redirects to `/solve`), `/solve`,
  `/solve/:problem`, `/benchmarks`, `/benchmarks/new`, `/benchmarks/:id`,
  `/jobs`, `/jobs/:id`, `/learn` and `/learn/:topic`. `/jobs/:id` shows a
  solve or encode job on its own page, and redirects a benchmark to its
  results page. Any other path shows "Page not found". The Python server
  returns `index.html` for any path outside the API, so deep links work.
- **Tests**: vitest runs the tests in jsdom. Tests check pure helpers
  directly (`lib/<module>.test.ts` next to `lib/<module>.ts`). Shared
  fixtures such as `field()` and `row()` are in `test/`. A component test
  renders through `renderWithApp()` (`test/render.tsx`). This function
  supplies the Mantine theme, a router and a new React Query client: a small
  version of the frame above. A test supplies server data by seeding that
  client (`queryData: [[["job", 7], job]]`), and seeded data never goes
  stale.

  There is no server. `test/setup.ts` fails a test that calls `fetch`, and
  names the URL. So a query that the test did not seed shows up.
  `test/fields.ts` builds parameter fields for fixtures. `test/setup.ts`
  also adds the browser APIs that jsdom does not have (`matchMedia`,
  `ResizeObserver`), and it unmounts after each test.

## Serving

`python -m sat_web` (`sat_web/__main__.py`) is the launcher. It does these
steps in order:

1. It reads the lock of the data folder, `wizsat.lock`. When a server
   holds it, the launcher opens the browser at the address in the file and
   exits. A second server on the same database would mark the first
   server's running jobs as interrupted. With `--strict-port` or `--dev`,
   the launcher exits with an error instead. This step comes before the
   build, because Vite empties `frontend/dist` while the running server
   serves it.
2. It builds the frontend again when its sources are newer than
   `frontend/dist`. The sources are `SOURCE_PATHS` (each entry page,
   `index.html` and `processes/`, and the config files that `vite build`
   reads). They also include the notes in `docs/algorithms/`, from which
   the build makes the Learn pages. Without Node.js, the server still
   starts, and the page explains how to build the interface.
3. It picks a free port: 8000, or the next free one up to 8019. It puts
   the address in `WIZSAT_ADDRESS` for the app.
4. It opens the browser after 1.5 s, unless the server has stopped by then.
5. It runs Uvicorn with the app factory `sat_web.api:create_app`. Uvicorn is
   the program that listens on the port and gives each connection to the
   app. A factory is a function that builds a new app. Tests get a new app
   with their own settings, and `--dev` can build the app again after every
   change.

The app takes the lock in its lifespan, before it opens the database, and
holds it until it stops (`sat_web/data_lock.py`,
[ADR 0017](../adr/0017-one-server-per-data-folder.md)). The lock is an
operating system lock, so it ends with the process, also after a crash. The
app writes its address into the file for a second start. A server that
cannot take the lock stops with `WizSAT already runs at <address>`, before
it touches the database. This also holds for a server started without the
launcher. Two servers on two data folders, such as two git worktrees, run
side by side. A third-party library such as `filelock` would wrap the same
operating system calls (`fcntl.flock` and `msvcrt.locking`) and add a
runtime dependency. The code that writes, reads and probes the server
address would still stay our own.

On a full disk, the server cannot always write its address into the lock
file. It then logs a warning and starts all the same, and a second start
names the data folder instead of the address. When the full disk has no room
for the lock file, the folders or the files of SQLite, the server cannot
start. The console then names the data folder and says how to free space.
This message, the one of
a held lock, and the one of a database that another program has open come without a traceback (`start_failure` in `sat_web/api.py`).
Any other error keeps its traceback.

Ctrl+C starts the graceful shutdown of Uvicorn. Uvicorn asks the connections
to close, and waits for pending requests to finish. Then the lifespan of the
app calls `JobManager.shutdown()` and closes SQLite. The launcher prints
`[wizsat] Stopped.` when Uvicorn exits.

The app serves these paths:

| Path | Content |
|---|---|
| `/api/...` | REST endpoints and the WebSocket |
| `/docs` | FastAPI's interactive list of the endpoints |
| `/assets/...` | the built frontend bundle (`frontend/dist/assets/`) |
| `/media/...` | the repository's `assets/` folder (logo, problem pictures) |
| `/visualisations/...` | `docs/visualisations/` (the standalone HTML visualisers) |
| `/processes/` | the process map page, a second entry of the frontend build (`frontend/processes/`, code in `frontend/src/processes/`); a folder of `frontend/dist`, so the catch-all row below serves its `index.html` |
| anything else | a file from `frontend/dist` if one matches, the `index.html` of a folder of `frontend/dist` if one matches (a folder asked for without its trailing `/` is redirected to it first), else `index.html` (client-side routes) |

Do not mix up the names. The URL `/assets` is the frontend bundle, and the
app serves the folder `assets/` as `/media`.

The last row makes deep links work. `/jobs/7` is a React route, not a file.
So the server answers with `index.html`, and the router in the browser
shows the correct page. There are two exceptions. An unknown path under
`/api/` gets a 404, so a mistyped API call fails as an error and not as a
web page. And the server never serves a path that would resolve outside
`frontend/dist` as a file.

In development, two servers run. `npm run dev` serves the frontend with hot
reload. It proxies `/api` (also the WebSocket), `/media` and
`/visualisations` to the Python server, which you start with
`python -m sat_web --dev`. The proxy targets a fixed address
(`http://127.0.0.1:8000`, or `WIZSAT_BACKEND`). That is why `--dev` exits
when its port is busy, and does not move to the next port.

## Limits and safety

- By default, the server binds to `127.0.0.1`, an address that only
  programs on the same machine can reach. There is no authentication,
  because nothing is exposed to the network. With `--host`, anyone who can
  reach the port can run and delete jobs. The checks below protect against
  web pages, and they are not a password.
- A page on another website can still make the browser of the user send
  requests to `127.0.0.1`. So the middleware `LocalOnlyGuard`
  (`sat_web/api.py`) makes three checks in front of every route, also the
  static files and the WebSocket. It also adds two headers to every reply.
  - It answers 403 when an `Origin` header names a host that is not
    allowed. A script on another site can send a POST or open a WebSocket
    to the server. The browser adds `Origin` to these requests, and the
    script cannot change it. Requests without `Origin` (curl, scripts, page
    loads from the same origin) pass.
  - It answers 400 when the `Host` header is not an allowed name. This stops
    DNS rebinding. In this attack, a hostile site changes its own name to
    resolve to 127.0.0.1. Then the browser sees its page and the server as
    one site. But the request still carries the hostile name in `Host`.
  - It answers 403 to a request under `/api` whose `Sec-Fetch-Site` header
    is `cross-site`. A browser sends no `Origin` when another site loads a
    URL as an image or a frame. But it does send this header, and a page
    cannot change it. The middleware does not check the pages themselves,
    so a link from another site still opens the app. curl sends no
    `Sec-Fetch-Site`.

    Browsers send the header only to `localhost`, `127.0.0.1` and https
    sites. So a server reached under `--host` by a plain-http LAN name does
    not get this check. Another site can still load its GET routes as
    images. It cannot read the answer, and framing stays forbidden. The
    project accepts this, like the rest of `--host` use (finding A26).
  - Every reply carries `Content-Security-Policy: frame-ancestors 'self'`
    and `X-Frame-Options: SAMEORIGIN`. The one exception is the bare 500 of
    an unhandled error, which the server sends outside the middleware. With
    these headers, only the app itself may show its pages in a frame. (The
    Learn page frames the DPLL, CDCL and WalkSAT pages under
    `/visualisations/`.) So another site cannot put the app under a
    transparent overlay and steer the clicks of the user onto Cancel or
    Delete.

  The allowed names are `Settings.allowed_hosts`: `localhost`, `127.0.0.1`
  and `[::1]`, plus the names in `WIZSAT_ALLOWED_HOSTS`. The middleware
  compares them exactly (lower case, any port). "Any port" lets the Vite dev
  server on another port use the API. It also means that the server trusts
  every page served from `localhost`. The launcher adds its `--host` value
  to that variable, and a value that is not a plain name or address stops
  the start. [ADR 0002](../adr/0002-origin-and-host-checks.md) gives the
  reasons. The last two checks come from audit item A13.
- Size limits refuse a request before it can use up the memory:

  | Limit | Defined in | Bounds |
  |---|---|---|
  | `MAX_CLAUSES` (2,000,000, `WIZSAT_MAX_CLAUSES`) | `problems/base.py` | the estimated size of one instance |
  | `MAX_BENCHMARK_RUNS` (200,000) | `sat_core/benchmark.py` | the runs of one benchmark |
  | `MAX_CASES` (100,000) | `sat_core/params.py` | the cases one parameter grid expands to |
  | `MAX_SWEEP_VALUES` (10,000) | `sat_core/params.py` | the values of one sweep |

  The server compares `MAX_CLAUSES` with the `estimate()` of the problem.
  This function calculates the size from the parameters without building
  the formula. So the server refuses an oversized instance before any
  encoding starts. The app checks the limit twice. The preview reports
  `too_large`, and the page disables Solve. The server also refuses the
  job, because a request does not have to come from the page.
- The download endpoint accepts exactly three names, `instance.cnf`,
  `model.txt` and `export.zip`, and only inside the folder of that job. With
  `version=simplified`, the first one gives `instance.simplified.cnf`. The app
  serves static files only from their directories.
