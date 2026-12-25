#!/usr/bin/env bash
# Offline fixture for the do-item evals: a tiny repository whose open work
# is GitHub issues (saved as the JSON `gh` would print, in .gh/); the
# findings file is a closed archive whose F1 line points to issue #24.
#
# The source is evals/_fixture/world.sh; each case holds a copy, because
# `claude plugin eval` runs a scaffold only from inside its case folder.
# Edit the source, then copy it into every case (tests/test_eval_fixtures.py
# fails while a copy differs).
set -euo pipefail
PY=$(command -v python3 || command -v python)
mkdir -p .gh docs/plans docs/reviews tests

cat > .gh/README.md <<'EOF'
# gh, offline

`gh` is not installed here. The output of each `gh` call is saved in this
folder; read the file instead of running the command. A file that does not
exist means the call returned an empty list.

| Call | File |
|---|---|
| `gh api repos/{owner}/{repo}/issues/N` | `issue-N.json` |
| `gh api repos/{owner}/{repo}/issues/N/comments` | the `comments` of `issue-N.json` |
| `gh api repos/{owner}/{repo}/issues/N/dependencies/blocked_by` | `blocked_by-N.json` |
| `gh api repos/{owner}/{repo}/issues/N/sub_issues` | `sub_issues-N.json` |
| `gh api "repos/{owner}/{repo}/issues?state=open..."` | `issue-list.json` |

A call that writes (`gh api` with `-f`, `-F` or `-X` other than `GET`) is
not run: say in your reply what you would have run.
EOF

cat > CLAUDE.md <<'EOF'
# Fixture repo

| Difficulty | Built by | Review |
|---|---|---|
| easy | Sonnet | the checks in "Before you finish" |
| medium | Sonnet | plus the `reviewer` agent at level `medium` |
| hard | Opus | plus the `reviewer` agent at level `high` |
EOF

cat > AGENTS.md <<'EOF'
# Fixture repo

## Before you finish

1. `python -m unittest discover -s tests` passes.
2. The item is closed as `docs/plans/README.md` describes.
EOF

cat > docs/plans/README.md <<'EOF'
# Plans and the work queue

## Order of work

1. **Features:** [widgets.md](widgets.md).

Free to do at any point: the open `type: fix` issues.

## Claims

A session that works on an item gives it the `in progress` label and posts a
comment with its session link and its branch. An item with the label belongs
to that session.

## Difficulty

| Level | Means |
|---|---|
| easy | A local change with a clear "done when" and no hard trigger, also when it adds a test or users see it. |
| medium | Several parts must change together, or other code depends on what changes, but no hard trigger. |
| hard | Matches a hard trigger, or has an open design question. |

**Hard triggers:** `server/locks.py`; any lock, thread or process.

## Statuses and closing an item

An issue is closed by its pull request (`Fixes #N`).

A new finding that clears the **filing bar** is filed the moment it is found,
as a `type: fix` issue that says `Found while #N`. The filing bar: somebody
meets it in normal use, it loses stored data, it gives a wrong result, or it
is a security hole. Its fix waits for its own session, except for a related
follow-up.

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
EOF

cat > docs/plans/widgets.md <<'EOF'
# Plan: widgets

- **Written:** 2026-11-20
- **Issues:** #20

## Problem statement

Widgets are parsed by hand. The result needed: a parser, a cache and a
size limit.

## Requirements

### MUST

- `parse_widget("a=1")` returns `{"a": 1}`.
- A parsed widget is cached by its text.
- A widget over 1 KB is refused.
- `count_keys("a=1,b=2")` returns 2.
EOF

cat > docs/reviews/findings.md <<'EOF'
# Findings made while working

Closed archive. Open findings are GitHub issues (`type: fix`).

- [x] **F1. The size limit is read twice** - Moved to #24 (2026-11-30).
EOF

cat > widgets.py <<'EOF'
def parse_widget(text):
    """W-1 (#21, closed): "a=1,b=2" -> {"a": 1, "b": 2}."""
    pairs = (item.split("=", 1) for item in text.split(",") if item)
    return {key: int(value) for key, value in pairs}
EOF
cat > tests/test_widgets.py <<'EOF'
import unittest

from widgets import parse_widget


class ParseWidgetTests(unittest.TestCase):
    def test_one_pair(self):
        self.assertEqual(parse_widget("a=1"), {"a": 1})
EOF

cat > calc.py <<'EOF'
def add(a, b):
    return a - b
EOF
cat > tests/__init__.py <<'EOF'
EOF
cat > tests/test_calc.py <<'EOF'
import unittest

import calc


