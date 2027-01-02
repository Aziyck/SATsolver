# Architecture

WizSAT is a Python backend with a React frontend, both running on the user's
machine. This page shows the system and its parts, which record decides each
fact, what happens when something fails, how the code depends on itself,
where each rule lives, and what is stored. For the reasons behind each
choice and a step-by-step walk through one solve, read [How it
works](how-it-works.md). The [file map](#file-map) says what each file holds.
Words with a fixed meaning are in the [glossary](../../GLOSSARY.md).

## The big picture

This section describes WizSAT the way a system design document does: first
the system and what is outside it, then the programs it is made of, then the
records that decide what is true, then one request with what can go wrong.
The page "How WizSAT runs" (`/processes/` in the running app, also on the
Learn page) draws the same parts with every thread and plays them step by
step.

### System view

```mermaid
flowchart LR
    user["User<br/>one person, on their own machine"]
    wizsat["WizSAT<br/>encode problems as CNF, solve, benchmark"]
    pypy["PyPy interpreter<br/>external, optional"]
    user -->|"Picks a problem and a solver, starts solves and benchmarks, reads results"| wizsat
    wizsat -->|"Runs the solvers of a job that asks for it, one child per run"| pypy
```

WizSAT is a local app: one user, one machine, no login, no network service
beyond the browser talking to the server on `127.0.0.1`
([ADR 0002](../adr/0002-origin-and-host-checks.md)). PyPy is the only system
outside it, and it is optional: the server finds it from
`WIZSAT_SOLVER_PYTHON` or the `PATH`, and a job uses it only when its request
says `"interpreter": "pypy"`
([ADR 0007](../adr/0007-each-job-chooses-its-interpreter.md)).

### Container view

A container here is a program or a store that runs or lives on its own.

```mermaid
flowchart LR
    user["User"]
    subgraph always["Always running while the app is open"]
        browser["Browser<br/>React app + React Query cache"]
        server["Server process<br/>FastAPI, JobManager"]
        db[("Database<br/>SQLite, output/wizsat.db")]
        folders[("Job folders<br/>output/jobs/N")]
    end
    subgraph perjob["Exists only while a job runs"]
        job["Job process<br/>one per job"]
        workers["Pool workers<br/>only with workers > 1"]
        child["Solver child<br/>PyPy or Measure memory, one per run"]
    end
    user -->|"Uses"| browser
    browser -->|"HTTP requests; WebSocket for live events"| server
    server -->|"Saves and loads jobs and rows"| db
    server -->|"Writes pasted formulas and an export's snapshot; serves the two formulas, model.txt and export.zip; deletes with the job"| folders
    server -->|"Starts; raises the Stop flag, writes the time of a Skip"| job
    job -->|"Events: environment, log, progress, plan, instance, result, row, then done, error or cancelled"| server
    job -->|"Writes instance.cnf, instance.simplified.cnf and model.txt; an export reads snapshot.jsonl and writes export.zip"| folders
    job -->|"Case numbers and the shared skip time out, rows back; Stop"| workers
    job -->|"Request on stdin; lines back"| child
    workers -->|"Request on stdin; lines back"| child
```

| Container | Responsibility | Lifetime |
|---|---|---|
| Browser (`frontend/`) | The pages the user works in. Server data is kept in the React Query cache; pages read only the cache, and live events patch it (`frontend/src/api/live.ts`) | the open tab |
| Server process (`sat_web/`) | Answers HTTP and the WebSocket, validates requests, keeps every job in `JobManager`, starts job processes (at most `WIZSAT_MAX_JOBS` at once, and at most one tagged benchmark), and is the only writer of the database | while the app runs |
| Database (`sat_web/store.py`) | Jobs and benchmark rows, so they survive a restart ([The database](#the-database)) | kept |
| Job folders (`output/jobs/N/`) | The large files of a job: the formulas the user pasted or dropped (`inputs/`), the encoded formula (`instance.cnf`), the simplified one when the job simplified (`instance.simplified.cnf`) and the model (`model.txt`); for an export job, the snapshot of its sources (`snapshot.jsonl`, deleted when the job ends) and its zip (`export.zip`) | until the job is deleted |
| Job process (`sat_core/jobs.py`) | Runs one solve, encode, benchmark or export: builds the instance, runs the solver, judges the answer, sends events up its queue. An export reads the snapshot the server wrote into its folder and writes the zip there. It never touches the database or a socket | one job |
| Pool workers (`sat_core/parallel.py`) | Run the cases of a benchmark with `workers` above 1, one case at a time each, and send rows back to the job process | one benchmark |
| Solver child (`sat_core/solver_process.py`) | Runs one solver run under PyPy and answers with log lines and a result, as JSON lines | one run |

Each process talks only to the process that started it. The server never sees
a pool worker or a solver child: the job process turns their rows and lines
into ordinary events.

### Records that settle important state

Several parts hold a copy of the same fact. This table says which one decides.

| State | Settled by | Never settled by |
|---|---|---|
| A job's status | `JobManager._transition`, which asks the pure rule `next_status` (`sat_web/lifecycle.py`), saved to the job's row in the database | the browser's copy; a late event after the job finished; the job process itself |
| That a solver's answer is right ("verified") | `judge_answer` (`sat_core/answers.py`): the model against every clause, then the decoded solution against the problem | the solver's own claim of SAT |
| The interpreter of a tag | `JobManager._refuse_mixed_tag`: the interpreter of the listed benchmarks with that tag, checked under `JobManager.lock` | a check made before the lock was taken |
| When a queued job starts | `JobManager._schedule`, under `JobManager.lock`: by job number, when a slot is free; a tagged benchmark only when no other tagged one runs ([The queue](how-it-works.md#the-queue)) | the time of the submit; the browser |
| A benchmark's rows | The `rows` table, each row at index `case x solvers + position`, so a parallel run gives the same rows as a sequential one | the order in which rows arrive |
| The formula, the simplified formula and the model of a job | `instance.cnf`, `instance.simplified.cnf` and `model.txt` in the job's folder | the summary in an event |
| A pasted or dropped formula's text | `inputs/<n>.cnf` in the job's folder ([ADR 0013](../adr/0013-pasted-formulas-are-stored-in-the-job-folder.md)); the request in the database for a job saved before | `instance.cnf`, rewritten from the parsed clauses |
| What the page shows | Nothing: the React Query cache only holds copies of the server's replies and events | the cache, which never decides |
| Which server owns a data folder | The operating system lock on `wizsat.lock` in the folder, held by the server for its whole life ([ADR 0017](../adr/0017-one-server-per-data-folder.md)) | a port that answers; the address written in the file |
| The interpreter and machine a job ran on | The environment event the job sends first, saved with the job | the server's own interpreter |
| The CNF features of a formula | The `cnf_features` table, one entry per hash and version; the first entry stored stays, unless it holds an error | the copy in a live `instance` event; a later computation of the same formula |
| A random instance | Its parameters and seed: the same seed gives the same formula (`sat_core/seeds.py`) | the time of day |

### Inside the server

The server process is one program with several threads. The **event loop**
(the main thread) runs every endpoint and the WebSocket, and hands slow work
(validation, submit, reading rows, delete) to a **pool of threads** with
`run_in_threadpool`; it writes the HTTP reply itself when the result is back.
Each running job has a **reader thread** that takes the job's events off its
queue and applies them. A Stop starts a **timer thread** that ends the process
if it has not stopped after 3 seconds. All of them read or change the same
jobs, so they take turns through one lock, `JobManager.lock`; the database has
a lock of its own and is always called "manager, then store", so the two
cannot deadlock. The why and the details: [Locks and
threads](how-it-works.md#locks-and-threads) and [Every process and its
threads](how-it-works.md#every-process-and-its-threads).

The three paths a request, an event and a Stop take through the server:

How to read the diagram: a yellow band is a **process**, a separate running
program. A rounded box is work done on one of the server's **threads**. The
other shapes are things that hold data or carry a signal. An arrow means
"this travels this way", and the numbers mark the three paths.

```mermaid
flowchart LR
    pages["pages and forms"] -- "1. ask: solve, stop, fetch" --> req("HTTP handlers<br/>api.py")
    req -- "JSON reply" --> cache[("React Query cache")]
    req -- "read or change jobs,<br/>holding the lock" --> jobs[["JobManager<br/>all jobs + ONE lock"]]
    jobs -- "start" --> worker["run_job<br/>problems + solvers"]
    worker -- "2. events" --> q[/"event queue"/]
    q -- "next event" --> reader("reader thread<br/>one per running job")
    reader -- "apply an event to its job,<br/>holding the lock" --> jobs
    jobs -- "save" --> db[("SQLite")]
    jobs -- "publish" --> loop("event loop<br/>WebSocket")
    loop -- "push" --> live["live.ts"]
    live -- "patch" --> cache
    jobs -. "3. Stop" .-> flag{{"cancel flag"}}
    flag -. "checked at checkpoints" .-> worker
    subgraph browser["BROWSER PROCESS"]
        pages
        live
        cache
    end
    subgraph server["SERVER PROCESS"]
        req
        jobs
        reader
        loop
    end
    subgraph jobp["JOB PROCESS, one per running job"]
        flag
        worker
        q
    end
```

The boxes:

| Box | Shape | What it is |
|---|---|---|
| BROWSER, SERVER, JOB PROCESS | yellow band | a separate running program; the job band exists once per running job |
| pages and forms | rectangle | the React pages the user clicks |
| React Query cache | cylinder | the browser's copy of server data; pages read only this |
| live.ts | rectangle | the browser end of the WebSocket |
| HTTP handlers (`api.py`) | rounded | the code that answers each request. The job endpoints run on the event-loop thread; slow work (validation, submit, reading rows, delete) is handed to a pool of worker threads |
| JobManager (`manager.py`) | double box | the server's list of all jobs, and the one lock that guards it |
| event loop | rounded | the server's main thread. It also runs the job endpoints; it is drawn here for the part it plays in path 2, writing messages to open browser tabs |
| reader thread | rounded | one per running job; takes that job's events and applies them |
| SQLite (`store.py`) | cylinder | the database file, `output/wizsat.db`, written only by the server (drawn outside its band: a file, not a thread) |
| run_job (`sat_core/jobs.py`) | rectangle | the code that encodes and solves, inside the job process |
| event queue | parallelogram | the pipe from a job process to its reader thread |
| cancel flag | hexagon | a yes/no flag shared by the server and one job process |

The arrows:

| Path | Arrow | What travels |
|---|---|---|
| 1 | pages -> HTTP handlers | an HTTP request: create a job, Stop, fetch a job or its rows |
| 1 | HTTP handlers -> JobManager | the request reads or changes the jobs in the server's memory while holding the lock: a snapshot for a reply, a new job, a Stop, a delete. Starting a process or setting the cancel flag is a result of that change; the lock never reaches a process |
| 1 | HTTP handlers -> cache | the JSON reply |
| | JobManager -> run_job | "start": a new job process, when fewer than `WIZSAT_MAX_JOBS` run, and for a tagged benchmark, when no other tagged one runs |
| 2 | run_job -> event queue | an event: environment (always first), log line, progress, plan, instance, result, row, then done, error or cancelled |
| 2 | event queue -> reader | the reader takes the next event; it waits while the queue is empty |
| 2 | reader -> JobManager | `_apply`: the reader updates its job while holding the same lock, so a request never sees the job half updated |
| 2 | JobManager -> SQLite | what must survive a restart is saved |
| 2 | JobManager -> event loop | the change is published |
| 2 | event loop -> live.ts | it is pushed over the WebSocket |
| 2 | live.ts -> cache | the cached job is patched, and the page re-renders |
| 3 | JobManager -> cancel flag | a Stop sets the flag (dotted: a signal, not data) |
| 3 | cancel flag -> run_job | the solver checks it at its checkpoints and stops |

Pages read only the cache, whether a value came as a reply (path 1) or as an
event (path 2). The reader thread is code of the `JobManager` running on
its own thread. The lock is what lets the event loop, the pool threads and
the reader threads touch the same jobs safely. More in
[How it works](how-it-works.md): why the reader thread is needed
([What the big picture hides](how-it-works.md#what-the-big-picture-hides)),
every way the server can reach a running job
([Talking to a running job](how-it-works.md#talking-to-a-running-job)), when
the cancel flag and the skip time are read
([Stop, Skip and timeouts](how-it-works.md#stop-skip-and-timeouts)), and
which threads share the lock
([Locks and threads](how-it-works.md#locks-and-threads)). The walk through one
solve is in
[How it works](how-it-works.md#one-solve-start-to-finish).


### Main flow and failures

One solve on CPython, at the level of the containers:

```mermaid
sequenceDiagram
    actor User
    participant Browser
    participant Server as Server process
    participant DB as Database
    participant Job as Job process
    participant Folder as Job folder
    User->>Browser: Solve
    Browser->>Server: POST /api/jobs
    Server->>Server: Validate (thread pool)
    Server->>DB: Insert the job as queued
    Server->>Job: Start a process (a slot is free)
    Server-->>Browser: 201 and the job summary
    Job->>Server: environment (event)
    Job->>Folder: Write instance.cnf
    Job->>Server: instance, with the file's path (event)
    Job->>Job: Run the solver, judge the answer
    Job->>Folder: Write model.txt
    Job->>Server: result, then done (events)
    Server->>DB: Save each event that must survive
    Server-->>Browser: Each event over the WebSocket
    Browser->>Browser: Patch the cache, then the page shows SAT (verified)
```

**Success point:** the job is `done` in the database, with its result saved.
The answer shows on the page as soon as the `result` event arrives; the
status turns final when `done` does, and a refresh fetches the same.

What the user sees when something goes wrong:

| Failure | What happens | What the user sees |
|---|---|---|
| A bad request (a value out of range, an unknown solver) | Validation refuses it before any job exists | HTTP 422; the form names the field |
| The solver ignores Stop | The job is `cancelling`; after 3 seconds the timer thread terminates the process | The job ends `cancelled` |
| The job or a pool worker crashes | No final event arrives, or a worker dies; the job process reports an error or simply ends | The job ends `failed`, with the error or the exit code |
| A solver child (PyPy) breaks the protocol or dies | The job process kills it and makes the run's result itself | That run ends `ERROR`; the end of the child's stderr goes to the server's console; the job goes on |
| The server dies mid-job | Each job process's watchdog sees it within a second and exits; pool workers follow their job; each solver child ends when its stdin closes ([ADR 0006](../adr/0006-the-solver-child-ends-with-its-stdin.md)) | On the next start the job is marked `interrupted`; rows already saved stay |

### Quality goals

What the design is for, and the part of it that delivers each:

- **The UI never blocks.** Work runs in job processes; the server's event loop
  hands slow requests to a thread pool; the browser listens to events instead
  of polling.
- **Every long operation can be stopped.** Code checks `stop_requested(token)`
  regularly; a process that does not stop is terminated.
- **One crash fails one job.** Each job is a process; the server records the
  failure and goes on.
- **An answer is never trusted unchecked.** `judge_answer` verifies every SAT
  model.
- **Runs are reproducible.** An instance comes from its parameters and seed;
  `UNKNOWN` is never shown as `UNSAT`.

The decisions behind these, and the alternatives that were set aside, are
the [ADRs](../adr/README.md).

## Layers

| Layer | Package | Knows about | Never touches |
|---|---|---|---|
| Solvers | `solvers/` | CNF clauses, options, cancellation token | problems, files, web |
| Problems | `problems/` | one NP problem: parameters, encoding, decoding, checks | web, solvers' internals |
| Core | `sat_core/` | parameter schema, solver registry, benchmarks, jobs, DIMACS | web, UI |
| Server | `sat_web/` | HTTP, WebSocket, processes, SQLite | encodings, solver internals |
| Frontend | `frontend/` | the JSON API | Python |

Who imports whom:

```mermaid
flowchart TD
    frontend["frontend/"]
    web["sat_web/<br/>api, manager, job, lifecycle, export_snapshot, formula_files, store, data_lock, config"]
    engine["sat_core engine<br/>answers, jobs, benchmark, export, solver_registry, solver_process, solver_protocol, parallel, presets"]
    problems["problems/"]
    solvers["solvers/"]
    base["sat_core base<br/>models, params, seeds, dimacs, runtime, verify, environment, memory, cnf_features"]

    frontend -. "JSON API only" .-> web
    web --> engine
    web --> problems
    web --> base
    engine --> problems
    engine --> solvers
    engine --> base
    problems --> base
    solvers -- "runtime only" --> base
```

Here an arrow means "imports": A -> B means A depends on B. The dotted arrow
is the JSON API, the frontend's only link to the backend.

**Every arrow points down.** Code may import what is below it, never what is
above it, and `tests/test_layers.py` checks every import statement, the ones
inside functions too. `sat_core` is drawn as two boxes because as one box it
would be in a cycle with `problems/`. The base modules import nothing from
the other packages; the engine modules connect problems and solvers. A new
`sat_core` module is placed in one half in `tests/test_layers.py`.

## Where each rule lives

Each of these rules is written once, in the green box, and read by the
boxes that point at it. An arrow means "uses". To change the rule, change
the green box; nothing else holds a copy.

### Parameters

```mermaid
flowchart LR
    rule["ParamField<br/>sat_core/params.py"]:::deep
    c0["solve and benchmark forms<br/>(via GET /api/catalog)"] --> rule
    c1["validation<br/>parse_params"] --> rule
    c2["sweeps<br/>expand_params"] --> rule
    c3["CSV columns, labels,<br/>reset buttons"] --> rule
    classDef deep fill:#d8f0e0,stroke:#1b6e3c,stroke-width:2px,color:#10331f
```

Every parameter of a problem or a solver is one `ParamField`. The frontend never declares a field of its own, so a new parameter is one line in Python. Details: [the parameter schema](how-it-works.md#the-parameter-schema).

### Problems and solvers

```mermaid
flowchart LR
    rule["the registries<br/>problems/base.py,<br/>sat_core/solver_registry.py"]:::deep
    c0["jobs"] --> rule
    c1["benchmarks"] --> rule
    c2["the catalog<br/>for the browser"] --> rule
    classDef deep fill:#d8f0e0,stroke:#1b6e3c,stroke-width:2px,color:#10331f
```

Code asks `get_problem(key)` or `get_solver(name)` and never branches on a name. A new problem is one file under `problems/`, imported in `problems/__init__.py`. Details: [registries](how-it-works.md#registries-instead-of-switch-statements).

### Where a solver runs

```mermaid
flowchart LR
    rule["run_solver<br/>sat_core/solver_registry.py"]:::deep
    c0["solve jobs"] --> rule
    c1["benchmark cases<br/>(run_case)"] --> rule
    c2["pool workers"] --> rule
    classDef deep fill:#d8f0e0,stroke:#1b6e3c,stroke-width:2px,color:#10331f
```

With the option **Simplify first** on, `run_solver` calls `simplify`
(`solvers/preprocess.py`) before the solver and turns the model back after it.
When simplifying decides the formula, the solver does not start. The caller sees
only the original formula and a model of it, unless it asks for the simplified one
(`on_simplified`), as a solve job does to show it on the page.

`run_solver` reads `WIZSAT_SOLVER_PYTHON`: unset, the solver runs in the
calling process; set, `run_in_child` (`sat_core/solver_process.py`) runs it in
a child of that interpreter. No other code asks which. The server's own
start-up setting does not reach `run_solver`: it only says where PyPy is
(`find_pypy()`, `sat_core/environment.py`). Each job process sets or clears
the variable in itself at its start from the request's `interpreter`
(`choose_solver_python()` in `sat_core/jobs.py`), and its pool workers inherit
it; a benchmark that measures memory and has no PyPy sets it to its own
interpreter while it runs (`solver_child_for_memory()` in
`sat_core/benchmark.py`), so every run is a child, so one job never runs on two interpreters. The child's protocol is
`sat_core/solver_protocol.py`: pure code that builds the log and result lines
the child writes and parses the lines the parent reads, with no process,
thread or pipe in it, so it is tested alone. `solver_process.py` holds the
processes and calls it from both sides (the module docstring tells how the
two fit). The child's lifetime is in
[ADR 0006](../adr/0006-the-solver-child-ends-with-its-stdin.md) (its parent
ends) and [ADR 0033](../adr/0033-a-killed-launcher-takes-its-interpreter-along.md)
(its parent kills it), and the
interpreter a result records comes from one probe per job
(`interpreter_facts()` in `sat_core/environment.py`).

### Requests

```mermaid
flowchart LR
    rule["parse_solve_request<br/>parse_request, parse_cases"]:::deep
    c0["validate_job<br/>(the API)"] --> rule
    c1["the job process"] --> rule
    c2["pool workers"] --> rule
    c3["row lookup<br/>(api.py)"] --> rule
    classDef deep fill:#d8f0e0,stroke:#1b6e3c,stroke-width:2px,color:#10331f
```

A solve request is parsed by `parse_solve_request` (`sat_core/jobs.py`) and a benchmark request by `parse_request` (`sat_core/benchmark.py`), on the server and again in the job process, with the same checks. `parse_cases` gives a benchmark's cases without its solvers.

### Is the answer right?

```mermaid
flowchart LR
    rule["judge_answer<br/>sat_core/answers.py"]:::deep
    c0["solve job"] --> rule
    c1["benchmark run<br/>run_case"] --> rule
    classDef deep fill:#d8f0e0,stroke:#1b6e3c,stroke-width:2px,color:#10331f
```

One rule decides `verified`: the model satisfies every clause, it decodes, and the problem's own check passes. A result without a model is not judged.

### Statistics

```mermaid
flowchart LR
    rule["STAT_SPECS<br/>sat_core/solver_registry.py"]:::deep
    c0["CSV columns<br/>export.py"] --> rule
    c1["run summary<br/>in the log"] --> rule
    c2["labels, charts, sort<br/>(via GET /api/catalog)"] --> rule
    classDef deep fill:#d8f0e0,stroke:#1b6e3c,stroke-width:2px,color:#10331f
```

Each statistic of a run is one `StatSpec`: label, log name, explanation, CSV and chart flags, and decimals. The frontend keeps no list of statistic keys.

### Job status

```mermaid
flowchart LR
    rule["next_status<br/>sat_web/lifecycle.py"]:::deep
    c0["JobManager._transition"] --> rule
    classDef deep fill:#d8f0e0,stroke:#1b6e3c,stroke-width:2px,color:#10331f
```

The manager assigns a job's status in one place, `JobManager._transition`, which asks this pure function. `tests/test_lifecycle.py` checks it arrow by arrow.

## Statuses

```mermaid
stateDiagram-v2
    [*] --> queued: submit
    queued --> running: a slot is free, and no other tagged benchmark runs if this one has a tag
    queued --> cancelled: Stop before it started
    queued --> failed: no job folder, queue, cancel flag or skip time
    running --> cancelling: Stop
    running --> done: done event, process exited
    running --> failed: error event, an event could not be recorded, or the process died or could not start
    cancelling --> cancelled: process exited
    cancelling --> done: the work was already finished
    cancelling --> failed: error event, or an event could not be recorded
    queued --> interrupted: server stopped
    running --> interrupted: server stopped
    cancelling --> interrupted: server stopped
    done --> [*]
    failed --> [*]
    cancelled --> [*]
    interrupted --> [*]
```

The rule behind every arrow is `next_status` in `sat_web/lifecycle.py`. A
happening on a finished job changes nothing. To add a status or an arrow,
change `next_status`, the table in `tests/test_lifecycle.py` and this
diagram together. The test checks the code against its table; nothing checks
the diagram, so keep it in step by hand. What each arrow means is in
[How it works](how-it-works.md#statuses), and how Stop, Skip and timeouts
reach a solver in
[Stop, Skip and timeouts](how-it-works.md#stop-skip-and-timeouts).

## The database

`sat_web/store.py` keeps everything in one SQLite file, `output/wizsat.db`
(`WIZSAT_DATA_DIR` moves it). Only one server uses a data folder at a time:
it holds the lock `wizsat.lock` there (`sat_web/data_lock.py`,
[ADR 0017](../adr/0017-one-server-per-data-folder.md)). While it runs, no other
program can open the database
([ADR 0027](../adr/0027-the-server-alone-opens-the-database.md)). There are three tables:

```mermaid
erDiagram
    jobs ||--o{ rows : "a benchmark has"
    jobs {
        INTEGER id PK
        TEXT kind
        TEXT title
        TEXT status
        TEXT created_at
        TEXT started_at
        TEXT finished_at
        TEXT request "JSON"
        TEXT progress "JSON"
        TEXT instance "JSON"
        TEXT result "JSON"
        TEXT error
        TEXT errors "JSON"
        TEXT logs "JSON"
        TEXT workdir
        TEXT environment "JSON, added later"
        TEXT tag "added later"
    }
    rows {
        INTEGER job_id PK
        INTEGER idx PK
        TEXT data "JSON"
    }
    cnf_features {
        TEXT sha256 PK
        INTEGER version PK
        TEXT data "JSON"
        TEXT created_at
    }
```

`cnf_features` has no link to the other two: a row or a job's `instance`
names a formula by its `cnf_sha256`, and readers join on that hash.

**`jobs`**: one row per job, of every kind.

| Column | Holds |
|---|---|
| `id` | the job number, J7 is 7 |
| `kind`, `title`, `status` | `solve`, `generate`, `benchmark` or `export`; the name shown in the UI; one of the [statuses](#statuses) |
| `created_at`, `started_at`, `finished_at` | ISO times |
| `request` | the request after validation, with defaults and seeds filled in, so a rerun repeats the same job; each CNF text is replaced by `{name, text_length, file}`, the file in the job's `inputs/` folder (a job saved before [ADR 0013](../adr/0013-pasted-formulas-are-stored-in-the-job-folder.md) keeps the text here). An option that a solver got later is missing in an older request; `with_recorded_options` (`sat_core/jobs.py`) fills it in on reading |
| `progress` | the last progress report: current step, total, message |
| `instance` | the encoded formula's summary: size, facts, the picture to draw (`InstanceSummary` in `sat_core/models.py`) |
| `result` | a solve job's outcome: status, time, statistics, decoded answer, `verified` (`SolveOutcome`); a benchmark's `cnf_features_version`; an export's `fingerprint`, `format_version`, files, counts and, once its sources changed, the `outdated` mark |
| `error`, `errors` | why a job failed, and the per-field messages of a request that was refused in the job |
| `logs` | the last 1000 log lines, written when the job ends |
| `workdir` | not used any more: `NULL`, or the job's folder as an older version stored it. The server uses `jobs/<id>/` beside the database, so copy or move the whole data folder, not only `wizsat.db` |
| `environment` | the machine and software the job ran on (`run_environment()` in `sat_core/environment.py`) |
| `tag` | the tag of a benchmark, or `NULL`. It is not in `request`, because it can change after the run ([ADR 0020](../adr/0020-a-tag-orders-its-benchmarks.md)) |

**`rows`**: one row per benchmark run, keyed by the job and the row index.
`data` is the whole `BenchmarkRow` as JSON: case, parameters, solver, status,
time, formula size and statistics. The CSV export is built from these rows.

**`cnf_features`**: one entry per formula and features version
([ADR 0011](../adr/0011-cnf-features-are-stored-once-per-formula.md)), keyed
by the CNF hash (`cnf_sha256`) and the `version` of the feature set. `data`
is the whole `cnf_features` object as JSON (the fields are in
`CNF_FEATURE_SPECS`, `sat_core/cnf_features.py`); `created_at` is when the
server stored it. A job process cannot write the database, so the features
arrive in the job's events and the manager stores them (`Store.add_cnf_features`).
An entry that exists stays, unless it holds an `error` and the new one does
not; then the new one replaces it. Deleting a job leaves the entries, since
other jobs may share them.

Large files are not in the database. Each job's folder holds `instance.cnf`,
`instance.simplified.cnf` (only when the job simplified) and `model.txt`, which
can be downloaded or read in pieces, and `inputs/`,
the formulas the user pasted or dropped, which Edit and rerun read back
through `JobManager.full_request`; the benchmark row view reads only its own
row's file.

**The export job** is the fourth job kind, `export`
([ADR 0010](../adr/0010-an-export-is-a-job.md)). It has no database access, so
the server first writes `snapshot.jsonl` into the job's folder: the source
benchmarks, their rows and the `cnf_features` entries of their hashes. The job
process reads that file, writes `export.zip` into the folder and deletes the
snapshot. A done export keeps its folder and its zip until it is deleted.
Because the job reads a copy, a benchmark deleted meanwhile does not stop it.
Deleting a source benchmark marks its done exports outdated. How the server submits it, and what a
matching done export does, is in [How it works](how-it-works.md#jobs); the
benchmark side is in [Benchmarking](benchmarking.md#extended-export).

The JSON columns are not split into SQL columns, so a new field in a result
or a row needs no migration. A new column on `jobs` is added with
`ALTER TABLE` when the store opens an older file (`ADDED_COLUMNS`). How the
store handles threads, the WAL files and startup is in
[How it works](how-it-works.md#persistence).

## File map

```text
problems/        one module per problem, each a registered ProblemSpec
  base.py          ProblemSpec, register_problem, MAX_CLAUSES, RESULT_VIEWS
  encoding.py      variable numbering helpers (sudoku_var, readable_pair_var, ...)
  graph.py         shared graph fields (gnp/gnm/gnd/manual + seed) and GraphProblemSpec
solvers/         dpll.py (iterative), cdcl.py, walksat.py (WalkSAT and ProbSAT)
  formula.py       input preparation, option and log setup shared by the solvers
  preprocess.py    simplify(): a smaller formula before the search, and its model turned back (run_solver calls it)
sat_core/
  params.py        ParamField schema: parsing, validation, sweeps ("1..30", "0.1..0.5:0.1")
  models.py        ProblemInstance, SolveResult, BenchmarkRow, STATUS_* constants
  solver_registry.py  SolverSpec registry and run_solver()
  benchmark.py     request parsing, plan expansion, limit rules, run_benchmark/run_case
  export.py        CSV export of benchmark rows (rows_to_csv, one format for all problems)
  parallel.py      opt-in process pool for benchmarks ("workers" > 1), parent watchdog
  presets.py       benchmark presets (plain request dicts)
  jobs.py          job bodies run in worker processes (solve, generate, benchmark)
  runtime.py       RunEvent protocol, RunToken (cancel / skip / timeout), the garbage collector during a solve
  dimacs.py        DIMACS parser and writer (with line-numbered errors), canonical_dimacs (the CNF hash's text)
  cnf_features.py  CNF_FEATURE_SPECS (the catalogue) and cnf_features(): hash and structural measures of a formula
  solver_process.py  one solver run in a child process (JSON over pipes), used by a job that runs on PyPy ("interpreter": "pypy")
  solver_protocol.py the child protocol as pure code: message shapes, parse_line
  verify.py        check a model against the clauses
  answers.py       judge_answer: the one rule for "verified" (model, decode, problem check)
  seeds.py         deterministic seeding helpers
  environment.py   the machine and the software that a run happens on
  memory.py        peak memory of this process
sat_web/
  api.py           FastAPI app factory, REST endpoints, WebSocket, static files
  lifecycle.py     next_status(): the job status rule, pure (the manager's only source of job.status)
  job.py           Job: what the server holds about one job (summary, detail, outdated)
  manager.py       JobManager: worker processes, queue, event fan-out, persistence
  formula_files.py the files of pasted formulas in a job's folder (ADR 0013)
  export_snapshot.py  an export's source check, size estimate and snapshot
  store.py         SQLite store (jobs and benchmark rows)
  data_lock.py     the lock on a data folder: one server per folder (ADR 0017)
  config.py        Settings from environment variables
  __main__.py      the launcher (running server check, build, free port, browser, uvicorn)
frontend/src/
  api/             types.ts (mirrors the JSON), client.ts, live.ts (WebSocket), queries.ts
  lib/             pure helpers (params, benchmark drafts, stats, formatting) + tests
  components/      forms (fields/ParamForm.tsx), result views (views/), charts (charts/)
  pages/           Solve, Benchmarks, BenchmarkBuilder, BenchmarkResults, Jobs, Learn
  test/            renderWithApp() and field() fixtures for component tests, vitest setup
  processes/       the "How WizSAT runs" page, a second build entry (frontend/processes/index.html): catalogue of parts, React Flow map
tests/           unittest suites
docs/            guide/, algorithms/, visualisations/ (standalone HTML),
                 plans/ (design docs), reviews/ (closed review archive),
                 adr/ (decisions), report/ (thesis material)
.claude/         skills/, agents/ (reviewer), hooks/, archive/
```

## Where to read more

| Question | Section of [How it works](how-it-works.md) |
|---|---|
| What happens, step by step, when I click Solve? | [One solve, start to finish](how-it-works.md#one-solve-start-to-finish) |
| How do the processes, threads, queues and the lock move over time? | the page "How WizSAT runs": `/processes/` in the running app, or the Learn page (scenarios in `frontend/src/processes/scenarios.ts`) |
| Why processes and not threads? What is the GIL? | [Jobs](how-it-works.md#jobs) |
| What does the lock protect? | [Locks and threads](how-it-works.md#locks-and-threads) |
| Why is there a reader thread? | [What the big picture hides](how-it-works.md#what-the-big-picture-hides) |
| How can the server reach a running job? | [Talking to a running job](how-it-works.md#talking-to-a-running-job) |
| Which waiting job starts next? | [The queue](how-it-works.md#the-queue) |
| When does a solver notice Stop, Skip or a timeout? | [Stop, Skip and timeouts](how-it-works.md#stop-skip-and-timeouts) |
| How do jobs end when the server crashes? | [Daemons and the watchdog](how-it-works.md#daemons-and-the-watchdog) |
| When is a job or a row saved, and what if the write fails? | [Persistence](how-it-works.md#persistence) |
| Where do forms, checks and sweeps get their fields? | [The parameter schema](how-it-works.md#the-parameter-schema) |
| How do parallel benchmarks keep the same rows? | [Parallel benchmark runs](how-it-works.md#parallel-benchmark-runs) |
| How do REST and WebSocket agree? | [Consistency between REST and WebSocket](how-it-works.md#consistency-between-rest-and-websocket) |
| How is the frontend put together? | [Frontend](how-it-works.md#frontend) |
| What does the server serve, and how is it protected? | [Serving](how-it-works.md#serving), [Limits and safety](how-it-works.md#limits-and-safety) |
| Endpoints, JSON and events | [API reference](api.md) |
