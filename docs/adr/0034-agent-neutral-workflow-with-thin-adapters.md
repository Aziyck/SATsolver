# 0034. Agent-neutral workflow with thin per-agent adapters

- **Status:** Accepted (2026-12-30)
- **Decided by:** the repository owner
- **Replaces:** [ADR 0029](0029-the-skills-are-for-claude-code-only.md)

## Context

ADR 0029 removed `.agents/` and made the skills Claude-only because the earlier
Codex setup duplicated 36 files (83 KB), drifted behind `.claude/skills/`, and
required ten test files to check both copies.

The repository owner now uses Google Antigravity alongside Claude Code (local
Windows 11 PowerShell 5.1 and Linux cloud sessions) and wants the workflow to
avoid vendor lock-in without bringing back duplicated skill prose or brittle
cross-copy tests.

## Decision

- Shared workflow documents (`AGENTS.md`, `docs/plans/`, `docs/guide/github.md`)
  and the canonical skills in `.claude/skills/` stay agent-neutral and
  PowerShell-safe.
- Agent-specific rules live only in each agent's own file (`CLAUDE.md` for
  Claude Code, `GEMINI.md` for Google Antigravity).
- `.agents/skills/` holds thin pointer shims (frontmatter plus a link to
  `.claude/skills/<name>/SKILL.md`), never copied skill procedures.
- Separate agent files exist only where agent runtimes genuinely differ:
  - `.agents/skills/retro/SKILL.md` (Antigravity `transcript.jsonl` layout);
  - `.agents/agents/reviewer.md` (non-editing Antigravity custom subagent on
    tier `pro` using `view_file`, `run_command`, and `send_message`);
  - `.agents/hooks.json` pointing at the shared `.claude/hooks/stop-checks.py`,
    which speaks both Claude Code and Antigravity Stop-hook contracts;
  - `.agents/environment.json` and `.agents/setup-env.sh` for Antigravity
    Remote Agents VM startup.
- Prose-scraping tests that assert exact markdown phrasing inside skills or
  agent definitions are removed; behavioral tests (such as `test_stop_hook.py`,
  `test_layers.py`, and `ReviewCheckScriptTests`) remain.

## Alternatives considered

- **Full copies of the skills in `.agents/skills/`.** Reintroduces the drift
  and double-maintenance cost that led to ADR 0029.
- **Git symlinks between `.agents/skills/` and `.claude/skills/`.** Breaks on
  Windows 11 checkouts without Developer Mode and `core.symlinks=true`.
- **`.agents/skills.json` pointing to `.claude/skills/`.** Zero files to
  maintain, but verified in Antigravity Remote Agents not to load
  `.claude/skills/` into the skill catalog.
- **Stay Claude-only.** Prevents evaluating or migrating to Google Antigravity
  or other coding agents.

## Consequences

- Each shared skill procedure still lives in one file (`.claude/skills/`), so
  workflow edits happen in one place with no Windows symlink issues.
- Adding or removing a shared skill requires adding or removing its 6-line
  pointer shim under `.agents/skills/`.
- The self-checked model gate of
  [ADR 0028](0028-one-item-skill-the-owner-switches-the-model.md) remains
  Claude-only: Antigravity does not expose its exact model ID in the system
  prompt, so the owner chooses model and thinking effort in the UI or CLI.
- GitHub Actions workflows (`plan-issues.yml`, `claude.yml`) remain on Claude
  Code for now.
