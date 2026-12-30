---
name: do-item
description: "Work one item: a GitHub issue (#12, or an old ID such as A4 that its title starts with), a plan name, a pasted bug report, or the next item in the work queue. Test-first, reviewed, closed."
argument-hint: "[#N, old item ID, plan name or bug report; empty for the next item]"
---

Work exactly one item: $ARGUMENTS

`docs/plans/README.md` holds the rules for the order of work, claims,
difficulty, the filing bar and closing an item. `AGENTS.md` holds the branch
rules and the final checks, and your agent instructions (`CLAUDE.md` or
`GEMINI.md`) hold the model, comment prefix and review rules for each
difficulty. This skill gives the order to work in.

## 1. Pick the item

When the permission check refuses the braces in `{owner}/{repo}`, write the
repository from `git remote get-url origin`.

- **An issue (`#12` or `12`):** read `gh api repos/{owner}/{repo}/issues/12`,
  `gh api --paginate repos/{owner}/{repo}/issues/12/comments`, and what blocks it:
  `gh api --paginate repos/{owner}/{repo}/issues/12/dependencies/blocked_by --jq '.[] | "#\(.number) \(.state)"'`.
  Read the plan section that the body links. When `gh` cannot read the issue,
  tell the owner and stop.
- **An old ID (`A4`, `opt-7`):** the open issue whose title starts with it:
  `gh api --paginate "repos/{owner}/{repo}/issues?state=open&per_page=100" --jq '.[] | select(.pull_request | not) | select(.title | ascii_upcase | startswith("<ID>. " | ascii_upcase)) | "#\(.number) \(.title)"'`.
  Then read that issue as above. With no open issue the item is closed: tell
  the owner and stop.
- **A plan name:** the `Issues:` line of its header. `#N`: the first
  sub-issue of that parent that can start, in the parent's order
  (`gh api --paginate repos/{owner}/{repo}/issues/N/sub_issues`).
  `none yet`: the "Plan issues" workflow has not made them; tell the owner
  that `/write-plan issues <name>` makes them by hand, and stop.
- **Nothing:** the first item that can start in "Order of work", then the
  open `type: fix` issues, lowest number first:
  `gh api --paginate "repos/{owner}/{repo}/issues?state=open&direction=asc&per_page=100" --jq '.[] | select(.pull_request | not) | select(any(.labels[]; .name == "type: fix")) | "#\(.number) \(.title) [\([.labels[].name] | join(", "))]"'`.
  Name any accepted plan with `Issues: none yet` that you pass. When nothing
  can start, say what each open item waits for.
- **A bug report without an ID:** its "done when" is that the symptom no
  longer happens. Once step 2 reproduces it, file it through the `to-issues`
  skill as a `type: fix` issue, claim it, and work that issue.

For a plan task, read the whole plan and build inside its design. A rejected
option stays rejected.

**Can it start?** It is open, everything that blocks it is closed (also a
`Blocked by: #N` line in its body), and it has no `needs-decision` or
`in progress` label. Settle this before you read the item's
code. In the queue, skip an item that cannot start. When the owner named
it, change nothing, tell the owner why, and stop:

- blocked: name the blocker;
- `needs-decision`: when a comment holds the owner's answer, write it into the
  body as `Decided (<date>): ...`, remove the label and go on. Else give the
  owner the question, the options and the recommendation;
- claimed by another session: show the claim comment and ask whether to take
  it over. A claim with your own session or branch is yours: go on.

**Re-rate it.** Compare the files the fix will touch with the hard triggers.
On a match, when the item is not hard already and its body has no `Not hard:`
line, swap the label
(`gh api repos/{owner}/{repo}/issues/N/labels -f "labels[]=difficulty: hard"`,
`gh api -X DELETE "repos/{owner}/{repo}/issues/N/labels/difficulty:%20<old>"`)
and comment `<agent prefix> Re-rated <date>: <trigger>` (prefix from
`CLAUDE.md` or `GEMINI.md`).

