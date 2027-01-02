# HTTP API

The web UI talks to the Python server through a small JSON API under `/api`,
plus one WebSocket for live updates. You can use the same API from scripts.
The server listens on `http://127.0.0.1:8000` by default (see the launcher
options in the README).

FastAPI also serves interactive documentation of the REST endpoints at
`/docs` while the server is running.

The TypeScript types in `frontend/src/api/types.ts` mirror every JSON shape
below and are the most precise reference.

## Conventions

- Request and response bodies are JSON.
- Validation errors return **422** with one message per field:

  ```json
  {
    "message": "variables: must be at least 3; ratio: 'x' is not a number",
    "errors": {"variables": "must be at least 3", "ratio": "'x' is not a number"}
  }
  ```

  Field names are paths for nested requests: `segments.0.nodes`,
  `solvers.1.options.noise`, `rules.0.seconds`. The key `_` holds errors that
  belong to no single field (for example "instance too large"). The key
  `params` or `options` alone means that the value is not an object.
  Half of a two-part Unicode character (`\ud800` alone) is refused at its
  field: in a job title, a solver label, a formula or a formula's file name.
  A rerun of an older job that holds one is refused too. A reply about such an older job sends the
  character as its JSON escape; CSV and DIMACS downloads hold the text
  `\ud800` in its place.
- Unknown jobs or rows return **404**; deleting a running job returns
  **409**.
- Only this machine's own pages may use the API. A request whose `Host`
  header is not `localhost`, `127.0.0.1`, `[::1]` or a name in
  `WIZSAT_ALLOWED_HOSTS` (any port) returns **400** with a plain-text
  message. A request whose `Origin` header names any other host returns
  **403** (`{"detail": "Requests from this Origin are not allowed"}`), and so
  does a request under `/api` whose `Sec-Fetch-Site` header is `cross-site`
  (`{"detail": "Requests from another site are not allowed"}`). Browsers
  send `Sec-Fetch-Site` only to `localhost`, `127.0.0.1` and https, so a
  server reached by a plain-http LAN name under `--host` does not get that
  second check. The
  WebSocket handshake is refused with 403 in these cases. Requests without
  `Origin` and `Sec-Fetch-Site` headers (curl, scripts) are accepted, so the
  examples below work unchanged.
- Every reply carries `Content-Security-Policy: frame-ancestors 'self'` and
  `X-Frame-Options: SAMEORIGIN` (a 500 for an unhandled error excepted): no
  other site may show the app in a frame.

## Catalog

### `GET /api/health`

`{"ok": true, "version": "2.0.0"}`

### `GET /api/catalog`

Everything the UI needs to draw its forms:

```json
{
  "version": "2.0.0",
  "problems": [ProblemSpec, ...],
  "solvers": [SolverSpec, ...],
  "benchmark_simplify": {...},
  "stats": [StatSpec, ...],
  "cnf_features": [CnfFeatureSpec, ...],
  "presets": [Preset, ...],
  "log_levels": ["normal", "periodic", "debug"],
  "interpreters": {"pypy": {"available": true, "version": "3.12.15"}},
  "limits": {"max_clauses": 2000000, "max_benchmark_runs": 200000, "max_workers": 4},
  "defaults": {
    "solve_timeout": 60,
    "benchmark_timeout": 30,
    "benchmark_rules": [{"solver": "dpll", "action": "cap", "min_variables": 200, "seconds": 10.0}]
  }
}
```

`interpreters.pypy` says whether the server found a PyPy it can run solvers
in (`WIZSAT_SOLVER_PYTHON`, else `pypy3` or `pypy` on `PATH`; PyPy 3.10 or
newer) and its Python version. The path is never sent. The server looks once,
when it starts, so installing PyPy needs a restart, and so does a PyPy that
did not answer the probe in time (a cold start after an antivirus scan, for
example).

