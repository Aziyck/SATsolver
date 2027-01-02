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

python -m pip install -r requirements-dev.txt   # FastAPI, httpx (API tests), mypy, ruff, python-sat (the reference solvers)
python -m ruff check .                   # lint (settings in pyproject.toml)
python -m mypy                           # check the types of the annotated functions (settings in pyproject.toml)
python -m unittest discover -s tests     # Python tests
python scripts/benchmark_cdcl.py         # smoke-run every solver
python scripts/solver_timings.py         # time the solvers on a fixed set (docs/guide/performance.md)
python scripts/compare_solvers.py --download   # fetch the SATLIB files of the comparison set (scripts/comparison_set.py)
python scripts/compare_solvers.py --pilot      # time ten formulas of each family of the comparison set, and other sizes (limit 10 minutes a run, hours in all), estimate the full run and propose sizes and numbers of formulas, into output/comparison/pilot.jsonl and pilot.md; run alone
python scripts/compare_solvers.py              # the full run on the comparison set: CDCL with its new techniques off and on, and WalkSAT and ProbSAT (all on this CPython and on PyPy), and the reference solvers MiniSat and CaDiCaL, and DPLL with CDCL on the small set, each formula also after CaDiCaL simplified it, three passes (limit 120 seconds a run, several nights), into output/comparison/full.jsonl; after a stop, the same command continues; run alone
python scripts/compare_solvers.py --one-each   # the full run on one formula of each family, into output/comparison/one-each.jsonl: can the whole table be made?
python scripts/compare_solvers.py --tables <result file>   # Markdown tables of such a run: main, memory and time to simplify, and DPLL apart; runs no solver
python scripts/compare_solvers.py --option <name>  # pass mark run of one CDCL option (target_phases, minimise_learned, bump_reasons): on against off, pass or fail (hours), into output/comparison/<name>.jsonl and <name>.md; it stops early with FAIL when a CPython check leaves no gain (--run-all runs the rest); after a stop, the same command continues; run alone
python scripts/compare_solvers.py --option <name> --screen    # filter before a mark run: conflicts on against off, on PyPy, 4 runs at a time (--workers), no file; it may only reject a clear failure, never passes; run alone
python scripts/compare_solvers.py --simplify <solver>  # pass mark run of the simplify settings for cdcl, dpll, walksat or probsat: each against Off, and the defaults that the marks give (hours), into output/comparison/simplify-<solver>.jsonl and .md; --progress works here too; after a stop, the same command continues; run alone
python scripts/compare_solvers.py --option <name> --progress  # print the report of a pass mark run from the rows done so far, without taking the lock or changing any file
python scripts/child_cost.py [PYTHON]    # what the solver child process costs per run
python scripts/screenshots.py --help     # before and after screenshots for a pull request
python scripts/compact_db.py             # shrink output/wizsat.db after deleting jobs (server stopped)
WIZSAT_SOLVER_PYTHON=<pypy>              # tell the server and scripts/compare_solvers.py where PyPy is; a job runs on it with "interpreter": "pypy" (README)
python scripts/mutation_sample.py [--since <commit>] [--quick] [--part K/N] [--workers N] <file.py ...>  # do the tests catch small bugs? A sample of each whole file; with --since, every place in the lines changed since the commit; --quick does not rerun a survivor on the whole suite; --part splits a long run; --workers tests N mutants at the same time (up to about 2 minutes a mutant with one worker; run alone)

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

