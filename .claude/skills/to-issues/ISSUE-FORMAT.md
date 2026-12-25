# Issue format

What an issue of this repository looks like, and what each label means.
[ADR 0008](../../../docs/adr/0008-work-items-are-github-issues.md) records
the decision; the plan is
[github-issues.md](../../../docs/plans/done/github-issues.md).

## Title and commit subject

- An item with an ID has it as a prefix of its title: `A4. A large DIMACS
  file's text is sent and kept everywhere`, `PLP-3. <task>` (a plan task).
  Any other issue has only its title.
- An issue whose title starts with an ID (`A4.`, `PLP-3.`) gets the commit
  subject and the pull request title `<ID> (#N): ...`, for example
  `PLP-3 (#N): ...`. Any other issue gets `#N: ...`. A `#N` there is
  always an issue.

## Body

The item's fields, as the file format has them today; leave out a field
with nothing to say:

- `Problem` (a finding) or `What` (a task): what is wrong or missing, with
  the case that shows it. A finding that a session files also says how it clears
  the filing bar.
- `Fix` or `How`: the smallest change that works.
- `Worth it when`: the bar for a speed or memory item, set before measuring.
- `Done when`: behaviour that can be observed and tested.
- `Not hard`: why a matching hard trigger does not apply, only when the
  issue is rated below one.
- `Needs decision`: the question, the options and the recommendation, with
  the label. The owner answers in a comment; the next session rewrites it as
  `Decided (date): ...` and removes the label.
- Where it came from: `From the 2026-10-16 audit (A4)`, `Found while #N`,
  `Found by retro (<date>)`, or `From plan <name>, section <heading>` with a
  absolute link to the plan file on `main`
  (`https://github.com/Aziyck/SATsolver/blob/main/docs/plans/<name>.md#<anchor>`).
  A relative link breaks: an issue resolves it against `/issues/`.

Text is copied from the source item unchanged, apart from the `Blocked by`
line (it becomes a dependency) and the checkbox. Names, not line numbers;
snippets only for interfaces.

## Labels

Every issue has one `difficulty:`, one `area:` and one `type:` label. A parent
issue has the `plan` label instead (see "Dependencies and parents"). An idea
issue has only the `idea` label (see "Idea issues").

| Label | Means |
|---|---|
| `difficulty: easy` | a local change with a clear "done when" and no hard trigger, also when it adds a test or users see it |
| `difficulty: medium` | several parts must change together, or other code depends on what changes, but no hard trigger |
| `difficulty: hard` | matches a hard trigger or has an open design question; sets Opus and the review at level `high` (`docs/plans/README.md`, "Difficulty") |
| `area: solvers` | the fix touches `solvers/` most |
| `area: problems` | `problems/` |
| `area: sat_core` | `sat_core/` |
| `area: sat_web` | `sat_web/` |
| `area: frontend` | `frontend/` |
| `area: workflow` | skills, agents, hooks, CI, `AGENTS.md`, `CLAUDE.md` |
| `area: docs` | documentation only, outside the above |
| `type: fix` | existing code is wrong or worse than it should be (a bug, a risk, a clean-up); the work starts from a reproduction or from reading the code |
| `type: feature` | a task of a plan that builds something new; the work starts from the design |
| `needs-decision` | an owner question is open; work stops |
| `in progress` | a session works on this item; its comment names the session and the branch; other sessions skip it (`docs/plans/README.md`, "Claims") |
| `idea` | context for a future plan, not an item: `/do-item` skips it, and `/write-plan` turns it into a plan |
| `plan` | a parent issue (`Plan: <name>` or `Audit: <date>`) that groups the issues of one plan or audit; for sorting in the issues list |

The area is the folder the fix touches most; when two tie, the one that holds
the behaviour change. The difficulty is copied from the item and re-rated
against the hard triggers: a task whose fix matches a trigger (a file,
Pattern-setting: later tasks of the plan copy its output, or Plan closing:
the closing task of a plan or an audit, which is always hard) and has no
`Not hard` line gets `difficulty: hard`, and the body says why.

