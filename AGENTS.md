# WizSAT: guide for contributors and coding agents

WizSAT is a local web app for encoding NP problems as CNF, solving them with
several SAT solvers, and benchmarking the solvers. A Python backend (FastAPI)
serves a React frontend. Everything runs on the user's machine.

The original Tkinter app and the Romanian thesis documents are archived in
`legacy/`, a frozen archive: read it for reference, and keep imports and
edits outside it. Its tests are not run and may no longer pass
([ADR 0003](docs/adr/0003-legacy-is-a-frozen-archive.md)).

Words such as *case*, *run*, *row*, *item* or *glue clause* have one meaning
each, pinned in [`GLOSSARY.md`](GLOSSARY.md). Use them that way.

## Commands

```bash
python -m sat_web                        # build the UI if stale, start, open the browser
python -m sat_web --dev --no-browser     # API with auto-reload on :8000
cd frontend && npm run dev               # UI with hot reload on :5173 (proxies /api)

python -m pip install -r requirements-dev.txt   # FastAPI, httpx (API tests), ruff
python -m ruff check .                   # lint (settings in pyproject.toml)
python -m unittest discover -s tests     # Python tests
python scripts/benchmark_cdcl.py         # smoke-run every solver
python scripts/solver_timings.py         # time the solvers on a fixed set (docs/guide/performance.md)
python scripts/child_cost.py [PYTHON]    # what the solver child process costs per run
python scripts/screenshots.py pair <issue> <what>=<path>...  # shoot main and HEAD, save the images, print the PR section (frontend/AGENTS.md)
python scripts/screenshots.py shoot main <dir> <path>...  # screenshots of one ref; "print <issue>" writes the PR section
python scripts/compact_db.py             # shrink output/wizsat.db after deleting jobs (server stopped)
WIZSAT_SOLVER_PYTHON=<pypy>              # tell the server where PyPy is; a job runs on it with "interpreter": "pypy" (README)
python scripts/mutation_sample.py <file.py ...>  # do the tests catch small bugs? (minutes; run alone)

cd frontend
npm run typecheck                        # tsc
npm run lint                             # ESLint: React hook rules
npm test                                 # vitest unit tests
npm run build                            # production build into frontend/dist
npm run test:e2e                         # Playwright against the real server (build first)
```

`tests/test_api.py` skips itself when FastAPI is missing, and a skip looks
like a pass. Set `WIZSAT_REQUIRE_API_TESTS=1` (CI and cloud sessions do) so a
missing dependency fails the run instead.

The e2e tests start `python -m sat_web --skip-build --strict-port --port 8799`
with a temporary `WIZSAT_DATA_DIR`. Set `WIZSAT_PYTHON` to pick the interpreter.
On POSIX, the API suite also sends SIGINT to a real launcher subprocess with
an idle WebSocket to verify clean shutdown.

## Layout

