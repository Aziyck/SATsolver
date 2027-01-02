<p align="center">
  <img src="assets/logo.png" alt="WizSAT logo" width="120">
</p>

<h1 align="center">WizSAT</h1>

<p align="center">
  A local SAT-solving workbench. Encode classic NP problems as CNF, solve them
  with DPLL, CDCL, WalkSAT or ProbSAT, and compare the solvers in benchmarks.
  Everything runs in a web page on your own machine.
</p>

---

## What it does

- **Solve** Sudoku, N-Queens, graph coloring, Hamiltonian path, clique,
  independent set, random 3-SAT or any DIMACS `.cnf` file. The app draws the
  answer on the problem itself: a filled board, a colored graph or a
  highlighted path. It also checks the answer twice. The model must satisfy
  every clause, and the decoded answer must pass the problem's own rules.
- **Look inside the encoding.** Each job has its own page. The page shows the
  generated CNF, its size and the meaning of each variable. It also shows the
  solver statistics and the full solver log, live.
- **Benchmark** the solvers on parameter sweeps (`n = 50..200`, ratios
  `3, 3.5, 4.26`, seeds `1..30`, ...). A benchmark can have repeats, time
  limits and a limit rule for each solver, for example "cap DPLL at 10 s once
  formulas reach 200 variables". The results arrive live. You can chart,
  filter and compare them across benchmarks, and export them as CSV. A
  benchmark can also solve several cases at the same time, one per CPU core.
- **Presets** reproduce the experiments of the report (Random 3-SAT A/B/C)
  and a few classic experiments: the 3-SAT phase transition, the 3-coloring
  threshold and CDCL branching heuristics.
- **Learn** how DPLL, CDCL and WalkSAT work, with interactive step-by-step
  visualisations and notes.

Everything runs locally. The server listens only on `127.0.0.1`. A small
SQLite database under `output/` keeps the jobs and their results.

## Screenshots

![The Solve page with a 3-colored random graph](docs/images/solve.png)

![Results of the "Random 3-SAT phase transition" preset](docs/images/benchmark-results.png)

![the benchmark builder with a parameter grid and two solvers](docs/images/benchmark-builder.png)

## Requirements

