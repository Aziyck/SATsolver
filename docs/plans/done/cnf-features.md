# Plan: CNF features for statistical analysis

- **Written:** 2026-11-30
- **Status:** done (2026-12-05; CNF-1 to CNF-7)
- **Related:** [ADR 0009](../../adr/0009-cnf-hash-is-sha256-of-canonical-dimacs.md)
  (the hash rule), [ADR 0011](../../adr/0011-cnf-features-are-stored-once-per-formula.md)
  (one stored entry per formula), [memory-measurement.md](memory-measurement.md)
  (`peak_memory_mb`), issue #104 (A6, rows kept in server memory), issue #127
  (A24, size recounted per case), [Benchmarking](../../guide/benchmarking.md),
  [encodings](../../algorithms/encodings.md)
- **Issues:** #173

## Problem statement

A benchmark records how each solver did on each case, but almost nothing about
the formula itself: only its variable and clause counts. Statistical work on
solver performance (regression of time on instance structure, grouping runs of
the same formula across benchmarks) needs the standard structural measures of
a CNF and a stable identity for it. Today a colleague who analyses the CSV
cannot tell whether two runs saw the same formula, and has no feature to
explain why one instance of a given size is harder than another. The result
needed: every encoded instance, in a benchmark, a Solve job or an encode job,
carries a **CNF hash**, and a fixed set of cheap **CNF features** is
computed when it is encoded and stored once per distinct formula, defined in
one catalogue and documented field by field. Two later plans build on it: an export (runs CSV with the feature
columns, one CNF file per distinct hash, a manifest, a data dictionary) and a
benchmark view.

## Requirements

### MUST

1. **Benchmarks.** Every row of a case that encoded carries `cnf_sha256`,
   SKIPPED rows included; rows of a case whose encoding failed carry
   `cnf_sha256: null`. The features are computed once per case and sent to
   the server once per case, not once per run.
2. **Solve and encode jobs.** The instance summary carries `cnf_sha256`;
   the live `instance` event also carries the full `cnf_features` object,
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
   `MemoryError`), the features hold `error` with the message and every
   other field `null` except `version`, and are stored like any entry; the solver runs exactly as without features, and the
   run's status, `elapsed` and stats are unaffected.
6. **Stopping.** A cancel requested while the features are computed ends the
   job as a cancel during encoding does today; the computation checks
   `stop_requested(token)` between its passes.
7. **Timing kept apart.** The time spent on features is not in any run's
   `elapsed` and does not count against a run's timeout; it is reported as
   `cnf_seconds`.
8. **Memory measure kept honest.** On a large CDCL Solve job in process
   (Random 3-SAT, n chosen so the solve takes a few seconds), `peak_memory_mb`
   with features is within 5% of the value without them.
9. **One description per field.** A catalogue in `sat_core` lists each field
   with key, label, unit, group and a one-line meaning; every key starts with
   `cnf_`. A test checks that the keys the compute function returns, less
   `version` and `error`, equal the catalogue's keys, and that
   `docs/algorithms/cnf-features.md` has an entry for each key.
10. **Solve page.** The Solve page's instance panel shows a "CNF features"
    section, collapsed by default, from the live `instance` event or, for a
    finished job, from `GET /api/cnf-features/{sha256}`; opened, it lists each field with the label,
    value and unit from the catalogue (served by the API, as the solver stat
    specs are). An `error`, or a hash with no stored entry, shows as one line
    instead of the table. A component test covers the three cases.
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
    its rows whether the job has features (absent: none, a benchmark run
    before this plan; the export plan greys out "Extended..." on it) and
    which set; rows of different versions can then be mixed knowingly.
13. **Stored once per formula.** After a job sends the features of a hash,
    the features table holds exactly one entry for that hash and version,
    with every key of the catalogue (Architecture); a second case, repeat or
    job with the same formula adds none. An entry whose `error` is set is
    replaced when a later computation of the same hash succeeds. Rows and the
    jobs' stored `instance` hold only the hash.
14. **Read by hash.** `GET /api/cnf-features/{sha256}` returns the stored
    entry (the highest version), and 404 when there is none. A job's API
    response and its benchmark rows return the hash as before, unchanged
    otherwise.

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
- Change the columns of the `jobs` or `rows` tables. Rows are JSON in
  `rows.data`, so `cnf_sha256` is a new key and older rows read it as
  missing; the features table is new, created with `CREATE TABLE IF NOT
  EXISTS` like the others in `sat_web/store.py`.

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
  run, sends the features to the server in one event for the case, and puts
  only `cnf_sha256` on each row.
