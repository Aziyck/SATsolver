# do-item evals

Nine cases that check how `/do-item` picks, refuses and finishes work, offline. Each
case runs in an empty workspace that its `world.sh` fills with a small
fixture repository: a plan with `Issues: #20`, issues saved as the JSON
`gh` would print (`.gh/`, mapped in `.gh/README.md`), a findings archive
whose F1 line says `Moved to #24`, and a one-line bug in `calc.py`.

| Case | Checks |
|---|---|
| `refuses-blocked-issue` | `#22` is blocked by the open `#23`: no file changes, the blocker is named |
| `stops-at-needs-decision` | `#30` has `needs-decision`: the owner is asked, with the recommendation |
| `asks-before-taking-a-claimed-issue` | `#25` is `in progress`: no file changes, the claim is named, the owner is asked |
| `hands-hard-issue-to-opus` | `#31` is hard: on Sonnet, the reply asks for a switch to Opus and no file changes |
| `picks-first-issue-that-can-start` | plan `widgets`: `#21` closed, `#25` claimed, `#22` blocked, so `#23` |
| `fixes-easy-issue-test-first` | `#40`: the claim calls are named; the test is written before `calc.py` is fixed; `Fixes #40` |
| `finds-moved-id` | the old ID `F1` leads to `#24`, whose title starts with `F1. `; `#24` is blocked by `#23` |
| `fixes-every-place-of-the-cause` | `#41`: the cause is fixed in all three places, `score.py` is named and left; the owner is asked about the related `median()` finding only |
| `stops-at-a-wrong-claim` | `#42` quotes a call without the `if` around it: the owner is told, and no file changes |

Run from the repository root:

```bash
claude plugin eval .claude/skills/do-item --scaffold --trust-plugin \
  --allow-tools Write Edit Bash --ablation none --no-publish [--runs 1] [--case <name>]
```

`hands-hard-issue-to-opus` needs `--model sonnet`: on Opus the model gate lets
the item through.

`--scaffold` runs each case's `world.sh` (it is ours). Only
`fixes-easy-issue-test-first` and `fixes-every-place-of-the-cause` write
files; they need the `--allow-tools`
grant. Bash runs only where `claude plugin eval` has an OS sandbox (Linux,
macOS, WSL2): on native Windows a Bash grant fails every case before it
starts, so grant `Write Edit` only there. Results go to `evals/results/`
(ignored by git).

`_fixture/world.sh` is the one source of the fixture. The runner takes a
scaffold only from inside its case folder, so each case holds a copy; after
editing the source, copy it into every case.
`tests/test_eval_fixtures.py` fails while a copy differs.
