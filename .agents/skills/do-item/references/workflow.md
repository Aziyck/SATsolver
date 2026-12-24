# Work one WizSAT item

Read the root `AGENTS.md`, the [queue and difficulty rules](../../../../docs/plans/README.md), and area guidance for each affected directory. Use GitHub CLI REST endpoints and the repository's configured `origin`. Retrieve the actual issue state before editing.

## Select and rate

- **Issue number.** Read `gh api repos/{owner}/{repo}/issues/N`, paginated `issues/N/comments`, and paginated `issues/N/dependencies/blocked_by`. If the dependency endpoint is unavailable, check the body's `Blocked by: #N` lines. Read each dependency's current state. If GitHub issue access fails, report the blocker.
- **Old ID.** List open issues with `gh api --paginate 'repos/{owner}/{repo}/issues?state=open&per_page=100'`. Exclude pull requests and match the beginning of the title, such as `F11. `. Read the matched issue as above. If there is no open match, report that and stop.
- **Plan.** Read `docs/plans/<name>.md`. An `Issues: #N` header leads to `issues/N/sub_issues`, in the parent's order. Pick the first item that can start. With `Issues: none yet`, report the pending issue creation and name `$write-plan issues <name>` as the fallback. Read the full plan for a chosen task, including its non-goals and rejected alternatives.
- **No selector.** Follow the queue's order, including the rules for plan tasks and lowest-numbered standalone fixes. Report accepted plans encountered whose issues are still pending.
- **Bug report.** Reproduce the exact symptom. Use [issue creation](../../to-issues/SKILL.md) to draft a standalone finding and file it with the owner's authorization. Continue from the resulting issue.

An item starts when it is open, its blockers are closed, and it has no `needs-decision` or `in progress` label. For a blocker, name the waiting item and its open dependency. For `needs-decision`, present the recorded question, choices and recommendation. Leave the worktree untouched while the decision is open. `in progress` means that a session claimed the item. When the claim comment names your own session or branch, go on. Otherwise skip the item in the queue; when the owner named it, show the claim comment and ask whether to take it over.

Compare the intended files against the hard triggers. Respect a valid `Not hard:` line. When the item needs re-rating, update its GitHub difficulty label and record the trigger when authorized. On `$do-item`, hand a hard item over with `$do-item-hard <ID>` before editing.

**Claim it** as soon as the hand-over check lets you go on, as "Claims" in `docs/plans/README.md` says. Claim a bug report's issue as soon as it is filed. The item stays claimed while you wait for the owner. When you continue after a wait, check that the claim is still yours: it expires after 2 days without activity.

On `$do-item-hard`, check for any unsettled choice that needs an ADR. Give the owner two or three options and their costs before proceeding. For process or message flow decisions, include a small Mermaid diagram.

Tell the owner which item was selected, the difficulty, the acceptance criteria and the expected files before changing the tree. Use a branch or an isolated worktree for code, test, CI and dependency changes. Preserve other work in the checkout.

## Reproduce and implement

Run a focused test that fails for the exact reported reason before changing the implementation. For a plan task, take one acceptance criterion at a time. For a pure refactor or a measured change, save the specified baseline. Prefer a reproducible regression test and use a focused script when the test harness cannot reach the symptom.

A visible change (`GLOSSARY.md`) also gets its **before** screenshots now, while the problem still shows: the addresses that show it, into the scratchpad, with `python scripts/screenshots.py shoot main <dir> <path>...`, plus `--setup <file.json>` for a page that needs data and `--script <file.mjs>` for one that needs clicks (it builds and serves `main` in a temporary worktree, and cleans up; `python scripts/screenshots.py --help` has the options). Note each address; `$write-pr` takes the after screenshots at the same ones. After the fix, the before state is gone. The files decide: compare the files you expect to touch with the rule at the top of `scripts/check_pull_request.py`. Write `No visible change: <reason>` under `## Screenshots` only when the page truly shows nothing different. The "Pull request check" workflow fails a visible change whose `## Screenshots` section has neither the images nor that line.