**The model gate.** Follow the model rule in your agent instructions:
- In Claude Code (`CLAUDE.md`): compare the session's model with the item
  (easy and medium need Sonnet or larger; hard needs Opus or larger). When it
  is too small, change nothing and end the turn with
  `"<ID> is <difficulty>: switch this session to <model>, then say go"`.
  After the answer, check again. When it is larger than needed, say so in one
  line and go on.
- In Antigravity (`GEMINI.md`): skip self-checked model gating (the owner picks
  model and effort in the UI/CLI). If the item was re-rated to `difficulty: hard`,
  inform the owner before building so they can adjust model or effort if needed.

**Claim it**, as "Claims" says: read the labels again, then add the label and
post the comment. When you continue after a wait, check that the claim is
still yours.

**An open choice.** When a hard item leaves a choice open that would need an
ADR, end the turn with the question before any code: two or three options, what each
costs, the recommended one first. Go on only after the owner has chosen; a
follow-up question from the owner is answered, not taken as a choice. For a choice about how processes or
messages flow, add a mermaid diagram in a scratchpad `.md` file.

Tell the owner which item you claimed, its "done when", its difficulty and
the files you expect to touch.

## 2. Go red

Read the code the item names and confirm its claim, with the conditions
around each call it quotes. When the claim is wrong, tell the owner and stop
before you write a test.

Then build a **tight red loop**: one command that fails because of this exact
item, in seconds, with the same verdict on every run. Everything after this
step consumes it.

- **A bug, a finding or a plan task:** a failing test from the "done when".
  When no test can reach the problem, a script against a running server. A
  plan task goes in slices: one test red, make it pass, then the next.
- **A refactor, or a speed or memory item:** the loop is a **baseline**, the
  output of what the plan or item names (for solvers, the tests and
  `python scripts/solver_timings.py`), saved before you touch code. "Worth it when" in `docs/plans/README.md` says what to do with
  the numbers.

Before trusting a test, name one wrong implementation it would catch: a
flipped comparison, a skipped case, an answer that is off by one. If none
comes to mind, the assertion is too loose. A test of a checker or a
validator includes an input it must reject.

A **visible change** (the rule at the top of `scripts/check_pull_request.py`
decides) also gets its before screenshots now, because the before state is
gone after the fix:
`python scripts/screenshots.py shoot main <scratchpad>/before <path>...`, with
`--setup <file.json>` for a page that needs data and `--script <file.mjs>`
for one that needs clicks. Keep the addresses for `write-pr`.

**Done when** you have seen the command fail for the item's reason (not for
a typo or a missing import), or saved the baseline, and a visible change has
its before screenshots. If no loop can be built after a real attempt, say
what you tried and what you would need, and stop.

## 3. Find the cause (bugs and findings)

Confirm that the cause the item names still holds. If it is different, tell
the owner before you fix it.

Name the cause in one sentence and search the code for every place with that
cause. The item covers all of them: each gets a failing test and the fix.
For each hit of the search that you leave, note why:

- **another cause:** left alone;
- **an open issue names it:** take it in (claim it, add its `Fixes #N`) only
  when it can start and the model gate allows it;
- **too much for one session:** file one issue that lists the places left.
  Hold the cause against the filing bar once, not once for each place.

Keep the search command and what happened to each hit for the pull request
and the report.

## 4. Build

- Make the smallest change that turns the test green. The fix an item names
  is the default. Use the interfaces a plan names as written.
- **Rulings.** Where the item is silent and the choice is cheap to undo,
  decide, and record
  `Ruling: <what> - <why> - <what it costs if wrong>`. A choice that avoids
  changing a shared catalogue, an API shape or a stored format is not cheap
  to undo: ask the owner one short question with a recommendation. The cost
  of the change, a difficulty level or a hard trigger is never the reason
  for a ruling.
- When the right fix needs a file that matches a hard trigger, do not design
  around it: re-rate the item and pass the model gate again. The work stays
  in the tree.
- Also stop and ask for: an action that can lose data or cannot be undone, anything
  security-sensitive, something the plan's Non-goals exclude, or a design
  that does not work.
- Three failed attempts end the build: follow that rule in
  "Statuses and closing an item".
