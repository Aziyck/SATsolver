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
skill `/do-item` works on one issue at a time; `/write-plan` turns an idea into a design doc, `to-issues` turns a
source into issues, and `/retro` looks back on finished work.

The files in [`docs/reviews/`](../reviews/) are a closed archive: a line
that says `Moved to #N` names its issue.
Old IDs (A4, F14, MEM-4) stay at the start of their issue's title.

## Order of work

Take the first issue, going down this list, that can start: it is open,
every issue it is blocked by is closed, and it has no `needs-decision` or
`in progress` label. Statuses live on the issues, not here. Finished plans move to
[`done/`](done/).

A plan whose tasks are open is listed here, with its place in the order,
until its closing task closes.

1. [solver-techniques](solver-techniques.md): a fixed set of formulas, new CDCL techniques, and a comparison with MiniSat and CaDiCaL.
2. [preprocessor](preprocessor.md): make a formula smaller before the search, as a setting of each solver.

The two plans overlap, and the `blocked by` links hold the order:

- The preprocessor steps and their pages (#900 to #906) need nothing from
  solver-techniques. A second session can build them at the same time.
- The preprocessor is measured (#907) after the last CDCL technique (#887),
  with the formulas and the script of solver-techniques.
- The full run of solver-techniques (#893) waits until the preprocessor plan
  (#899) is closed.
- Both plans add fields to `sat_core/solver_registry.py`, so two sessions can meet
  a merge conflict there.

Free to do at any point: the open `type: fix` issues, whole-repo and solver
clean-up alike.

An accepted plan whose header says `Issues: none yet` gets its issues when
it reaches `main`: the "Plan issues" workflow runs `to-issues` on it, and a
second job without AI commits the header change. The session that wrote the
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
  label and post the comment, starting with your agent's comment prefix
  (`**Claude:**` in `CLAUDE.md`, `**Antigravity:**` in `GEMINI.md`,
  `**Vibe:**` in `AGENTS.md`) and ending with any session footer your
  instructions require. A session without a link writes `local session`.

  ```bash
  gh api repos/{owner}/{repo}/issues/N/labels -f "labels[]=in progress"
  gh api repos/{owner}/{repo}/issues/N/comments -f body='**<Agent>:** Working on this: <session link>, branch `<branch>`.'
  ```

- **Your own claim** names your session link or your branch. Go on with the
  item.
- **Another session's claim** stays with that session. When the owner names
  such an item, show the claim comment and its date, and ask whether to take
  the item over. After a yes, post your own claim comment.
- **Keep** the claim while you wait for the owner, for CI or for the merge,
  and when you ask for a larger model with the work still in your tree. The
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

Each plan and audit ends with a **closing task**, whose steps are in
[CLOSING.md](CLOSING.md).

## Worth it when

This field is the bar for an item whose purpose is speed or memory,
written before anything is measured, for example "at least 10% faster on
100-Queens in `scripts/solver_timings.py`, same conflict counts". The work goes
in this order: measure the current code; build a rough version and measure it;
below the bar, stop and report both numbers and the size of the change (files
and lines changed) to the owner, who keeps or drops the item; above it, build
it properly with tests and docs, measure again and report the numbers before
and after. The bar is set before the numbers are seen, so the decision does not
bend to them: above the bar it alone decides. Below it, a small change can
still be worth a small gain (OPT-2, #519), and only the owner can weigh that.

## Difficulty

Difficulty says how much can go wrong, not how long it takes or how big the
change is. Your agent instructions (`CLAUDE.md` or `GEMINI.md`) map it to a
model and a review. Mistral Vibe's rules are in `AGENTS.md`.

| Level | Means |
|---|---|
| easy | A local change with a clear "done when" and no hard trigger, also when it adds a test or users see it. |
| medium | Several parts must change together, or other code depends on what changes, but no hard trigger. |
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
- **Mutation testing:** `scripts/mutation_sample.py` (#674; run the script on
  itself in the background, ~20 s per mutant plus the full suite per survivor).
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
medium and hard, take hard; between easy and medium, take easy.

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

- The commit subject, the pull request title and the `Needs decision` field:
  [`ISSUE-FORMAT.md`](../../.claude/skills/to-issues/ISSUE-FORMAT.md). A
  decision that shapes the project also gets an ADR.
- **Three failed attempts.** After three different attempts to make the "done
  when" test pass, stop and leave the issue open. A wrong fix that looks done
  costs more than an open issue. Keep the work in the tree; in a cloud session,
  commit it and push the branch. Write each attempt, how it failed and the
  branch in a signed comment on the issue, because the next session reads only
  the issue. Release the claim ("Claims"). Report the same to the owner. What comes next depends on the
  difficulty:
  - easy or medium: it was rated too low. Swap the label to hard, start the
    comment with `Re-rated <date>: three failed attempts`, and name the
    model for hard items as the next step.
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
  line to the pull request. A hard follow-up joins only a session on
  the model for hard items: any other session files and reports it, and does
  not ask. Every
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
