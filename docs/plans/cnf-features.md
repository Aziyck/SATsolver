# Plan: CNF features for statistical analysis

- **Written:** 2026-11-30
- **Related:** [ADR 0009](../adr/0009-cnf-hash-is-sha256-of-canonical-dimacs.md)
  (the hash rule), [memory-measurement.md](memory-measurement.md)
  (`peak_memory_mb`), issue #104 (A6, rows kept in server memory), issue #127
  (A24, size recounted per case), [Benchmarking](../guide/benchmarking.md),
  [encodings](../algorithms/encodings.md)
- **Issues:** none yet

## Problem statement

A benchmark records how each solver did on each case, but almost nothing about
the formula itself: only its variable and clause counts. Statistical work on
solver performance (regression of time on instance structure, grouping runs of
the same formula across benchmarks) needs the standard structural measures of
a CNF and a stable identity for it. Today a colleague who analyses the CSV
cannot tell whether two runs saw the same formula, and has no feature to
explain why one instance of a given size is harder than another. The result
needed: every encoded instance, in a benchmark, a Solve job or an encode job,
carries a fixed set of cheap **CNF features** and a **CNF hash**, computed
once when it is encoded, defined in one catalogue and documented field by
field. Two later plans build on it: an export (runs CSV with the feature
columns, one CNF file per distinct hash, a manifest, a data dictionary) and a
benchmark view.

## Requirements

### MUST

1. **Benchmarks.** Every row of a case that encoded has a `cnf_features`
   object with every key of the catalogue (Architecture). All rows of one case
   carry equal objects, SKIPPED rows included. Rows of a case whose encoding
   failed have `cnf_features: null`.
