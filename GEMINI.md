# Notes for Google Antigravity

`AGENTS.md` holds the shared rules for this repository and loads automatically.
This file adds only what is specific to Antigravity.

## Environment and shells

- **Remote Agents (cloud Linux VM):** `.agents/environment.json` runs
  `.agents/setup-env.sh` on VM startup (installs `requirements-dev.txt`,
  `frontend/node_modules`, `WIZSAT_REQUIRE_API_TESTS=1`, and attempts
  Playwright Chromium and PyPy 3.10). If a check fails for a missing package,
  run `bash .agents/setup-env.sh` instead of working around it.
- **Local Windows 11:** `run_command` executes in Windows PowerShell 5.1. Run
  `python`, never `python3` or `bash` (both can resolve to WSL and break on
  Windows paths). Use PowerShell-safe commands (`Select-String` instead of
  `grep -E`, `git -C <dir>` instead of `cd <dir> &&`, and `gh api` without
  leading `VAR=val` prefixes).
- **Subfolder rules:** Antigravity walks upward from the working directory and
  does not auto-load subfolder `AGENTS.md` files from the repository root. Read
  the matching folder's `AGENTS.md` from the table in root `AGENTS.md` before
  changing code in `solvers/`, `problems/`, `sat_core/`, `sat_web/`, or
  `frontend/`.
- **Stop hook:** `.agents/hooks.json` runs `.claude/hooks/stop-checks.py`
  (`ruff` and `tests/test_layers.py`) on `Stop` when Python files outside
  `legacy/` changed. The full check run in `AGENTS.md` ("Before you finish") is
  still yours.
- **Scratchpad:** Write temporary scripts, PR drafts, and before-screenshots to
  `<Artifact Directory Path>/scratch/` (create it if needed). Never write
  scratch files inside the repository.
- **Local server runs:** Pass `--no-browser` (and `--strict-port` for a fixed
  port), use a fresh temporary `WIZSAT_DATA_DIR`, and set `IsDaemon: true` only
  for a server that must outlive the turn. Rebuild the frontend
  (`npm run build` in `frontend/`) before testing UI edits through
  `python -m sat_web`.

## GitHub and attribution

- Comments posted through `gh` appear under the owner's account. Start every
  GitHub comment and review reply with `**Antigravity:** `.
- In item claim comments, include your `Conversation ID` from system context
  (or `local session` if none is shown):
  ``**Antigravity:** Working on this: conversation `<conversation-id>`, branch `<branch>`.``
- Use `gh api` REST calls (documented in `docs/guide/github.md`); they work in
  both local and Remote Agent sessions.
- End every commit message with `Antigravity-Session: <conversation-id>` so
  `/retro` can map commits back to their transcript folder. It is the only
  attribution line: leave out `Co-Authored-By` and "Generated with" footers.

## Difficulty, models, and review

- The owner selects the model and thinking effort in the Antigravity UI or CLI
  (recommended: Gemini Neon for `difficulty: hard`, reserving Carbon for stuck
  items or failed attempts; Gemini Helium or Neon for `easy` and `medium`).
  Because Antigravity does not inject the exact model ID into the system
  prompt, skip self-checked model gates; if an item is re-rated to
  `difficulty: hard`, inform the owner before building so they can switch model
  or effort if needed.
- For `medium` and `hard` items, dispatch the custom `reviewer` subagent
  (`.agents/agents/reviewer.md`, `invoke_subagent` with `TypeName: "reviewer"`,
  `Model: "inherit"` so it keeps its frontmatter `pro` tier) in a fresh context
  and leave the working tree untouched until it replies.
- For a UI pull request, the owner can also ask Claude for a second review.
  Claude only reports; Antigravity fixes.
- Antigravity Remote Agents do not have `subscribe_pr_activity`: after opening
  a pull request, check CI status when requested or use `/schedule` only if the
  owner asks to monitor it.

## Subagents and long-running work

- Implement in the main session, one item at a time.
- Use `research` for broad read-only lookups (such as inspecting external
  libraries or many files before editing), `reviewer` for medium/hard reviews,
  and `browser` for live UI checks when needed (one at a time unless the owner
  asks for more).
- For long commands (benchmarks, `scripts/solver_timings.py`, `mutation_sample.py`,
  e2e tests), run them in the background (`run_command` with a short
  `WaitMsBeforeAsync`) and wait for the system notification instead of polling.
- Timings you report must run alone, with `workers` at 1 and no parallel test
  or build jobs.