| Tool | Version | Why |
|---|---|---|
| Python | 3.10 or newer | server, encoders and solvers |
| Node.js | 20.19+, or 22.13 or newer (includes `npm`) | builds the web interface once |
| PyPy | 3.10 or newer, optional | runs the solvers faster on long runs ([below](#running-the-solvers-under-pypy)) |

The solvers and encoders are pure Python. The only Python dependencies are
FastAPI and Uvicorn (`requirements.txt`).

## Quick start

To install and start the app, run the commands for your system. They clone
the repository, create a virtual environment, install the two Python
dependencies and start the app. The first start installs the packages of the
web UI and builds the interface. This takes about a minute. Later starts take
a second.

**Windows (PowerShell)**

```powershell
git clone https://github.com/Aziyck/SATsolver.git
cd SATsolver
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m sat_web
```

**macOS / Linux**

```bash
git clone https://github.com/Aziyck/SATsolver.git
cd SATsolver
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m sat_web
```

The browser opens at `http://localhost:8000`, or at the next free port.
When WizSAT already runs on the same data folder, a second
`python -m sat_web` opens the browser at the running server and exits, so
two servers never share one database. To
stop the server, press `Ctrl+C` once. This also works while a tab is open.
After the shutdown, the launcher prints `[wizsat] Stopped.`. To start the app
again, activate the environment and run `python -m sat_web`.

### Launcher options

```text
python -m sat_web                 build the UI if it changed, start, open the browser
python -m sat_web --no-browser    do not open a browser window
python -m sat_web --port 8080     use another port, 1 to 65535 (moves to the next free one if busy)
python -m sat_web --strict-port   exit instead of moving when the port is busy, or when WizSAT already runs on the data folder
python -m sat_web --build         force a rebuild of the web UI
python -m sat_web --skip-build    never build (serve whatever is in frontend/dist)
python -m sat_web --dev           auto-reload the Python server while you edit it
python -m sat_web --host NAME     listen on another interface, IPv4 or IPv6 (default: 127.0.0.1, this machine only)
```

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `WIZSAT_DATA_DIR` | `output/` | where the job database and job files are stored |
| `WIZSAT_MAX_JOBS` | CPU cores - 1 | jobs that may run at the same time; the rest wait in a queue |
| `WIZSAT_MAX_CLAUSES` | `2000000` | instances larger than this are refused before encoding |
| `WIZSAT_FRONTEND_DIST` | `frontend/dist/` | the built web UI to serve |
| `WIZSAT_ALLOWED_HOSTS` | empty | extra host names, comma-separated, that the server answers for |
| `WIZSAT_SOLVER_PYTHON` | empty | path of a PyPy the app and `scripts/compare_solvers.py` may run solvers in; without it they look for `pypy3` or `pypy` on `PATH` ([below](#running-the-solvers-under-pypy)) |

The server has no login. It answers only requests addressed to one of these
names, on any port: `localhost`, `127.0.0.1`, `[::1]`, the `--host` value
and the names in `WIZSAT_ALLOWED_HOSTS`. It also refuses requests that a page
on another website makes through your browser. With `--host 0.0.0.0`, put in
`WIZSAT_ALLOWED_HOSTS` the names or addresses that other machines will type.
Leave out the port, for example `WIZSAT_ALLOWED_HOSTS=192.168.1.20,my-pc`.

If Node.js is missing, the server still starts, and the page explains how to
build the interface.

### Running the solvers under PyPy

The solvers are plain Python loops. On runs that take seconds, PyPy makes
them about 3 times faster, and up to 8 times faster for DPLL. On runs shorter
than about half a second, PyPy is slower, because it needs time to warm up.
Only the solvers move to PyPy; the server itself stays on CPython.

1. Install PyPy 3.10 or newer from <https://pypy.org/download.html>. There is
   no installer: unpack the archive anywhere outside the project. With Conda,
   run `conda install -c conda-forge pypy3.10`. The solvers use only the
   standard library, so PyPy needs no other packages.
2. Check the installation: run `pypy3 --version`. On Windows, run
   `pypy.exe --version` in the unpacked folder.
3. Tell the server where PyPy is. Before you start the app, do one of these
   two things:
   - Put the PyPy folder on `PATH`. The server then finds `pypy3` or `pypy`
     itself.
   - Set `WIZSAT_SOLVER_PYTHON` to the path of PyPy:

```powershell
$env:WIZSAT_SOLVER_PYTHON = "C:\pypy\pypy.exe"; python -m sat_web      # Windows PowerShell
```

```bash
WIZSAT_SOLVER_PYTHON=/opt/pypy3/bin/pypy3 python -m sat_web             # Linux, macOS
```

This setting tells the server only where PyPy is. Each job chooses its
interpreter. A job whose request says `"interpreter": "pypy"` starts every
solve and benchmark run in a child process of PyPy. The default is
`"python"` (see the [API](docs/guide/api.md)). `GET /api/catalog` tells
whether the server found PyPy. On Windows, each run pays about 0.3 s to
start the PyPy child process
([measured](docs/guide/performance.md#the-solver-child-process)), so a
benchmark of many tiny cases gets slower, not faster. The job
detail and the CSV name the interpreter that ran the solvers (`PyPy 7.3.x`).
So each result records what produced it. For the numbers, the warm-up effect
and what to report, see
[Solver performance](docs/guide/performance.md#running-the-solvers-under-pypy)
and [Benchmarking](docs/guide/benchmarking.md#checklist-for-report-quality-experiments).

## Using the app

This is a short tour. The [user guide](docs/guide/user-guide.md) has the
details.

1. **Solve**: Pick a problem and fill in the form. A live preview shows the
   graph, board or clauses and the CNF size. Choose a solver and press
   **Solve**. **Encode only** builds the CNF without solving it, so you can
   download the `.cnf` file.
2. **Benchmarks**: Start from a preset or from a blank form. Each field that
   you can sweep accepts a list or a range: `10, 20, 30`, `1..30`,
   `3..6:0.25`. The plan panel shows how many cases and solver runs you are
   about to start.
3. **Jobs**: This page lists every solve, encoding and benchmark. Each line
   shows the status and the duration, and links back to the result.
4. **Learn**: This page has interactive visualisations of DPLL, CDCL and
   WalkSAT. They are also online:
   [DPLL](https://aziyck.github.io/SATsolver/docs/visualisations/dpll/),
   [CDCL](https://aziyck.github.io/SATsolver/docs/visualisations/cdcl/),
   [WalkSAT](https://aziyck.github.io/SATsolver/docs/visualisations/walksat/).
   The page "How WizSAT runs" is part of the app (on the Learn page, or at
   `/processes/`). It maps the processes and threads behind a solve and plays
   them step by step.

## Development

Run the Python server with auto-reload in one terminal. Run the Vite dev
server, which hot-reloads the UI, in another terminal:

```bash
python -m sat_web --dev --no-browser     # API on http://127.0.0.1:8000
cd frontend
npm install
npm run dev                              # UI on http://localhost:5173, proxies /api to :8000
```

### Tests

```bash
# Python: lint, type check, then core, encoders, solvers, and the web API
python -m pip install -r requirements-dev.txt   # FastAPI, httpx, mypy, ruff and python-sat
python -m ruff check .
python -m mypy
python scripts/run_tests.py                     # parallel test run; or: python -m unittest discover -s tests

# Frontend: type check, lint, unit tests, production build
cd frontend
npm run typecheck
npm run lint
npm test
npm run build

# End to end: drives the real server in Chromium (build first)
npx playwright install chromium          # once
npm run test:e2e
```

The end-to-end tests start `python -m sat_web` themselves, with a temporary
data directory. If your interpreter has a name other than `python`, set
`WIZSAT_PYTHON`.

When FastAPI is not installed, the web API tests skip themselves, and a
skipped test looks like a pass. To make a missing dependency fail the tests,
set `WIZSAT_REQUIRE_API_TESTS=1`. CI does this:

```bash
WIZSAT_REQUIRE_API_TESTS=1 python -m unittest discover -s tests     # Linux, macOS
$env:WIZSAT_REQUIRE_API_TESTS = "1"; python -m unittest discover -s tests   # Windows PowerShell
```

On Linux and macOS, the tests end with a warning such as `resource_tracker:
There appear to be 11 leaked semaphore objects to clean up at shutdown`. This
warning is expected. One test kills a job process on purpose, as the force
stop of the server does. When the tests end, Python deletes what that process
left behind (`test_a_job_process_that_is_killed_leaves_no_child_behind` in
`tests/test_api.py`).

CI also checks the solvers under PyPy. To run the same two checks locally on
Linux or macOS, use the path of your PyPy:

```bash
/opt/pypy3/bin/pypy3 -m unittest discover -s tests -p test_solver_agreement.py
WIZSAT_REQUIRE_API_TESTS=1 WIZSAT_TEST_SOLVER_PYTHON=/opt/pypy3/bin/pypy3 \
  python -m unittest discover -s tests -p test_api.py -k through_the_child
```

`WIZSAT_TEST_SOLVER_PYTHON` sets the interpreter for the API test that runs
jobs with the solvers in a child process. Without it, that test uses the
interpreter that runs the tests.

To check every solver quickly from the command line, without a server, run:

```bash
python scripts/benchmark_cdcl.py
```

### GitHub workflows

The "Pull request check" workflow fails a pull request that changes the UI
without before and after screenshots (or a line `No visible change: <reason>`
in the `## Screenshots` section), whose title leaves out the issue's ID, or
that holds a closing word before an issue reference (`#N`, `owner/repo#N` or
an issue URL) outside a `Fixes #N` line, in its body or in a commit message:
GitHub closes that issue on merge.
The top of `scripts/check_pull_request.py` gives the rules. The "Pull request conflicts" workflow comments
on an open pull request that a push to `main` made unmergeable, so a session
that watches it wakes. The "Expire claims" workflow frees an item whose session
stopped working on it.

Besides CI, two workflows run Claude Code. They use the repository secret
`CLAUDE_CODE_OAUTH_TOKEN`, which `claude setup-token` makes. A fork needs its
own secret. "Plan issues" makes the issues of a plan when its design doc
reaches `main`. It also needs a deploy key
([how](docs/guide/github.md#the-rules-of-main)). "Claude Code" answers an `@claude` mention from a user with
write access. [GitHub](docs/guide/github.md) describes every workflow.

## Project layout

```text
sat_web/        FastAPI server: REST API, WebSocket events, job manager, launcher
sat_core/       parameter schema, solver registry, benchmark engine, presets,
                DIMACS, verification, job runner
problems/       one module per problem: parameters, CNF encoding, decoding, checks
solvers/        DPLL, CDCL and WalkSAT/ProbSAT implementations
frontend/       React + TypeScript web interface (Vite, Mantine, ECharts, Cytoscape)
tests/          Python unit and API tests (standard-library unittest)
docs/           guides, algorithm notes, interactive visualisations, report material
scripts/        command-line helpers
input/examples/ small DIMACS examples
assets/         logo and problem pictures
legacy/         the original Tkinter app and Romanian documents, kept for reference
```

## Documentation

| Document | What it covers |
|---|---|
| [User guide](docs/guide/user-guide.md) | every page of the app, input formats, reading results |
| [Benchmarking](docs/guide/benchmarking.md) | sweeps, limit rules, presets, parallel runs, CSV columns, fair comparisons |
| [Solver performance](docs/guide/performance.md) | how fast the solvers are, what made them faster, how to measure |
| [Architecture](docs/guide/architecture.md) | the parts, the layers, where each rule lives, job statuses, the database |
| [How it works](docs/guide/how-it-works.md) | the long explanation: one solve step by step, processes, locks, live events, serving, safety |
| [HTTP API](docs/guide/api.md) | endpoints and WebSocket messages |
| [Adding a problem or solver](docs/guide/adding-a-problem.md) | step-by-step extension guide |
| [GitHub](docs/guide/github.md) | what each workflow does, and the `gh` calls that work from a cloud session |
| [Encodings](docs/algorithms/encodings.md) | how each problem becomes CNF, with sizes |
| [DPLL](docs/algorithms/dpll.md), [CDCL](docs/algorithms/cdcl.md), [WalkSAT](docs/algorithms/walksat.md) | the solver algorithms |
| [CNF features](docs/algorithms/cnf-features.md) | the CNF hash and every structural measure of a formula |
| [Report material](docs/report/README.md) | English, updated versions of the thesis documents |
| [AGENTS.md](AGENTS.md) | conventions for contributors and coding agents |
| [GLOSSARY.md](GLOSSARY.md) | what the project's words mean (case, run, row, glue clause, ...) |
| [Work queue](docs/plans/README.md) | open findings and planned features, in order, and how items are claimed and closed |
| [Decisions](docs/adr/README.md) | architecture decision records |

## Legacy

The archive [`legacy/`](legacy/README.md) keeps the original Tkinter desktop
app (with its own copy of the backend and tests), the early console scripts
and the Romanian thesis documents. The web app does not use them. The archive
is frozen: nobody edits or tests it any more, so its code may stop running
([ADR 0003](docs/adr/0003-legacy-is-a-frozen-archive.md)).
