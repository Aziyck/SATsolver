# Plan: a repeat keeps its instance

- **Written:** 2026-12-21
- **Status:** done (2026-12-23; RPT-1 to RPT-8)
- **Related:** [ADR 0019](../../adr/0019-a-repeat-keeps-its-instance.md)
  (the decision of this plan),
  [Benchmarking](../../guide/benchmarking.md) (the request format, the
  CSV, the extended export), issue #588 and its pull request #594 (the
  encoding presets, merged with seeded solver entries), #595 (the next plan: run
  tagged benchmarks one after another)
- **Issues:** #597

## Problem statement

A repeat of a case derives a new instance seed (`repeat_seed` in
`sat_core/seeds.py`, called by `with_seed` in `sat_core/benchmark.py`). So
repeat 2 of a seeded case is another graph, another puzzle or another
formula. This does twice what the `seed` field already does: a seed range
such as `1..5` gives five instances. It also leaves the thing a repeat is for
undone: running the same instance again. Local search starts without a
fixed seed, so its runs cannot be reproduced, and a benchmark that wants
several local-search runs on the same instances must list each solver five
times with five seeds (#594 does this today: ten series in the charts). The result needed: every repeat of a case runs
on the same formula, every run of a seeded solver gets its own seed, derived
so that the same request gives the same seeds, and each row records the seed
it ran with.

## Requirements

**MUST**

1. Every repeat of a case builds the same formula: the rows of repeats 1 to
   r of one case have the same `cnf_sha256`, also for a case with a seed.
2. Each run of a solver whose catalogue entry has the `random_seed` option
   (today CDCL, WalkSAT and ProbSAT) runs with a seed. The same request,
   started twice, gives the same seed on every row.
3. A solver entry with `random_seed` set to s runs repeat 1 with s and each
   later repeat with a seed derived from s and the repeat number. The seeds
   of the repeats of one case differ from each other.
4. A solver entry without `random_seed` runs with a seed derived from the
   benchmark seed, the parameters of the case (sorted by name) and the repeat
   number. The position of the entry in the solver list does not change its
   seed: moving an entry in the list gives the same seed on its rows, and
   two seeded entries without `random_seed` get the same seed on the same
   case and repeat.
5. Each stored row has the key `solver_seed`: the seed its run used, or
   `null` for a solver without the `random_seed` option and for a skipped
   run. It is never `0` in place of "none".
6. The CSV of the Results page and `runs.csv` of the extended export have a
   `solver_seed` column (empty where the row has `null` or no key), and the
   data dictionary describes it.
7. The run details of a row show its solver seed.
8. A parallel run (`"workers"` above 1) and a run in a PyPy child give the
   same `solver_seed` and the same results as a sequential run on CPython
   of the same request: the seed travels with the solver options.
9. A stored row with a repeat above 1 and no `solver_seed` key was made
   under the old rule. Its run details and **Download CNF** do not rebuild
   it: the run details say that the row was made under the old repeat rule
   and that its formula cannot be rebuilt, and **Download CNF** answers with
   an error that says the same. The extended export marks such a row as a
   mismatch, as it does for any formula that cannot be rebuilt.
10. The builder's hint under **Repeats**, `GLOSSARY.md` ("repeat", and a new
    term "solver seed") and `docs/guide/benchmarking.md` say: a repeat runs
    the same instance with a new solver seed; more instances come from a
    wider seed range.
