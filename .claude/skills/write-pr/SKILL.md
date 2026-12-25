---
name: write-pr
description: "Commit message, pull request and owner report for a finished item: the close step of /do-item and /do-item-hard, or a request to write a PR."
argument-hint: "[#N or item ID]"
---

Write the text that closes one item: $ARGUMENTS

You write it in the session that did the work, so the facts are in your
context. The reader is the owner, days later, with the diff open and without
this session. Do not retell the diff; show its shape, prove it works, and
say what it risks.

## 1. Gather

When the permission check refuses a `gh api` call for the braces in
`{owner}/{repo}`, write the repository from `git remote get-url origin`
in their place (`repos/<owner>/<repo>/...`).

- The item. An issue: `gh api repos/{owner}/{repo}/issues/N`, and for a
  plan task the plan section its body links (the plan's problem statement
  or Goal).
- `git add -N .`, then `git merge-base origin/main HEAD`, then
  `git diff --stat <that ID>`: what the branch changed, also when the local
  `main` is old. Every file in it belongs to an item of this branch; delete or leave out a stray file (scratch output, a log).
- From this session: each check run after the last edit with its result
  line; the failure each new test showed before the change; rulings; review
  findings fixed and left; new findings filed; the search of `do-item` step 3
  and what happened to each hit; measurements.

## 2. Commit message

Subject `<ID> (#N): <what changed>` for an issue whose title starts with an
ID (`A4.`, `PLP-3.`): `PLP-3 (#N): <what changed>`. Subject
`#N: <what changed>` for any other issue. At most 72 characters. A `#N` in a subject is always an issue. Git reads a line that
starts with `#` as a comment when the message goes through an editor:
commit with `-F`, and amend or reword such a commit with
`--cleanup=whitespace`, or the subject is dropped. Body wrapped at 72: the cause or reason in one or two
lines; one `Ruling: <what> - <why> - <what it costs if wrong>` per
ruling; measurements; one line of checks. In a cloud session, the last line is
`Claude-Session: ...` (`CLAUDE.md`).

## 3. Pull request

Title: the commit subject; with several items, the subject form of the first
item and a few words that cover them all. Style: `AGENTS.md`, "Conventions".
Omit a section that would be empty.

An **easy** item gets the opening line, `## Screenshots` for a visible
change, `## Evidence`, and `## Known gaps` when a finding is left unfixed. Nothing else.

1. **Opening line**, no heading: for an issue `Fixes #N` alone on the first
   line, one such line for each item of the branch (GitHub closes the issue
   when the pull request merges; a further
   `Fixes #<parent>` line when the issue is the closing task of a plan or an audit);
   then one or two lines: what was wrong or missing, what is true now.
2. `## Screenshots` (a visible change, at any difficulty), the first
   section after the opening line. Take before and after at the addresses
   of `do-item` step 2 with
   `python scripts/screenshots.py pair <N> <what>=<address>... [--setup <file.json>] [--script <file.mjs>]`
   (`--setup` makes the data a page needs, `--script` clicks first;
   `python scripts/screenshots.py --help` gives the options). It shoots `main` and this
   branch, commits `docs/images/<N>-<what>-before.png` and
   `<N>-<what>-after.png` (`N` the issue), and prints the section. Push
   the commit, then paste the section as printed: one address line and one
   `| Before | After |` table per pair, each image linked by the last
   commit that changed it (a branch link breaks when the branch is
   deleted after the merge). Under each table, replace the placeholder
   line with `Changed: <what the owner should look at>`: the place on the
   page and what is different there, because a small change is easy to
   miss between two images. A pair it flags as identical shows no change:
   fix the address, or write `No visible change: <reason>` instead. A pair is always before and after;
   a new page has a before shot too.
   A change of wording (text before and after) puts its table right after
   `## Screenshots`, under the one heading `## Wording, before and after`.
3. `## Shape` (medium and hard): the smallest view of the change. A
   `diff` block of a call tree, file tree or control flow, or pseudocode.
   Five to fifteen lines. Not a list of files.
4. `## Evidence`: before and after, from output you saw. For each new test,
   the failure it showed before the change and that it passes now. Each
   check as its command and result line (`262 tests OK, none skipped`). For
   the test run, quote each skip line with its reason, not only the count
   (`AGENTS.md`, "Before you finish", step 2). For a bug or a finding, give the
   search command for its cause and what happened to each hit. Name each
   check not run, with the reason. For a medium or hard item, the
   review's level, its model and Claude Code version (the first line of the
   reviewer's reply), and what it found. For an item that changes an agent or
   a skill, the output of one run of that agent or skill on a test branch
   or fixture (`docs/plans/README.md`, "Rules for writing one").