- **Solve and encode jobs.** `_build_instance` in `sat_core/jobs.py`, shared
  by both, calls it after encoding; `InstanceSummary` gains `cnf_sha256`, and
  the `instance` event carries the features as well.
- **Storage.** The job process has no database access, so the features
  travel in the job's events. The manager hands them to the store, which
  keeps one entry per hash and version (ADR 0011):

  ```sql
  CREATE TABLE IF NOT EXISTS cnf_features (
      sha256 TEXT NOT NULL,
      version INTEGER NOT NULL,
      data TEXT NOT NULL,          -- the JSON object below
      created_at TEXT,
      PRIMARY KEY (sha256, version)
  )
  ```

  An insert of an existing key is ignored, unless the stored entry has
  `error` set and the new one does not; then it is replaced. Deleting a job
  leaves the entries (they may be shared with other jobs).
- **API.** `GET /api/cnf-features/{sha256}` reads one entry. The catalogue is
  served next to the solver stat specs, so the frontend reads labels and
  units and hard-codes no field. The export plan joins rows to entries by
  hash.

### The fields (Tier 1)

`n` = distinct variables, `m` = clauses, `L` = literal occurrences. The doc
page owns the exact definitions.

| Group | Keys |
|---|---|
| Identity | `cnf_sha256` |
| Size | `cnf_variables`, `cnf_max_variable`, `cnf_clauses`, `cnf_literals`, `cnf_clause_variable_ratio` |
| Clause lengths | `cnf_clause_length_min`, `cnf_clause_length_mean`, `cnf_clause_length_max`, `cnf_unit_share`, `cnf_binary_share`, `cnf_ternary_share`, `cnf_horn_share` |
| Polarity | `cnf_positive_share`, `cnf_pure_variables`, `cnf_pure_fixpoint_variables`, `cnf_polarity_balance_mean`, `cnf_polarity_balance_std`, `cnf_polarity_balance_min`, `cnf_polarity_balance_max` |
| Variable degree | `cnf_degree_mean`, `cnf_degree_std`, `cnf_degree_max`, `cnf_degree_gini` |
| Structure | `cnf_components`, `cnf_largest_component_share`, `cnf_root_units`, `cnf_root_conflict`, `cnf_implication_sccs`, `cnf_equivalent_variables` |
| Random 3-SAT | `cnf_threshold_ratio` (m/n divided by 4.267; `null` for every other problem) |
| Regularity | `cnf_compression_ratio` (zlib size of the canonical DIMACS over its plain size) |
| Bookkeeping | `version`, `cnf_seconds`, `error` |

Every feature key starts with `cnf_`, so the catalogue's keys are the export
plan's column names with no renaming. `cnf_variables` and `cnf_clauses`
equal the row's existing `variables` and `clauses` (the CSV's
`cnf_variables` and `cnf_clauses` columns), so the export writes each once.
`version` and `error` are bookkeeping, not features: they are not in the
catalogue (the export writes `error` as `cnf_features_error`).

`cnf_root_units` and `cnf_root_conflict` come from unit propagation at level
0 only (no decisions, no failed-literal probing). `cnf_implication_sccs` and
`cnf_equivalent_variables` come from the strongly connected components of the
binary implication graph.

### JSON shape

```json
"cnf_features": {
  "version": 1,
  "cnf_sha256": "3f2a...",
  "cnf_variables": 64, "cnf_clauses": 1024, "...": "...",
  "cnf_threshold_ratio": null,
  "cnf_seconds": 0.004,
  "error": null
}
```

On failure: `"error": "MemoryError: ..."` and every other key `null` except
`version`, the keys still present.

## Main flow and failures

**Main flow (benchmark case).** `run_case` encodes the case; calls
`cnf_features(instance, token)`; the function makes its passes, checking the
token between them, builds the canonical DIMACS for the hash and the zlib
size, drops it, and returns the dict. `run_case` sends it in one event; the
manager's reader thread passes it to the store, which inserts it unless the
hash is already there. Each run of the case then proceeds as today, and
`_row` puts the hash on the row. **Success point:** the features table holds
the entry for the case's hash and the first row of the case carries that
hash. For a Solve or encode job the flow is the same inside
`_build_instance`, with the `instance` event carrying the features.

**Failure paths.**

- **The computation raises** (a bug, or `MemoryError` from the canonical
  copy at the clause limit): caught in `cnf_features`, the dict holds the
  error, the copy is freed, and the runs go on (MUST 5). The log gets one
  line with the message.
- **Cancel during the computation:** the token check between passes returns
  early, and the job ends cancelled exactly as a cancel during encoding does
  (MUST 6). No row of that case is written, as today.
