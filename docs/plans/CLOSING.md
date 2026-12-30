# Closing plans and audits

This file gives the steps of a closing task. A section that it names in quotes
and does not have, such as "Statuses and closing an item", is in
[`README.md`](README.md).

## Closing a plan

Every plan ends with one **closing task**, titled
`<PREFIX>-<n>. Close the plan`. `to-issues` makes it with the other tasks of
the plan, rated hard, and blocked by every other task of the plan. An
ordinary task never moves a plan to `done/` and never closes the parent
issue: when the last tasks run in parallel, each session sees the others
still open, so only a task that waits for all of them can close the plan.

The closing task, in this order:

1. **Check the reviewer.** A change to the agent or review tool can make the
   review weaker without a sign (#487, #643). Run
   `python scripts/review_check.py <scratchpad>/branch`. It checks out a small
   change with known defects in a new repository, and prints the prompt and the
   list of defects. Send the `reviewer` agent that prompt and nothing else: it
   must not know that the change is a test. Compare the reply with the list,
   then delete the folder. The reply must name all three defects (and include
   the reviewer header required by `CLAUDE.md` or `GEMINI.md`). When it misses
   one, stop, tell the owner, and file it as a fault of the review tool
   (`.claude/skills/to-issues/ISSUE-FORMAT.md`, "An issue about the review tool").
2. **Review the whole plan.** Run the `reviewer` agent at level `high` on
   the plan's whole change, not on one task. First run
   `git fetch origin main`. A cloud session can have a
   shallow clone, which leaves out older commits without a warning. So when
   `git rev-parse --is-shallow-repository` prints `true`, run
   `git fetch --unshallow origin` first. The plan's commits carry the
   subject `<PREFIX>-<n> (#N): ...`; list them with
   `git log --format=%h --grep '^<PREFIX>-[0-9]* (#' origin/main`.
   Send the reviewer two things:
   - the base commit: the parent of the oldest of those commits
     (`git rev-parse <oldest>^`);
   - the paths: every file those commits changed
     (`git show --name-only --format= <commit>` for each), and the files of
     the closing branch (`git merge-base origin/main HEAD`, then
     `git diff --name-only <that ID>`).

   The diff from that base also holds other work merged into the same files
   meanwhile. A finding in a line that no plan commit changed is not
   fixed in the closing task: step 4 says whether it is filed.
3. **Test the tests.** When the plan changed Python files in `sat_core/`,
   `sat_web/`, `problems/` or `solvers/`, run
   `python scripts/mutation_sample.py --since <base commit> <those files>`.
   The script makes one small bug at a time, a mutant, and runs the tests.
   Run it without `--quick`, so that each survivor also meets the whole suite.
   The base commit is the one of the review. Leave out the files that no
   longer exist, and give a renamed file its current name. Read each mutant
   that survived, which means that no test failed. One that shows a missing
   test is a finding of the review. Write that test in this change; when it is
   too big for that, file it, whatever the filing bar says. There is no target score. A plan that
   changed only the frontend skips this step.

   In a cloud session, a background command is killed after 2 hours at most,
   and a mutant takes about 1 to 2 minutes. So plan for at most 40 mutants in
   one run:
   - Count first: with `--per-module 0`, the command prints the number of
     places for a mutant in each file, and runs no test.
   - Divide the total by 40 and round up. For 3 parts, run the command three
     times, with `--part 1/3`, `--part 2/3` and `--part 3/3`. Give each part
     the same files, and do not change the files until the last part ends.
   - Add `--workers 2` to each run, which tests two mutants at the same time.
     Four workers were hardly faster than two in a run of 10 mutants (#746).
   - Start a part when the one before it has ended, with no other heavy job.
     Too much load can push a test past a time limit, which counts as killed.
   - A `TIMEOUT` in the output is a mutant that reached the time limit of the
     run. When its change cannot cause an endless loop or a wait that never
     ends, run its part again without `--workers` and with `--timeout 300`.
   - Give each run the 2-hour limit, because the default limit is shorter.
   - A mutant that survives takes longer, because the whole suite also runs.
     When a run is killed before its last line, split that part in two: part
     `2/3` becomes `2/6` and `5/6`.

   The pull request of the closing task gives the number of killed and
   surviving mutants, and how many survivors showed a missing test.
4. **File what it finds.** Each finding that holds and clears the filing bar
   ("Statuses and closing an item") becomes a standalone
   `type: fix` issue that says `Found while #<closing task>`. A finding that
   blocks the plan's goal is fixed in this change. When the fix is too big
   for it, it is filed, whatever the filing bar says, and the issue becomes a sub-issue of the plan's parent and blocks the
   closing task; the closing task stays open until it is closed.
5. **Close the plan.** Move the plan to [`done/`](done/) (fix its relative
   links and the links to it), and move decisions worth keeping into an ADR.
   The pull request body says `Fixes #<closing task>` and `Fixes #<parent>`.

The report to the owner then answers one question against the plan's goal:
what can the owner still not do that the goal promised (how to install it,
where to switch it on, where the result shows)? At most three lines, about
the goal only; it becomes an issue when the owner asks for that.

### Closing an audit

Every audit ends with a closing task too, `A<n>. Close the audit`, under the
audit's parent issue. `to-issues` makes it with the audit's other issues, as
`type: fix`, so it is in the queue like them. It
follows the steps of "Closing a plan", with these differences:

- **The commits (step 2).** The IDs of an audit's items do not mark its
  commits, because every audit uses the letter A. Find the commits by issue
  number. First list the sub-issues of the parent, then the commits whose
  subject names one of them. For the sub-issues 578 and 579:

  ```bash
  gh api --paginate "repos/{owner}/{repo}/issues/<parent>/sub_issues?per_page=100" --jq '.[].number'
  git log --format='%h %s' origin/main | grep -E '^[0-9a-f]+ [^:]*#(578|579)[,):]'
  ```
  (On Windows PowerShell, use `Select-String -Pattern '^[0-9a-f]+ [^:]*#(578|579)[,):]'`.)
- **The goal (step 4 and the report).** The goal of an audit is that each of
  its findings is fixed. So a finding that is not fully fixed, or a bug that
  one of the fixes added, blocks the goal.
- **The file (step 5).** The audit file stays in `docs/reviews/`. Add a
  paragraph below its title: `Closed on <date> with [#N](<link>) (A<n>)`, as in
  the [2026-12-19 audit](../reviews/2026-12-19-audit.md). The pull request body
  still says `Fixes #<closing task>` and `Fixes #<parent>`.
