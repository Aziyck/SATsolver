---
name: do-item
description: "Work one item: a GitHub issue (#12, or an old ID such as A4 that its title starts with), a plan name, a pasted bug report, or the next item in the work queue. Test-first, reviewed, closed."
argument-hint: "[#N, old item ID, plan name or bug report; empty for the next item]"
model: sonnet
effort: high
---

Work exactly one item: $ARGUMENTS

The rules live elsewhere and are not repeated here: the order of work, the
difficulty rules and the closing rule in `docs/plans/README.md`; the issue
format in `.claude/skills/to-issues/ISSUE-FORMAT.md`; branches and the final checks in `AGENTS.md`
("Working on items", "Before you finish"); the model and review for each
difficulty in `CLAUDE.md`. This skill is the order to work in. `/do-item-hard`
runs the same steps on Opus.

## 1. Pick the item

When the permission check refuses a `gh api` call for the braces in
`{owner}/{repo}`, write the repository from `git remote get-url origin`
in their place (`repos/<owner>/<repo>/...`).

- **An issue (`#12` or `12`):** `gh api repos/{owner}/{repo}/issues/12` and
  its comments `gh api --paginate repos/{owner}/{repo}/issues/12/comments`, then what
  blocks it:
  `gh api --paginate repos/{owner}/{repo}/issues/12/dependencies/blocked_by --jq '.[] | "#\(.number) \(.state)"'`.
  The labels give the difficulty, the type and `needs-decision`. Read the
  plan section the body links. When `gh` cannot read the issue (not
  installed, not logged in, no network, no such issue), stop and tell the
  owner that; do not fall back to the files.
- **An old ID (`A4`, `MEM-4`):** the open issue whose title starts with
  `<ID>. `, in any case (`opt-7` finds `OPT-7. ...`)
  (`T='<ID>. ' gh api --paginate "repos/{owner}/{repo}/issues?state=open&per_page=100" --jq '.[] | select(.pull_request | not) | select(.title | ascii_upcase | startswith(env.T | ascii_upcase)) | "#\(.number) \(.title)"'`):
  work that issue. With no open issue the item is closed; tell the owner,
  and stop.
- **A plan name:** read the `Issues:` line of its header.
  - `#N`: the first open sub-issue of that parent that can start, in the
    parent's order (`gh api --paginate repos/{owner}/{repo}/issues/N/sub_issues`).
  - `none yet`: the plan is accepted and its issues are not made; the
    "Plan issues" workflow makes them when the plan reaches `main`. Tell
    the owner its last run failed or has not finished, that
    `/write-plan issues <name>` makes them by hand, and stop.
- **Nothing:** follow "Order of work" in `docs/plans/README.md` to the first
  item that can start. A plan gives its tasks as in "A plan name". The rest
  are the open `type: fix` issues, lowest number first
  (`gh api --paginate "repos/{owner}/{repo}/issues?state=open&direction=asc&per_page=100" --jq '.[] | select(.pull_request | not) | select(any(.labels[]; .name == "type: fix")) | "#\(.number) \(.title) [\([.labels[].name] | join(", "))]"'`),
  the sub-issues of an audit's parent among them. Name any accepted plan (`Issues: none yet`) met on the way: its issues are
  still to be made.
- **A bug report without an ID** (a console error, a traceback, a wrong
  result): the report is the item, and its "done when" is "the reported
  symptom no longer happens". Once step 2 has a reproduction, file it
  through the `to-issues` skill as a standalone `type: fix` issue, and work
  that issue, so it is closed like any other. Claim it as soon as it is filed.

For a plan task, read the whole plan: Goal, Non-goals, Design and
"Considered and rejected". The plan already did the thinking; the task is
built inside that design, and a rejected option stays rejected.

An item **can start** when it is open, everything that blocks it is closed
(its `blocked by` dependencies, or a `Blocked by: #N` line in its body where
the dependency API was not usable), and it has no `needs-decision` or
`in progress` label. (For `needs-decision`, the question sits in the body, the
answer in a comment. `in progress` means that a session claimed the item. When
the claim comment names your own session or branch, go on. Otherwise skip the
item in the queue; when the owner named it, show the claim comment and ask
whether to take it over.) When it cannot, tell the owner what it
waits for and stop; when nothing in the queue can start, say what each open
item waits for.

