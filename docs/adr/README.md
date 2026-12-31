# Architecture decision records

An ADR is a short note of one decision that shapes the project: what the
situation was, what was decided, and what follows from it. Its job is to stop
a settled question from being reopened by someone (a person or an agent) who
does not know why it was settled.

## Rules

- One decision per file, named `NNNN-short-title.md`, numbered from `0001`.
- An ADR is never edited after it is accepted, apart from its status line. A
  decision that changes gets a new ADR that says which one it replaces, and
  the old one's status becomes `Superseded by NNNN`.
- Write one when a decision is hard to reverse, was chosen over a real
  alternative, or would surprise a newcomer. Routine choices do not need one.
- A `Needs decision` item in a plan or review that turns out to be a big
  choice becomes an ADR when it is decided. When a plan is finished, its
  "Considered and rejected" section is the raw material for one.
- Decisions made before 2026-11 have no ADR. Their reasons are in `AGENTS.md`,
  the guides and the "Considered and rejected" sections of the plans; write an
  ADR for an old decision only when it is questioned.

## Template

```markdown
# NNNN. Title of the decision

- **Status:** Accepted (YYYY-MM-DD) | Superseded by NNNN
- **Decided by:** who

## Context

The situation and the forces at play, in a few sentences.

## Decision

What we do, stated as a rule.

## Alternatives considered

Each option that was set aside, with the reason.

## Consequences

What becomes easier, what becomes harder, what to watch.
```

## Index

| ADR | Decision |
|---|---|
| [0001](0001-agent-workflow.md) | Work is tracked as items in reviews and plans; code changes go through a branch and a pull request |
| [0002](0002-origin-and-host-checks.md) | The server accepts only local `Host` and `Origin` values, and needs no token |
| [0003](0003-legacy-is-a-frozen-archive.md) | `legacy/` is a frozen archive; its tests are not kept passing |
| [0004](0004-where-the-run-environment-is-read.md) | The server reads the machine once; each job reads its interpreter and git |
| [0005](0005-one-item-skill-model-by-difficulty.md) | One item skill, `/do-item`; the difficulty picks the model, and hard is set by triggers |
| [0006](0006-the-solver-child-ends-with-its-stdin.md) | The solver child ends when its stdin reaches its end; the parent keeps it open for the run |
| [0007](0007-each-job-chooses-its-interpreter.md) | Each solve or benchmark job chooses Python or PyPy; the server finds PyPy, the browser never names a path |
| [0008](0008-work-items-are-github-issues.md) | Work items are GitHub issues; plans are design docs reviewed in a pull request |
| [0009](0009-cnf-hash-is-sha256-of-canonical-dimacs.md) | The CNF hash is the SHA-256 of the canonical DIMACS text; nothing else is normalised |
| [0010](0010-an-export-is-a-job.md) | An extended export is a job of its own kind, working from a snapshot of the rows and their CNF feature entries |
| [0011](0011-cnf-features-are-stored-once-per-formula.md) | CNF features are stored once per formula in their own table, keyed by the CNF hash; rows carry only the hash |
| [0012](0012-the-process-visualiser-is-a-react-flow-page.md) | The process visualiser is a React Flow page in the frontend project, bundled and served by the Python server |
| [0013](0013-pasted-formulas-are-stored-in-the-job-folder.md) | A pasted or dropped formula is stored in its job's folder; the request keeps its name, length and file name |
| [0014](0014-an-encoding-is-an-option-of-its-problem.md) | An encoding is a parameter field of the problem that offers it; the default is the old encoding, and the encodings live in `problems/encoding.py` |
| [0015](0015-the-server-cleans-an-imported-manifest.md) | The server cleans the requests of an imported manifest and names what it dropped; the origin lives in the request as `imported_from` |
| [0016](0016-item-skills-start-from-the-skill-tool.md) | The item skills start from the Skill tool; their model gate stops when the running model is below the item's level |
| [0017](0017-one-server-per-data-folder.md) | One server per data folder: the server holds an operating system lock on `wizsat.lock` in the folder; a second start opens the holder's address |
| [0018](0018-the-solvers-stay-plain-python.md) | The solvers stay plain Python, written as closures: no compiler, no C extension; a speed change clears a bar measured on CPython |
| [0019](0019-a-repeat-keeps-its-instance.md) | A repeat keeps its instance; each run of a seeded solver gets a derived seed, recorded on the row; old rows with repeats are refused, not rebuilt |
| [0020](0020-a-tag-orders-its-benchmarks.md) | A benchmark can have one tag; at most one tagged benchmark runs at a time, and the tag is a column beside the request |
| [0021](0021-the-rows-reply-is-the-stored-text.md) | The rows of a benchmark go to the browser as the stored JSON text, in batches, and are not parsed |
| [0022](0022-a-large-seed-is-text-only-in-the-frontend.md) | A seed too large for a JavaScript number is text only in the frontend; the server sends the exact number and has no limit |
| [0023](0023-only-changed-parameters-count-in-a-derived-seed.md) | A derived solver seed counts the problem and only the case parameters that differ from their default; a loaded formula counts without its file name |
| [0024](0024-the-process-handling-is-our-own.md) | The process handling stays our own code on the standard library: Pebble, psutil and Celery do not replace the watchdog that ends orphans |
| [0025](0025-plan-headers-are-pushed-with-a-deploy-key.md) | Required checks guard `main`; the owner bypasses them, and a job without AI pushes plan headers with a deploy key |
| [0026](0026-the-query-cache-owns-the-in-flight-event-stash.md) | The React Query cache decides when live events are stashed and merged into a reply; a query function only fetches |
| [0027](0027-the-server-alone-opens-the-database.md) | The server alone opens the database while it runs: SQLite's exclusive locking mode refuses every other program |
| [0028](0028-one-item-skill-the-owner-switches-the-model.md) | One item skill, `/do-item`, with no model pin; its gate asks the owner to switch the session's model |
| [0029](0029-the-skills-are-for-claude-code-only.md) | The skills are for Claude Code only; the Codex copies are removed |
| [0030](0030-a-clause-option-shares-its-field-name.md) | An option that adds or leaves out clauses is a field of its problem, and problems share its name when the values answer the same question |
| [0031](0031-reference-solvers-stay-in-a-script.md) | Reference solvers (CaDiCaL, MiniSat) run only in a script; the app does not list them, and PySAT is a development dependency |
| [0032](0032-simplifying-is-a-setting-of-the-solver.md) | Simplifying a formula is a setting of each solver; a row keeps the hash and the size of the original formula |
| [0033](0033-a-killed-launcher-takes-its-interpreter-along.md) | On Windows, the parent that kills a solver child also ends every process under the child; a job object does not reach them |
| [0034](0034-agent-neutral-workflow-with-thin-adapters.md) | Shared workflow docs and skills stay agent-neutral; `.agents/skills/` holds thin pointer shims and overrides only where runtimes differ (supersedes 0029) |
| [0035](0035-the-mistral-vibe-adapter.md) | Vibe loads `.agents/skills/` and `AGENTS.md` directly; `.vibe/hooks.toml` runs the shared `stop-checks.py` as a `post_agent` hook (refines 0034) |
