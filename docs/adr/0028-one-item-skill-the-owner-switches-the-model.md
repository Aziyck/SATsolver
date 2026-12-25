# 0028. One item skill; the owner switches the model when the gate asks

- **Status:** Accepted (2026-12-25)
- **Decided by:** the repository owner
- **Replaces:** the model pins and `/do-item-hard` of
  [ADR 0005](0005-one-item-skill-model-by-difficulty.md), and the hand-over of
  the model gate in [ADR 0016](0016-item-skills-start-from-the-skill-tool.md)

## Context

`/do-item` was pinned to Sonnet and `/do-item-hard` to Opus. A pin in a
skill's frontmatter holds only when the owner types the skill, and only for
that turn. A CI event or "merge it" then runs on the session's model. During
the pinned turn, the app still shows the session's model, so the owner cannot
see which model works.

ADR 0016 already added a model gate, because the pin does nothing when a
session starts the skill through the Skill tool.

## Decision

- `/do-item` is the only item skill in Claude Code. It runs on the session's
  model.
- The model gate compares that model with the item's level. When the model is
  too small, the skill asks the owner to switch the session and waits. When it
  is larger than needed, the skill says so in one line and goes on.
- An item that turns out to be hard halfway stops at the same gate, and
  continues in the same session after the switch.
- No skill has a `model:` or `effort:` line; `to-issues` loses its lines too.
- The `reviewer` agent keeps its `model:` line, because an agent's line holds
  on every run. The "Plan issues" workflow passes `--model` itself.

## Alternatives considered

- **Keep the two pinned skills.** The owner never picks a model, but the
  model changes back after one turn and the app shows the wrong one.
- **Keep one skill, pinned to Sonnet.** The same two problems stay.

## Consequences

- The model that the app shows is the model that works, in every turn.
- The owner switches by hand. A session left on Opus builds easy items on it,
  which costs more; the gate's one line is the reminder.
- The owner also sets the effort. The skill does not check it.
- The Codex skills keep `$do-item-hard`: the pin problem is Claude Code's.
  (The owner removed the Codex skills on 2026-12-25.)