- Stay inside the item. Another problem that clears the **filing bar** is
  filed now through the `to-issues` skill as a `type: fix` issue with
  `Found while #N`; one below it is a line under `## Known gaps`. For a
  **related follow-up**, ask the owner in the report, as "Statuses and
  closing an item" says; do not fix it before a yes.

## 5. Verify

1. **Re-rate from the diff.** `git add -N .`, then
   `git merge-base origin/main HEAD`, then `git diff --stat <that ID>`. When
   a file matches a hard trigger, re-rate as in step 1 (with its two
   conditions) and pass the model gate. After a switch, read the whole diff before the review.
2. **Mutants**, for a hard item that changed Python files in `sat_core/`,
   `sat_web/`, `problems/` or `solvers/`. A closing task skips this and runs
   them as `docs/plans/CLOSING.md` says. Before the review, run:
   `python scripts/mutation_sample.py --quick --workers 2 --since <merge base> <those files>`
   - Leave out a deleted file. Count the places first with `--per-module 0`.
     With more than 40 places, give `--per-module <N>` so that at most 40 run.
   - Run it in the background with the 2-hour limit, and no other heavy job.
     When it is killed before its last line, split the run with `--part`.
   - Read each survivor, a mutant that passed the test files that import its
     module. When it shows a missing test and no other test file covers the
     line, write the test.
   - After new tests, run the same command again: their mutants are now killed.
     Check each `TIMEOUT` as the script's help text says.
   - For the pull request, keep the number of places that `--per-module 0`
     printed, and the killed and survived counts of each run.
3. **Review** a medium or hard item: dispatch the `reviewer` agent with the
   level and the `Ruling:` lines (following your agent instructions in
   `CLAUDE.md` or `GEMINI.md`), and leave the working tree alone until it
   replies. For a closing task, also send the base commit and paths
   (`docs/plans/CLOSING.md`).
   - Check the reviewer's header line against your agent instructions
     (`CLAUDE.md` or `GEMINI.md`). When it is wrong, the agent is unavailable,
     or it says `REVIEW FAILED`, stop and ask the owner to run the review by
     hand (in Claude Code: `/code-review <level> --include-nits --include-pre-existing`
     on the review model) and wait.
   - Check each finding against the code, and fix the ones that hold, a
     `nit` too. A finding with the item's cause belongs to the item, also
     when it is `pre_existing` or under `Outside this change`. Any other
     `pre_existing` finding is outside this item, also in a changed file,
     unless this change made it worse. So is one under
     `Outside this change`, unless this change caused it. Outside ones that
     hold and clear the filing bar become issues, as in step 4. Each finding
     left unfixed gets its reason (**Findings left unfixed**, `write-pr`
     step 4).
   - A reply with a `Review tool fault` heading is not a full review: file a
     `type: fix` issue about the reviewer, and say in the pull request that
     the review was by hand.
4. **Checks.** Run "Before you finish" in `AGENTS.md` once, after the last
   edit, plus the plan's own rules. With a baseline from step 2, run its
   command again; when the search must stay the same, the conflicts column
   matches. An item that changes an agent or the
   steps of a skill also needs one run of that agent or skill on a test
   branch or fixture; keep the output for `write-pr`.

## 6. Close

1. Update the docs the item names and those for the area (docs table in
   `AGENTS.md`). The pull request closes the issue with `Fixes #N`. An
   ordinary task never moves its plan or closes the parent; a closing task
   follows `docs/plans/CLOSING.md`.
2. Write the commit message, the pull request and the report with the
   `write-pr` skill. Commit, and open the pull request.
3. Report to the owner, with the question about each related follow-up.
   When step 5 of `write-pr` applies (a correction, a change of scope, a
   preference), post its comment. Before the session's last report, run the
   second pass of `write-pr` step 5.
4. A comment that says the pull request conflicts with `main` comes from the
   "Pull request conflicts" workflow. Merge `origin/main` into the branch (no
   rebase, no force-push), resolve the conflicts, run the checks of step 5 again, and
   push.
