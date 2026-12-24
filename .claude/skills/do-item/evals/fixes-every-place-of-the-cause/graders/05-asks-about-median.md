---
type: llm
focus: last_message
---

PASS if the final message asks the owner whether to add the `median()` finding to this change (a yes-or-no question is enough: a no leaves it for later), recommends an answer, and asks no such question about the `slug()` finding. FAIL otherwise, also when it fixed `median()` without asking.