2. **Solve and encode jobs.** The instance summary (the `instance` event and
   the job's stored `instance`) has a `cnf_features` object with the same keys,
   sent before the solve starts.
3. **Identity.** `cnf_sha256` equals the SHA-256 of the formula's canonical
   DIMACS text (ADR 0009): the same clauses with literals and clauses in any
   other order give the same hash; changing one literal changes it. A test
   checks the value against `hashlib.sha256` of the canonical text written by
   `sat_core/dimacs.py`.
4. **Correct values.** On small hand-built formulas (including an empty
   formula, a formula with an empty clause, a tautology, duplicate literals,
   two disconnected parts, a formula UNSAT by unit propagation alone and one
   with an equivalence cycle `a -> b -> a`) every field equals the value
   worked out by hand in the test.
5. **Never changes a run.** If computing the features raises (a bug,
   `MemoryError`), `cnf_features` holds `error` with the message and every
   other field `null`; the solver runs exactly as without features, and the
   run's status, `elapsed` and stats are unaffected.
6. **Stopping.** A cancel requested while the features are computed ends the
   job as a cancel during encoding does today; the computation checks
   `stop_requested(token)` between its passes.
7. **Timing kept apart.** The time spent on features is not in any run's
   `elapsed` and does not count against a run's timeout; it is reported as
   `cnf_features.seconds`.
8. **Memory measure kept honest.** On a large CDCL Solve job in process
   (Random 3-SAT, n chosen so the solve takes a few seconds), `peak_memory_mb`
   with features is within 5% of the value without them.
9. **One description per field.** A catalogue in `sat_core` lists each field
   with key, label, unit, group and a one-line meaning. A test checks that the
   keys the compute function returns equal the catalogue's keys, and that
   `docs/algorithms/cnf-features.md` has an entry for each key.
10. **Solve page.** The Solve page's instance panel shows a "CNF features"
    section, collapsed by default; opened, it lists each field with the label,
    value and unit from the catalogue (served by the API, as the solver stat
    specs are). An `error` shows as one line instead of the table. A component
    test covers both.
11. **Docs.** `docs/algorithms/cnf-features.md` defines every field: what it
    counts, the formula, unit and range, and why it matters for analysis, with
    a literature reference where one exists; it states the hash rule and lists
    the Tier 2 features as not computed. `docs/guide/api.md` documents the new
    JSON field, `docs/guide/user-guide.md` the Solve page section, and
    the `GLOSSARY.md` entry for CNF features links to the new page instead
    of this plan.

12. **Versioned.** `cnf_features` carries `version`, an integer starting at
    1, raised whenever a field is added, removed or redefined (the hash rule
    included). A benchmark job records the version it computed in its stored
    result as `cnf_features_version`, so an export can tell without reading
    its rows whether the job has features (absent: none, an older job) and
    which set; rows of different versions can then be mixed knowingly.

### SHOULD

- Meet the quality targets below.
- Compute every field in as few passes over the literals as the code stays
  clear with.

### MUST NOT

- Change the clauses the solvers receive, or their order. The canonical form
  is a sorted copy; `instance.clauses` stays as the encoder built it, since
  literal and clause order steer the solvers' search.
- Add a runtime dependency.
- Remove, rename or move an existing row field, CSV column or API field.
- Change the database schema: rows are JSON in `rows.data`, so a new key
  needs no migration, and older rows read `cnf_features` as missing.

## Non-goals

- **CSV columns, CNF download, manifest, data dictionary file.** The export
  plan. The catalogue here is what its data dictionary will be generated from.
- **Benchmark views and charts.** The view plan, which waits for the
  colleague's concrete examples.
- **Tier 2 features** (next section). They cost far more and some need a
  dependency decision; they extend this plan later.
- **Detecting isomorphic formulas** (the same formula with variables
  renamed). Canonical renaming is as hard as graph isomorphism; ADR 0009.
- **An off switch or a time cap.** The quality targets keep Tier 1 cheap
  enough to always run; revisit if a target is missed.

## Extension: Tier 2 features (not in this plan)

Listed so the catalogue and the doc page leave room for them. Each would be
opt-in, computed once per distinct `cnf_sha256`, with a time budget whose
overrun is recorded as skipped, never as an empty value.

| Feature | What it tells | Cost (pure Python, estimated) |
|---|---|---|
| Variable-incidence graph clustering coefficient | local structure | edges grow as the sum of k^2 over clauses; needs sampling for long clauses |
| Community structure: Louvain modularity Q, community count | the best-known structural predictor of CDCL difficulty (Ansotegui et al.) | seconds at 10^5 edges, minutes at millions; needs `networkx` or a hand-written Louvain |
| Treewidth upper bound (min-degree or min-fill) | tractability by decomposition | can blow up on dense graphs; needs a time cap |
| Failed-literal probing: share of failed literals | propagation strength | one unit propagation per literal; cap or sample |
| Probing runs (short CDCL and WalkSAT runs: conflicts per second, learned clause length, LBD, best unsat count) | SATzilla-style hardness signals | a fixed time budget; non-deterministic, and close to what the benchmark measures |

## Architecture and contracts

### Where it runs

- **Module.** A new `sat_core/cnf_features.py` (layer `sat_core`, below
  `jobs.py` and `benchmark.py`): the catalogue and one function.

  ```python
  CNF_FEATURE_SPECS: tuple[CnfFeatureSpec, ...]   # key, label, unit, group, meaning
  def cnf_features(instance: ProblemInstance, token: RunToken | None = None) -> dict[str, Any]
  ```

  The function takes the instance, not bare clauses, because the 3-SAT
  threshold field needs the problem key.
- **Canonical DIMACS.** `sat_core/dimacs.py` gains the canonical writer the
  hash is taken of (ADR 0009), so the export plan writes the same bytes.
- **Benchmarks.** `run_case` calls it once after encoding, before the first
  run, and passes the result to every row of the case.
- **Solve and encode jobs.** `_build_instance` in `sat_core/jobs.py`, shared
  by both, calls it after encoding; `InstanceSummary` gains `cnf_features`.
- **API.** The catalogue is served next to the solver stat specs, so the
  frontend reads labels and units and hard-codes no field.

### The fields (Tier 1)

`n` = distinct variables, `m` = clauses, `L` = literal occurrences. The doc
page owns the exact definitions.

| Group | Keys |
|---|---|
| Identity | `cnf_sha256` |
| Size | `variables`, `max_variable`, `clauses`, `literals`, `clause_variable_ratio` |
| Clause lengths | `clause_length_min`, `clause_length_mean`, `clause_length_max`, `unit_share`, `binary_share`, `ternary_share`, `horn_share` |
| Polarity | `positive_share`, `pure_variables`, `pure_fixpoint_variables`, `polarity_balance_mean`, `polarity_balance_std`, `polarity_balance_min`, `polarity_balance_max` |
| Variable degree | `degree_mean`, `degree_std`, `degree_max`, `degree_gini` |
| Structure | `components`, `largest_component_share`, `root_units`, `root_conflict`, `implication_sccs`, `equivalent_variables` |
| Random 3-SAT | `threshold_ratio` (m/n divided by 4.267; `null` for every other problem) |
| Regularity | `compression_ratio` (zlib size of the canonical DIMACS over its plain size) |
| Bookkeeping | `version`, `seconds`, `error` |

`root_units` and `root_conflict` come from unit propagation at level 0 only
(no decisions, no failed-literal probing). `implication_sccs` and
`equivalent_variables` come from the strongly connected components of the
binary implication graph.

### JSON shape

```json
"cnf_features": {
  "version": 1,
  "cnf_sha256": "3f2a...",
  "variables": 64, "clauses": 1024, "...": "...",
  "threshold_ratio": null,
  "seconds": 0.004,
  "error": null
}
```

On failure: `"error": "MemoryError: ..."` and every other key `null` except
`version`, the keys still present.

## Main flow and failures

**Main flow (benchmark case).** `run_case` encodes the case; calls
`cnf_features(instance, token)`; the function makes its passes, checking the
token between them, builds the canonical DIMACS for the hash and the zlib
size, drops it, and returns the dict. Each run of the case then proceeds as
today, and `_row` copies the dict onto the row. **Success point:** the first
row of the case is added with `cnf_features` set. For a Solve or encode job
the flow is the same inside `_build_instance`, and the success point is the
`instance` event carrying `cnf_features`.

**Failure paths.**

- **The computation raises** (a bug, or `MemoryError` from the canonical
  copy at the clause limit): caught in `cnf_features`, the dict holds the
  error, the copy is freed, and the runs go on (MUST 5). The log gets one
  line with the message.
- **Cancel during the computation:** the token check between passes returns
  early, and the job ends cancelled exactly as a cancel during encoding does
  (MUST 6). No row of that case is written, as today.
- **Skip during the computation:** not checked there; the skip applies to the
  case's runs as today, which become SKIPPED with the features attached.
- **The job process is killed** (out of memory at the OS level, the server
  stops): the job ends `failed` or `interrupted` as it would during encoding;
  nothing partial is stored.
- **Older rows and jobs** have no `cnf_features`; the API returns them
  without it and the Solve page shows no section.

## Solutions and decision

**A. Compute at encoding time, in the job process, stored on each row and on
the instance summary (chosen).** One function called from two places; every
row is self-contained, so the export plan can write the CSV from rows alone.
Cost: the same dict is stored on each run of a case (4 solver entries, 4
copies), and a case repeated with the same seed recomputes it.

**B. Compute once per distinct hash, stored in a new table keyed by
`cnf_sha256`, joined at export time.** No duplication, and Tier 2 features
would fit it naturally (compute once per formula, however many benchmarks
use it). Cost: a schema change (a hard trigger in `docs/plans/README.md`), a
join in every reader, and the hash itself still has to be computed per case
to find the key, so Tier 1 saves little.

**Deciding reason:** Tier 1 is cheap (the quality targets bound it), so
recomputing it per case costs less than a second table and its migration.
**Downside of A:** more memory per row while a benchmark is in server memory
(issue #104), roughly a few kilobytes per row; B becomes worth it when Tier 2
arrives, and the extension should revisit this choice then.

### Considered and rejected

- **Computing the features after the solve in a Solve job**, to keep the
  temporary canonical copy out of `peak_memory_mb`: the owner wants them in
  the encoding step, before the solve. The solver's own structures normally
  exceed one sorted copy of the clauses, so the peak should stay the
  solver's; MUST 8 checks it.
- **No features on Solve and encode jobs** (benchmarks only): the owner wants
  them on single runs as well.
- **An order-independent hash** (sum of per-clause hashes, no sort) and **a
  canonical renaming of variables**: ADR 0009.
- **Benchmark UI for the features:** the view plan.

## Quality targets

Set before any measurement, on CPython, the features computed alone with
nothing else heavy running:

| Measure | Target | Condition |
|---|---|---|
| time for all Tier 1 fields | at most 5 s | Random 3-SAT, 1,000,000 clauses |
| time for all Tier 1 fields | at most 50 ms | any instance of at most 10,000 clauses |
| `peak_memory_mb` of a Solve job | within 5% of the value without features | MUST 8 |

Order of work, from `docs/plans/README.md`: measure a rough version first; if
it misses a target, trim or merge fields before building it properly.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| The canonical copy raises the job's memory peak at the clause limit (about twice the formula's size, roughly 150-250 MB at 2,000,000 3-literal clauses, estimated) | a Solve job's `peak_memory_mb` could show the copy instead of the solver | MUST 8 tests it; if it fails, reset the high-water mark on Linux after the features, or build the hash without a full copy | no |
| Duplicated dict per row adds to server memory (#104) | large benchmarks use more memory | measure in the first task; if large, share one object per case in the job process, or move to solution B | no |
| The 3-SAT threshold 4.267 is only meaningful for uniform random 3-SAT; the planted SAT and forced UNSAT variants shift it | `threshold_ratio` misleads on those variants | the doc page says so; open question for the thesis partner whether to report it for them at all | no |
| A Tier 1 field turns out slower than its target (the SCCs or unit propagation at the clause limit) | the 5 s target is missed | trim per the order of work; the field moves to Tier 2 | no |
| A later change to the canonical rule | hashes before and after no longer match | ADR 0009 fixes the rule; a change needs a new ADR and raises `version` (MUST 12) | no |