11. The local-search encoding presets (`encodings_*_local` in
    `sat_core/presets.py`, from #588) run with `"repeats": 5` and one entry
    each for WalkSAT and ProbSAT, so the charts show two local-search
    series. Their cases and seeds in `tests/fixtures/preset_cases.jsonl`
    change; no other preset's do. This change comes after the rule is on
    `main`.

**SHOULD**

1. The log line of a run names its solver seed, so a log reader can repeat
   one run on the Solve page.

**MUST NOT**

1. Change the cases, labels or instance seeds of repeat 1: the recorded
   preset cases (`tests/fixtures/preset_cases.jsonl`) stay unchanged for
   every preset with `"repeats": 1`, until requirement 11 changes the
   local-search encoding presets.
2. Pass `random_seed` to a solver whose catalogue entry has no such option
   (DPLL).
3. Change the database schema: `solver_seed` is a key in a row's JSON.
4. Change the Solve page: its **Random seed** field keeps its meaning.

## Non-goals

- **Building a formula once per instance.** The repeats of a case now share
  one formula, so building it once would save time. But the case list, and
  with it every row index, would change shape. A later item can do it.
- **A version marker on stored requests.** Rerunning or importing a
  benchmark made under the old rule runs it under the new rule, with other
  instances from repeat 2 on. The owner accepted this on 2026-12-21: few
  benchmarks used repeats, and the owner clears the jobs before the change.
- **Rebuilding old rows the old way.** Requirement 9 refuses them instead
  (Considered and rejected).
- **Running tagged benchmarks one after another** (#595), and the charts
  (#411).

## Architecture and contracts

- `sat_core/seeds.py`: one function gives the seed of a run from the
  entry's own `random_seed` (or none), the benchmark seed, the case
  parameters and the repeat number. `repeat_seed` stays for requirement 3.
- `sat_core/benchmark.py`: `with_seed` no longer changes the instance seed
  for a repeat; `run_case` adds the derived seed to the options of each
  seeded solver entry for that run only, and writes it to the row.
- Row JSON (`BenchmarkRow` in `sat_core/models.py`, `BenchmarkRow` in
  `frontend/src/api/types.ts`):

  ```json
  {"repeat": 2, "solver": "walksat", "solver_seed": 1734528811, "cnf_sha256": "..."}
  ```

- CSV and `runs.csv`: one new column, `solver_seed`, after `repeat`. The
  column list is pinned by `tests/fixtures/benchmark_csv.golden.csv` and
  `export_rows.golden.csv`; both are recorded again.
- The rebuild of a stored row (`_rebuild_case` in `sat_web/api.py`, and the
  formula of a case in `sat_core/export.py`) checks requirement 9 before it
  builds anything.

## Main flow and failures

1. The owner starts a benchmark with seeds `1..5` and `"repeats": 5`.
2. `parse_request` expands each instance into five cases, repeats 1 to 5,
   with the same parameters and the same instance seed.
3. For each case, `run_case` builds the formula once. For each solver entry
   it derives the run's seed, runs the solver with it, and stores the row
   with `solver_seed`.
4. **Success point:** the five rows of one instance and one seeded solver
   have the same `cnf_sha256` and five different `solver_seed` values, and
   the same request started again gives the same rows.

Failure paths:

- **A solver with no `random_seed` option** (DPLL, or a solver added later):
  the engine adds no seed, and the row has `solver_seed` `null`. Were the
  seed passed anyway, the options check of `run_solver` would raise
  `random_seed: unknown parameter` for every run of that solver;
  requirement MUST NOT 2 and a test prevent that.
- **A row made under the old rule** (repeat above 1, no `solver_seed` key):
  the run details and **Download CNF** refuse it with the message of
  requirement 9, and the export marks it as a mismatch. Nothing shows a
  formula that the row did not run on.
- **A rerun or an import of an old benchmark:** it runs under the new rule.
  The new rows are correct for the new rule; they do not match the old rows
  from repeat 2 on. No error is raised (Non-goals).
- **A user sets `random_seed` on an entry and also uses repeats:** repeat 1
  uses the typed seed and the later repeats derive theirs (requirement 3),
  so every run stays reproducible and no two repeats share a seed.

## Solutions and decision

**Solution A, chosen: one rule, and old rows refused.** The engine has one
repeat rule. A row without the `solver_seed` key and with a repeat above 1
is detected when it is rebuilt, and refused. Cost: the run details and
**Download CNF** of such rows stop working, and the export marks them as
mismatches.

**Solution B: a version marker on the request.** New requests carry a
field such as `"repeat_rule": 2`; a request without it keeps the old rule,
when it runs and when its rows are rebuilt. Old benchmarks stay whole and
rerun as before. Cost: the engine keeps two rules for good, every test of
repeats needs both, and the field must survive the import, the export
manifest and Rerun.

**Deciding reason:** the owner rarely used repeats and clears the jobs
before the change, so few rows, if any, are refused, while Solution B would
cost a second rule in every future change of the engine. **Downside of A:**
an old benchmark with repeats, kept by mistake, loses the run details and
**Download CNF** of its rows from repeat 2 on.

The decision is recorded in
[ADR 0019](../../adr/0019-a-repeat-keeps-its-instance.md): it changes what a
stored request means, so it is hard to reverse.

## Considered and rejected

- **Rebuild old rows with the old rule**, detected by the missing
  `solver_seed` key. Rejected by the owner on 2026-12-21: it keeps the old
  rule in the code for rows that hardly exist.
- **Keep the old rule and list a local solver five times** (the first
  version of #594). Rejected: ten chart series in place of two, and the
  same workaround in every benchmark that wants several local-search runs.
- **A fresh random seed for an entry without `random_seed`**, recorded on
  the row. Rejected: the same request would give other results each time.
- **A seed that depends on the position of the entry.** Rejected: moving an
  entry in the list would change its results.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| Rows of old benchmarks with repeats are still in the owner's data folder | Their run details and Download CNF are refused | The owner clears the jobs before the change; requirement 9 makes the refusal explicit | No |
| A fixed seed changes CDCL's search | CDCL reads its random generator only with "Random" branching or "Random" initial phase (`solvers/cdcl.py`), so the default search cannot change | `scripts/solver_timings.py` before and after confirms it: the conflict counts stay the same | No |
| A CSV reader expects the old column order | A script that reads columns by position breaks | `solver_seed` is a new column; the guide lists it, and scripts read columns by name | No |
| An export mixes rows made before and after the change | `repeat` means two things in one `runs.csv` | Rows without `solver_seed` are the old ones; the owner clears the jobs first | No |
