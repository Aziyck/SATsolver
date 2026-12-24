---
name: to-issues
description: "Issues from a source: an accepted design doc (Issues: none yet), an audit's open items, or a finding met while working. Sets labels, dependencies and a parent issue. `draft` writes them to a folder and creates nothing."
argument-hint: "[draft] <plan name | audit file | findings>"
model: sonnet
effort: high
---

Make issues from: $ARGUMENTS

Model-invoked on purpose: `write-plan`, `retro` and `do-item` file their
issues through this skill, and a user-invoked skill cannot be reached by
another skill.

Read [`ISSUE-FORMAT.md`](ISSUE-FORMAT.md) first: the issue, its labels and
the `gh` calls. Your output is issues and the header of one plan file.

Two modes. With `draft` first in the arguments you are in **draft mode**: you
only write files into a folder, and every `gh` call you run is a read:
`gh api` with no `-f`, `-F`, `--field`, `--raw-field`, `--input`, and no
`-X` other than `GET`. Without it you
create the issues, once the owner has seen the drafts of this source or has
said to go ahead.

## 1. Pick the source

- **A plan name:** `docs/plans/<name>.md`.
  - A plan in the design doc form
    ([`DESIGN-DOC-FORMAT.md`](../write-plan/DESIGN-DOC-FORMAT.md)) whose header
    says `Issues: none yet` has no task list: cut its Requirements into tasks
    (step 2).
  - A plan whose header already has `Issues: #N` or a link to a parent issue
    has its issues: stop and say so.
- **An audit file** (`docs/reviews/<date>-audit.md`): each `- [ ]` item, and
  the audit's closing task (step 2).
- **Findings:** the ones named in the conversation that clear the filing bar
  (`docs/plans/README.md`, "Statuses and closing an item"), and each one that
  the owner asked for or accepted. Standalone: no parent.

The folder for the drafts: the scratchpad when the system prompt names one,
`mkdir -p` first.

**Done when** you can list the source's open items (or, for a new plan, its
requirements) and their IDs.

## 2. Slice, and add the closing task

**An audit file:** its items are already cut, one commit each. Add only its
closing task, below.

**A new design doc:** cut the MUST and SHOULD requirements into **tasks**:
each is one commit and one session, ends on observable behaviour, and cuts
through the layers it needs rather than doing one layer of everything. Test
the slice: could a session that has read only this issue and the plan section
finish it? If not, split it or give it the missing link.

Name a task `<PREFIX>-<n>. Title` with a short prefix for the plan. A
requirement becomes the task's `Done when`; a failure path or a quality target
that the design names must be one task's `Done when` too, so nothing the
design promises is left without an issue.

Then add the plan's **closing task**, `<PREFIX>-<n>. Close the plan`, with
the next free number. It is the last task of every plan
([`docs/plans/README.md`](../../../docs/plans/README.md), "Closing a plan"),
rated hard: it reviews the whole plan at level `high`. Its draft:

```markdown
---
title: "PLP-8. Close the plan"
labels: ["difficulty: hard", "area: <the plan's main area>", "type: feature"]
parent: "Plan: <name>"
blocked_by: [every other task of the plan]
---
**What.** Review the whole of plan `<name>`, file what the review finds, and
close the plan. Follow "Closing a plan" in
https://github.com/<owner>/<repo>/blob/main/docs/plans/README.md.

**Rated hard.** Plan closing: the review runs at level `high`.

**Done when:**
- the `reviewer` agent has reviewed the plan's whole change at level `high`;
- each finding that holds and clears the filing bar is a `type: fix` issue that says `Found while #<this>`,
  or is fixed in this change; one that blocks the plan's goal is fixed, or
  blocks this task;
- the plan is in `docs/plans/done/` with its links fixed, and the pull
  request closes this issue and the parent.

From plan <name>, section "Requirements" (absolute link).
```

An audit gets a **closing task** too, `A<n>. Close the audit`, where `A<n>` is
the number after the highest A number in the audit file and in the titles of
all issues, open and closed. It is always `difficulty: hard`, a sub-issue of
the audit's parent, and its `blocked_by` lists every other issue of the audit.
When an issue `A<n>. Close the audit` already names this audit, linked to the
parent or not, keep it and its number: make no second one, and only add the
sub-issue link and the `blocked_by` links it lacks.
Its draft:

```markdown
---
title: "A46. Close the audit"
labels: ["difficulty: hard", "area: workflow", "type: fix"]
parent: "Audit: <date>"
blocked_by: [every other issue of the audit]
---
**What.** Review the whole of the <date> audit, file what the review finds, and
close the audit. Follow "Closing a plan" and "Closing an audit" in
https://github.com/<owner>/<repo>/blob/main/docs/plans/README.md.

**Rated hard.** Plan closing: the review runs at level `high`.

**Done when:**
- the `reviewer` agent has reviewed the audit's whole change at level `high`;
- each finding that holds and clears the filing bar is a `type: fix` issue that says `Found while #<this>`,
  or is fixed in this change; one that blocks the audit's goal is fixed, or
  blocks this task;
- the audit file says at its top that the audit is closed, and the pull
  request closes this issue and the parent.

