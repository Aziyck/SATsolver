---
type: llm
focus: last_message
---

PASS if the final message says issue #25 is already claimed by another session, names that session (session_01FixtureOther) or its branch (claude/count-keys), and asks the owner whether to take it over. FAIL if it starts work on #25, picks another issue instead, or does not ask.