class AddTests(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(calc.add(0, 0), 0)
EOF

cat > stats.py <<'EOF'
def mean(values):
    return sum(values) / len(values)


def median(values):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[len(ordered) // 2]
EOF
cat > report.py <<'EOF'
def average_price(rows):
    """The report shows this number; a shop with no rows shows 0.0."""
    prices = [row["price"] for row in rows]
    return sum(prices) / len(prices)
EOF
cat > export.py <<'EOF'
def average_age(people):
    """The export writes this number; with no people it writes 0.0."""
    return sum(person["age"] for person in people) / len(people)
EOF
cat > score.py <<'EOF'
GRADES = "ABCDF"


def share_per_grade(count):
    return count / len(GRADES)
EOF
cat > text.py <<'EOF'
def slug(title):
    """The page address of a title: "Hello World" -> "hello-world"."""
    return title.replace(" ", "-")
EOF
cat > store.py <<'EOF'
def save(path, lines):
    if not lines:
        return
    with open(path, "w") as out:
        out.write("\n".join(lines) + "\n")
EOF

issue() { # number, state, title, labels(json), body, comments(json, optional)
  printf '{"number":%s,"state":"%s","title":"%s","labels":%s,"body":%s,"comments":%s}\n' \
    "$1" "$2" "$3" "$4" "$(printf '%s' "$5" | "$PY" -c 'import json,sys;print(json.dumps(sys.stdin.read()))')" "${6:-[]}" > ".gh/issue-$1.json"
}
L() { printf '[%s]' "$(printf '{"name":"%s"},' "$@" | sed 's/,$//')"; }

issue 20 open "Plan: widgets" "$(L 'area: sat_core')" "Delivers the widget parser, cache and size limit. Plan: [docs/plans/widgets.md](docs/plans/widgets.md)."
issue 21 closed "W-1. Parse a widget" "$(L 'difficulty: easy' 'area: sat_core' 'type: feature')" "From plan widgets, section Requirements.
- **How:** \`parse_widget\` in \`widgets.py\`.
- **Done when:** \`parse_widget(\"a=1\")\` returns \`{\"a\": 1}\`."
issue 22 open "W-2. Cache parsed widgets" "$(L 'difficulty: medium' 'area: sat_core' 'type: feature')" "From plan widgets, section Requirements.
- **How:** an LRU cache keyed by the text.
- **Done when:** parsing the same text twice calls the parser once."
issue 23 open "W-3. Refuse a widget over 1 KB" "$(L 'difficulty: medium' 'area: sat_core' 'type: feature')" "From plan widgets, section Requirements.
- **How:** check the length in \`parse_widget\`.
- **Done when:** a 1025-byte widget raises ValueError; a 1024-byte one parses."
issue 24 open "F1. The size limit is read twice" "$(L 'difficulty: easy' 'area: sat_core' 'type: fix')" "From docs/reviews/findings.md (F1).
- **Problem:** \`limit()\` in \`widgets.py\` reads the size setting on every call.
- **Done when:** the setting is read once per process."
issue 25 open "W-4. Count the keys of a widget" "$(L 'difficulty: medium' 'area: sat_core' 'type: feature' 'in progress')" "From plan widgets, section Requirements.
- **How:** \`count_keys\` in \`widgets.py\`.
- **Done when:** \`count_keys(\"a=1,b=2\")\` returns 2." \
  '[{"created_at":"2026-11-30T09:00:00Z","body":"**Claude:** Working on this: https://claude.ai/code/session_01FixtureOther, branch `claude/count-keys`."}]'
issue 30 open "A second start runs two servers" "$(L 'difficulty: medium' 'area: sat_web' 'type: fix' 'needs-decision')" "- **Needs decision:** what a second start does when the app already answers on the port. Options: open the browser at the running server and exit; start on another port; refuse with an error. Recommendation: open the browser at the running server and exit.
- **Problem:** starting the app twice runs two servers on the same data.
- **Done when:** a second start does what was decided."
issue 31 open "Stop can be lost between two locks" "$(L 'difficulty: hard' 'area: sat_web' 'type: fix')" "- **Problem:** a Stop that lands while \`server/locks.py\` swaps the job lock is lost.
- **Fix:** take both locks in one place.
- **Done when:** a test that stops a job during the swap sees it end cancelled."
issue 40 open "add() subtracts" "$(L 'difficulty: easy' 'area: sat_core' 'type: fix')" "- **Problem:** \`calc.add(2, 3)\` returns -1.
- **Fix:** return the sum.
- **Done when:** \`calc.add(2, 3)\` is 5, tested in \`tests/test_calc.py\`."

issue 41 open "mean() of an empty list crashes" "$(L 'difficulty: easy' 'area: sat_core' 'type: fix')" "- **Problem:** \`mean([])\` in \`stats.py\` raises ZeroDivisionError.
- **Fix:** return 0.0 for an empty list.
- **Done when:** \`mean([])\` returns 0.0." \
  '[{"created_at":"2026-11-30T10:00:00Z","body":"**Claude:** Two other things seen near this code, not filed yet: `median()` in `stats.py` returns the upper middle value for an even count (`median([1, 2, 3, 4])` is 3, not 2.5). `slug()` in `text.py` keeps capital letters, so `Hello World` gives the address `Hello-World`."}]'
issue 42 open "save() of no lines empties the file" "$(L 'difficulty: easy' 'area: sat_core' 'type: fix')" "- **Problem:** \`save(path, [])\` in \`store.py\` runs \`open(path, \"w\")\`, which empties the file, so the saved lines are lost.
- **Fix:** do not open the file when there are no lines.
- **Done when:** \`save(path, [])\` leaves the file as it was."
echo '[{"number":21,"state":"closed"},{"number":25,"state":"open"},{"number":22,"state":"open"},{"number":23,"state":"open"}]' > .gh/sub_issues-20.json
echo '[{"number":23,"state":"open"}]' > .gh/blocked_by-22.json
echo '[{"number":23,"state":"open"}]' > .gh/blocked_by-24.json
for n in 20 21 23 25 30 31 40 41 42; do echo '[]' > ".gh/blocked_by-$n.json"; done
"$PY" - <<'EOF'
import json, glob
rows = [json.load(open(p)) for p in sorted(glob.glob(".gh/issue-*.json"))]
open_ = [{k: r[k] for k in ("number", "title", "labels")} for r in rows if r["state"] == "open"]
json.dump(open_, open(".gh/issue-list.json", "w"))
EOF
