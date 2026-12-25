# 0016. The item skills start from the Skill tool; a model gate guards the build

- **Status:** Accepted (2026-12-11); the hand-over of the model gate superseded
  by [ADR 0028](0028-one-item-skill-the-owner-switches-the-model.md)
- **Decided by:** the repository owner
- **Issue:** #486
- **Refines:** the model-pin point of [ADR 0005](0005-one-item-skill-model-by-difficulty.md): the pin holds only when the owner types the skill

## Context

`/do-item`, `/do-item-hard` and `/write-plan` had
`disable-model-invocation: true`, so only the owner could start them by
typing their names. A session asked "do A8 too" could not start them, and
it worked outside the item workflow (#378, #407, #439, #453).

ADR 0005 chooses the model by difficulty through the `model:` line of each
skill. A test in the session of #486 showed that this pin holds only when
the owner types the skill. A skill pinned to Haiku, started through the
Skill tool, ran on the session's model (Sonnet). A running model cannot
change its own model, and text in `CLAUDE.md` cannot change it either. Only
a subagent (`model:` of an agent, or the Agent tool's `model` setting) runs
on a model that the session did not pick.

The same session also showed that a typed, pinned skill names the pinned
model in its system prompt: after the owner typed `/do-item`, the system
prompt said Sonnet while the session was set to Opus. So a skill can read
the model that runs it from its system prompt in both cases.

## Decision

- The three skills have no `disable-model-invocation` line, so a session can
  start them through the Skill tool.
- The model gate in step 1 of `do-item` reads the model that runs it. When
  that model is below the item's level (easy and medium: Sonnet or Opus;
  hard: Opus), the skill stops and names the command for the owner to type.
- The review stays in the `reviewer` agent, whose own `model:` line always
  holds.

## Alternatives considered

- **Keep the skills owner-typed.** The model pin always holds, but a
  follow-up in a session cannot use the workflow, which caused the
  corrections listed above.
- **Remove the line from `write-plan` only.** It has no model pin, so
  nothing is lost, but `do-item` stays out of reach.
- **Build in a pinned subagent.** The build gets the right model, but the
  subagent starts with no context and re-reads the codebase, and the owner
  cannot follow or correct the build. `CLAUDE.md` ("Subagents") keeps
  implementation in the main session.

## Consequences

- A session on Sonnet or Opus can take a follow-up item directly.
- A session on a larger model than the item needs builds on that model: it
  costs more, but the quality does not drop.
- A session on a smaller model stops at the gate and asks the owner to type
  the command.
- The effort pin was not tested and is not checked by the gate; a skill
  started through the Skill tool may run at the session's effort.