Then **re-rate** it. List the files the fix or task will touch and compare
them with the hard triggers in `docs/plans/README.md` ("Difficulty"). When a
trigger matches and the item is not hard and has no `Not hard:` line, swap
its `difficulty:` label
(`gh api repos/{owner}/{repo}/issues/N/labels -f "labels[]=difficulty: hard"`,
then `gh api -X DELETE "repos/{owner}/{repo}/issues/N/labels/difficulty:%20<old>"`)
and add a comment
`**Claude:** Re-rated <date>: <trigger>`. A small change in a hard area is hard.

**The model gate.** The `model:` line pins the model only when the owner
types the skill. Started through the Skill tool, the skill runs on the
session's model (ADR 0016). So first read the model that runs you: the
system prompt names it. An easy or medium item needs Sonnet or Opus; a hard
item needs Opus. When your model is below that, stop: tell the owner
"<ID> needs <model>: type `/do-item <ID>`" (`/do-item-hard` for a hard
item), and change nothing else. Then:

- In `/do-item`, stop at a hard item: tell the owner "<ID> is hard: run
  `/do-item-hard <ID>`", and change nothing else.
- In `/do-item-hard`, an easy or medium item belongs to `/do-item`: say so,
  and go on only when the owner confirms.

**Claim it**, once the model gate lets you go on: read the item's labels
again, stop when another session claimed it meanwhile, add the `in progress`
label, and post the comment with your session link and branch. "Claims" in
`docs/plans/README.md` has the calls, and says when to keep and when to
release the claim. The item stays claimed while you wait for the owner.
When you continue after a wait, check that the claim is still yours: it
expires after 2 days without activity.

**The fork.** A hard item gets one more read, of the item and for a plan
task its Design: is a choice left open that would need an ADR (hard to
reverse, or chosen over a real alternative)? If so, end your turn with the
question as plain text before going red: two or three options, what each
costs, the recommended one first. Go on only after the owner has chosen; a
follow-up question from the owner is answered, not taken as a choice. For a
choice about how processes or messages flow, also write a mermaid diagram to
a throwaway `.md` in the scratchpad (`mkdir -p` it first) for the owner to
open in the preview, and delete it afterwards. A hard item with no open fork
goes on without asking.

**Done when** the item is claimed (a bug report without an issue: in step 2),
and you have told the owner so, which item
you are working on, its "done when" in your own words, its difficulty, and the
files you expect to touch; and for a hard item with an open fork, the owner has chosen.

## 2. Go red

Build a **tight red loop**: one command that fails because of this exact
item, in seconds, with the same verdict on every run. Everything after this
step consumes it.

- **A bug or a finding:** first read the code that the item names, with
  the conditions around each call it quotes, and confirm its claim. When the
  claim is wrong, tell the owner and stop before you write a test. Then write a
  failing test from the item's "done
  when" (`tests/` for Python, `frontend/src/**/*.test.ts(x)` for the UI).
  When a test cannot reach the problem: a script against a running server
  (`CLAUDE.md` says how to start one safely), a Playwright script, or a diff
  against a known-good output.
- **A plan task:** turn its "done when" into tests and work in slices: one
  test red, make it pass, then the next. Tests written all at once check an
  imagined design.
- **A refactor, or a plan with measuring rules:** the loop is a
  **baseline**. Run what the plan or item names (usually the solver tests
  and `python scripts/solver_timings.py`) and keep the output before
  touching code. For a speed or memory item, "Worth it when" in
  `docs/plans/README.md` says what to do with the numbers, also below the
  bar.

Before trusting a test, name one wrong implementation it would catch: a
flipped comparison, a skipped case, an answer that is off by one. If none
comes to mind, the assertion is too loose. A test of a checker or a
validator includes an input it must reject.

