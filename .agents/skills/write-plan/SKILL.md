---
name: write-plan
description: Write a WizSAT design doc, address review comments on its pull request, or prepare its GitHub issues after the plan merges.
---

Use the idea or mode supplied by the owner.

A plan is a design doc in `docs/plans/<name>.md`, in the form of
[shared design doc format](../../../.claude/skills/write-plan/DESIGN-DOC-FORMAT.md).
Read the format before writing. The owner reviews the plan in a
pull request, and the merge accepts it. Its tasks are issues, made after the
merge. You change docs only: `docs/plans/`, `GLOSSARY.md`, `docs/adr/`.
Never code, and never start a task.

The first word of the arguments picks the mode:

- `review <PR#>`: read [the review workflow](references/review.md) and follow it.
- `issues <name>`: step 5 below.
- anything else is the idea of a new plan: steps 1 to 4.

## 1. Read

`docs/plans/README.md` (order of work, difficulty, hard triggers),
`GLOSSARY.md`, and the problem statement of each plan in `docs/plans/`
(not `done/`). If an open plan already covers the idea, say so. One whose
header says `Issues: none yet` is extended on its own branch `plan/<name>`
and pull request; for one with issues (`Issues: #N`, or an older plan), the
idea gets a new design doc that names it under `Related`.

**Done when** you can say in one sentence what the plan will add and which
plan or files it is closest to.

## 2. Grill

Read [grilling](../grilling/SKILL.md) and
[domain modeling](../domain-modeling/SKILL.md). Apply them in the order of
the sections in `DESIGN-DOC-FORMAT.md`.

- **Look facts up yourself** with repository search and targeted reads.
  Send at most one subagent for a search across many folders.
- **No prototype** unless the owner asks for one.
- **Theory the owner cannot settle** (correctness of an encoding, complexity,
  how the custom algorithm should behave, what the thesis needs to show)
  is not guessed. Collect it as open questions for the thesis partner.
- **The failure path and the second solution** are asked for until each is
  real. When the owner has nothing to add, draft them from the code and
  mark them in "Risks and open questions" for the review.
- The owner can say "write it" at any round. What is still open then
  becomes a row of "Risks and open questions" that says whether it blocks
  the decision.

**Done when** every required section has its content, or the owner has said
"write it".

## 3. Write the doc

On a new branch `plan/<name>` from `main` (a clean tree first), create
`docs/plans/<name>.md`:

- the header: `Written` (today), `Related`, and `- **Issues:** none yet`;
  no `Status` field;
- the sections of `DESIGN-DOC-FORMAT.md`, with `Considered and rejected`
  (every option the grilling dropped, with the reason) when the grilling
  dropped any;
- requirements as observable behaviour, since each MUST becomes the "done
  when" of an issue; for speed or memory work, a quality target before any
  measurement.

In the same pull request: ask the owner where the plan goes in "Order of
work" in `README.md`, then add it there and to the table; add an ADR for a
decision that is hard to reverse or was chosen over a real alternative; add
a new term to `GLOSSARY.md`.

If questions for the thesis partner were collected, offer
`$to-questionnaire` for them, and save the questionnaire next to the plan.

**Done when** the doc has the failure path, two solutions with the deciding
reason and the downside of the chosen one, and a risks table whose rows say
whether they block the decision.

## 4. Open the pull request

When authorized, commit with the subject `Plan <name>: design doc`, push
the branch, and open a pull request titled `Plan: <name>`
(`gh api repos/{owner}/{repo}/pulls -f title="Plan: <name>" -f head=plan/<name> -f base=main -F body=@<file>`).
Its body: one sentence on what the plan delivers, the open questions that block the
decision (the owner closes them before the merge), and the line `Review
with line comments, then $write-plan review with this pull request's
number. After the merge: $write-plan issues <name>.` Stop: the merge is the
owner's.

Report the plan's path, the pull request, and what is still open.

## 5. Issues (after the merge)

The merge normally makes them: the "Plan issues" workflow
(`.github/workflows/plan-issues.yml`) runs `to-issues` on every plan on
`main` whose header says `Issues: none yet`. This mode is the fallback when
that run failed or did not start.

`$write-plan issues <name>`:

1. Fetch `origin/main` and inspect the plan at that ref, then
   check the acceptance: the pull request of `plan/<name>` is merged
   (`gh api "repos/{owner}/{repo}/pulls?state=closed&head={owner}:plan/<name>" --jq '.[] | select(.merged_at) | "#\(.number)"'`
   prints its number) and the doc on `main` says `Issues: none yet`. Otherwise stop and say which of the two fails.
2. Use a current, clean `main` checkout for the issue workflow, or an
   isolated worktree based on `origin/main`. Follow
   [issue creation](../to-issues/SKILL.md) in `draft <name>` mode and show
   the owner its report.
3. When the owner says to go ahead, follow `$to-issues <name>` in the same
   checkout. It creates the issues and writes the parent link into the
   doc's header. Verify the header update against current upstream before
   pushing it to `main` as the issue workflow describes.

**Done when** `to-issues` reports the parent issue and the header says
`Issues: #<parent>`.
The owner can start a fresh Codex session and use `$do-item <plan name>` or
`$do-item #<first task>`.
