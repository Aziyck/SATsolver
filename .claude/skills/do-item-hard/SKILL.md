---
name: do-item-hard
description: "Work one hard item (pinned to Opus when the owner types it): the same steps as /do-item, for the items it hands over."
argument-hint: "[#N or item ID]"
model: opus
effort: high
---

Work exactly one item: $ARGUMENTS

Read `.claude/skills/do-item/SKILL.md` and follow it from step 1 to the end.
You are running as `/do-item-hard`: where it names the two skills, take the
`/do-item-hard` branch. Its model gate checks that you run on Opus.
