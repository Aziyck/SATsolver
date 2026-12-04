---
name: do-item-hard
description: Work one hard WizSAT issue after checking its design decisions and acceptance criteria.
---

Read the [item workflow](../do-item/references/workflow.md) and use the hard path. The user's argument selects the item.

Use GPT-6.2 Astra at extra-high reasoning effort for implementation. Select it in Codex or start `codex -m gpt-6.2-astra -c 'model_reasoning_effort="xhigh"'`. If the active model is known to differ, ask the owner to switch before implementation. For an easy or medium issue, direct the owner to `$do-item` and continue only if they confirm. Resolve any design decision the item leaves open before writing a test.
