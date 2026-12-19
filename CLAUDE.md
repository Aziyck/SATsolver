@AGENTS.md

## Notes for Claude Code

- Read the relevant guide before larger changes: `docs/guide/architecture.md`
  and `docs/guide/how-it-works.md` for server or job changes,
  `docs/guide/adding-a-problem.md` for new problems or solvers,
  `docs/guide/benchmarking.md` for the benchmark engine.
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
- To check a UI change by eye: start the server on a temp data dir, create
  jobs with `curl -X POST localhost:<port>/api/jobs` (same body as the UI),
  and take the screenshots with `frontend/e2e/screenshot.mjs`
  (`frontend/AGENTS.md`). A flow that needs clicks first starts from a copy
  of `screenshot.mjs`, which imports the pinned Playwright. For a pull
  request, `scripts/screenshots.py pair` shoots `main` and `HEAD` in one
  command, saves and commits the images and prints the `## Screenshots`
  section; `--setup <file.json>` makes the data a page needs (a finished
  benchmark: `scripts/screenshot_setups/finished_benchmark.json`) and
  `--script <file.mjs>` runs a click script (`frontend/AGENTS.md`). A change
  that is truly not visible writes `No visible change: <reason>` in the
  section instead of images. Mantine's SegmentedControl
  and Switch hide their inputs: click `label[for$="-<value>"]`, or the
  switch role with `{ force: true }`.
- A push to `main` starts three workflows: "CI" (the tests), "pages build
  and deployment" and "Pull request conflicts" (`AGENTS.md`). Check "CI". A push that changes `docs/plans/*.md` also
  starts "Plan issues", which makes the issues of an accepted plan
  (`AGENTS.md`, after "Before you finish").
- Run `python`, not `python3`: in Git Bash on Windows `python3` can be WSL's
  Python, which sees the repository as `/mnt/e/...` and fails on Windows paths.
- Line endings: git stores LF and converts on checkout (`.gitattributes`), and
  Edit keeps a file's own endings. Edit files with Edit; a CRLF rule from a
  parent folder's `CLAUDE.md` does not apply here.
- GitHub issues from a cloud session (tested 2026-11-30, MIG-4; the session
  needs no setup in `.claude/hooks/session-start.sh`):
  - `gh` is installed and its REST calls (`gh api`) work with the session's
    own access. `gh auth status` calls the token invalid; ignore it.
  - GraphQL is refused (HTTP 403), so `gh issue ...`, `gh pr ...` (also
    `gh pr checkout`), `gh label ...`, `gh search` and `gh api graphql`
    fail. The skills name the REST forms (F22); for anything else, these
    are tested. Keep `{owner}/{repo}` literal, `gh api` fills it in from
    the git remote:
    - list open issues, pull requests left out (the endpoint returns both):
      `gh api --paginate "repos/{owner}/{repo}/issues?state=open&per_page=100" --jq '.[] | select(.pull_request | not) | "#\(.number) \(.title)"'`
    - only those with a label, filtered here (the `labels=` query parameter
      returned nothing for a labelled issue):
      `gh api --paginate "repos/{owner}/{repo}/issues?state=open&per_page=100" --jq '.[] | select(.pull_request | not) | select(any(.labels[]; .name == "type: fix")) | "#\(.number) \(.title)"'`
    - add a label: `gh api repos/{owner}/{repo}/issues/N/labels -f "labels[]=difficulty: hard"`;
      remove one: `gh api -X DELETE "repos/{owner}/{repo}/issues/N/labels/difficulty:%20medium"`
      (a space in the name is `%20`)
    - read one issue and its comments: `gh api repos/{owner}/{repo}/issues/N`
      and `.../issues/N/comments`
    - create: `gh api repos/{owner}/{repo}/issues -f title=... -f body=...`
    - comment: `gh api repos/{owner}/{repo}/issues/N/comments -f body=...`
    - close: `gh api -X PATCH repos/{owner}/{repo}/issues/N -f state=closed -f state_reason=not_planned`
      (`completed` for done)
    - dependencies and sub-issues, read: `.../issues/N/dependencies/blocked_by`
      and `.../issues/N/sub_issues`; written with an issue's `id`, not its
      number (`ISSUE-FORMAT.md` in `to-issues`; tested from a local session
      in MIG-5, not yet from a cloud session)
  - Pull requests and their review threads: see
    `.claude/skills/write-plan/REVIEW.md` (tested 2026-11-30, F22).
  - What a session posts shows under the owner's account, so a comment ends
    with the footer the session's instructions give. `do-item` stops and
    names the problem when it cannot read the issue.

## Difficulty and models

Every item carries a difficulty (`docs/plans/README.md` defines the levels
and the hard triggers). This table maps it to a model. The `model:` lines of
`.claude/skills/do-item/SKILL.md`, `.claude/skills/do-item-hard/SKILL.md` and
`.claude/agents/reviewer.md` set it, and the two skills name their model in
their text: change them together.

| Difficulty | Built by | Review before the item is closed |
|---|---|---|
| easy | `/do-item`: Sonnet, high effort | the checks in "Before you finish" |
| medium | `/do-item`: Sonnet, high effort | plus the `reviewer` agent at level `medium` (Opus, fresh context); fix what it confirms |
| hard | `/do-item-hard`: Opus, high effort | plus the `reviewer` agent at level `high`; for solver items, unchanged conflict counts and timings |

- The two skills pin their model and effort in their frontmatter. The pin
  holds only when the owner types the skill: then the session's model does
  not matter. A session may also start the skill through the Skill tool
  (for "do A8 too"); it then runs on the session's model, and its model
  gate stops when that model is below the item's level
  ([ADR 0016](docs/adr/0016-item-skills-start-from-the-skill-tool.md)).
  `/do-item` re-rates the item against the hard triggers, and at a hard item it
  stops and names `/do-item-hard <ID>`. A pinned skill's `/code-review` would
  run on the skill's model, so the review always goes through
  `.claude/agents/reviewer.md` (its `model:` is the review model above):
  a fresh context that did not watch the change being built.
- Outside the skills, if the session's model is below the item's level, say
  so before starting and let the owner choose: switch model, or proceed and
  dispatch `reviewer` for the review.
- After three failed attempts at an item's "done when", stop, leave the item
  open and report what was tried (`docs/plans/README.md`). Do not keep trying
  variations.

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
- Waiting plus judgment (read the output, rerun a failure once, summarise a
  large table): hand it to a background subagent on a cheaper model. Give it
  the exact command, the data dir and the port, and ask for a short report
  (statuses and times per case, failures with their message), not the raw
  log. Keep working on something else meanwhile.
- Timings you will report must run alone: builds, test suites or a second
  benchmark running at the same time make them noisy. Run them as the only
  heavy job, with `workers` at 1.