- **Skip during the computation:** not checked there; the skip applies to the
  case's runs as today, which become SKIPPED with the hash on their rows.
- **The job process is killed** (out of memory at the OS level, the server
  stops): the job ends `failed` or `interrupted` as it would during encoding;
  nothing partial is stored.
- **The store fails to write the entry** (disk full, a locked database):
  the manager logs it and the job goes on; its rows still carry the hash,
  `GET /api/cnf-features/{sha256}` answers 404, and the Solve page says the
  features were not stored. A later case or job with the same formula stores
  it then.
- **The job dies after sending the features but before its rows:** the
  entry stays, unreferenced; it is harmless and is reused by the next job
  with that formula.
- **Two jobs send the same hash at once:** the store's lock and the primary
  key keep one entry.
- **Older rows and jobs** have no `cnf_sha256`; the API returns them
  without it and the Solve page shows no section.

## Solutions and decision

**A. Compute at encoding time, stored on each row and on the instance
summary.** One function called from two places, no schema change; every row
is self-contained, so the export plan can write the CSV from rows alone.
Cost: the same dict is stored on each run of a case (4 solver entries, 4
copies) in the database and in server memory (issue #104), and Tier 2 would
later need its own storage anyway.

**B. Compute at encoding time, stored once per distinct hash in a new table
keyed by `cnf_sha256`; rows and jobs carry only the hash (chosen, ADR 0011).**
No duplication, grouping runs by formula is built in, and Tier 2 features fit
the same table (one computation per formula, however many benchmarks use it).
Cost: a new table (a stored-data hard trigger in `docs/plans/README.md`), a
new event handled by the manager (a concurrency hard trigger), and a join in
every reader. The job still computes the features per case, since it needs
the hash to find the key and cannot read the database.

**Deciding reason** (the owner, in the review of this plan): no copy per
run, and one home for Tier 2 later. **Downside of B:** the tasks that add the
table and the event are hard, and readers must join by hash; an entry
outlives the jobs that used it.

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

On CPython, the features computed alone with nothing else heavy running:

| Measure | Target | Condition |
|---|---|---|
| time for all Tier 1 fields | at most 3 times the encoding time of the same instance | Random 3-SAT, 100,000 variables (the field's maximum), ratio 4.26: 426,000 clauses |
| time for all Tier 1 fields | at most 50 ms | any instance of at most 10,000 clauses |
| `peak_memory_mb` of a Solve job | within 5% of the value without features | MUST 8 |

The large-instance target was first "at most 5 s at 1,000,000 clauses". It
was replaced (2026-12-04) after CNF-1 measured the cost: on the owner's
Windows machine, the CNF-1 fields alone took 13-18 s at 1,000,000 clauses, of
which sorting and writing the canonical text took 7-11 s and SHA-256 itself
0.02 s. A numpy version still took about 6 s. At 426,000 clauses the
CNF-1 fields took 4.5 s against 2.35 s of encoding (1.9 times), while CDCL
did not solve even a 4,260-clause instance of the same generator within
120 s. Feature time is reported apart (`cnf_seconds`) and never counted in
a run's `elapsed`, so what matters is its share of a case, not an absolute
time. Measurements: issue #175.

Order of work, from `docs/plans/README.md`: measure a rough version first; if
it misses a target, trim or merge fields before building it properly.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| The canonical copy raises the job's memory peak at the clause limit (about twice the formula's size, roughly 150-250 MB at 2,000,000 3-literal clauses, estimated) | a Solve job's `peak_memory_mb` could show the copy instead of the solver | MUST 8 tests it; if it fails, reset the high-water mark on Linux after the features, or build the hash without a full copy | no |
| The features table only grows: entries are not deleted with their jobs | the database grows by a few kilobytes per distinct formula | acceptable for Tier 1; a later item can delete entries no row or job refers to | no |
| Tasks touching `sat_web/store.py` and `sat_web/manager.py` | rated hard (stored data, concurrency) | split so the compute function and the doc page are easy or medium tasks, and only the storage and event task is hard | no |
| The 3-SAT threshold 4.267 is only meaningful for uniform random 3-SAT; the planted SAT and forced UNSAT variants shift it | `cnf_threshold_ratio` misleads on those variants | the doc page says so; open question for the thesis partner whether to report it for them at all | no |
| A Tier 1 field turns out slower than its target (the SCCs or unit propagation at the clause limit) | the large-instance target (3 times the encoding time) is missed | trim per the order of work; the field moves to Tier 2 | no |
| A later change to the canonical rule | hashes before and after no longer match | ADR 0009 fixes the rule; a change needs a new ADR and raises `version` (MUST 12) | no |
