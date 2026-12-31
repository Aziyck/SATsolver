# 0029. The skills are for Claude Code only

- **Status:** Superseded by [ADR 0034](0034-agent-neutral-workflow-with-thin-adapters.md) (was Accepted 2026-12-25)
- **Decided by:** the repository owner
- **Replaces:** the last consequence of
  [ADR 0028](0028-one-item-skill-the-owner-switches-the-model.md), that the
  Codex skills keep `$do-item-hard`

## Context

`.agents/skills/` and `.codex/` held a second set of the skills, adapted for
Codex: 36 files, 83 KB. Every change of the workflow had to be made twice, and
ten test files checked both sets. The Codex set still lagged behind. The owner
does not use Codex on this repository.

## Decision

The repository has one set of skills, in `.claude/skills/`. `.agents/` and
`.codex/` are removed.

## Alternatives considered

- **Keep the copies and update them.** Each change costs twice the work, for a
  tool that nobody uses here.
- **Keep the copies as they are.** A session that finds them follows old rules.

## Consequences

- A workflow change is made in one place.
- Codex still reads the `AGENTS.md` files, which hold the rules of the code.
- To use Codex again, take the files from the parent of the commit "Remove the
  Codex copies of the skills", and compare them with `.claude/skills/` first.