Confirm the cause from the code that the test exercised. If it differs from the issue, tell the owner before implementing. Make the smallest change that satisfies the item, respecting the plan's interfaces. Record each reversible choice for the PR as `Ruling: <what> - <why> - <what it costs if wrong>`. A choice that would avoid changing a shared catalogue, an API shape or a stored format is not reversible cheaply, because later work builds on the workaround. Ask the owner one short question with a recommendation, then continue. The cost of the change, a difficulty level or a hard trigger is never the reason for a ruling. When the right fix needs a file that matches a hard trigger, do not design around it. On `$do-item`, stop before building it, name `$do-item-hard <ID>` and leave the work done so far in the tree. On `$do-item-hard`, build the right fix. Stop for a required owner decision or an irreversible operation. Draft unrelated findings that clear the filing bar (`docs/plans/README.md`, "Statuses and closing an item") through [issue creation](../../to-issues/SKILL.md) under `Found while #N`, in keeping with the repository's one-item rule.

**Three failed attempts** to make the focused check pass end the build. Stop, and follow the rule of that name in `docs/plans/README.md` ("Statuses and closing an item"), with `$do-item-hard <ID>` as the hand-over. For optimisation items, apply the issue's performance target to the measurements as "Worth it when" in `docs/plans/README.md` says: below the bar, the owner decides whether to keep the change.

## Review and verify

For an item that changes benchmark manifests, use the [manifest example and validation command](../../../../docs/guide/benchmarking.md#writing-a-manifest-by-hand). Exercise the affected path from **Save as manifest** or an extended export through **Import manifest** and **Open in builder**. Check the cleaned settings in the builder and start the benchmark explicitly. For validation changes, cover both a dropped setting and a blocked entry. For provenance changes, check the origin on the results page and its removal on **Edit as new**. Follow [ADR 0015](../../../../docs/adr/0015-the-server-cleans-an-imported-manifest.md) for request cleaning.

For an item that changes run details or statistics, include an incomplete run in the test data. Check the information icon and the detail panel. Check any affected charts and CSV columns against the [Results rules](../../../../docs/guide/user-guide.md#results) for missing values.

Compare the full scoped diff with the hard triggers again before review. If ordinary work became hard, re-rate as authorized and hand it over with the changes in place.

For medium and hard items, spawn `wizsat_reviewer` in a fresh context at review level `medium` or `high`, respectively. Give it the issue, exact worktree and base commit, acceptance criteria, rulings and test evidence. Let it choose its configured model. Keep the working tree unchanged during review. Verify findings against the code, fix those within scope, and document the disposition of the rest. If the Astra reviewer is unavailable, report that and ask the owner to approve a substitute or supply an Astra review. A prior approval covering this work is enough.

Run every applicable check in `AGENTS.md` after the last edit and update the area's docs. Compare measured work such as conflict counts to the saved baseline where required. An item that changes an agent or the steps of a skill also needs one run of that agent or skill on a test branch or fixture; keep its output for the PR. A wording test does not replace the run.

## Close

Use [PR writing](../../write-pr/SKILL.md) for the commit, pull request and owner report. Only a closing task moves its plan (or marks its audit file as closed) and closes the parent; follow "Closing a plan" and "Closing an audit" in the queue's rules (`docs/plans/README.md`). Commit only the scoped files and open the PR when authorized. The owner merges it. Report the observed check results, PR and any remaining decisions. Before the session's last report (after CI and review answers too), run the second pass of `write-pr` step 5: the owner's corrections since the pull request opened.

A comment on the PR that says it conflicts with `main` comes from the "Pull request conflicts" workflow, because GitHub sends no event for a conflict. Merge `origin/main` into the branch (no rebase, no force-push), resolve the conflicts, run the checks again, and push.