```text
problems/        one module per problem, each a registered ProblemSpec
  base.py          ProblemSpec, register_problem, MAX_CLAUSES, RESULT_VIEWS
  encoding.py      variable numbering helpers (sudoku_var, readable_pair_var, ...)
  graph.py         shared graph fields (gnp/gnm/gnd/manual + seed) and GraphProblemSpec
solvers/         dpll.py (iterative), cdcl.py, walksat.py (WalkSAT and ProbSAT)
sat_core/
  params.py        ParamField schema: parsing, validation, sweeps ("1..30", "0.1..0.5:0.1")
  models.py        ProblemInstance, SolveResult, BenchmarkRow, STATUS_* constants
  solver_registry.py  SolverSpec registry and run_solver()
  benchmark.py     request parsing, plan expansion, limit rules, run_benchmark/run_case
  export.py        CSV export of benchmark rows (rows_to_csv, one format for all problems)
  parallel.py      opt-in process pool for benchmarks ("workers" > 1), parent watchdog
  presets.py       benchmark presets (plain request dicts)
  jobs.py          job bodies run in worker processes (solve, generate, benchmark)
  runtime.py       RunEvent protocol, RunToken (cancel / skip / timeout)
  dimacs.py        DIMACS parser and writer (with line-numbered errors), canonical_dimacs (the CNF hash's text)
  cnf_features.py  CNF_FEATURE_SPECS (the catalogue) and cnf_features(): hash and structural measures of a formula
  solver_process.py  one solver run in a child process (JSON over pipes), used by a job that runs on PyPy ("interpreter": "pypy")
  solver_protocol.py the child protocol as pure code: message shapes, parse_line
  verify.py        check a model against the clauses
  answers.py       judge_answer: the one rule for "verified" (model, decode, problem check)
  seeds.py         deterministic seeding helpers
sat_web/
  api.py           FastAPI app factory, REST endpoints, WebSocket, static files
  lifecycle.py     next_status(): the job status rule, pure (the manager's only source of job.status)
  manager.py       JobManager: worker processes, queue, event fan-out, persistence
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

## Rules by area

The rules for one part of the code live in that folder's `AGENTS.md`. Claude
Code loads it (through the folder's `CLAUDE.md`) when it reads a file there;
if it is not in your context, read it before changing code in that folder.

| Working in | Read |
|---|---|
| `solvers/` | [`solvers/AGENTS.md`](solvers/AGENTS.md): signatures, hot loops, stats |
| `problems/` | [`problems/AGENTS.md`](problems/AGENTS.md): encoders, variable numbering |
| `sat_core/` | [`sat_core/AGENTS.md`](sat_core/AGENTS.md): benchmark invariants, workers |
| `sat_web/` | [`sat_web/AGENTS.md`](sat_web/AGENTS.md): processes, locks, security |
| `frontend/` | [`frontend/AGENTS.md`](frontend/AGENTS.md): data flow, types, charts |

How a request flows from the form to the solver and back:
[architecture](docs/guide/architecture.md#the-big-picture) and
[How it works](docs/guide/how-it-works.md#one-solve-start-to-finish).

Rules that hold everywhere:

- **Layers.** Code imports only what is below it
  ([architecture](docs/guide/architecture.md#layers));
  `tests/test_layers.py` checks it.
- **Parameters.** A `ParamField` (`sat_core/params.py`) is the single
  description of a parameter; forms, validation, sweeps, CSV columns and
  reset buttons all come from it. The frontend never hard-codes a field:
  change it in Python
  ([options](docs/guide/adding-a-problem.md#parameter-fields)).
- **Stopping.** Every long operation checks `stop_requested(token)`
  regularly, so cancel, skip and timeouts work.
- **Statuses.** A run's status is one of the seven in
  [`GLOSSARY.md`](GLOSSARY.md). `run_solver` never raises for solver
  failures (`ERROR` carries the message). `UNKNOWN` is never `UNSAT`: keep
  them apart in code, tables and charts.

## Working on items

Open work is a queue of **items**, each a GitHub issue: `type: fix` for a
finding, `type: feature` for a task of a plan (a design doc in
`docs/plans/`). Read [`docs/plans/README.md`](docs/plans/README.md) before
taking one: it gives the order of work, the difficulty levels and how to
close an item; the issue format is in
[`ISSUE-FORMAT.md`](.claude/skills/to-issues/ISSUE-FORMAT.md). Use `/do-item`
in Claude Code or [$do-item in Codex](docs/plans/README.md#working-in-codex).
`docs/reviews/` is a closed archive.

- **Test first.** Turn the item's "done when" into a failing test before
  changing code.
- **Stop at `needs-decision`** and at anything the item does not settle that
  the owner would want a say in; ask instead of choosing silently.
- **Branches.** A change that touches code, tests, CI or dependencies is made
  on a branch (in a Claude Code cloud session: the branch the session was
  given), one item or a few small related items per branch, and reaches
  `main` through a pull request so CI runs first. Open the pull request when
  the work is verified; merging is the owner's call. In a cloud session,
  subscribe to the pull request with `subscribe_pr_activity` right after you
  open it, without asking, and fix failing CI. Documentation-only
  changes may go straight to `main`, except a new or changed design doc in
  `docs/plans/`, which goes through a pull request.
- **One thing per change.** A new problem noticed along the way becomes a new
  item, not an extra edit.
- **Decisions** that are hard to reverse or were chosen over a real
  alternative get an ADR ([`docs/adr/`](docs/adr/README.md)).

## Which docs go with which code

Update the docs of the area you changed, in the same change. Nothing else
needs a routine edit.

| You changed | Update |
|---|---|
| a solver (`solvers/`, `sat_core/solver_registry.py`) | `docs/algorithms/<solver>.md`; `docs/guide/performance.md` when speed or the search changed; solver options in `docs/guide/user-guide.md` |
| a problem or an encoding (`problems/`) | `docs/algorithms/encodings.md`; `docs/guide/user-guide.md` |
| how problems or solvers are added | `docs/guide/adding-a-problem.md` |
| benchmark engine, presets, CSV (`sat_core/benchmark.py`, `export.py`, `parallel.py`, `presets.py`) | `docs/guide/benchmarking.md` |
| server, jobs, storage, events (`sat_web/`, `sat_core/jobs.py`, `runtime.py`) | `docs/guide/architecture.md` when a part, layer, rule's home, status or database column changes; `docs/guide/how-it-works.md` for how it behaves; `docs/guide/api.md` for endpoints, JSON and events |
| a page or a component (`frontend/src/`) | `docs/guide/user-guide.md`; "Frontend" in `docs/guide/how-it-works.md` if the structure changed |
| launcher, settings, dependencies, CI | `README.md`, this file |
| the processes, threads, queues, pipes, flags, `Store` callers or `JobManager.lock` (`sat_web/manager.py`, `store.py`, `sat_core/jobs.py`, `parallel.py`, `solver_process.py`, `runtime.py`) | `frontend/src/processes/` (`catalogue.ts` draws them, `scenarios.ts` animates them; `tests/test_visualisation_refs.py` catches a renamed function, not a changed order) |
| a rule that holds only in one folder | that folder's `AGENTS.md` |
| a term's meaning, or a new term | `GLOSSARY.md`; when a term is renamed, rename it in the open issues that use it (search them with the REST call in `CLAUDE.md`) |
| the workflow | `docs/plans/README.md` |
| the issue format or the labels | `.claude/skills/to-issues/ISSUE-FORMAT.md` and the labels' descriptions on GitHub |
| `docs/report/` | thesis material: edit only when the owner asks |
| `legacy/` | never (frozen archive, ADR 0003) |

## Before you finish

1. `python -m ruff check .` is clean.
2. Run the tests once, with a command that also lists the skips:
   `python -m unittest discover -s tests -v 2>&1 | grep -E "\.\.\. skipped|^Ran|^OK|^FAILED"`
   (Git Bash; in PowerShell use `Select-String` with the same pattern). The
   run passes, and the API tests really run: no skip line names `test_api`
   for a missing dependency (`WIZSAT_REQUIRE_API_TESTS=1` enforces it). Do
   not run the suite again to find a skip.
   - A skip whose reason names an operating system other than the current one
     is expected. Explain any other skip in the pull request.
   - A skip reason of an OS-specific test names the operating system, for
     example `"Linux reads /proc"`.
3. For solver, DIMACS or example changes: `python scripts/benchmark_cdcl.py`,
   and `python scripts/solver_timings.py` when speed may have changed.
4. For frontend changes: `npm run typecheck`, `npm run lint`, `npm test`,
   `npm run build`, and `npm run test:e2e` when a user flow changed.
5. The docs for the area are updated (table above).
6. The pull request body starts with `Fixes #N` (a documentation-only
   change pushed straight to `main`: its commit body), and the commit
   subject names the issue (`A4 (#N): ...` or `#N: ...`), as
   `docs/plans/README.md` describes.

