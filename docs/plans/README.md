# Plans and the work queue

Open work is GitHub issues on
[Aziyck/SATsolver](https://github.com/Aziyck/SATsolver/issues)
([ADR 0008](../adr/0008-work-items-are-github-issues.md)):

- **`type: fix`**: a finding about the code as it is (a bug, a risk, a
  clean-up). A deliberate review of the code, such as the
  [2026-10-16 audit](../reviews/2026-10-16-audit.md), groups its findings
  under one parent issue; a finding met while working is a standalone issue.
- **`type: feature`**: a task of a plan. A plan is an engineering design doc
  in this folder, written and reviewed in a pull request before its tasks
  exist ([design doc format](../../.claude/skills/write-plan/DESIGN-DOC-FORMAT.md));
  its tasks are the sub-issues of its parent issue.
- **`idea`**: the context for a future plan, kept until `/write-plan` writes
  the plan. It is not an item, and `/do-item` skips it.

What an issue holds, what each label means and the `gh` calls that make one:
[`ISSUE-FORMAT.md`](../../.claude/skills/to-issues/ISSUE-FORMAT.md). The
skill `/do-item` (`/do-item-hard` for a hard item) works on one issue at a
time; `/write-plan` turns an idea into a design doc, `to-issues` turns a
source into issues, and `/retro` looks back on finished work. Words such as
*item*, *case* or *run* are defined in [`GLOSSARY.md`](../../GLOSSARY.md);
decisions are recorded in [`docs/adr/`](../adr/).

The files in [`docs/reviews/`](../reviews/) are a closed archive: every item
open there on 2026-11-30 became an issue, and its line says `Moved to #N`.
Old IDs (A4, F14, MEM-4) stay at the start of their issue's title.

## Working in Codex

Type `$do-item B1`, `$do-item-hard F11`, or `$write-plan <idea>`, or select
a skill from `/skills`. [Repository skills](../../.agents/skills/) use the
same queue, labels, area rules and done-when checks as Claude Code.

The skills in `.agents/skills/` may lag behind `.claude/skills/`. Before you
use one, compare the two, and rewrite it for what Codex can do.

| Work | Model | Reasoning |
| --- | --- | --- |
| Easy and medium items | GPT-6.2 Sol | High |
| Hard items | GPT-6.2 Astra | Extra high |
| Independent review of medium and hard items | GPT-6.2 Astra | High |

The [project config](../../.codex/config.toml) sets the Sol default, and the
[reviewer](../../.codex/agents/wizsat-reviewer.toml) uses Astra. For a hard
item, select Astra before invoking the skill. In the CLI, start with
`codex -m gpt-6.2-astra -c 'model_reasoning_effort="xhigh"'`.

The [Codex do-item evals](../../.agents/skills/do-item/evals/README.md)
reuse the offline GitHub fixture. Run the evals separately when assessing
changes to skill behaviour.

## Order of work

Take the first issue, going down this list, that can start: it is open,
every issue it is blocked by is closed, and it has no `needs-decision` or
`in progress` label. Statuses live on the issues, not here. Finished plans move to
[`done/`](done/).

A plan whose tasks are open is listed here, with its place in the order,
until its closing task closes.

1. [tagged-benchmarks](tagged-benchmarks.md): benchmarks with the same tag start together, run one at a time and are exported together.

Free to do at any point, when there is time or when the code is being
touched anyway: the open `type: fix` issues, whole-repo and solver clean-up
alike.

An accepted plan whose header says `Issues: none yet` gets its issues when
it reaches `main`: the "Plan issues" workflow runs `to-issues` on it, and a
second job without AI commits the header change. The Claude Code session that wrote the
plan waits for the run and checks the issues against the plan and the code.
When that run fails (its log says why), or that session is gone,
`/write-plan issues <name>` does the same by hand.

To list the open issues:
`gh api --paginate "repos/{owner}/{repo}/issues?state=open&per_page=100" --jq '.[] | select(.pull_request | not) | "#\(.number) \(.title) [\([.labels[].name] | join(", "))]"'`.

## Claims

A session **claims** its item, so that no other session picks it or suggests
it to the owner. An item with the `in progress` label is claimed. The newest
claim comment says by whom.

- **Claim** the item after the pick and before any work. Read its labels again
  first: another session may have claimed it since the pick. Then add the
  label and post the comment, with the footer when the session's instructions
  give one. A session without a link writes `local session`. Codex starts the
  comment with `**Codex:**`.

  ```bash
  gh api repos/{owner}/{repo}/issues/N/labels -f "labels[]=in progress"
  gh api repos/{owner}/{repo}/issues/N/comments -f body='**Claude:** Working on this: <session link>, branch `<branch>`.'
  ```

- **Your own claim** names your session link or your branch. Go on with the
  item.
- **Another session's claim** stays with that session. When the owner names
  such an item, show the claim comment and its date, and ask whether to take
  the item over. After a yes, post your own claim comment.
- **Keep** the claim while you wait for the owner, for CI or for the merge,
  and when you name `/do-item-hard` with the work still in your tree. The
  merge closes the issue, so a finished item needs no release.
- **Release** the item when the work ends without a merge: the owner drops it,
  its pull request is closed unmerged, three attempts failed, or no red loop
  can be built. Do it only when the newest claim is your own.
  `gh api -X DELETE "repos/{owner}/{repo}/issues/N/labels/in%20progress"`

A claim **expires** after 2 days without a new claim or a pushed commit on its
branch, unless an open pull request comes from that branch or says `Fixes #N`.
A session that works longer without a push posts a new claim comment. The "Expire claims"
workflow then removes the label and comments on the issue. It also removes the
label from closed issues, so a session does nothing after the merge. A claim
from before the issue was last closed does not count.

When you continue after a wait, check that the claim is still yours: read the
labels and the newest claim comment. When it expired and nobody took the item,
claim it again. When another session claimed it, stop and tell the owner.

## Closing a plan

Every plan ends with one **closing task**, titled
`<PREFIX>-<n>. Close the plan`. `to-issues` makes it with the other tasks of
the plan, rated hard, and blocked by every other task of the plan. An
ordinary task never moves a plan to `done/` and never closes the parent
issue: when the last tasks run in parallel, each session sees the others
still open, so only a task that waits for all of them can close the plan.

The closing task, in this order:

1. **Check the reviewer.** A new version of Claude Code can make the review
   weaker without a sign (#487, #643). Run
   `python scripts/review_check.py <scratchpad>/branch`. It checks out a small
   change with known defects in a new repository, and prints the prompt and the
   list of defects. Send the `reviewer` agent that prompt and nothing else: it
   must not know that the change is a test. Compare the reply with the list,
   then delete the folder. The reply
   must name all three defects and give the Claude Code version. When it
   misses one, stop, tell the owner, and file it as a fault of the review tool
   ("Statuses and closing an item"). The step checks the review tool of Claude
   Code, so a Codex session skips it.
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
     run. When its change cannot cause an endless loop, run its part again
     without `--workers`.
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
- **The goal (step 4 and the report).** The goal of an audit is that each of
  its findings is fixed. So a finding that is not fully fixed, or a bug that
  one of the fixes added, blocks the goal.
- **The file (step 5).** The audit file stays in `docs/reviews/`. Add a
  paragraph below its title: `Closed on <date> with [#N](<link>) (A<n>)`, as in
  the [2026-12-19 audit](../reviews/2026-12-19-audit.md). The pull request body
  still says `Fixes #<closing task>` and `Fixes #<parent>`.

## Rules for writing one

These hold for every issue, whoever writes it:

- **One commit, one session.** An item that needs more is split, or becomes
  a design doc.
- **One owner.** A piece of work is described in one place; other places link
  to it by its issue number.
- **Done when** is behaviour ("a POST from a foreign Origin gets 403"), not
  an activity ("add a check"). The session that takes the item writes it as
  a test first and watches it fail. For a pure refactor it is "the existing
  tests pass, and the conflict counts of `scripts/solver_timings.py` are
  unchanged".
- **An agent or a skill is run.** An item that changes an agent in
  `.claude/agents/`, or the steps of a skill so that the agent does
  something else, has a "Done when" that includes one run of that agent or
  skill on a test branch or fixture. The pull request shows the run's output
  (#487 did). A test of the wording may stay as a guard. It does not replace
  the run: #370 passed its wording test, and the reviewer still read the
  wrong target (#487, #543).
- **Names, not line numbers.** Refer to files, functions, settings and
  behaviour. Line numbers are stale after the first edit.
- **Snippets only for interfaces:** a setting name, a JSON shape, a function
  signature, a command to run. No implementation code: it goes stale and gets
  copied even when wrong.
- **Worth it when** is the bar for an item whose purpose is speed or memory,
  written before anything is measured, for example "at least 10% faster on
  100-Queens in `scripts/solver_timings.py`, same conflict counts". The work
  goes in this order: measure the current code; build a rough version and
  measure it; below the bar, stop and report both numbers and the size of
  the change (files and lines changed) to the owner, who keeps or drops the
  item; above it, build it properly with tests and docs, measure again and
  report the numbers before and after. The bar is set before the numbers
  are seen, so the decision does not bend to them: above the bar it alone
  decides. Below it, a small change can still be worth a small gain (OPT-2,
  #519), and only the owner can weigh that.

## Difficulty

Difficulty says how much can go wrong, not how long it takes or how big the
change is. `CLAUDE.md` maps it to a model and a review.

| Level | Means |
|---|---|
| easy | A local change, covered by existing tests, with a clear "done when". Nothing subtle, and no hard trigger. |
| medium | Several files or new tests, or a behaviour users see, but no subtle interaction and no hard trigger. |
| hard | The change matches a hard trigger below, or has an open design question. |

**Hard triggers.** An item is hard when its fix matches any of these, however
small the change. A one-line change in a hard area is hard.

- **Concurrency:** `sat_web/manager.py`, `sat_core/parallel.py`,
  `sat_core/runtime.py`, `sat_core/solver_process.py`,
  `frontend/src/api/live.ts`; any lock, thread,
  process or queue; a race between two channels (a REST reply and a
  WebSocket event).
- **Stopping:** how Stop, Skip or a timeout is handled, or which event ends a
  job.
- **Security:** `LocalOnlyGuard`, what the server serves, file downloads.
- **Stored data:** the database schema or a migration (`sat_web/store.py`).
- **Solvers:** a solver's hot loop (propagation, the main search loop,
  flips), or a change meant to alter a solver's search or results. A
  solver change outside the loops that keeps the search, proven by unchanged
  conflict counts, is not hard by this trigger.
- **Pattern-setting:** the first task of a plan whose output later tasks of
  the plan copy (a tone, a pattern, a template). Each later task repeats a
  mistake in it, so it is built and reviewed on the hard level, however
  small it is. Only a task that later tasks copy matches: the first task of
  a plan whose tasks are independent does not.
- **Failed attempts:** three attempts at the item failed (see "Statuses and
  closing an item").
- **Plan closing:** the closing task of a plan or an audit (see "Closing a
  plan"). It reviews the whole plan or audit at level `high`, so it is always hard, and a
  `Not hard:` line does not apply to it.

An item that matches a trigger is rated lower only with a `Not hard:` line
in its body that says why the trigger does not apply. When unsure between
two levels, take the higher one.

The rating is checked twice: `/do-item` compares the files the fix will
touch with the triggers before starting, and the files in the diff before
the review, and swaps the `difficulty:` label when a trigger matches.

## Statuses and closing an item

| Status | On GitHub |
|---|---|
| open | open issue |
| waiting | open, with a `blocked by` dependency or the `needs-decision` label |
| in progress | open, with the `in progress` label: a session claimed it ("Claims") |
| done | closed as completed, by the merged pull request whose body starts with `Fixes #N` (a documentation-only commit pushed to `main` carries `Fixes #N` in its body) |
| dropped | closed as not planned, with the reason in a closing comment |

- The commit subject and the pull request title are `<ID> (#N): ...` for an
  issue whose title starts with an ID (`A4.`, `PLP-3.`: `PLP-3 (#N): ...`)
  and `#N: ...` for any other, so `git log --grep "(#N)"` or `--grep "^#N:"`
  finds the change.
- A `Needs decision` question sits in the issue body, with the label. The
  owner answers in a comment; the next session rewrites it as
  `Decided (date): ...` and removes the label. A choice that shapes the
  project also gets an ADR.
- **Three failed attempts.** After three different attempts to make the "done
  when" test pass, stop and leave the issue open. A wrong fix that looks done
  costs more than an open issue. Keep the work in the tree; in a cloud session,
  commit it and push the branch. Write each attempt, how it failed and the
  branch in a signed comment on the issue, because the next session reads only
  the issue. Release the claim ("Claims"). Report the same to the owner. What comes next depends on the
  difficulty:
  - easy or medium: it was rated too low. Swap the label to hard, start the
    comment with `Re-rated <date>: three failed attempts`, and name
    `/do-item-hard <ID>` as the next step.
  - hard: the owner decides.
- A **new finding** met along the way (a bug, a weak spot, a review finding
  left unfixed) that clears the filing bar is filed the moment it is found,
  through the `to-issues` skill: a standalone `type: fix` issue whose body says
  `Found while #N`. It goes into the pull request body and the report to the
  owner; the fix waits for its own session, except for a related follow-up.
- A **related follow-up** is a new finding whose fix needs the same files as
  the current item, or continues the same change. File it first, as every new
  finding. Then ask the owner one question in the report: add it to this pull
  request, or leave it for later? Recommend one of the two. After a yes, claim
  its issue ("Claims"), fix it with its own failing test, have the new change
  reviewed at the level of the harder of the two items, and add its `Fixes #N`
  line to the pull request. A hard follow-up joins only a `/do-item-hard`
  session: a `/do-item` session files and reports it, and does not ask. Every
  other finding waits for its own session. A place with the same
  cause as the item is not a follow-up: the item covers it.
- The **filing bar**: a session files a finding only when at least one of these
  holds, and the issue's `Problem` says which one.
  - Somebody meets it in normal use: a user of the app on a supported setup, or
    a normal session or CI run for the tooling.
  - It loses or damages stored data.
  - It gives a wrong result: a status, a model, a benchmark number, or a check
    that passes when it must fail.
  - It is a security hole.

  A finding below the bar gets one line under `## Known gaps` in the pull
  request and in the report to the owner, with the reason, and no issue.
  Examples: a rare fault that must meet
  a second rare fault, a setup that an ADR calls unsupported, or a better
  message for an error that is already shown. The bar does not cover a fault
  that this change caused: fix that one here. The owner can have any finding
  filed.
- An issue about a **fault of the review tool** (the `reviewer` agent, the
  `code-review` levels it runs, or a check in "Before you finish") names the
  date the fault started. It also lists the pull requests merged with a review
  since that date. The issue closes only when each of those pull requests has
  a second review, or when an audit issue that lists them exists. A fixed
  fault does not make the earlier reviews good: after #487 was fixed, 30 pull
  requests stayed without a second review (#554).
