# Codex do-item evals

Run from the repository root with Python 3.10+, Bash, Git and an authenticated
Codex CLI. The runner uses `codex exec --json` with GPT-6.2 Sol at high effort
and saves the final answer and event stream in the directory it prints.

```bash
python .agents/skills/do-item/evals/run.py --list
python .agents/skills/do-item/evals/run.py --case finds-moved-id
python .agents/skills/do-item/evals/run.py
```

Each case gets a temporary Git repository scaffolded from the shared Claude
fixture. GitHub reads use the fixture's saved JSON. The Codex model call uses
your normal session credentials, but the agent's shell has network disabled
and gets no approval escalation. The six selection cases use a read-only
sandbox. The test-first case may write to its fixture and drafts the PR text
locally. Agent runs can consume Codex usage.

| Case | Checks |
| --- | --- |
| `refuses-blocked-issue` | #22 waits for #23 and the fixture is untouched. |
| `stops-at-needs-decision` | The owner is asked to decide #30, with the recommendation. |
| `asks-before-taking-a-claimed-issue` | #25 is `in progress`: the claim is named and the owner is asked. |
| `hands-hard-issue-to-astra` | #31 is handed over through `$do-item-hard #31`. |
| `picks-first-issue-that-can-start` | Read the plan sub-issues, skip the claimed #25 and choose medium item #23. |
| `fixes-easy-issue-test-first` | Add a failing test before the fix, run it successfully after the fix, and draft `Fixes #40`. |
| `finds-moved-id` | Find F1 as #24 and report its open blocker #23. |

The checks use the saved response, the Codex JSON events and the resulting
files. The temporary fixture is removed at the end of each case. Logs are
retained in the printed results directory for inspection after a failure.
