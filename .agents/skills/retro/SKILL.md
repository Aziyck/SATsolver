---
name: retro
description: "Retrospective on finished work: find what made the agents slow or wrong, and turn each fix into a check, a pointer or a finding."
---

Use the specified plan, PRs or supplied session evidence. With no argument, review this session.

You improve the **environment** the next agent works in, not the code of
this change. Run it after a plan or a run of items is finished, not after
every item.

## 1. Gather, cheaply

Start with what the repository already records, before any transcript:

- the pull requests' review findings and the owner's comments:
  `gh api --paginate repos/{owner}/{repo}/issues/<n>/comments` (the
  conversation), `gh api --paginate repos/{owner}/{repo}/pulls/<n>/reviews`
  and `gh api --paginate repos/{owner}/{repo}/pulls/<n>/comments` (line
  comments); a comment that starts `**Claude:** Owner corrections` is the
  first evidence to read: it lists what the owner had to correct, added to
  the scope or wants in later work, also in a cloud session;
- notes that sessions left for the retro: a comment on an issue or a pull
  request that starts `**Claude:** Notes for retro`. A session that wants
  the next retro to read something writes it under that heading. Find them
  by creation time, from the first day of the retro's range to the day after
  its last (`since` filters on the update time, so the `created_at` check
  stays):
  `gh api --paginate "repos/{owner}/{repo}/issues/comments?since=<first day>T00:00:00Z&per_page=100" --jq '.[] | select(.created_at >= "<first day>" and .created_at < "<day after last>") | select(.body | startswith("**Claude:** Notes for retro")) | "\(.html_url)\n\(.body)"'`;
- findings filed "found while" an item: issues
  (`gh api --paginate "repos/{owner}/{repo}/issues?state=all&per_page=100" --jq '.[] | select(.pull_request | not) | select((.body // "") | test("found while"; "i")) | "#\(.number) \(.state) \(.title)"'`).

Use the current Codex context for this session. For an earlier session, use the transcript or log the owner points to and extract user corrections, failed tool calls and the recovery. Use PRs and issue evidence when the requested session is unavailable.

## 2. Look for

- **Navigation:** the agent searched long for a file or a rule. Fix: a
  pointer in the folder's `AGENTS.md` or the guide, not in the root file.
- **Mechanical mistakes:** a pattern, an import, a name, a banned call.
  Fix: a test or a ruff rule. Check `pyproject.toml`, `package.json` and
  `.github/workflows/ci.yml` first: a check that exists but is not wired is
  the finding.
- **Judgement mistakes** the review missed: a focused instruction for the `wizsat_reviewer` agent.
- **No-ops and load:** lines in `AGENTS.md`, `CLAUDE.md` or a skill that did
  not change what the agent did. Fix: delete them. Root `AGENTS.md` only
  shrinks.
- **Expensive steps:** a tool call, a subagent or a check that cost a lot for
  little. Fix: a cheaper command named where the agent looks for it.
- **Missing information:** something the agent needed and could not see
  (a log, a server output). Fix: a way to reach it.

## 3. Report

Candidates ranked by how much they cost, each with the evidence (session,
PR, line) and the fix. A new skill is never the fix unless it replaces one
(root `AGENTS.md`, "Conventions"). For each candidate the owner accepts,
follow [issue creation](../to-issues/SKILL.md) with the accepted candidates as its
findings: each is a standalone `type: fix` issue with a Problem, a Fix, a
Done when and a difficulty (the owner's acceptance is the go-ahead), and its
origin line says `Found by retro (<date>)`. Fix nothing in this session.
