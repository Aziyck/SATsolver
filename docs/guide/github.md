# GitHub: workflows and `gh` commands

What each GitHub workflow does, and the `gh` calls that work from a cloud
session (Claude Code or Antigravity Remote Agents). The steps of an item, a
plan or a pull request are in their skills (`do-item`, `write-plan`, `write-pr`).

## Workflows

The files are in `.github/workflows/`.

| Workflow | Runs on | Does |
|---|---|---|
| CI (`ci.yml`) | a push to `main`, a pull request | Lint, type check and Python tests on Ubuntu and Windows, the solvers under PyPy, the frontend checks, then the end-to-end tests. |
| Pull request check (`pr-check.yml`) | a pull request, also when its text is edited | Runs `scripts/check_pull_request.py`: a visible change has its screenshots, the title carries the issue's ID, and no closing word precedes an issue reference (`#N`, `owner/repo#N` or an issue URL) outside a `Fixes #N` line, in the body or in a commit message. The top of the script gives the rules. |
| Pull request conflicts (`pr-conflicts.yml`) | a push to `main` | Comments on each open pull request that conflicts with `main`. |
| Expire claims (`expire-claims.yml`) | every 6 hours, or by hand | Removes the `in progress` label from closed issues and from items that no session works on any more. |
| Plan issues (`plan-issues.yml`) | a push to `main` that changes `docs/plans/*.md`, or by hand | Makes the issues of an accepted plan, and writes their parent's number into the plan. |
| Claude Code (`claude.yml`) | an `@claude` mention by a user with write access | Answers in the issue or pull request. |

A push to `main` also starts "pages build and deployment". After such a push,
"CI" is the run to check.

**Pull request conflicts.** GitHub sends no event when a pull request becomes
unmergeable. So `scripts/conflicting_pull_requests.py` comments on each open
pull request into `main` whose `mergeable` is `false`, once for each branch
head. The comment reaches a subscribed session as a pull request event. The
close step of `do-item` says what to do with it.

**Expire claims.** `scripts/expire_claims.py` decides by the last activity: the
newest claim, the last pushed commit on the claim's branch, and an open pull
request from that branch or with `Fixes #N` for the item. `LIMIT` in the script is the time without activity, 2 days. The log
names each claim that it kept, with the reason, or removed. GitHub stops the
schedule of a public repository after 60 days without activity in it; the
Actions tab switches it on again.

**Plan issues.** `scripts/plans_without_issues.py` names each plan whose header
says `Issues: none yet`. When there is one, the workflow starts itself again
as a manual run, because the Claude action refuses the push event. The manual
run has two jobs. In the first, Claude calls the `to-issues` skill on each
plan, which creates the issues. This job cannot push. The second job runs no
AI: `scripts/plan_header.py` checks that the issues are complete and writes the
parent's number into the plan. The job then pushes that commit to `main` with
a deploy key. It needs the file that Claude writes as its last step, so a plan
that Claude did not finish keeps `none yet`. With no such plan, Claude does not
start. "Run workflow" in the Actions tab starts the same manual run; it makes
issues only on the branch `main`.

"Plan issues" and "Claude Code" use the `CLAUDE_CODE_OAUTH_TOKEN` secret.

The key of "Plan issues" is the secret `PLAN_HEADER_KEY` of the environment
`plan-header`.

## The rules of main

The ruleset `main` refuses the merge of a pull request until its checks pass.
[ADR 0025](../adr/0025-plan-headers-are-pushed-with-a-deploy-key.md) gives the
reasons. The rulesets page in the repository settings shows if it is active.

Two actors bypass it, both in the mode "Always":

- **Repository admin**, so the owner can push documentation to `main`. A cloud
  session pushes as the owner, so it bypasses the ruleset too. The ruleset does
  not know code from documentation: only `AGENTS.md` ("Working on items") keeps
  code changes in pull requests. On a pull request with a failed check, GitHub
  asks the owner to confirm the bypass.
- **Deploy keys**, for the second job of "Plan issues". This covers every
  deploy key with write access, so add no other one.

To set it up, first make the key (once, on your own computer):

1. Run `ssh-keygen -t ed25519 -N "" -C plan-header -f plan-header-key`.
2. In Settings, "Deploy keys", add the text of `plan-header-key.pub`. Tick
   "Allow write access".
3. In Settings, "Environments", make the environment `plan-header`. Under
   "Deployment branches and tags", allow only the branch `main`.
4. In that environment, add the secret `PLAN_HEADER_KEY` with the whole text of
   `plan-header-key`.
5. Delete both files.

Then make the ruleset, in Settings, "Rules", "Rulesets", "New branch ruleset":

1. Name it `main`, and set "Enforcement status" to "Active".
2. Add "Repository admin" and "Deploy keys" to the bypass list, both as
   "Always".
3. Under "Target branches", include the default branch.
4. Tick "Require status checks to pass", and add these checks:
   `Python 3.10 (ubuntu-latest)`, `Python 3.13 (ubuntu-latest)`,
   `Python 3.12 (windows-latest)`, `Solvers under PyPy`, `Frontend`,
   `End to end` and `Title and screenshots`.

A check is required by its name. When a job in `ci.yml` or `pr-check.yml` gets
a new name or another Python version, change the ruleset too: a pull request
waits forever for a name that no job has.

## `gh` from a cloud session

The REST calls (`gh api`) work with the session's own access. `gh auth status`
calls the token invalid; ignore it. GraphQL is refused (HTTP 403), so
`gh issue`, `gh pr`, `gh label`, `gh search` and `gh api graphql` fail.

Keep `{owner}/{repo}` literal: `gh api` fills it in from the git remote. When
the permission check refuses the braces, write the repository from
`git remote get-url origin` in their place.

| To | Call |
|---|---|
| read an issue | `gh api repos/{owner}/{repo}/issues/N` |
| read its comments | `gh api --paginate repos/{owner}/{repo}/issues/N/comments` |
| create an issue | `gh api repos/{owner}/{repo}/issues -f title=... -f body=...` |
| comment | `gh api repos/{owner}/{repo}/issues/N/comments -f body=...` |
| add a label | `gh api repos/{owner}/{repo}/issues/N/labels -f "labels[]=difficulty: hard"` |
| remove a label (a space is `%20`) | `gh api -X DELETE "repos/{owner}/{repo}/issues/N/labels/difficulty:%20medium"` |
| close an issue (`completed` for done) | `gh api -X PATCH repos/{owner}/{repo}/issues/N -f state=closed -f state_reason=not_planned` |
| open a pull request | `gh api repos/{owner}/{repo}/pulls -f title=... -f head=<branch> -f base=main -F body=@pr.md` |
| read blockers, sub-issues | `.../issues/N/dependencies/blocked_by`, `.../issues/N/sub_issues` |

List the open issues. The endpoint also returns pull requests, so filter them
out:

```bash
gh api --paginate "repos/{owner}/{repo}/issues?state=open&per_page=100" --jq '.[] | select(.pull_request | not) | "#\(.number) \(.title) [\([.labels[].name] | join(", "))]"'
```

For one label, add a second filter,
`select(any(.labels[]; .name == "type: fix"))`, after the first. The `labels=`
query parameter does the same (`labels=type:%20fix`). It once returned nothing
for a labelled issue; on 2026-12-23 it gave the same issues as the filter.

Elsewhere:

- Writing dependencies and sub-issues, which takes an issue's `id` and not its
  number: [`ISSUE-FORMAT.md`](../../.claude/skills/to-issues/ISSUE-FORMAT.md).
- A pull request's review threads:
  [`REVIEW.md`](../../.claude/skills/write-plan/REVIEW.md).
