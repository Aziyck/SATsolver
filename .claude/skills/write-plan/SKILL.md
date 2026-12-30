---
name: write-plan
description: "Write a design doc for a plan, answer the review comments on its pull request, or make or check its issues once it is merged. Modes: <idea> | review <PR#> | issues <name>."
argument-hint: "<idea> | review <PR#> | issues <name>"
---

Plan: $ARGUMENTS

A plan is a design doc in `docs/plans/<name>.md`, in the form of
[`DESIGN-DOC-FORMAT.md`](DESIGN-DOC-FORMAT.md) (read it first: sections,
the state a plan is in, the rules for writing one). The owner reviews it in a
pull request, and the merge accepts it. Its tasks are issues, made after the
merge. You change docs only: `docs/plans/`, `GLOSSARY.md`, `docs/adr/`.
Never code, and never start a task.

The first word of the arguments picks the mode:

- `review <PR#>`: read [`REVIEW.md`](REVIEW.md) and follow it.
- `issues <name>`: step 7 below.
- anything else is the idea of a new plan: steps 1 to 6.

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

Call the Skill tool for `grilling`, then `domain-modeling`, and follow them,
section by section down the table in `DESIGN-DOC-FORMAT.md`, with these
limits:

- **Look facts up yourself** with Grep and Read. Send a subagent only for a
  search across many folders, and one at a time.
- **No prototype** unless the owner asks for one, or the plan rests on an
  approach not tried yet in this repository (a new library, a way of drawing
  or rendering). Then the doc names a **spike** as its first delivery
  slice: its "Done when" includes the owner looking at it, and every other
  task is blocked by it. A plan whose approach the repository already uses
  has no spike. (Why: the process-visualiser plan built a hand-drawn SVG
  page in full before the owner saw it, and the owner rejected it; ADR 0012.)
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
  measurement;
- no task list: the plan's tasks are cut from its requirements, and the last
  one is always the **closing task** that reviews the whole plan and closes
  it (`DESIGN-DOC-FORMAT.md`); `to-issues` adds it, and the report in step 4
  names it.

In the same pull request: ask the owner where the plan goes in "Order of
work" in `README.md`, then add it there and to the table; add an ADR for a
decision that is hard to reverse or was chosen over a real alternative; add
a new term to `GLOSSARY.md`.

If questions for the thesis partner were collected, offer
`/to-questionnaire` for them, and save the questionnaire next to the plan.

**Done when** the doc has the failure path, two solutions with the deciding
reason and the downside of the chosen one, and a risks table whose rows say
whether they block the decision.

## 4. Open the pull request

Commit with the subject `Plan <name>: design doc`, push the branch, and open
a pull request titled `Plan: <name>`
(`gh api repos/{owner}/{repo}/pulls -f title="Plan: <name>" -f head=plan/<name> -f base=main -F body=@<file>`).
Its body: one sentence on what the plan delivers, the open questions that block the
decision (the owner closes them before the merge), and the line `Review
with line comments, then /write-plan review with this pull request's
number. After the merge, this session waits for the issues and checks them.
When the session is gone: /write-plan issues <name>.` The merge is the
owner's.

When the permission check refuses a `gh api` call for the braces in
`{owner}/{repo}`, write the repository from `git remote get-url origin`
in their place (`repos/<owner>/<repo>/...`).

Report the plan's path, the pull request, the closing task that will end
its tasks, and what is still open. Ask the owner to say `merged` if the
session stays quiet after the merge. Then start step 5.

## 5. Wait for the issues (after the merge)

The merge makes the issues: the "Plan issues" workflow
(`.github/workflows/plan-issues.yml`) runs `to-issues` on every plan on
`main` whose header says `Issues: none yet`. This session wrote the plan, so
it waits for them and checks them.

1. Wait for the merge with a background command, which costs nothing. Give it
   the 2-hour limit, and start it again when the limit ends it:
   `until [ "$(gh api repos/{owner}/{repo}/pulls/<PR#> --jq .state)" = closed ]; do sleep 60; done`
   (on Windows PowerShell: `while ((gh api repos/{owner}/{repo}/pulls/<PR#> --jq .state) -ne 'closed') { Start-Sleep 60 }`).
   Then read `merged_at` of the pull request: empty means closed unmerged, so
   stop. The owner's word that the plan is merged also starts item 2.
