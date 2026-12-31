# 0035. The Mistral Vibe adapter

- **Status:** Accepted (2026-12-31)
- **Decided by:** the repository owner
- **Refines:** [ADR 0034](0034-agent-neutral-workflow-with-thin-adapters.md)

## Context

The repository owner uses Mistral Vibe alongside Claude Code and Google
Antigravity. ADR 0034 keeps the workflow agent-neutral with thin per-agent
adapters. Vibe follows the Agent Skills specification and reads `AGENTS.md`,
so the shared documents already reach it.

## Decision

- No skill copies: Vibe loads the project skills from `.agents/skills/`, the
  thin pointer shims of ADR 0034. `.vibe/skills/` stays unused.
- Agent instructions: Vibe reads the shared `AGENTS.md`; no `CLAUDE.md`-like
  copy is added.
- Hooks: `.vibe/hooks.toml` declares a `post_agent` hook with `match = "main"`
  that runs the shared `.claude/hooks/stop-checks.py`. Vibe has no Stop event;
  `post_agent` gives the same feedback loop: `decision: "deny"` with a reason
  asks the agent to retry (at most 3 retries per turn).
- `stop-checks.py` speaks a third contract: Vibe's payload names the event
  `hook_event_name`; failures are reported as
  `{"decision": "deny", "reason": ...}` with exit code 0, clean runs as empty
  stdout, or as a `system_message` when ruff is missing.

## Alternatives considered

- **Copy the skills into `.vibe/skills/`.** Vibe already loads
  `.agents/skills/`; a copy would reintroduce the drift ADR 0029 removed.
- **A Stop hook in `.vibe/hooks.toml`.** Vibe has no Stop event; `post_agent`
  is its equivalent.

## Consequences

- A workflow change is made in one place; adding a shared skill needs no Vibe
  shim.
- Hook changes must keep the three contracts in `stop-checks.py` and
  `tests/test_stop_hook.py` in step.
- Project hooks and `.agents` skills load only in trusted folders; the model
  gate of ADR 0028 remains Claude-only.
- The `retro` skill has an Antigravity-only override
  (`.agents/skills/retro/SKILL.md`). Its canonical form reads GitHub records and
  Claude Code transcripts, but no Vibe session transcripts: `/retro` in Vibe
  can use the GitHub parts and must list unreadable Vibe sessions as a gap.
  A Vibe override would follow the same thin-override pattern, after checking
  how Vibe deduplicates same-named skills in `.vibe/skills/` and
  `.agents/skills/`.