State a result only from output you have just seen: "tests pass" means the
command ran in this session after the last edit.

CI (`.github/workflows/ci.yml`) runs the same checks on every push to `main`
and on pull requests: lint and Python tests on Ubuntu (3.10, 3.13) and Windows
(3.12); the solver agreement tests under PyPy 3.10 and one API test with
the solvers in a PyPy child (`WIZSAT_TEST_SOLVER_PYTHON`); the frontend
checks, then the end-to-end tests.

The "Pull request check" workflow (`.github/workflows/pr-check.yml`) runs
`scripts/check_pull_request.py` on every pull request. A diff changes what a
user sees when it changes a non-test `.tsx` or `.css` file under
`frontend/src/`, or a non-test file under `frontend/src/processes/`. Then the
check needs a `## Screenshots` section with a Before and an After image, or
the line `No visible change: <reason>` with a reason (the check prints it). The
check also needs the title `<ID> (#N): ...` when the issue title starts with
an ID.

The "Pull request conflicts" workflow (`.github/workflows/pr-conflicts.yml`)
runs `scripts/conflicting_pull_requests.py` on every push to `main`. GitHub
sends no event when a pull request becomes unmergeable. So the script comments
on each open pull request into `main` whose `mergeable` is `false`, once for
each branch head. The comment reaches a subscribed session as a pull request event, and
the close step of `do-item` says what to do with it.