A `ProblemSpec` has `key`, `title`, `summary`, `description`, `category`,
`image`, `result_view` (`sudoku`, `queens`, `graph` or `assignment`),
`graph_based` and `fields`. A `SolverSpec` has `key`, `title`, `complete`,
`summary`, `description` and `fields`. The first three fields of every
solver are `simplify` (Simplify first, `false` by default), `simplify_probing`
(Probing) and `simplify_elimination` (Elimination). The last two are `true` by
default, and are used only when `simplify` is `true`. `benchmark_simplify` is the
field `simplify` of a [benchmark request](#post-apijobs---201): a field as below,
whose `choices` are the values with an explanation each, and `switches`, which gives
the three solver options of each value: `{"basic": {"simplify": true,
"simplify_probing": false, "simplify_elimination": false}, ...}`. The value `best`
is not in `switches`, because it means the defaults of each solver. A `StatSpec` declares one
statistic of a run: `key`, `label`, `short` (the name in the log line; empty when
the log leaves it out), `help` (one line), `unit`, `csv` (a column of the
benchmark CSV), `chart` (a chart measure and a column of the Runs table) and `decimals` (the
most decimals that the page shows when there is no unit; 0 for a count). The list is in the order of the
log summary and the CSV columns. A `CnfFeatureSpec` declares one CNF
feature: `key` (starts with `cnf_`), `label`, `unit`, `type` (`text`, `integer`,
`number` or `boolean`), `group` and `meaning` (one line), in the order the
features are listed (`CNF_FEATURE_SPECS` in
`sat_core/cnf_features.py`). Each field:

```json
{
  "name": "probability", "label": "Edge probability p", "kind": "float",
  "default": 0.3, "help": "...", "min": 0, "max": 1, "step": 0.05,
  "choices": [], "optional": false, "sweepable": true, "group": "",
  "show_if": {"graph_mode": ["gnp"]}, "placeholder": "", "benchmark_placeholder": "", "unit": "",
  "advanced": false, "short": "p"
}
```

`kind` is one of `int`, `float`, `bool`, `choice`, `text`, `seed`, `edges`,
`sudoku_grid`, `cnf`. `group` names the fields that belong together, and is
empty for the rest: `graph` for the fields that describe a graph, `simplify` for
the switches that simplify the formula before a solver starts. A preset is `{key, title, description, labels, request,
cases, runs, rules}`, where `request` is a benchmark request (below).

### `POST /api/problems/{key}/preview`

Body: `{"params": {...}}`. Validates the parameters without encoding:

```json
{
  "label": "n=10 p=0.3 seed=2 k=3",
  "estimate": {"variables": 30, "clauses": 357},
  "too_large": false,
  "preview": {"nodes": [...], "edges": [[1, 2], ...]}
}
```

`preview` depends on the problem (a graph, a board size, a sample of clauses)
and may be `null`.

### `POST /api/benchmarks/plan`

Body: `{"request": BenchmarkRequest}`. Expands the plan without running it:

```json
{
  "cases": 260, "runs": 260, "solvers": ["CDCL"],
  "rules": ["cap DPLL at 10 s when variables >= 200"],
  "largest": {"variables": 50, "clauses": 300},
  "total_clauses": 45000,
  "sample": [{"problem": "random_3sat", "label": "n=30 r=3 Random seed=1", "repeat": 1, "estimate": {...}}],
  "seed": 1,
  "workers": 1,
  "measure_memory": false
}
```

### `POST /api/benchmarks/manifest`

Body: a manifest, as an extended export writes it (`manifest.json`) or as
written by hand. Reads each benchmark and starts no job. The minimal manifest
is `{"format_version": 1, "benchmarks": [{"label": "...", "request":
BenchmarkRequest}]}`. The server also reads `exported_at`, `fingerprint` and
`interpreter` of the manifest and `id` and `interpreter` of each benchmark, and
ignores every other key.

```json
{
  "format_version": 1,
  "interpreter": "python",
  "dropped": [],
  "benchmarks": [
    {
      "label": "Sudoku sweep",
      "request": {"problems": ["sudoku"], "segments": [...], "solvers": [...], "imported_from": {...}},
      "dropped": ["solvers.1.options.noise"],
      "blocked": null
    }
  ]
}
```

`interpreter` is the one interpreter of the file, `"python"` or `"pypy"`. It
is the manifest's top-level `interpreter`; else the one that all its open
benchmarks share (a request without the
field counts with the `interpreter` beside its benchmark, else as Python); else
`"python"`. A request that names no interpreter gets the `interpreter` beside its
benchmark, else the top-level one. An extended export writes that key for each
benchmark. A value other than `python` or `pypy` there is not used. It is listed in the
`dropped` of that benchmark when its request names no interpreter.

The top-level `dropped` is `[]`, or it lists what the server did not use:

- `interpreter=<value>` for a top-level value other than `python` or `pypy`.
- `interpreter=pypy` when the file is a PyPy one and the server found no PyPy.
  The answer then gives `"python"`.

The entries come in the order of the manifest. Each request is cleaned. As
in Rerun, a key this server does not know (a top-level key, a
segment field, a solver entry key, a solver option or a limit rule key) is
removed and named in `dropped`. A choice value that its field no longer
offers is removed too, and `dropped` names it as `<path>=<old value>`, such as
`solvers.0.options.branching=old_name`; the field takes its default when no
value is left. A blank or non-text value is not reset: it blocks. On a server without PyPy, `"interpreter": "pypy"` becomes
`"python"` and `dropped` gets `interpreter=pypy`. A `workers` above the number
of CPU cores of the server becomes that number, and `dropped` gets
`workers=<old value>`. Rerun does not do this: it refuses the job. An open entry's request is the normalized
request: the one `POST /api/jobs` stores for the same benchmark. So the client
reads one shape, and no shorthand of the file:

- `problem` and `params` come back as `problems` and `segments`.
- A solver given as a name (`"cdcl"`) comes back as an object.
- A time limit given as text comes back as a number or `null`.
- A setting that the file leaves out comes back with its default.

The seed and the solver labels are not filled in. They stay as the file gives
them: a missing seed is `null`, and a missing label stays missing. A label
that is not text is left out. Otherwise
the server would choose a random seed, and labels from the options. The request carries
[`imported_from`](#post-apijobs---201), and an `imported_from` of the source
request is replaced, not nested.

`blocked` is `null`, or a message when the benchmark cannot run here: it
names a solver or a problem this server does not have, or it is still invalid
after the cleaning (then the message is the one `POST /api/jobs` gives). A
blocked entry keeps the request as the file gave it. One blocked benchmark
does not stop the others.

A file that this server cannot read as a manifest gets 422 with one message
in `detail`, and no list: a body that is not JSON, a missing or invalid
`format_version`, a `format_version` above the server's export format ("This
file was made by a newer WizSAT (format 4). Update WizSAT to load it."), or
no `benchmarks` list.

### `POST /api/benchmarks/group` -> 201

Starts a [tag group](../../GLOSSARY.md): many benchmarks with one tag, all of
them or none.

```json
{
  "tag": "encodings",
  "interpreter": "pypy",
  "workers": 1,
  "benchmarks": [{"title": "optional", "request": BenchmarkRequest}]
}
```

- `tag` follows [the rules of a tag](#post-apijobs---201), and is required.
- `interpreter` (`python` or `pypy`) replaces the one in each request.
- `workers` replaces the one in each request too. `null` means "as in each
  request".

The answer is `{"jobs": [job summary, ...]}`, in the order of `benchmarks`. The
job numbers have the same order, so the benchmarks run in it, one at a time
([The queue](how-it-works.md#the-queue)).

A refused call creates no job:

- 422 for a benchmark that is not valid. The key in `errors` names the
  first such benchmark by its place in the list, counted from 0:
  `benchmarks.2.solvers`. The message is the one that `POST /api/jobs` gives.
  `"interpreter": "pypy"` on a server without PyPy is refused in this way too.
- 422 on `tag` for a tag that is not valid, or whose benchmarks run on another
  interpreter.
- 422 on `benchmarks` for an empty list. A body with a missing key is also a
  422.
- 507 when the disk is full, and 500 for another database error, with the cause
  in the message.

If the server stops during the call, the next start can show a part of the
benchmarks as `interrupted`, without the tag.

### `POST /api/benchmarks/group/stop` -> 200

Stops a tag group. The body is `{"tag": "encodings"}`. The call cancels every
waiting benchmark of the tag and stops its running one, as
[`POST /api/jobs/{id}/cancel`](#actions) does. No waiting benchmark of the tag
starts in between.

The answer is `{"jobs": [job summary, ...]}`, by job number. It holds the
benchmarks of the tag that were queued, running or cancelling before the call.
The list is empty when there were none, also for a tag that no benchmark has. A
tag that is not valid is a 422 on `tag`.

### `POST /api/benchmarks/group/rerun` -> 201

Reruns every benchmark of a tag that is failed, cancelled or interrupted, in the
order of their job numbers: all of them or none. The body is
`{"tag": "encodings"}`. Each Rerun follows the rules of
[`POST /api/jobs/{id}/rerun`](#actions). So the tag moves to the new benchmarks,
and the old ones stay without a tag.

The answer is `{"jobs": [job summary, ...]}` with the new benchmarks. A refused
call creates no job and moves no tag:

- 422 for a benchmark that cannot run again. The key in `errors` names the first
  such benchmark by its label: `J5.interpreter`. The key is the label alone
  (`J5`) when its formula file is missing or it was deleted during the call.
- 422 on `tag` for a tag that is not valid, or without a benchmark to rerun, or
  while a benchmark of the tag is `cancelling` (for example right after
  `group/stop`). That one would otherwise be left out. Try again in a moment. The
  same answer comes when one of the benchmarks lost the tag or was deleted
  during the call, for example because of a second call at the same time.
- 507 when the disk is full, and 500 for another database error, with the cause
  in the message.

### `GET /api/cnf-features/{sha256}`

The stored CNF features of one formula, by its CNF hash (`cnf_sha256`):

```json
{
  "version": 1,
  "cnf_sha256": "3f2a...",
  "cnf_variables": 64, "cnf_clauses": 1024, "...": "...",
  "cnf_seconds": 0.004,
  "error": null
}
```

The keys are `version`, every key of the catalog's `cnf_features`,
`cnf_seconds` and `error`. When the computation failed, `error` holds the
message and every other key is `null` except `version`. The server keeps one
entry per hash and `version`, and answers with the highest `version` stored;
`404` when none is. An entry stays when its jobs are deleted. The server
stores the features a job sends (in a `cnf_features` event, or as
`cnf_features` inside its `instance` event); the job's own `instance` keeps
only the hash. Solve and encode jobs send them in their `instance` event; a
benchmark sends them once per case, in a `cnf_features` event before the
case's first row, and its rows carry only the hash.

## Jobs

A job is one solve, one encoding (`generate`), one benchmark or
one extended export (`export`). Jobs run in background worker processes; at most `WIZSAT_MAX_JOBS` run at once and the
rest are `queued`.

Job statuses: `queued`, `running`, `cancelling`, `done`, `failed`,
`cancelled`, `interrupted` (the server stopped while it ran).

### `POST /api/jobs` -> 201

```json
{"kind": "solve", "title": "optional", "request": SolveRequest}
{"kind": "generate", "request": {"problem": "sudoku", "params": {...}, "simplify": {"simplify": true}}}
{"kind": "benchmark", "tag": "optional", "request": BenchmarkRequest}
{"kind": "export", "request": {"jobs": [12, 15], "files": ["instances", "dictionary", "cnf"]}}
```

`tag` is for a benchmark only: one line of 1 to 60 visible characters, trimmed, or
`null` for no tag. It is not part of the request
([ADR 0020](../adr/0020-a-tag-orders-its-benchmarks.md)). All benchmarks with
the same tag have the same interpreter. A start that would mix two of them is
refused with a 422 on `tag` that names the tag and its interpreter. A tag that
no benchmark has any more is free again. The tag is changed with
[`PATCH /api/jobs/{id}`](#actions). Rerun of a finished benchmark moves
the tag to the new one. At most one
tagged benchmark runs at a time, whatever its tag, in the order of the job
numbers ([The queue](how-it-works.md#the-queue)).

A job that the database cannot store gives a 507 when the disk is full. Another
database error gives a 500. The message names the
cause. Rerun answers the same way.

A **generate** job encodes the problem and runs no solver. Its optional
`simplify` holds the switches that a solver has among its options: `simplify`
(default `false`), `simplify_probing` and `simplify_elimination` (default
`true`). With `simplify` on, the job also writes the simplified formula. A bad
value is refused with a 422 that names it, for example `simplify.simplify`.

An **export** job writes the extended export of finished benchmark jobs
(`jobs`, in the order of `runs.csv`) into `export.zip`. `files` holds any of
`instances`, `dictionary` and `cnf`; `runs.csv` and `manifest.json` are always
in the zip. A source that is not a benchmark, has not finished, or has no CNF
features is refused with a 422 on `jobs`. The server writes a snapshot of the
source rows into the job's folder before it answers, so a source deleted later
does not stop the export. Its progress counts cases, and its `result` is
`{"fingerprint", "format_version", "files", "cases", "runs",
"mismatched_cases"}` (the last one a count). `format_version` is the one in the
zip's manifest; an export made before the field existed has none. A snapshot
the disk has no room for gives a 507; another write error gives a 500. The
message names the file and the reason, not the file's folder: the data folder's
path names the user. The server's console gets the full message.

The same export twice gives one job. When a `done` export job has the same
`jobs`, the same `files`, the same fingerprint and the server's current
`format_version`, and its zip is still in its folder, the reply is that job,
with its own title, and no job starts. A new job is never `done` in the reply,
so the status tells the two apart. A done export of the same `jobs` and `files`
whose fingerprint differs gets `"outdated": true` in its `result`, and a new
job starts. Deleting a source benchmark also marks its done exports outdated. A
feature entry that changes later marks nothing until the same export is started
again. Another `format_version`, or none, sets no mark in the `result`, but the
`outdated` field of the job summary is then `true` too. Read that field to know
whether an export is outdated. Queued and running exports are never matched:
two identical exports started together both run. Rerun
(`POST /api/jobs/{id}/rerun`) of an export always starts a new job.

### `POST /api/exports/estimate`

```json
{"jobs": [12, 15], "files": ["instances", "dictionary", "cnf"]}
```

The same body as an export job's request. It answers the size of each file of
the extended export without starting a job and without rebuilding a case:

```json
{"files": [{"name": "runs.csv", "holds": "One line per run: ...", "choice": null,
            "in_zip": "always", "bytes": 175289, "included": true}, ...],
 "total_bytes": 311000, "snapshot_bytes": 305376,
 "runs": 744, "formulas": 6, "unknown_formulas": 0}
```

`files` has one entry for every file of the zip, in the order of the dialog,
with `holds` (what the file holds) and `in_zip` taken from the dictionary
source `EXPORT_FILES` in `sat_core/export.py`, so the text exists once. `bytes`
is the size before the zip compresses it, also for a file that `files` leaves
out; `included` says whether the zip has it, and `total_bytes` adds those.
`snapshot_bytes` is the temporary disk space of the job's snapshot. The CSV
files and the manifest are measured on a sample of their lines, each CNF file
is computed from the counts in the features table entry of its hash at the
benchmark's `cnf_features_version`, the entry the export's snapshot holds.
When that entry holds an error, the newest entry of the hash sizes the file,
because the zip rebuilds every case and writes its file anyway.
The texts of pasted formulas count in the manifest and the snapshot, as there.
`unknown_formulas` counts the formulas that have no usable entry: they add
nothing to the CNF files. The estimate checks the sources with the export
job's own check (`export_sources` in `sat_web/export_snapshot.py`): a source
that cannot be exported, also one whose formula file is missing, gets the same
422 on `jobs`.

A **SolveRequest**:

```json
{
  "problem": "graph_coloring",
  "params": {"graph_mode": "gnp", "nodes": 10, "probability": 0.3, "seed": 2, "colors": 3},
  "solver": "cdcl",
  "options": {"branching": "vsids", "restarts": true},
  "timeout": 60,
  "log_level": "normal",
  "interpreter": "python"
}
```

Missing parameters and options take their defaults. A blank seed is replaced
by a fresh one before the job is queued, so the stored request always
reproduces the instance.

A **BenchmarkRequest**:

```json
{
  "problems": ["random_3sat"],
  "segments": [{"variables": "50, 100", "ratio": "3..6:0.5", "mode": ["random"], "seed": "1..10"}],
  "solvers": [{"solver": "cdcl", "options": {}, "label": "CDCL"}, {"solver": "dpll"}],
  "simplify": ["off", "basic"],
  "repeats": 1,
  "timeout": 30,
  "rules": [{"solver": "dpll", "action": "cap", "min_variables": 200, "seconds": 10}],
  "seed": 1,
  "log_level": "normal",
  "title": "optional",
  "workers": 1,
  "measure_memory": false,
  "interpreter": "python"
}
```

Sweepable fields take a single value, a list, or a string with lists and
ranges (see [Benchmarking](benchmarking.md#writing-parameter-values)).
`rules[].solver` may be `"*"` for any solver; `action` is `cap` (needs
`seconds`) or `skip`. `workers` (default 1, at most `limits.max_workers`,
the number of CPU cores) is how many cases are solved at the same time; see
[Benchmarking](benchmarking.md#parallel-runs).

`simplify` is optional: a list of `off`, `basic`, `probing`, `elimination`,
`all` and `best` ([what they mean](benchmarking.md#comparing-with-and-without-simplifying)).
Every entry of `solvers` runs once per value, so the example makes four runs per
case, and the limit on runs counts them. An entry for which `best` equals another
value of the list runs once for both. The values set the three switches, so an
entry that names `simplify`, `simplify_probing` or `simplify_elimination` itself is
then a 422 on that option. The stored request keeps `simplify`,
each value once, and one entry per line of `solvers`. Without the field, or with
`null`, a run simplifies only when its entry says `"simplify": true`. An empty list
or an unknown value is a 422 with `{"errors": {"simplify": "..."}}`. The plan reply
lists one label per solver and value, and one label for two equal values.

`measure_memory` (default `false`; a JSON boolean, anything else is a 422 with
`{"errors": {"measure_memory": "..."}}`) runs every solver run in its own
child process of the job's interpreter and puts `baseline_memory_mb` and
`peak_memory_mb` into each row's `stats`; see
[Benchmarking](benchmarking.md#measuring-memory). The plan reply repeats it as
`measure_memory`.

`interpreter` (solve and benchmark requests; `"python"` when missing) is where
the job's solvers run: `"python"`, in the job's own process, or `"pypy"`, each
run in a child process of the PyPy the server found (`interpreters.pypy` in
the [catalog](#get-apicatalog)). The choice covers every run of the job, pool
workers included, and Rerun keeps it; a job saved before the field existed
reruns on PyPy when its `environment` names PyPy or `unknown` (the rule of
the summary's `interpreter`, below). Any other value, and `"pypy"` when the
catalog says PyPy is not available, is refused with 422 and
`{"errors": {"interpreter": "..."}}` before a job is created.

`imported_from` (benchmark requests only) records where a benchmark opened
from a manifest came from: `{"label", "id", "exported_at", "fingerprint",
"dropped"}`. `id`, `exported_at` and `fingerprint` are `null` when the
manifest does not have them, and `dropped` lists the settings the import
removed. The key is stored in the request and kept by Rerun; a request
without it is stored without it. A value of another shape is refused with 422
and `{"errors": {"imported_from": "..."}}`. See
[`POST /api/benchmarks/manifest`](#post-apibenchmarksmanifest).

The response is the job summary.

### Job summary

```json
{
  "id": 12, "rev": 5, "label": "J12", "kind": "solve",
  "title": "Graph Coloring: n=10 p=0.3 seed=2 k=3 (CDCL)",
  "status": "done",
  "created_at": "2026-09-27T19:24:20.419+00:00",
  "started_at": "...", "finished_at": "...",
  "progress": {"current": null, "total": null, "message": ""},
  "row_count": 0,
  "problems": ["graph_coloring"], "solver": "cdcl", "interpreter": "python", "tag": null,
  "result_status": "SAT", "verified": true, "elapsed": 0.0012,
  "error": null, "export": null, "outdated": false
}
```

`export` is an export job's request, `{"jobs", "files"}`, and `null` for the
other kinds. `outdated` is `true` for a done export job whose result has the
outdated mark, or whose zip has another export format (see the export job
above). It is `false` otherwise. With the two, the Results page finds the
earlier exports of the same benchmarks and files in the job list. Marking an
export outdated also publishes its summary.

`interpreter` is the interpreter the job chose for its solvers: `"python"` or
`"pypy"`, from the request, or for a job saved before requests carried it, `"pypy"` when its
`environment` names PyPy or `unknown` (only the setting's interpreter could
fail to answer the probe, so `unknown` means the solvers ran there); `null` for a generate job, which runs no solver. What really ran is in the
detail's `environment`; the two differ only for a job that failed before its
runs (PyPy gone since the server started).

`tag` is the tag of a benchmark, and `null` for a benchmark without one and
for every other kind.

`rev` grows by one every time the server publishes a new version of the
summary. When you combine polling and the WebSocket, keep the copy with the
higher `rev`.

### `GET /api/jobs`

`{"jobs": [JobSummary, ...]}`, all jobs.

### `GET /api/jobs/{id}`

The summary plus:

| Key | Content |
|---|---|
| `request` | the normalized request, except that each CNF value (a parameter, or a file in a benchmark's `segments`) is `{"name", "text_length"}` without its text; [`GET /api/jobs/{id}/request`](#get-apijobsidrequest) returns it in full |
| `instance` | the encoded instance (solve and generate jobs): `name`, `problem`, `params`, `variables`, `clauses`, `size_variables`, `facts`, `visual`, `expected`, `encode_seconds`, `cnf_file`, `cnf_sha256` (the CNF hash, the key of [`GET /api/cnf-features/{sha256}`](#get-apicnf-featuressha256); `null` when the features failed or were stopped; absent on jobs stored before it), `simplified` (what simplifying made of the formula: `null` when the job did not simplify, absent on older jobs; [below](#the-simplified-formula)) |
| `result` | for a benchmark job, `{"cnf_features_version": 1}`: the CNF features version its rows' hashes point to (`null` on a benchmark run before the features); for a solve job, the solver result: `solver`, `solver_label`, `options`, `status`, `elapsed`, `stats` (besides the solver's own statistics, `baseline_memory_mb` and `peak_memory_mb` in MiB: the peak of the process that ran the solver before and after it ran, that is the job's process, or the solver child for a job whose `interpreter` is `pypy`; absent when the platform cannot report memory), `decoded`, `verified`, `check_errors`, `expected`, `timeout`, `error`, `model_file` |
| `errors` | field errors if the job failed validation inside the worker |
| `environment` | the machine and software the worker ran on, from `sat_core/environment.py`: `python_implementation`, `python_version`, `os`, `cpu_model`, `cpu_logical_cores`, `cpu_physical_cores`, `ram_total_gb`, `wizsat_version`, `git_commit`, `git_dirty`. The first two and `wizsat_version` are always set (the first two are `"unknown"` and `""` when the `WIZSAT_SOLVER_PYTHON` interpreter does not answer); any other fact that could not be read is `null`. The whole value is `null` before the worker starts and for jobs stored before it was recorded. Not in the summary; it arrives as its own `environment` live event when the worker reports it. See [The `environment` value](#the-environment-value) |
| `logs` | the last 400 log lines as `[time, text]` pairs |
| `log_first` | the number of the first line of `logs` ([Log line numbers](#log-line-numbers)) |
| `log_count` | total log lines kept |

### The simplified formula

`instance.simplified` says what simplifying made of the formula, in a job with
Simplify first on:

| Key | Content |
|---|---|
| `variables`, `clauses` | the size that is left; the size before is `instance.variables` and `instance.clauses` |
| `status` | `SAT` or `UNSAT` when simplifying decided the formula, so nothing is left to solve; else `null`. A formula decided as UNSAT keeps one clause, the empty one |
| `seconds` | the time to simplify. For a solve job, it is `simplify_seconds` of the run |
| `steps` | per step that is on: `{"label", "variables", "clauses"}`, how many of each it removed |
| `cnf_file` | `instance.simplified.cnf` in the job's folder; read it with [`version=simplified`](#files-and-exports) |
| `cnf_sha256` | the CNF hash of the simplified formula, the key of its features; `null` when they failed or were stopped |

It arrives in a second `instance` live event. In a solve job, this event comes
after the `result`. `instance.simplified` stays `null` for a run that ended before or
while it was simplifying, for a stopped run and for a run that ended as `ERROR`.

### The `environment` value

Read inside the process that runs the job, so it names the interpreter that
ran the solver. For a job whose request says `"interpreter": "pypy"`, the
solvers run in a child of the PyPy the server found instead, and the job asks
it once for its name and version: those two facts are then the solver interpreter's (a
generate job runs no solver and keeps the worker's). The server reads the operating system, processor and RAM once
and hands them to each job; git is asked again for every job, so code edited
while the server runs shows up as `git_dirty`.

```json
{
  "python_implementation": "CPython",
  "python_version": "3.12.0",
  "os": "Linux 6.8.0 (x86_64)",
  "cpu_model": "Example CPU @ 3.00GHz",
  "cpu_logical_cores": 8,
  "cpu_physical_cores": 4,
  "ram_total_gb": 15.5,
  "wizsat_version": "2.0.0",
  "git_commit": "0000000",
  "git_dirty": false
}
```

| Key | Meaning |
|---|---|
| `python_implementation`, `python_version` | `platform.python_implementation()` and `platform.python_version()` of the worker, or of the PyPy of a job that asked for `"pypy"` (solve and benchmark jobs); `"unknown"` and `""` when that interpreter cannot be started, does not answer within 15 seconds or gives no readable answer |
| `os` | system, release and machine, as `Windows 11 (AMD64)` |
| `cpu_model` | the processor's name |
| `cpu_logical_cores` | `os.cpu_count()` |
| `cpu_physical_cores` | physical cores; read on Linux only, `null` elsewhere |
| `ram_total_gb` | RAM in GB, one decimal; the container's memory limit when that is smaller than the host's |
| `wizsat_version` | `VERSION` in `sat_core/environment.py` |
| `git_commit` | the first seven characters of the commit of the project folder; `null` when it is not a git checkout, git is missing or the repository has no commit |
| `git_dirty` | `true` when a file is changed or untracked; `null` together with `git_commit` |

The number of parallel workers is not part of `environment`: it is `workers`
in a benchmark's `request`. The start time is `started_at` on the job. The
computer's name is not recorded.

`decoded` is the answer in the problem's own terms, for example
`{"coloring": [...], "colors_used": 3}`, `{"path": [...]}`,
`{"queens": [[1, 2], ...]}`, `{"grid": [[...]]}` or, for Random 3-SAT and
DIMACS, `{"variables": n, "true_count": k, "bits": "0110..."}`.

Graph Coloring adds `"extra_colors": {"7": [1, 3]}` when the model gives a node
several colors: all its colors, by node number, the lowest first. `coloring`
holds the lowest one. The key is absent when each node has one color. A
benchmark row also leaves it out when the answer would be longer than 16,000
characters with it.

### `GET /api/jobs/{id}/request`

The job's normalized request as it was submitted, CNF texts included: what
Edit on the Solve page and "Edit as new" on a benchmark put back in the form.
The texts are read from the job's folder (`inputs/`, [ADR 0013](../adr/0013-pasted-formulas-are-stored-in-the-job-folder.md)),
or from the database for a job saved before. 404 for an unknown job; 409 when
a formula file is missing (the job's folder was changed by hand).

### `GET /api/jobs/{id}/rows`

Benchmark rows: `{"job_id", "label", "rows": [BenchmarkRow, ...]}`. A row has
`index`, `case_index`, `problem`, `case_label`, `params`, `repeat`, `solver`,
`solver_label`, `status`, `elapsed`, `variables`, `clauses`,
`size_variables`, `expected`, `verified`, `check_errors`, `stats`, `timeout`,
`rule`, `error`, `decoded`, `cnf_sha256` and `solver_seed`. In a benchmark whose
request has `simplify`, it also has `solver_options`: the options of its solver
entry, with the switches of its value. The row index is then
`case_index * (solvers * values) + position`, where the values of the first solver
come first. `variables`, `clauses` and `size_variables` are those of the original
formula. `cnf_sha256` is the CNF hash of
the case's formula, the same on every row of a case, skipped rows included;
its features are read with
[`GET /api/cnf-features/{sha256}`](#get-apicnf-featuressha256). It is `null`
when the case's encoding failed or its features failed, and absent on rows
stored before the features. `solver_seed` is the random seed the run used. It
is `null` for a solver without the `random_seed` option, for a skipped run and
for a case whose encoding failed. It is absent on rows stored before the key existed. A seed is sent as an exact
JSON number, however large ([ADR 0022](../adr/0022-a-large-seed-is-text-only-in-the-frontend.md)). A client whose numbers cannot hold it, such as
JavaScript above 2^53 - 1, must read its digits as text (`parseJson` in
`frontend/src/lib/json.ts` does). A request may give any seed as that text. A run of a benchmark whose `measure_memory` is
`true` goes through the solver child and has `baseline_memory_mb` and
`peak_memory_mb` in its `stats`, measured in that child (absent when the
platform cannot report memory); the rows of any other benchmark have no memory
numbers, on PyPy too.

### `GET /api/jobs/{id}/logs`

`{"job_id", "first", "logs": [[time, text], ...]}`, every kept line. The
lines are consecutive, and `first` is the number of the first one (see
[Log line numbers](#log-line-numbers)).

#### Log line numbers

The server numbers the log lines of a job from 1, in the order they are
logged. A job keeps only its last lines, so the first kept line can have a
number above 1. A job loaded from the database at start-up numbers its stored
lines from 1 again. A client merges the full log and the live `log` events by
number: a live line with a number above the last line of the full log is new.

### Actions

| Request | Effect |
|---|---|
| `POST /api/jobs/{id}/cancel` | stop a queued or running job (cooperative first, forced after 3 s) |
| `POST /api/jobs/{id}/skip` | benchmarks: skip the cases that run now (their unfinished runs become SKIPPED) and continue |
| `POST /api/jobs/{id}/rerun` -> 201 | submit the same request (CNF text included; 409 when the job's formula file is missing) as a new job; solver options the solver no longer has (ProbSAT's old `noise`) are dropped first; an option that the solver got after the job was saved (CDCL's `target_phases` and `minimise_learned`, ProbSAT's `adaptive_cb`) is `false`, also in the job's details and request; for a benchmark, every unknown key is dropped too: top-level keys, segment fields, solver entry keys and limit rule keys (the rule the manifest import uses for unknown keys). Rerun does not reset a choice value that a field no longer offers: such a job is refused with 422, so the search never changes without notice. A new request to `POST /api/jobs` is not cleaned: an unknown setting there is a 422. The tag of a finished benchmark moves to the new job, and the old one stays without a tag. When the rerun is refused, the old one keeps its tag. A rerun of a benchmark that is queued, running or cancelling when the call arrives gets no tag. 422 on `tag` when the benchmark lost the tag or was deleted during the call |
| `PATCH /api/jobs/{id}` | body `{"tag": "encodings"}` or `{"tag": null}`: set, change or remove the tag of a finished benchmark; returns the job summary. 409 while the benchmark is queued, running or cancelling. 422 on `tag` for a tag that is not valid, for another kind of job, and when the tag's benchmarks run on another interpreter ([the rules](#post-apijobs---201)). A body without `tag` is a 422 too. When the database cannot save the tag, it returns 507 on a full disk and 500 otherwise, with the reason, and the tag stays as it was |
| `DELETE /api/jobs/{id}` -> 204 | delete a finished job and its files (409 while it runs; 404 when it is unknown or another request deleted it first). When the database refuses the delete, it returns 507 on a full disk and 500 otherwise, with the reason, and the job stays listed. On a full disk, its files are then already gone |
| `POST /api/jobs/clear` | body `{"kinds": ["solve", ...], "ids": [1, 2, ...]}`, both optional: delete the finished jobs of those kinds, only those in `ids` when it is given; returns `{"deleted": [ids]}`. An id of an active, unknown or already deleted job is skipped. When the disk is too full to delete a job, the others still are deleted. Any other database error stops at that job. In both cases the reply names the jobs that stayed and the last error. It is a 507 when that error is a full disk, and a 500 otherwise. **Delete finished** on the Jobs page sends the ids of the finished jobs that the list shows |
| `POST /api/jobs/reset-numbering` -> 204 | make the next job J1 again and compact the database file; 409 while any job exists (ids are otherwise never reused); 507 when the disk is full and 500 for another database error, with the cause in the message |

Cancel, skip and rerun return a job summary.

## Files and exports

| Request | Returns |
|---|---|
| `GET /api/jobs/{id}/files/instance.cnf` | the job's DIMACS file. `version=simplified` gives the simplified formula, and is a 404 for a job without one; the default is `version=original` |
| `GET /api/jobs/{id}/files/model.txt` | the SAT model as `s SATISFIABLE` and `v` lines |
| `GET /api/jobs/{id}/files/export.zip` | an export job's zip, once the job is done |
| `GET /api/jobs/{id}/cnf?offset=0&limit=500` | a page of CNF lines: `{"offset", "lines", "total"}` (limit up to 5000). It takes `version` too |
| `GET /api/jobs/{id}/export.csv` | the benchmark as CSV |
| `GET /api/export.csv?jobs=3,4,5` | several benchmarks in one CSV (the `benchmark` column tells them apart) |
| `GET /api/jobs/{id}/rows/{index}/case` | rebuilds one benchmark case: `{"row", "problem", "params", "instance"}`; the saved solvers and rules are not re-checked, and no CNF features are computed (`instance.cnf_sha256`, `instance.cnf_features` and `instance.simplified` are `null`) |
| `GET /api/jobs/{id}/rows/{index}/simplified` | makes the simplified formula of a run again: `{"variables", "clauses", "matches"}`. `matches` is `false` when the size is not the one in the row's `stats`, because another version of the steps made it. It can take seconds for a large formula, and stops when the client closes the request |
| `GET /api/jobs/{id}/rows/{index}/cnf` | the DIMACS file of one benchmark case. `version=simplified` gives the simplified formula of the run, made again, and is a 409 when it has another size than the row says; the default is `version=original` |

`simplified` and `version=simplified` are a 404 for a run without a simplified
formula: it did not simplify, or it ended before it had.

The row endpoints rebuild the case from the saved request, reading and
parsing only that row's formula; when that file is missing they return 409.
They also return 409 for a row made under the old repeat rule: its `repeat` is
above 1 and it has no `solver_seed` key
([ADR 0019](../adr/0019-a-repeat-keeps-its-instance.md)). For a graph
problem they build the case from the parameters of the row, not from the
request. A later version can make other cases from the same request.

Only the two formulas, `model.txt` and `export.zip` can be downloaded from a job folder. The
CSV format is described in [Benchmarking](benchmarking.md#csv-columns). Both
CSV endpoints end every row with the machine columns of the job that row
belongs to, so a combined export keeps each row's own machine. The
server sends the CSV in pieces, without a `Content-Length`. When a benchmark is
deleted during the download, the connection ends early.

## Live events: `WS /api/ws`

Connect a WebSocket to `/api/ws`. The server first sends

```json
{"type": "hello", "version": "2.0.0", "jobs": [JobSummary, ...]}
```

and then batches of events:

```json
{"type": "batch", "events": [Event, ...]}
```

| Event | Sent when |
|---|---|
| `{"type": "job", "job": JobSummary}` | a job is created, starts, finishes, or its progress changes (throttled to about 5 per second) |
| `{"type": "log", "job_id", "n", "line": [time, text]}` | a log line with its number `n` ([Log line numbers](#log-line-numbers)); at most 60 per second per job are streamed, the rest are summarised in a line with `"synthetic": true` and kept in the job log. The synthetic line has the number of the last line it stands for |
| `{"type": "environment", "job_id", "environment": {...}}` | the worker of a job started and reported the machine and software it runs on; sent once per job, as the first event the worker itself emits |
| `{"type": "instance", "job_id", "instance": {...}}` | a solve or generate job finished encoding; when the job computed them, `instance.cnf_features` holds the features, which only this event carries (the job's stored `instance` keeps the hash). A job with Simplify first on sends the event a second time, with `instance.simplified`: a generate job once it has simplified, a solve job after its `result` |
| `{"type": "result", "job_id", "result": {...}}` | a solve job has its answer; a benchmark job sends its `{"cnf_features_version"}` when it starts; an export job has finished, or was marked outdated |
| `{"type": "row", "job_id", "row": BenchmarkRow}` | a benchmark run finished |
| `{"type": "deleted", "job_id"}` | a job was deleted |
| `{"type": "numbering_reset"}` | job numbers restart at 1; drop anything cached by job id |
| `{"type": "resync"}` | this client fell behind and events were dropped; fetch the state again (the browser opens a new connection, which starts with `hello`) |

The socket is read-only. The server ignores client messages and actions go
through the REST endpoints. The subscription ends when the client disconnects
or the server shuts down, even if the socket is idle. After a reconnect,
refetch what you display, since events sent while you were disconnected are
not replayed.

An event can arrive while a `GET` for the same job is in flight, and the
`GET` reply can be older than the event. The web UI handles this with `rev`
for summaries and by merging environment, instance, result and row events into the reply
(see `frontend/src/api/live.ts`).

## Example: solve from Python

```python
import json, time, urllib.request

BASE = "http://127.0.0.1:8000/api"

def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read() or "null")

job = call("POST", "/jobs", {"kind": "solve", "request": {
    "problem": "n_queens", "params": {"size": 12}, "solver": "cdcl"}})
while (detail := call("GET", f"/jobs/{job['id']}"))["status"] not in ("done", "failed", "cancelled"):
    time.sleep(0.2)
print(detail["result"]["status"], detail["result"]["decoded"]["queens"])
```