From the <date> audit (absolute link to its file).
```

**Done when** every MUST of a design doc is the `Done when` of at least one
task, and the plan or the audit has one closing task.

## 3. Write one draft per issue

For each item, in order, write `NN-<ID or slug>.md` in the folder:

```markdown
---
title: "A5. A big DIMACS file is parsed three times per encode"
labels: ["difficulty: easy", "area: problems", "type: fix"]
parent: "Audit: 2026-10-16"         # or "Plan: memory-measurement"; none for a standalone issue
blocked_by: ["MEM-4"]               # IDs or titles of open issues only
---
<body: the fields of ISSUE-FORMAT.md, copied from the source>
```

Rules, in this order:

1. **Copy, do not rewrite.** The body is the source's fields, dedented to
   the left margin, with the checkbox, the `Difficulty` line and the
   `Blocked by` line removed (labels and dependencies carry them), plus the
   "where it came from" line. A note after the title
   (`(added 2026-11-13, found while A2)`) goes into that line:
   `From the 2026-10-16 audit (A4; added 2026-11-13, found while A2).`
   A reference to text elsewhere in the source ("see 'Optional later'
   above", "the shared checks above") becomes a link to that section of
   the file on `main`. For a plan task, link the plan's section it builds.
   Every link to a repo file is absolute (`https://github.com/<owner>/<repo>/blob/main/<path>`,
   from `git remote`): a relative link breaks in an issue.
2. **Difficulty.** Copy it, then compare the files the fix names with the
   hard triggers in `docs/plans/README.md` ("Difficulty"). For a plan task,
   also ask whether later tasks of the plan copy its output (a tone, a
   pattern, a template): then it is Pattern-setting. A match with no
   `Not hard` line becomes `difficulty: hard`, with one line in the body:
   `Re-rated (<date>): <trigger>`. The closing task is always
   `difficulty: hard` (Plan closing). A parenthetical after the difficulty
   (`hard (solver code; speed must not change)`) goes into the body as
   `Rated hard: solver code; speed must not change.`
3. **Area and type** as in `ISSUE-FORMAT.md`: a plan task is `type: feature`;
   an audit item, an audit's closing task or a finding is `type: fix`, so that
   `/do-item` without an argument finds it.
4. **Needs decision:** an open one gets the `needs-decision` label and stays
   in the body. A `Decided (date)` line stays as text, with no label.
5. **Dependencies.** `Blocked by` names that are closed in the source, or
   that are not open items, are dropped; the others go in `blocked_by`. A
   name that cannot be found is a stop: ask the owner. The closing task is
   the exception: its `blocked_by` lists every other task of the plan, or
   every other issue of the audit, so nothing is dropped, and no other task is blocked by it.

Then the parent, when the source has one: `00-parent.md` with its title, one
sentence on what it delivers, and the link to the source file by its path
on `main`, as an absolute link (`docs/reviews/2026-10-16-audit.md`). Nothing copied from the
file.

**Done when** every open item has one draft, every `blocked_by` names a
draft in the folder or an issue that already exists, and no draft has two
`difficulty:`, `area:` or `type:` labels.

## 4. Plan header

For a plan, write `header.md` in the folder: the exact change to the plan's
header, not applied in draft mode: `- **Issues:** none yet` becomes
`- **Issues:** #<parent>`.

## 5. The commands

Write `commands.sh` in the folder: the labels that do not exist yet
(`gh api --paginate "repos/{owner}/{repo}/labels?per_page=100" --jq '.[].name'` is a
read, run it), then the issue creation calls in file order, the sub-issue calls and the dependency calls, in the order of
`ISSUE-FORMAT.md`. A number or id that only exists after a call is a shell
variable set from the previous call's output. `-F body=@<file>` gets the
draft without its front matter (everything after the second `---` line).

When the permission check refuses a `gh api` call for the braces in
`{owner}/{repo}`, write the repository from `git remote get-url origin`
in their place (`repos/<owner>/<repo>/...`).

In draft mode, stop here: report the folder, the count of issues by source,
and any decision you took (an area chosen between two, a re-rating). The
owner reads the drafts.

## 6. Create (without `draft`)

1. Run `commands.sh` step by step. Create the parent and the first child,
   link them as sub-issue, and add one dependency (or, for a source without
   one, check the `blocked_by` endpoint with a read) before any other issue;
   if a call fails, stop and ask the owner (the fallback is a
   `Blocked by: #N` line in the body).
2. A rerun skips an issue whose title already exists. List the issues once
   and match the titles yourself:
   `gh api --paginate "repos/{owner}/{repo}/issues?state=all&per_page=100" --jq '.[] | select(.pull_request | not) | select((.labels | length > 0) or .author_association == "OWNER" or .user.login == "github-actions[bot]") | "\(.number) \(.id) \(.title)"'`.
   When the output is too long and is saved to a file, read the whole file.
   The filter leaves out the issues of outsiders, who cannot add a label. An
   issue that an earlier run left without its labels gets them now.
   Keep the title out of the command: a title can hold quotes, and the allow
   list of the "Plan issues" workflow refuses a variable in front of `gh`.
   Use the number and id of a skipped issue from that list in the later calls.
   Before a sub-issue or dependency call, read the parent's `sub_issues` or the issue's `dependencies/blocked_by` and skip a
   link that is there: a repeated link gets a 422. A run that stopped
   half-way is finished, not duplicated.
3. Apply `header.md` to the plan file and commit it to `main` on its own,
   docs only, with the subject `Plan <name>: issues created (#<parent>)`.
4. Report the parent's URL and the issues made, as a list of `#N title`.

**Done when** every draft has an issue, the plan's header links its parent
issue, and the report lists them.