Two more workflows run Claude Code with the `CLAUDE_CODE_OAUTH_TOKEN`
secret. "Plan issues" (`.github/workflows/plan-issues.yml`) runs on a push
to `main` that changes `docs/plans/*.md`: when
`scripts/plans_without_issues.py` names a plan whose header says
`Issues: none yet`, it starts itself again as a manual run (the action
refuses the push event), and that run calls the `to-issues` skill on each
plan, which creates the issues and commits the header change; otherwise it
stops before Claude starts. "Run workflow" in the Actions tab starts the
same manual run. "Claude Code" (`.github/workflows/claude.yml`) answers an `@claude`
mention in an issue or pull request from a user with write access.

## Conventions

- **Writing style.** Docs, code comments, commit bodies, pull requests and
  UI text follow Simplified Technical English (ASD-STE100), loosely:
  - Full sentences, with their articles.
  - Procedures: one instruction per sentence, imperative, at most 20 words.
    Descriptions: at most 25 words per sentence, one topic per paragraph.
  - Active voice: the sentence names what does the action.
  - One word for one thing, also for terms outside `GLOSSARY.md`.
  - Noun stacks of at most three words.
  - Commit subjects and pull request titles stay short titles.
- Commit messages and pull requests are read later without the session's
  context: each claim names its file, test or term instead of leaning on
  the session.
- Replies, progress updates and reports to the owner: plain full sentences
  for a **cold reader**, someone who saw none of the session. Lead with what
  the owner will notice (on a page, in a number, in a job's status) and why
  it matters; a function or file name comes last, as where to change it.
  Give each term the owner has not met a few plain words. State the current
  fact on its own; a value or option comes in only when the owner saw it.
- **Skills.** A new skill must replace an existing one, or do a job already
  done by hand three times. A skill is refined only after three uses since
  its last change. Before writing or changing a skill, `AGENTS.md` or
  `CLAUDE.md`, read the `writing-for-agents` skill.
- Python 3.10+, standard library `unittest`, solvers pure Python. When a
  dependency (dev or runtime) would much simplify or fix a problem, say so and
  let the owner decide; a runtime one still needs a good reason.
- Use ASCII in Python source and docs. The UI may use typographic symbols
  where it helps (for example `µs`).
- Comments explain why, especially around SAT and CDCL logic.
- Never commit `__pycache__/`, `output/`, `input/generated/`,
  `frontend/node_modules/`, `frontend/dist/` or test reports (`.gitignore`
  covers them).
- Small stable examples live in `input/examples/`; tests and
  `scripts/benchmark_cdcl.py` use `input/examples/sudoku_4x4.cnf` and
  `input/examples/graph_coloring/gc_n10_p10_k2.cnf`.
