# 0025. Required checks guard main; a job without AI pushes plan headers with a deploy key

- **Status:** Accepted (2026-12-23)
- **Decided by:** the repository owner
- **Issue:** #715

## Context

`main` had no protection, so GitHub allowed the merge of a pull request with a
failed check. A ruleset with required checks stops that, but it also refuses
each direct push to `main`. Two direct pushes exist: documentation-only commits
of the owner, and the one-line header commit of the "Plan issues" workflow.

In that workflow, the job that ran Claude also had the right to push. A mistake
of Claude, or an instruction hidden in text that it read, could push anything.

## Decision

- A ruleset for `main` requires the checks of `ci.yml` and `pr-check.yml`.
- The repository admin role bypasses it always.
- In "Plan issues", the job that runs Claude makes the issues and cannot push.
- A second job without AI runs `scripts/plan_header.py` and pushes the header
  commit with a deploy key. Deploy keys bypass the ruleset.
- The key is a secret of the environment `plan-header`, for runs on `main` only.

## Alternatives considered

- **The workflow opens a pull request for the header.** It needs no key, but
  the owner does not want a pull request for a one-line change.
- **The "GitHub Actions" app in the bypass list.** It needs no key, but the
  bypass list of this repository does not offer the app.
- **The Claude app in the bypass list.** The list offers it, but it gives the
  bypass to the AI, which this decision takes away.
- **Bypass "For pull requests only" for the admin.** It stops code pushed to
  `main` by accident, but documentation then needs a pull request too.

## Consequences

- A merge with a failed check becomes a deliberate step of the owner.
- A cloud session pushes as the owner, so the ruleset does not stop it from
  pushing code to `main`. That stays a rule in `AGENTS.md`.
- The key can push any file. It must stay out of every job that runs an AI;
  `tests/test_plan_header.py` checks this for "Plan issues".
- The push of the header no longer shows that Claude finished. Two things show
  it now: a file that Claude writes as its last step, and a check of the issues
  by the script (the closing task is blocked by exactly the other tasks).
- A push with a deploy key starts workflows, and would cancel the CI run of the
  plan's merge. So the header commit has `[skip actions]` in its message.
