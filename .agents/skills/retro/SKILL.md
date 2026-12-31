---
name: retro
description: "Retrospective on finished work: find what made the agents slow or wrong, and turn each fix into a check, a pointer or a finding."
disable-model-invocation: true
---

Run a retrospective on the requested scope (default: this session). If the user
asked to `trim ...`, go straight to "Trim".

**The retro log** is the GitHub issue titled `Retro log`. Its body holds the
list of problems seen once and the last day a retro covered ("since the last
retro" starts there). Its comments hold the history, one per retro. Read the
body first, and read a comment only for a problem that came back:

```text
gh api --paginate "repos/{owner}/{repo}/issues?state=all&per_page=100" --jq '.[] | select(.title == "Retro log") | "\(.number) \(.state)\n\(.body)"'
```

Reopen the issue if it is closed. If no such issue exists and the owner said
"since the last retro", ask for the start date.

Improve the **environment** the next agent works in, not the product code of
this change. Run a retro after a plan or a batch of items finishes, not after
every item.

## 1. Gather, cheaply

Start with what GitHub already records before reading any session transcript:

- Pull request comments and reviews:
  `gh api --paginate repos/{owner}/{repo}/issues/<n>/comments`,
  `gh api --paginate repos/{owner}/{repo}/pulls/<n>/reviews`, and
  `gh api --paginate repos/{owner}/{repo}/pulls/<n>/comments`.
  Read comments starting with `**Claude:** Owner corrections`,
  `**Antigravity:** Owner corrections` or `**Vibe:** Owner corrections` first: they list what the owner
  corrected, added to scope, or asked for in later work.
- Notes left for the retro: comments starting with `**Claude:** Notes for retro`,
  `**Antigravity:** Notes for retro` or `**Vibe:** Notes for retro` created between `<first day>` and
  `<day after last>`:

  ```text
  gh api --paginate "repos/{owner}/{repo}/issues/comments?since=<first day>T00:00:00Z&per_page=100" --jq '.[] | select(.created_at >= "<first day>" and .created_at < "<day after last>") | select((.body | startswith("**Claude:** Notes for retro")) or (.body | startswith("**Antigravity:** Notes for retro")) or (.body | startswith("**Vibe:** Notes for retro"))) | "\(.html_url)\n\(.body)"'
  ```

- Findings filed while working:

  ```text
  gh api --paginate "repos/{owner}/{repo}/issues?state=all&per_page=100" --jq '.[] | select(.pull_request | not) | select((.body // "") | test("found while"; "i")) | "#\(.number) \(.state) \(.title)"'
  ```

Then inspect session transcripts only when the owner steered the work and no
`Owner corrections` comment already records it (for example: planning sessions,
PRs that changed scope beyond the claimed item, or `Decided (<date>)` changes):

- **This session:** already in your context.
- **Antigravity transcripts:** Antigravity commits end with
  `Antigravity-Session: <conversation-id>` and claim comments carry
  ``conversation `<conversation-id>` ``. Compact JSONL logs live at
  `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`.
  Never read a transcript whole; filter for user messages and tool errors, or
  delegate a large transcript to a `research` subagent on `flash`
  (`Model: "flash"`).
- **Local Claude Code transcripts (if present on disk):** run
  `python .claude/skills/retro/digest.py <file.jsonl>`, which prints only what
  the owner typed and failed tool calls.
- **Claude cloud sessions (`Claude-Session:` commits):** Antigravity cannot
  fetch Claude cloud transcripts. Rely on their pull request comments and list
  any unreadable session in the report as a gap in the evidence.

## 2. Look for

- **Navigation:** the agent searched long for a file or rule. Fix: a pointer in
  the folder's `AGENTS.md` or the guide, not in root `AGENTS.md`.
- **Mechanical mistakes:** a pattern, import, name, or banned call. Fix: a test
  or a ruff rule. Check `pyproject.toml`, `package.json`, and
  `.github/workflows/ci.yml` first.
- **Judgement mistakes** the review missed: a check for `.agents/agents/reviewer.md`
  (and `.claude/agents/reviewer.md` when applicable).
- **No-ops and load:** lines in `AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, or a
  skill that did not change agent behaviour. Fix: delete them. Root `AGENTS.md`
  only shrinks.
- **Expensive steps:** a command, subagent, or check that cost too much for
  little value. Fix: name a cheaper command where the agent looks for it.
- **Missing information:** something the agent needed and could not see. Fix: a
  way to reach it.

## 3. Choose the smallest fix

Take the first level that would have prevented the problem. Product code bugs
are reported as findings, not environment fixes.

1. **Once is a note.** A problem seen for the first time gets one line in the
   report and in the retro log (step 4). Check the retro log and `Found by
   retro` issues first. Escalate immediately only if it lost data, opened a
   security hole, silently gave a wrong result, or the owner asks for it.
2. **A check:** a test, lint rule, or hook. It adds zero reading cost.
3. **An existing rule, sharpened.** Search `AGENTS.md`, `GEMINI.md`,
   `CLAUDE.md`, and the skills for the rule that almost covers it, and tighten
   that one.
4. **A new rule**, only when 2 and 3 fail. Explain why and place it where only
   sessions that need it read it.

## 4. Report

Rank candidates by cost, each with evidence (session, PR, line), proposed fix,
and its step-3 level. List first-time problems last, one line each. Follow the
skill rule in root `AGENTS.md` ("Conventions"): never propose a new skill
unless it replaces one.

For each candidate the owner accepts, run the `to-issues` skill with the
accepted candidates as findings: standalone `type: fix` issues with Problem,
Fix, Done when, difficulty, and `Found by retro (<date>)`. Fix nothing in this
session.

After the owner reads the report, update the `Retro log` issue (creating it with
label `area: workflow` alone if missing):

- **Body** (`gh api -X PATCH repos/{owner}/{repo}/issues/<n> -F body=@log.md`):
  add each new first-time problem, remove fixed problems and entries older than
  60 days, and update `Last day covered` only when every day since the previous
  date was covered.

  ```text
  Problems that a retro saw once. `/retro` keeps this list; nobody works on this issue.
  Last day covered: <last day>

  | First seen | Problem | Where |
  |---|---|---|
  | <date> | <what happened, in one line> | <link to the pull request, issue or commit> |
  ```

- **Comment** (history):

  ```text
  **Antigravity:** Retro of <first day> to <last day>: <pull requests or sessions read>.
  Seen once: <each new problem, with what the next retro needs to recognise it>
  Now a fix: <links to the issues filed; "first seen <date>" for a problem that came back>
  Taken out after 60 days: <problems>
  ```

End the report with the line-count growth of `AGENTS.md`, `GEMINI.md`,
`CLAUDE.md`, each `SKILL.md`, and `reviewer.md` since its last `Trim <file>:`
commit (or since 2026-12-25 if none). Recommend `/retro trim <files>` for any
file that grew by 25% or more.

## Trim

Trim agent files when the owner asks, after a model change, or when a retro
recommends it.

1. **Measure first.** For a reported symptom ("too many tokens", "PRs too
   long"), measure what loads every turn and what recent sessions read and
   wrote, and name the files causing it with numbers.
2. **Audit each rule** in a table per file: the rule, why it exists
   (`git log -S'<words>' -- <file>`), and a verdict (keep, shorten, move, or
   delete). Apply "Pruning" in `writing-for-agents`.
3. **Stop for owner approval.** Apply accepted edits with one commit per file
   (`Trim <file>: ...`) so each change can be compared or reverted alone.
4. **Compare before and after** on a representative check (naming expected cost
   first): `scripts/review_check.py` for `reviewer.md`, or one finished item
   replayed from its prior commit for skill edits.
5. **Review** the branch with `reviewer` at level `medium`, asking which cut
   rules are now written nowhere, and restore any that still matter.