`solvers/` holds the SAT solvers, `problems/` one module per NP problem,
`sat_core/` the shared engine, `sat_web/` the server, `frontend/` the UI,
`tests/` the unittest suites and `docs/` the guides. To find the file for
something, read the [file map](docs/guide/architecture.md#file-map).

## Rules by area

The rules for one part of the code live in that folder's `AGENTS.md`. Read it
before changing code in that folder if your agent has not loaded it.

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
[`ISSUE-FORMAT.md`](.claude/skills/to-issues/ISSUE-FORMAT.md). Use `/do-item`.
`docs/reviews/` is a closed archive.

- **Test first.** Turn the item's "done when" into a failing test before
  changing code.
- **Stop at `needs-decision`** and at anything the item does not settle that
  the owner would want a say in; ask instead of choosing silently.
- **Claims.** Claim an item before you work on it, also outside the skills
  ([how](docs/plans/README.md#claims)). An item that another
  session claimed (`in progress` label) is not free: do not start it, and do
  not suggest it.
- **Branches.** A change that touches code, tests, CI or dependencies is made
  on a branch, one item or a few small related items per branch, and reaches
  `main` through a pull request so CI runs first. Open the pull request when
  the work is verified; merging is the owner's call. Documentation-only
  changes may go straight to `main`, except a new or changed design doc in
  `docs/plans/`, which goes through a pull request.
- **One thing per change.** A new problem noticed along the way becomes a new
  item when it clears the
  [filing bar](docs/plans/README.md#statuses-and-closing-an-item), not an extra
  edit. A related follow-up joins the pull request only after the owner's yes,
  as that section says. A place with the item's cause is part of the item.
- **Decisions** that are hard to reverse or were chosen over a real
  alternative get an ADR ([`docs/adr/`](docs/adr/README.md)).
- **Mistral Vibe** has no file of its own, so its rules are here. It takes
  only `difficulty: easy` items. They need no AI review, only the checks in
  "Before you finish". It starts every GitHub comment and review reply with
  `**Vibe:** `. When an item is re-rated higher, it stops and tells the owner.

## Which docs go with which code

The docs stay true: in the same change, correct each statement that your
change made wrong or incomplete, and describe what is new. The table says
where to look; search there for the names and the behaviour you changed. When
every statement is still true, the docs need no edit.

| You changed | Check |
|---|---|
| a solver (`solvers/`, `sat_core/solver_registry.py`) | `docs/algorithms/<solver>.md`; `docs/visualisations/<solver>/` (ProbSAT's is in `walksat/`) when the solver's search rules change; `docs/guide/performance.md` when speed or the search changed; solver options in `docs/guide/user-guide.md` |
| a problem or an encoding (`problems/`) | `docs/algorithms/encodings.md`; `docs/guide/user-guide.md` |
| how problems or solvers are added | `docs/guide/adding-a-problem.md` |
| benchmark engine, presets, CSV (`sat_core/benchmark.py`, `export.py`, `parallel.py`, `presets.py`) | `docs/guide/benchmarking.md` |
| the parameter schema (`sat_core/params.py`) | "The parameter schema" in `docs/guide/how-it-works.md`; "Parameter fields" in `docs/guide/adding-a-problem.md` |
| CNF features, DIMACS (`sat_core/cnf_features.py`, `dimacs.py`) | `docs/algorithms/cnf-features.md`; `docs/algorithms/encodings.md` |
| how an answer is checked (`sat_core/verify.py`, `answers.py`) | "Is the answer right?" in `docs/guide/architecture.md` |
| a source file added, renamed or removed | "File map" in `docs/guide/architecture.md` (`tests/test_file_map.py` checks the Python files, but finds no missing file of `problems/`) |
| server, jobs, storage, events (`sat_web/`, `sat_core/jobs.py`, `runtime.py`) | `docs/guide/architecture.md` when a part, layer, rule's home, status or database column changes; `docs/guide/how-it-works.md` for how it behaves; `docs/guide/api.md` for endpoints, JSON and events |
| a page or a component (`frontend/src/`) | `docs/guide/user-guide.md`; "Frontend" in `docs/guide/how-it-works.md` if the structure changed |
| launcher, settings, dependencies | `README.md`, this file |
| a GitHub workflow (`.github/workflows/`) | `docs/guide/github.md`; `README.md` ("GitHub workflows"); "Before you finish" here when a check is added or removed |
| the processes, threads, queues, pipes, flags, `Store` callers or `JobManager.lock` (`sat_web/manager.py`, `export_snapshot.py`, `store.py`, `sat_core/jobs.py`, `parallel.py`, `solver_process.py`, `runtime.py`) | `frontend/src/processes/` (`catalogue.ts` draws them, `scenarios.ts` animates them; `tests/test_visualisation_refs.py` catches a renamed function, not a changed order) |
| a rule that holds only in one folder | that folder's `AGENTS.md` |
| a term's meaning, or a new term | `GLOSSARY.md`; when a term is renamed, rename it in the open issues that use it (list them with the call in `docs/guide/github.md`) |
| the workflow | `docs/plans/README.md`, `docs/plans/CLOSING.md`, `GEMINI.md`, `CLAUDE.md` |
| the issue format or the labels | `.claude/skills/to-issues/ISSUE-FORMAT.md` and the labels' descriptions on GitHub |
| `docs/report/` | thesis material: edit only when the owner asks |
| `legacy/` | never (frozen archive, ADR 0003) |

## Before you finish

1. `python -m ruff check .` and `python -m mypy` are clean. mypy checks the
   code of the platform it runs on, so add `--platform win32` (or `linux`)
   when you change platform code. An ignore names its error code and has a
   comment with the reason: `# type: ignore[attr-defined]  # <reason>`.
2. Run the tests once, with a command that also lists the skips:
   `python scripts/run_tests.py` (on a machine where the parallel parts
   disturb each other, use the single command
   `python -m unittest discover -s tests -v 2>&1 | grep -E "\.\.\. skipped|^Ran|^OK|^FAILED"`;
   in PowerShell use `Select-String` with the same pattern). The
   run passes, and the API tests really run: no skip line names `test_api`
   for a missing dependency (`WIZSAT_REQUIRE_API_TESTS=1` enforces it). Do
   not run the suite again to find a skip.
   - A skip whose reason names an operating system other than the current one
     is expected, and so is the IPv6 skip on a machine without IPv6. Explain
     any other skip in the pull request.
   - A skip reason of an OS-specific test names the operating system, for
     example `"Linux reads /proc"`.
3. For solver, DIMACS or example changes: `python scripts/benchmark_cdcl.py`,
   and `python scripts/solver_timings.py` when speed may have changed.
4. For frontend changes: `npm run typecheck`, `npm run lint`, `npm test`,
   `npm run build`, and `npm run test:e2e` when a user flow changed.
5. The docs for the area are true (table above).
6. The pull request body starts with `Fixes #N` (a documentation-only
   change pushed straight to `main`: its commit body), and the commit
   subject names the issue (`A4 (#N): ...` or `#N: ...`).

State a result only from output you have just seen: "tests pass" means the
command ran in this session after the last edit.

CI runs the same checks on every pull request and every push to `main`.
[`docs/guide/github.md`](docs/guide/github.md) describes each GitHub workflow
and gives the `gh` calls that work in a cloud session. Read it when a workflow
fails or comments, before you open a pull request without the `write-pr`
skill, and before a `gh` call that no skill gives.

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
  its last change. Before writing or changing a skill, `AGENTS.md`, `GEMINI.md`
  or `CLAUDE.md`, read the `writing-for-agents` skill.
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
