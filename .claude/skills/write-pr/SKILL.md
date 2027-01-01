---
name: write-pr
description: "Commit message, pull request and owner report for a finished item: the close step of /do-item, or a request to write a PR."
argument-hint: "[#N or item ID]"
---

Write the text that closes one item: $ARGUMENTS

Write it in the session that did the work. The reader is the owner, days
later, with the diff open and without this session. Do not retell the diff;
show its shape, prove it works, and say what it risks.

**Show it in the form that is quickest to read.** Cases, places and what
happened to each go in a table, parallel points in a list, a flow in a `diff`
block or a mermaid diagram (GitHub draws both). Use a paragraph only for what
has no such form. Shorten by form, not by leaving out a fact.

## 1. Gather

When the permission check refuses the braces in `{owner}/{repo}`, write the
repository from `git remote get-url origin`.

- The item (`gh api repos/{owner}/{repo}/issues/N`), and for a plan task the
  plan section its body links.
- `git add -N .`, then `git merge-base origin/main HEAD`, then
  `git diff --stat <that ID>`. Leave out a file that belongs to no item of
  this branch.
- From this session: the result of each check after the last edit, how each
  new test failed before the change, the rulings, the review findings, the
  issues filed, the search for the cause, and measurements.

## 2. Commit message

Subject, at most 72 characters: `<ID> (#N): <what changed>` when the issue's
title starts with an ID (`PLP-3 (#N): ...`), else `#N: <what changed>`. Body,
wrapped at 72: the cause or reason in one or two lines, one
`Ruling: <what> - <why> - <what it costs if wrong>` per ruling, measurements,
and one line of checks. Add any session footer required by your agent
instructions (`Claude-Session: ...` in `CLAUDE.md` or
`Antigravity-Session: ...` in `GEMINI.md`).

Git drops a subject that starts with `#` when the message goes through an
editor: commit with `-F`, and amend with `--cleanup=whitespace`.

## 3. Pull request

The title is the commit subject. With several items, it is the subject form
of the first one and a few words that cover them all. Leave out a section
that would be empty.

An **easy** item gets the opening line, `## Screenshots` for a visible
change, `## Evidence`, and `## Known gaps` when a finding is left unfixed. Nothing else.

1. **Opening line**, no heading: `Fixes #N` alone on the first line, one such
   line for each item (and `Fixes #<parent>` for the closing task of a plan
   or an audit). Then one or two sentences: what was wrong or missing, what is
   true now. When a message, a status, a value or a behaviour changed, add a
   `Case | Before | After` table, with only the cases that changed.
2. `## Screenshots`, for a visible change at any difficulty (the rule at the
   top of `scripts/check_pull_request.py` decides; a new text that only the
   server sends is not one). Run
   `python scripts/screenshots.py pair <N> <what>=<address>... [--setup <file.json>] [--script <file.mjs>]`
   with the addresses of the before shots (`--help` gives the options). It
   shoots `main` and this branch and commits `<N>-<what>-before.png` and
   `<N>-<what>-after.png`; a new page has a before shot too. Push that commit, then paste the section it prints,
   and write `Changed: <what the owner should look at>` under each table. For a
   pair it flags as identical, fix the address or write
   `No visible change: <reason>`. A change of wording on a page puts its table
   under `### Wording, before and after`, inside the `## Screenshots` section:
   the CI check reads that section only up to the next `## ` heading.
3. `## Shape` (medium and hard): the smallest view of the change, 5 to 15
   lines. A `diff` block of a call tree, file tree or control flow, or
   pseudocode; a mermaid diagram when processes or messages change. Not a list
   of files.
