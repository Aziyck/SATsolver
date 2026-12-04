---
name: do-item
description: Work one easy or medium WizSAT issue from a number, old item ID, plan name, bug report or the work queue.
---

Read the [item workflow](references/workflow.md) and use the easy/medium path. The user's argument selects the item. With no argument, select the next unblocked item from the queue.

The normal model is GPT-6.2 Sol at high reasoning effort. If the item is hard, tell the owner to select GPT-6.2 Astra and use `$do-item-hard` with the same selector.