**A visible change** (`GLOSSARY.md`) also gets its **before** screenshots now, while
the problem still shows: the addresses that show it, into the scratchpad,
with `python scripts/screenshots.py shoot main <dir> <path>...`, plus
`--setup <file.json>` for a page that needs data and `--script <file.mjs>`
for one that needs clicks (it builds and serves `main` in a temporary worktree, and cleans up;
`python scripts/screenshots.py --help` has the options). Note each address; `write-pr` takes the
after screenshots at the same ones. After the fix, the before state is gone.
An item with the `area: frontend` label usually makes such a change, but the
files decide: compare the files you expect to touch with the rule at the top
of `scripts/check_pull_request.py`. `## Known gaps` is not a place to skip screenshots. Write
`No visible change: <reason>` under `## Screenshots` only when the page truly
shows nothing different. The "Pull request check" workflow fails a visible
change whose `## Screenshots` section has neither the images nor that line.

**Done when** you have seen the command fail for the item's reason (not for
a typo or a missing import), or saved the baseline, and a visible
change has its before screenshots. If no loop can be built
after a real attempt, say what you tried and what you would need, and stop.

## 3. Find the cause (bugs and findings)

Read the code the loop runs through. The item names a cause and a fix, but
was written against older code: confirm both still hold. If the cause is
different, tell the owner before fixing. When the cause is unclear, write
three ranked guesses, each with the observation that would confirm it, and
test them one at a time.

Then name the cause in one sentence, and search the code for every place with
that cause. The item covers all of them: add a failing test for each, and fix
it in step 4. When that is too big for one session, fix what the item names
and file one issue that lists all the places that are left. Hold the cause
against the filing bar once, not once for each place. A hit of the search with
another cause is left alone. A hit that an open issue names is that issue's:
claim it and add its `Fixes #N` line only when it can start (step 1) and is no
harder than this skill takes, else leave it and name it in the report. When a
place is in a hard trigger file, `/do-item` stops and names `/do-item-hard`, as
step 4 does. Keep the search command and what you did with
each hit, for the pull request.

**Done when** you can point at the lines that produce the symptom, and each
hit of the search is in the loop, in the filed issue, left to the open
issue that names it, or named with its other cause. A plan task skips this step.

## 4. Build

- Make the smallest change that turns the loop green. The fix an item names
  is the default; the interfaces a plan names (settings, JSON shapes,
  modules, functions) are used as written, because later tasks and the docs
  rely on them.
- Typecheck and run the single test file often; the full suite runs once, in
  step 5.
