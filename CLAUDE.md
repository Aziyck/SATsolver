@AGENTS.md

## Notes for Claude Code

- Subfolder `AGENTS.md` files load automatically through each folder's
  `CLAUDE.md` when you read a file there.
- In a Claude Code cloud session, work on the branch the session was given, and
  subscribe to the pull request with `subscribe_pr_activity` right after you
  open it, without asking, and fix failing CI.
- Before a larger change, read the one section of a guide that covers it. The
  guides are long (`how-it-works.md` is about 20,000 tokens), so find the
  section first:
  - server and jobs: `sed -n '/^## Where to read more/,$p' docs/guide/architecture.md`
    prints a short table from question to section;
  - any guide: `grep -n '^##' <guide>` lists its sections with their lines.
    Read from that line to the next heading (`offset` and `limit` of Read).
- Python API tests start real worker processes; they need
  `pip install -r requirements-dev.txt` and take a few seconds.
- Cloud sessions get their dependencies from `.claude/hooks/session-start.sh`
  (pip packages, `frontend/node_modules`, `WIZSAT_REQUIRE_API_TESTS=1`, and
  PyPy 3.10 as `pypy3`). If a check fails because a package is missing, run
  that script instead of working around the missing package.
- The hook downloads PyPy from `downloads.python.org`, which the cloud
  environment must allow; when it cannot, it warns and the PyPy checks run
  only in CI. To run CI's PyPy checks in the session:
  `pypy3 -m unittest discover -s tests -p test_solver_agreement.py`, and the
  API test of the "Solvers under PyPy" job in `.github/workflows/ci.yml`
  with `WIZSAT_TEST_SOLVER_PYTHON=$(command -v pypy3)`. Run that job's
  PyPy check first: with no `pypy3`, the variable is empty and the API test
  passes on CPython without PyPy.
- A Stop hook, `.claude/hooks/stop-checks.py`, runs `ruff` and
  `tests/test_layers.py` at the end of a turn. It runs them only when a Python
  file outside `legacy/` differs from the merge base with `origin/main`. A
  failure sends the turn back once. The full test run of "Before you finish"
  is still yours.
- When you start the server in the background, pass `--no-browser`, and
  `--strict-port` if something else will connect to a fixed port. Stop it by
  PID. Do not `pkill -f` a pattern that also appears in your own command line.
- A fresh `WIZSAT_DATA_DIR` (a temp folder) keeps experiments out of the
  user's `output/wizsat.db`.
- The scratchpad folder exists only after the Write tool has written into it.
  Run `mkdir -p` on it before a Bash command redirects there (`> "$S/out.txt"`),
  or a background run never starts.
- The frontend build is what `python -m sat_web` serves. After changing
  `frontend/src`, rebuild (`npm run build`) before testing through the
  Python server, or use `npm run dev`.
- Playwright is pinned in `frontend/package.json`, and each Playwright version
  runs only its own Chromium build. After changing the pin, run
  `npx playwright install chromium` (the session hook does it in cloud
  sessions; the cloud environment must allow the host `cdn.playwright.dev`,
  or the hook warns and the install is retried next session); the pin stays
  at a version whose Chromium installs on the CI's `ubuntu-latest`.
- The scratchpad is gone when the session ends. When a script that you wrote
  there would help a later session, name it in the report to the owner: what
  it does, and where in the repository it would live. The owner decides
  whether to keep it.
- Run `python`, not `python3`: in Git Bash on Windows `python3` can be WSL's
  Python, which sees the repository as `/mnt/e/...` and fails on Windows paths.
- Line endings: git stores LF and converts on checkout (`.gitattributes`), and
  Edit keeps a file's own endings. Edit files with Edit; a CRLF rule from a
  parent folder's `CLAUDE.md` does not apply here.
- GitHub from a cloud session: only REST works (`gh api`). `gh issue`, `gh pr`
  and every other GraphQL call is refused. The skills give the calls they
  need; the rest are in [`docs/guide/github.md`](docs/guide/github.md).
- What a session posts on GitHub shows under the owner's account. So every
  comment and review reply starts with `**Claude:** `, and ends with the footer
  when the session's instructions give one.
- In a cloud session, every commit message ends with the line
  `Claude-Session: https://claude.ai/code/session_<id>`, with the ID that the
  session's instructions give. `/retro` finds the session through it. It is
  the only attribution line: leave out `Co-Authored-By` and "Generated with
  Claude Code", in commits and in pull requests.

## Difficulty and models

Every item carries a difficulty (`docs/plans/README.md` defines the levels
and the hard triggers). This table maps it to a model. The model gate in
`.claude/skills/do-item/SKILL.md` names the build models, and the `model:`
line of `.claude/agents/reviewer.md` sets the review model: change them
together.

| Difficulty | Built by | Review before the item is closed |
|---|---|---|
| easy | Sonnet, high effort | the checks in "Before you finish" |
| medium | Sonnet, high effort | plus the `reviewer` agent at level `medium` (Opus, fresh context); fix what it confirms |
| hard | Opus, high effort | plus the mutant run of `/do-item` step 5, then the `reviewer` agent at level `high`; for solver items, unchanged conflict counts and timings |

- `/do-item` runs on the session's model, and the owner sets the model and the
  effort. Its model gate re-rates the item against the hard triggers, and
  asks the owner to switch when the model is below the item's level
  ([ADR 0028](docs/adr/0028-one-item-skill-the-owner-switches-the-model.md)).
  Skills carry no `model:` or `effort:` line: it holds for one turn only, and
  the app keeps showing the session's model.
- The review always goes through `.claude/agents/reviewer.md`, whose `model:`
  line holds on every run: a fresh context that did not watch the change being
  built.
- Outside the skills, if the session's model is below the item's level, say
  so before starting and let the owner choose: switch model, or proceed and
  dispatch `reviewer` for the review.
- When the owner asks for a second review of an Antigravity UI pull request,
  only report. Antigravity fixes.

## Subagents

- Implement in the main session, one item at a time. A subagent starts with
  no context and re-reads the codebase, so parallel implementers multiply the
  token cost without making a one-item change faster.
- Use a subagent for read-only research, for the long wait described below,
  for the review of a medium or hard item (`reviewer`), or when the
  owner asks for one. One at a time unless the owner asks for more. The closing
  text is written in the session, with the `write-pr` skill.

## Long-running work

Benchmarks, `scripts/solver_timings.py`, local-search runs on UNSAT
formulas, the e2e suite and waiting for CI take minutes. Don't block on them:

- Waiting only: run the command with Bash `run_in_background` (or an
  `until` loop that exits when the condition holds). It costs nothing while
  it waits, and you are notified when it ends.
- A background command is killed after 2 hours at most. Start a longer run of
  `scripts/compare_solvers.py` with `timeout -s INT 6600 python ...` and Bash
  `timeout: 7100000`: it stops cleanly after 1 h 50 min (exit code 124). The
  same command continues with the first run that is missing.
- Waiting plus judgment (read the output, rerun a failure once, summarise a
  large table): hand it to a background subagent on a cheaper model. Give it
  the exact command, the data dir and the port, and ask for a short report
  (statuses and times per case, failures with their message), not the raw
  log. Keep working on something else meanwhile.
- Timings you will report must run alone: builds, test suites or a second
  benchmark running at the same time make them noisy. Run them as the only
  heavy job, with `workers` at 1.