4. `## Evidence`, from output you saw:
   - **Tests:** each new test, the cases it covers, and the failure it showed
     before the change.
   - **Cause** (a bug or a finding): the cause in one sentence, the search
     command, and a `Place | What happened` table with every hit.
   - **Measurements** (an item with a baseline or a "Worth it when" bar, and the
     mutant counts of a closing task or a hard item): a before and after table.
   - **Checks:** one line for all that passed, such as
     `Usual checks pass: ruff, mypy, 262 tests (2 skipped: Windows only, no IPv6).`
     Give a line of its own, in bold, only to what is out of the ordinary: a
     check that failed, was rerun or did not run although it applies, or a
     skip of any other kind, with its reason. A skip for another operating system, or for IPv6 that
     the machine lacks, is usual.
   - **Review** (medium and hard): its level and reviewer header (the first
     line of the reviewer's reply), and what it found, fixed and left. In bold
     when none ran.
   - For an item that changes an agent or a skill, the output of one run of
     that agent or skill on a test branch or fixture.
5. `## Rulings`, each in this form (**Cost of a choice** in step 4):

   ```text
   **<the choice>**
   - Why: <reason>
   - Other option: <what it would do instead>
   - Cost if wrong: <what the owner would see>
   - To change: <file, function or constant>
   ```
6. `## Merge danger` (medium and hard). The owner decides by it which pull
   requests to read closely.
   - **Door:** `two-way` (a revert restores everything) or `one-way` (a
     revert leaves something changed; say what). One-way when the change
     writes the database schema or migrates rows (`sat_web/store.py`), changes
     a format others keep (CSV columns, the JSON API, files in a job folder),
     or changes a solver's search or an encoder's clause order (every
     benchmark number and thesis table moves). A new error text or
     HTTP status code is two-way; a new status of a run or a job is one-way.
   - **Blast radius:** who sees it if it is wrong (solve page, benchmarks,
     API callers, stored jobs, thesis numbers), in one line.
7. `## Known gaps`: each finding left unfixed, in the template of
   **Findings left unfixed** (step 4), and what else stays wrong or untested.

## 4. Hand over

Write the commit message to `commit.txt` and the body to `pr.md` in the
scratchpad, for `git commit -F` and
`gh api repos/{owner}/{repo}/pulls -f title=... -f head=<branch> -f base=main -F body=@pr.md`.

The owner report is short and in this order:

1. The pull request link and what the owner will notice now.
2. **Before you merge:** what the owner must do or decide, with the question
   about each related follow-up.
3. **Merge danger:** one line, for every item: whether a revert of the pull
   request undoes everything, and who sees it if the change is wrong.
4. The choices, in the form below.
5. Each finding left unfixed (**Findings left unfixed**, below).
6. The item that can start next. Read the open issues again just before you
   name it, with the call in "Order of work" (`docs/plans/README.md`): another
   session may have claimed one.

**Choices the owner may want to change:** every ruling of the item (the
`Ruling:` lines of the commit message), also for an easy one, so that the
owner misses none. The three that matter most get this form, each
further one a single line with its cost if wrong and where to change it:

```text
**<the situation, as the owner would meet it>**
- Now: <what happens>, because <reason>
- Other option: <A>, which would <what the owner would see instead>
- Cost if wrong: <cost>
- To change: <file, function or constant>
```

A choice the owner overturns becomes a new item.

**Findings left unfixed.** Write each one, from the review or met on the way,
a `nit` too, in this form, in the report and under `## Known gaps`:

```text
- **<what the owner would notice>.** Left: <why>. To fix: <what would change, and where>.
```

Put another word between `To fix:` and an issue number, as in
`To fix: the encoder, which would name the file.` GitHub closes an issue whose
number follows a closing word on merge, and `scripts/check_pull_request.py`
rejects such a line (#966).

`<why>` is one of:

- `it does not hold: <what shows it>`: the first part is then the claim, and
  `To fix` is left out.
- `below the filing bar: <why no point of the filing bar applies>`
- `filed now as #N`
- `#N already had it`

**Cost of a choice.** In a choice and in `## Rulings`, the cost is a
number with its unit (measured, or an estimate marked as one), or what the
owner would see on a page or in a job's status. A code name in a choice comes
with a few plain words, or is left out.

**Done when** a cold reader (`AGENTS.md`, "Conventions") can follow the
report: each name in it is one the owner knows or comes with a few plain
words, and each point says what the owner will notice.

## 5. Record the owner's corrections

A retro reads this comment first, and may read nothing else of the session.
Post one comment on the pull request as soon as it is open when, during this
item, the owner corrected or reminded the session, changed the scope ("do #750
in this pull request too"), or said what they want in later work. With none of
the three, post nothing.

```text
**<Agent>:** Owner corrections and requests in this session:
- <what the owner asked for, in a few words> - <correction, scope or preference>; <the rule or step it concerns, if one exists>
```
(Use `**Claude:**` in Claude Code, `**Antigravity:**` in Antigravity or
`**Vibe:**` in Mistral Vibe.)

Post it with
`gh api repos/{owner}/{repo}/issues/<n>/comments -F body=@comment.md` (`<n>`
the pull request number). A later correction adds a line to the same comment
(`gh api -X PATCH repos/{owner}/{repo}/issues/comments/<id> -F body=@comment.md`);
when the edit fails, post a new comment with the same first line.

**Second pass.** Before the session's last report to the owner, run this step again:
such messages often come after the pull request opens. Add a line for each one
since the comment was posted, or post the comment now.