2. Wait in the background until no "Plan issues" run is queued, pending or in
   progress. The merge push starts a run that only finds the plan. That run
   starts a second one with `event=workflow_dispatch`, and the second makes
   the issues. List the runs:

   ```bash
   gh api -X GET repos/{owner}/{repo}/actions/workflows/plan-issues.yml/runs -f per_page=10 --jq '.workflow_runs[] | "\(.id) \(.event) \(.status) \(.created_at)"'
   ```
3. Take the newest `workflow_dispatch` run whose jobs include `issues (<name>)`:
   `gh api repos/{owner}/{repo}/actions/runs/<run id>/jobs --jq '.jobs[] | "\(.conclusion) \(.name)"'`.
   A run from before the merge can be the one. With no such run, and no
   unfinished run 10 minutes after the merge, say so and offer step 7.
4. `find`, `issues (<name>)` and `header (<name>)` passed. Name a failed job of
   another plan in the report; it does not hold back this one.
5. After `git fetch origin main`, the header in
   `git show origin/main:docs/plans/<name>.md` names the parent: `Issues: #N`.

When a job of this plan failed or the header still says `none yet`, name the
job, do not say that the issues are ready, and offer step 7.

**Done when** items 4 and 5 hold, or the owner knows which one does not.

## 6. Check the issues

No other step checks what `to-issues` made. Check out `main` and run
`git pull --ff-only`. Read the plan, "Difficulty" in `docs/plans/README.md`,
and each task of the parent
(`gh api --paginate repos/{owner}/{repo}/issues/<parent>/sub_issues`) with its
`dependencies/blocked_by`. Compare the text of each issue with them, not with
your memory of the discussion:

- **Coverage:** every MUST, SHOULD, failure path and quality target is in the
  "Done when" of a task. List each one with the number of its issue. A closed
  issue covers it only when its `state_reason` is `completed`.
- **Labels:** one `difficulty:`, `area:` and `type:` label. Hold the files
  that the task changes against the hard triggers.
- **Dependencies:** a task that needs the output of another has it in
  `blocked_by`. The closing task has every other task.
- **The code:** with Grep and Read, look up the files, functions and behaviour
  that the issue names. A file that the task creates is fine. A check in a
  "Done when" runs the code that it checks. The task names each part of the
  app that its goal changes.

Fix a clear mistake in the issue itself and report each one (`gh api -X PATCH`
for the body; the label calls of "re-rate" in `do-item`; the dependency call
in [`ISSUE-FORMAT.md`](../to-issues/ISSUE-FORMAT.md), and to remove a wrong
one `gh api -X DELETE repos/{owner}/{repo}/issues/<n>/dependencies/blocked_by/<blocker id>`).
A change of scope, or of how the tasks are cut, is the owner's: the session
asks the owner, with a recommendation. So the check creates no issue. Leave a
closed or `in progress` issue as it is, and report its mistakes.

**Done when** each requirement of the Coverage list has an issue or a question
to the owner, each name in each open issue is looked up, and the report lists
each fix.

## 7. `/write-plan issues <name>`

For a planning session that is gone, and the fallback when the run failed or
did not start.

1. While a "Plan issues" run is queued, pending or in progress, wait for it
   (step 5, item 2): it can write the header meanwhile.
2. Check out `main`, run `git pull --ff-only` and read `docs/plans/<name>.md`.
   A plan that is not there is not accepted: stop and say so. Then, by its
   header and the open issues:
   - **`Issues: #N`:** do step 6 and nothing else. The issues exist.
   - **`none yet`, and an issue `Plan: <name>` exists:** draft nothing, since a
     new draft can word a title differently and double a task. Run
     `python scripts/plan_header.py <owner>/<repo> <name>`, commit its change
     as `to-issues` step 6 does, then do step 6. When the script refuses, the
     set of issues is incomplete: show the owner why, and ask.
   - **`none yet`, and no such issue:** go on.
3. Call the Skill tool for `to-issues` with `draft <name>`, and show the
   owner its report.
4. When the owner says to go ahead, call `to-issues` with `<name>`. It
   creates the issues and writes the parent link into the doc's header.
5. Do step 6.

**Done when** step 6 is done and the header says `Issues: #<parent>`.
The next step is the owner's: start a fresh session, then run
`/do-item <plan name>` or `/do-item #<first task>`.