5. `## Rulings`: one bullet each: the choice, why, the alternatives (one
   line), what it costs if wrong (**Cost of a choice** in step 4), and
   where to change it (a file, function or constant).
6. `## Merge danger` (medium and hard):
   - **Door:** `two-way` (a revert restores everything) or `one-way` (a
     revert leaves something changed). One-way when the change writes the
     database schema or migrates rows (`sat_web/store.py`), changes a
     format others keep (CSV columns, the JSON API, files in a job folder),
     or changes a solver's search or an encoder's clause order (every
     benchmark number and thesis table moves). Say what a revert cannot undo.
   - **Blast radius:** who sees it if it is wrong (solve page, benchmarks,
     API callers, stored jobs, thesis numbers), in one line.
7. `## Known gaps`: each finding left unfixed, in the template of
   **Findings left unfixed** (step 4), and what else stays wrong or untested.

## 4. Hand over

Write the commit message to `commit.txt` and the body to `pr.md` in the
scratchpad, for `git commit -F` and
`gh api repos/{owner}/{repo}/pulls -f title=... -f head=<branch> -f base=main -F body=@pr.md`
unchanged.
The owner report is short: the pull request link, the door (whether a
revert of the pull request undoes everything), the choices the
owner may want to change, each finding left unfixed (**Findings left unfixed**,
below), the question about each related follow-up, and which item can start
next. Read the open issues again just before
you name it, with the call in "Order of work" (`docs/plans/README.md`), which
prints the labels: another session may have claimed an item since you last
looked.

**Choices the owner may want to change:** the rulings the owner would want a
say in, at most three; the rest stay in the pull request. A short
paragraph each, in this order:

```text
**<the situation, as the owner would meet it>.** <What happens now>, because <reason>.
The other option: <A>, which would <what the owner would see instead>.
If this is wrong: <cost>. To change: <file, function or constant>.
```

**Findings left unfixed.** Write each one, from the review or met on the way,
a `nit` too, in this form, in the report and under `## Known gaps`:

```text
- **<what the owner would notice>.** Left: <why>. To fix: <what would change, and where>.
```

`<why>` is one of:

- `it does not hold: <what shows it>`: the first part is then the claim, and
  `To fix` is left out.
- `below the filing bar: <why no point of the filing bar applies>`
- `filed now as #N`
- `#N already had it`

**Cost of a choice.** In a choice and in `## Rulings`, the cost is a
number with its unit (measured, or an estimate marked as one), or what the
owner would see on a page or in a job's status. "Stop is slower" gives the
owner nothing to judge; "Stop takes about 0.5 s instead of 0.1 s
(estimate)" does. A code name in a choice comes with a few plain words, or
is left out.

A choice the owner overturns becomes a new item.

**Done when** the report reads to a cold reader (`AGENTS.md`,
"Conventions"): read it once as the owner who saw none of the session.
Each name in it (a function, a label, a field, an item ID) is one the
owner already knows or comes with a few plain words, each point says what
the owner will notice and why it matters, and each value in it is one the
owner has seen or is the current one.

## 5. Record the owner's corrections

Post one comment on the pull request as soon as it is open when, during this
item, the owner did one of these:

- corrected or reminded the session (a missed step, a wrong choice, a rule the
  session ignored);
- changed the scope ("do #750 in this pull request too");
- said what they want in later work.

A retro reads this comment first, and may not read this session at all. With
none of the three, post nothing.

```text
**Claude:** Owner corrections and requests in this session:
- <what the owner asked for, in a few words> - <correction, scope or preference>; <the rule or step it concerns, if one exists>
```

Post it with
`gh api repos/{owner}/{repo}/issues/<n>/comments -F body=@comment.md` (`<n>`
the pull request number), in a local and in a cloud session alike. A later
correction adds a line to the same comment
(`gh api -X PATCH repos/{owner}/{repo}/issues/comments/<id> -F body=@comment.md`);
when the edit fails, post a new comment with the same first line.

**Second pass.** Before the session's last report to the owner, run this step again:
such messages often come after the pull request opens (CI fixes, review
answers, the owner's comments). Add a line for each one since the
comment was posted, or post the comment now when the session had none
before.

**Done when** each such message of the session, up to its last report, has
a line in the comment, or the session had none and no comment exists.