- **Rulings, not stalls.** Where the item is silent on a detail and the
  choice is cheap to undo, decide it and record
  `Ruling: <what> - <why> - <what it costs if wrong>` for the commit message.
  A choice that would avoid changing a shared catalogue, an API shape or a
  stored format is not cheap to undo: later work builds on the workaround
  (#346, #364). Ask the owner one short question with a recommendation, then
  continue. The cost of the change, a difficulty level or a hard trigger is
  never the reason for a ruling.
- **A fix in a hard area.** When the right fix needs a file that matches a
  hard trigger, do not design around it. In `/do-item`, stop before building
  it and name `/do-item-hard <ID>`, as step 5 does; the work done so far
  stays in the tree. In `/do-item-hard`, build the right fix.
- **Three failed attempts** to turn the loop green end the build. Stop, and
  follow the rule of that name in `docs/plans/README.md` ("Statuses and
  closing an item"): it re-rates the item and says who takes it over.
- Stop and ask only for: a `Needs decision`; a choice that no ruling may
  settle (above); an action that can lose data or cannot be undone; anything
  security-sensitive; something a plan's Non-goals exclude; or a design that
  turns out not to work (say what you found).
- Stay inside the item. Hold each other problem you meet against the
  **filing bar** (`docs/plans/README.md`, "Statuses and closing an item").
  One that clears it, file now as a **new finding** and carry on: through the
  `to-issues` skill, a standalone `type: fix` issue whose body says
  `Found while #N`. It goes into the pull request body and the report to the
  owner. Its fix waits for its own session, unless it is a **related
  follow-up** ("Statuses and closing an item" says what to ask). One below the
  bar is a line under `## Known gaps`. A place with the same cause (step 3) is
  inside the item, not a new finding.

**Done when** the loop is green: every test from steps 2 and 3 passes, and for a
baseline, the tests pass and the conflicts column matches it.

## 5. Verify

1. **Re-rate from the diff.** `git add -N .`, then
   `git merge-base origin/main HEAD`, then `git diff --stat <that ID>`: the
   whole branch, committed or not. If a file in it matches a hard trigger
   and the item is not hard, re-rate it as in step 1. In `/do-item`, stop there and hand over
   to `/do-item-hard`; the work stays in the tree for it.
2. **Review** a medium or hard item: dispatch the `reviewer` agent with the
   level (`medium` or `high`, as `CLAUDE.md` gives), the `Ruling:` lines of
   step 4 and no `model` argument, and leave the working tree alone until it
   replies. It reviews that same diff, everything since the branch left
   `origin/main`, so a commit made before or during the review (the cloud
   Stop hook asks for one) stays in it. Its reply starts with the model it
   ran on; check that it is the one in `CLAUDE.md`. If the
   agent is unavailable, says `REVIEW FAILED`, or ran on another model, ask
   the owner to run
   `/code-review <level> --include-nits --include-pre-existing` on that model
   and wait for the findings. For a closing task, send `reviewer` the base commit and
   paths of the plan or audit too (`docs/plans/README.md`, "Closing a plan" or
   "Closing an audit"), so it reviews the whole change. Check each finding against the code: fix the ones that hold,
   a `nit` too, file a holding one outside this item that clears the filing bar as a new finding, and
   list the rest with the reason for `write-pr`. A `pre_existing` finding is
   outside this item, also in a changed file, unless this change made it
   worse. A finding with the item's cause (step 3) belongs to the item, also
   when it is `pre_existing` or under `Outside this change`: fix it here, or add
   it to the one issue that lists the places left. The reviewer puts findings about files
   the diff does not change under `Outside this change`. Fix one there that
   this item's change caused, such as a caller it broke. File the others
   that hold and clear the filing bar through the `to-issues` skill, each as a standalone issue that
   says `Found while #N`. A reply with a `Review tool fault` heading is not a
   full review: the `code-review` skill reviewed other files than the
   changed ones (#553). File a `type: fix` issue about the reviewer through
   the `to-issues` skill, with `Found while #N`, and say in the pull request
   that the review was by hand.
3. **Checks.** Run every check of "Before you finish" in `AGENTS.md` that
   applies, once, after the last edit, plus the plan's own rules (for a
   "same search" task: the conflicts column matches the baseline). An item
   that changes an agent in `.claude/agents/` or the steps of a skill also
   needs one run of that agent or skill on a test branch or fixture; keep
   its output for `write-pr`. A wording test does not replace the run.

## 6. Close

1. Close the item. An issue is closed by the pull request: its body starts with `Fixes #N` (`write-pr`), so nothing is
   ticked. An ordinary task never moves its plan or closes the parent. A
   closing task does, as `docs/plans/README.md` ("Closing a plan", "Closing an
   audit") says: the same change moves the plan to `docs/plans/done/` or marks
   the audit file as closed, and the pull request body also says
   `Fixes #<parent>`. Update
   the docs the item names and those for the area (`docs/plans/README.md`,
   docs table in `AGENTS.md`). Measured numbers go where the plan says.
2. Write the commit message, pull request and report with the `write-pr`
   skill.
3. Commit and open the pull request with its files unchanged, as "Working
   on items" in `AGENTS.md` says. When step 5 of `write-pr`
   applies (a correction, a change of scope, a preference), post its comment now.
4. Report to the owner: the short report from `write-pr`, with the question
   about each related follow-up. Before the
   session's last report (after CI and review answers too), run the second
   pass of `write-pr` step 5: the owner's messages since the pull
   request opened.
5. A comment on the pull request that says it conflicts with `main` is the
   "Pull request conflicts" workflow (GitHub sends no event for a conflict).
   Merge `origin/main` into the branch (no rebase, no force-push), resolve
   the conflicts, run the "Checks" of step 5 again (item 3), and push.