GitHub's nine default labels (`bug`, `enhancement`, ...) were deleted in
MIG-5; an agent offered `bug` next to `type: fix` would have to guess.
Each label has a GitHub description, the one-line "Means" above. Colours:
one per group (`difficulty:` green to red by level, `area:` one shared
colour, `type:` one shared colour, `needs-decision` yellow,
`in progress` teal, `plan` blue).

## Statuses

| Status | On GitHub |
|---|---|
| open | open issue |
| waiting | open, with a `blocked by` dependency or `needs-decision` |
| in progress | open, with the `in progress` label |
| done | closed as completed, by the merged pull request's `Fixes #N` |
| dropped | closed as not planned, with the reason in a closing comment |

An issue may start when it is open, every issue it is blocked by is closed,
and it has no `needs-decision` or `in progress` label.

## Dependencies and parents

- "Blocked by" is a GitHub issue dependency. A blocker that is already closed
  or done is left out. A blocker in another plan is a dependency across
  parents.
- A **parent issue** groups the issues of one plan or one audit as
  sub-issues: one sentence on what it delivers, the link to its file
  (`docs/plans/<name>.md`, or the archived audit file), and nothing copied
  from the file. Its title is `Plan: <name>` or `Audit: <date>`. It carries
  no difficulty or type label; it has the `plan` label, and `area:` only
  when all its children share one.
- The **closing task** of a plan or an audit is blocked by every other
  sub-issue of the parent; no other one is blocked by it.
- A finding met while working that clears the filing bar is a standalone `type: fix` issue with
  `Found while #N`. It becomes a sub-issue of a plan or an audit only when
  that cannot finish without it, and then it also blocks the task it holds up.

## Idea issues

An idea issue keeps the context for a future plan until `/write-plan` writes
it. Examples: the extension section of a finished plan, or a "later" note in
a guide.

- The title is `Idea: <what> (future plan)`.
- The body starts with one paragraph: it is not an item, do not start it with
  `/do-item`, write the plan with `/write-plan`, and close the issue when the
  plan exists.
- Then `From plan <name>, section <heading>` (or the doc it came from), and
  the source text copied unchanged, with what the plan must settle.
- It carries only the `idea` label. Without a `type:` label, the queue of
  `/do-item` never picks it.

## The `gh` calls

Created in this order, so every call has what it needs:

1. Labels (once):
   `gh api repos/{owner}/{repo}/labels -f name="difficulty: easy" -f description="..." -f color=...`
   (`color` is six hex digits, no `#`).
2. Each issue:
   `gh api repos/{owner}/{repo}/issues -f title=... -F body=@<file> -f "labels[]=..." --jq '"\(.number) \(.id)"'`,
   one `-f "labels[]=..."` per label; the output is its number and id. The
   parent comes first.
3. Each child as a sub-issue, right after it is created:
   `gh api repos/{owner}/{repo}/issues/<parent>/sub_issues -F sub_issue_id=<child id>`.
4. Each dependency, once both issues exist:
   `gh api repos/{owner}/{repo}/issues/<blocked>/dependencies/blocked_by -F issue_id=<blocker id>`.

The two `gh api` calls take an issue's **id**
(`gh api repos/{owner}/{repo}/issues/<n> --jq .id`), not its number, as an
integer: `-F`, since `-f` sends a string and gets a 422. A link that already
exists also gets a 422 ("may not contain duplicate sub-issues" in MIG-5);
on a rerun, read the parent's `sub_issues` or the issue's
`dependencies/blocked_by` first and skip a link that is there.

Both endpoints worked through `gh api` in MIG-5 (2026-11-30, a local
session). If one is not reachable, stop and ask the owner. The fallback is a
`Blocked by: #N` line in the body.
