# Plan: extended export of benchmarks

- **Written:** 2026-12-01
- **Status:** done (2026-12-08; EXP-1 to EXP-9)
- **Related:** [cnf-features.md](cnf-features.md)
  (the features and the CNF hash this export carries),
  [ADR 0009](../../adr/0009-cnf-hash-is-sha256-of-canonical-dimacs.md) (the hash
  rule), [ADR 0011](../../adr/0011-cnf-features-are-stored-once-per-formula.md)
  (features stored once per formula in the `cnf_features` table; rows carry
  only `cnf_sha256`),
  [ADR 0010](../../adr/0010-an-export-is-a-job.md) (an export is a job),
  [Benchmarking](../../guide/benchmarking.md) ("Extended export"),
  issue #104 (A6, rows kept in server memory)
- **Issues:** #163

## Problem statement

A benchmark exports one CSV of runs, and a CNF only one row at a time ("Download
CNF" rebuilds that case). A colleague doing statistical analysis on solver
performance needs more in one download: the runs with the CNF features of the
cnf-features plan, one row per distinct formula, the formulas themselves,
something that says what every column means, and a record of how the data was
made, so the analysis can be checked and repeated. A thousand cases on several
solvers is a normal size for that work. The result needed: next to today's
CSV, an **extended export**: one zip built by an **export job**, with a
progress bar, chosen file by file, that the owner can find again in the Jobs
tab, and that says when its source rows have changed since (an **outdated
export**).

## Requirements

### MUST

1. **Two buttons.** On the Results page, a click on "Export" shows two
   buttons, "Benchmark CSV" and "Extended export"; a second click on
   "Export", or a click anywhere else on the page, hides them. "Benchmark
   CSV" downloads today's file, unchanged, for one benchmark or for the
   compared ones. (The owner renamed the two buttons on 2026-12-08, in EXP-7;
   they were "Runs CSV" and "Extended...".)
2. **The dialog.** "Extended export" opens a dialog that lists the files below,
   each with a checkbox (none for the files that are always included), its
   estimated size, and its name underlined; hovering a name shows what the
   file holds. The total estimate updates when a box changes. "Start export"
   starts an export job; the dialog then shows its progress bar and a Stop
   button, and when the job ends, downloads the zip.

   | File | What it holds | In the zip |
   |---|---|---|
   | `runs.csv` | One line per run: today's CSV, with the CNF feature columns and `cnf_match` (does the rebuilt formula still match the run) added at the end. | always |
   | `manifest.json` | How the data was made: the export time, the app's commit, each benchmark with the full request it was started with (the settings that run it again), which run used which formula, and the mismatched cases. | always |
   | `instances.csv` | One line per distinct formula: its hash, problem, parameters and features. No solver results. | checked by default |
   | `dictionary.json` and `README.md` | What every column of the two CSVs means: unit, type and a one-line meaning. The same content twice, generated from one source: the JSON for a program that reads the data, the README for a person. | checked by default (one checkbox) |
   | `cnf/<cnf_sha256>.cnf` | One DIMACS file per distinct formula, named by its hash; runs of the same formula share one file, and a run's `cnf_sha256` names its file. | unchecked by default |

3. **When "Extended export" is greyed out.** With a tooltip that says why: the
   benchmark has no CNF features (its stored result has no
   `cnf_features_version`: run before the cnf-features plan); it is
   queued or running; or, when runs are compared, any compared benchmark is
   one of those, and the tooltip names it.
4. **`runs.csv`.** Every column of today's CSV, in today's order, then one
   column per CNF feature named by its key in the cnf-features catalogue
   (every key starts with `cnf_`), then `cnf_features_version`,
   `cnf_features_error` and `cnf_match`. A row's feature cells come from the
   features table entry of its `cnf_sha256`, at its benchmark's
   `cnf_features_version`, looked up by hash: rows hold only the hash. A
   feature key that is already a column (`cnf_variables`, `cnf_clauses`) is
   written once, in its existing place. A test checks that no column name
   repeats, and that two runs of one formula in two benchmarks get the same
   feature cells from one entry.
5. **`instances.csv`.** One row per distinct pair of `cnf_sha256` and
   `cnf_features_version` across the exported benchmarks: the hash, the
   version, the problem, the case's parameters and every feature column,
   from the same entries as `runs.csv`. Its row count equals the number of
   distinct pairs in `runs.csv` that have a hash, plus one row per case
   without a hash (its encoding failed): that row has the problem and the
   parameters, empty feature cells, and the encoding error in
   `cnf_features_error`, so a failed case stays visible.
6. **The CNF files.** One file per distinct hash, at `cnf/<cnf_sha256>.cnf`,
   holding exactly the canonical DIMACS text of ADR 0009, so `sha256sum` of
   each file equals its name. A test checks it on a small benchmark.
7. **Rebuilt and checked.** The export job rebuilds each case from the
   benchmark's request (as "Download CNF" does) and compares the rebuilt
   formula's hash with the rows' `cnf_sha256`. On a mismatch it writes no
   CNF file for that case, sets `cnf_match` to `false` on its runs (`true`
   otherwise, empty when no CNF files were asked for), lists the case in the
   manifest, and the dialog and the job's log show the count when the job
   ends. A test makes a mismatch by changing a stored row's hash.
8. **A formula without usable features:** when the entry of its hash has
   `error` set (the cnf-features plan's MUST 5), or the table has no entry
   for its hash (the features were lost before they were stored), its
   feature cells are empty, `cnf_features_error` holds the entry's message
   or "no stored features", and the export goes on.
9. **`manifest.json`.** `format_version` (1), the export time, the app's
   commit, the chosen files, each source benchmark's label, id and full
   request (enough to run it again) and `cnf_features_version`, the
   fingerprint of the source data (the SHA-256 of the snapshot: the rows and
   their feature entries), one entry per run that maps its row to its
   `cnf_sha256`, and the mismatched cases.
10. **The data dictionary.** `dictionary.json` has one entry per column of
    `runs.csv` and `instances.csv` (name, type, unit, group, meaning), and
    `README.md` presents the same entries as tables, with the file list and
    what changed between format versions. Both are generated from the
    existing sources (the base columns, the solver stat specs, the parameter
    fields, the CNF feature catalogue), never written by hand. A test checks
    that every column of both CSVs has an entry.
11. **Compared benchmarks.** With benchmarks compared on the Results page,
    the extended export covers all of them: `runs.csv` has their rows (the
    `benchmark` column tells them apart, as today), and a formula that
    several benchmarks share is one row of `instances.csv` and one CNF file.
12. **The export job.** It is a job of kind `export`: it waits for a free
    job slot like any job, runs in its own worker process, reports progress
    (cases done of cases total), and Stop cancels it. It reads a snapshot
    that the server writes into its folder when the job is created: the
    source rows, and the features table entries of their distinct hashes
    (the job process has no database access). It deletes the snapshot when
    it ends, and writes the zip into its folder.
13. **In the Jobs tab.** An export job is listed like any job. Its page shows
    the benchmarks it came from (as links), the files chosen, its progress
    and log, and a "Download zip" button. Delete removes its zip. Rerun makes
    the same export again, with the same sources and choices.
14. **The same export twice.** When an export job that is done has the same
    sources, the same file choices and the same fingerprint, "Start export"
    downloads its zip instead of starting a job, and the dialog links that
    job. When the source rows or their feature entries have changed since
    (an entry whose `error` was replaced by a later successful computation
    counts), that job's page and the dialog mark it **outdated**, and "Start
    export" makes a new one.
15. **Docs.** `docs/guide/benchmarking.md` describes the extended export and
    its files (the column meanings stay in the generated dictionary);
    `docs/guide/user-guide.md` the buttons, the dialog and the export job's
    page; `docs/guide/api.md` the new endpoints and the job kind;
    `docs/guide/architecture.md` the new job kind.

### SHOULD

- Meet the quality targets below.
- The size estimates are within a factor of two of the real file sizes on
  the presets.

### MUST NOT

- Change today's CSV ("Benchmark CSV"), its columns or its endpoints.
- Add a runtime dependency: the zip, the CSVs and the JSON use the standard
  library.
- Hold the whole zip, or more than one case's formula, in memory: the zip is
  written to disk entry by entry.
- Change a benchmark's stored rows or the features table: an export only
  reads them.

## Non-goals

- **Exporting Solve jobs.** One run has its own `instance.cnf` and
  `model.txt` already.
- **Other formats** (Parquet, JSON lines, Excel): a new dependency, and CSV
  with a JSON dictionary is read everywhere.
- **Features for benchmarks run before the cnf-features plan.** "Extended export"
  is greyed out for them instead of computing features at export time.
- **Rerunning runs inside a benchmark** and updating it. Its own plan; see
  the last section. This plan only marks an export outdated when the rows
  change.
- **The benchmark view and its charts.** A later plan, once the colleague's
  concrete examples are collected.

## Quality targets

Set before any measurement, on CPython, with nothing else heavy running:

| Measure | Target | Condition |
|---|---|---|
| time of an extended export | at most 10 s | 4,000 runs, CNF files not chosen |
| time of an extended export with CNF files | no target: encoding time plus writing, shown by the progress bar | - |
| memory of the export job | the snapshot (rows and feature entries) plus at most one case's formula | any size; the zip is written to disk as it goes |

## Architecture and contracts

### Where it runs

- **`sat_core/export.py`** keeps `rows_to_csv` for "Benchmark CSV" and gains the
  extended export: the column list for `runs.csv` and `instances.csv`, the
  dictionary entries, the manifest, and the writer that adds each file to the
  zip as it is produced.
- **`sat_core/jobs.py`** gains `export_job`, the fourth entry of
  `JOB_FUNCTIONS`. It reads the snapshot, rebuilds each case that needs it
  (for CNF files, and for the hash check), writes the zip, and emits
  progress events.
- **`sat_web/manager.py`** creates an export job like any job, and writes the
  snapshot into the job's folder before the worker starts (ADR 0010): the
  source rows, then the features table entries of their distinct hashes,
  read from the store by hash at each benchmark's `cnf_features_version`.
  The fingerprint is taken of that file.
- **`sat_web/api.py`** gains the endpoints below. The size estimate does not
  rebuild cases: it collects the distinct `cnf_sha256` of the rows, looks up
  their entries in the features table, and takes each CNF's size from the
  entry's `cnf_clauses` and `cnf_literals`; the CSV sizes from the row and
  distinct-hash counts.
- **Frontend:** the Export button pair and the dialog on the Results page,
  the export job's page; the dialog's hover texts come from the dictionary
  source through the API, so no file description is written twice.

### Endpoints and request

```text
POST /api/exports/estimate   {"jobs": [12, 15], "files": [...]}  -> sizes per file, total
POST /api/jobs               {"kind": "export", "request": {...}} -> the export job (or the done one it matches)
GET  /api/jobs/{id}/files/export.zip                             -> the zip
```

```json
{"jobs": [12, 15], "files": ["instances", "dictionary", "cnf"]}
```

`runs.csv` and `manifest.json` are not named in `files`; they are always in
the zip. The matching rule of MUST 14 compares `jobs`, `files` and the
fingerprint.

### The snapshot

A JSON-lines file in the export job's folder: one line per source benchmark
(label, id, request, `cnf_features_version`), one per row as stored (with
its `cnf_sha256`), and one per distinct hash with its features table entry,
or a line saying the hash has none. The job joins rows to entries by hash in
memory; the entries are few (one per distinct formula), so the join costs
little next to the rows.

### The zip

```text
J43_export.zip
  manifest.json
  runs.csv
  instances.csv          (if chosen)
  dictionary.json        (if chosen)
  README.md              (if chosen)
  cnf/3f2a...e1.cnf      (if chosen; one per distinct cnf_sha256)
```

## Main flow and failures

**Main flow.** The owner clicks "Export", then "Extended export"; the dialog asks
for the estimate and shows it. The owner picks the files and clicks "Start
export". The server looks for a done export job with the same sources,
choices and fingerprint; finding none, it creates an export job, writes the
snapshot (rows, then the feature entries of their hashes) into its folder,
and queues it. When a slot is free, the
worker reads the snapshot, writes `runs.csv` and `instances.csv` into the zip,
then for each case (when CNF files were chosen) rebuilds it, checks its hash
and adds its CNF file, emitting progress after each case; it writes the
dictionary, the README and the manifest last, closes the zip and deletes the
snapshot. **Success point:** the job ends done with `export.zip` in its
folder, and the dialog starts the download.

**Failure paths.**

- **Stop during the export:** the job checks `stop_requested(token)` between
  cases and between files, deletes the partial zip and the snapshot, and ends
  cancelled.
- **The worker dies** (out of memory, the server stops): the job ends
  `failed` or `interrupted` as any job does; on the next start the server
  deletes a partial zip and a snapshot left in an export job's folder, so no
  half-written zip can be downloaded.
- **The disk fills up while writing:** the write raises, the job deletes the
  partial zip and ends failed with the message in its log.
- **A rebuilt case fails to encode** (a generator changed and now raises):
  the case is treated as a mismatch (MUST 7), with the error in the
  manifest; the export goes on.
- **A source benchmark is deleted while its export is queued or running:**
  the job works from its snapshot and finishes; its page shows the source as
  deleted, and the export counts as outdated.
- **The browser is closed during the export:** the job runs on; the zip is
  found on its page in the Jobs tab.

## Solutions and decision

**A. The export is a job (chosen, ADR 0010).** A worker process like a
benchmark: progress, Stop, the job slot and the job folder all exist already,
and the Jobs tab is where the zip is found again. Cost: the snapshot is
written to disk first (about 5 KB per row: 20 MB at 4,000 runs, about 1 GB at
the 200,000-run limit, deleted at the end), the change touches
`sat_web/manager.py` (a hard trigger), and export jobs mix with runs in the
Jobs list.

**B. A thread in the server builds the zip,** and the page polls its
progress. No snapshot (the thread reads the store), no new job kind. Cost: a
second kind of background work with its own progress, cancel and cleanup
rules, rebuilding cases on the server's own process (an encode of a big case
holds the server's memory and CPU), and no place to find the zip again after
the page closes.

**Deciding reason:** the progress bar, Stop and "find it again later" are all
things a job already has; B would rebuild them for one feature. **Downside of
A:** the snapshot's disk cost at the run limit, and the hard-trigger change in
the manager.

### Considered and rejected

- **One plain download with no progress** (a spinner): rebuilding 1,000 cases
  takes minutes, and a download's size is unknown until it ends.
- **Separate downloads** (CSV, CNF zip, dictionary): the owner wants one
  file that holds a whole analysis.
- **Storing every case's CNF at run time:** instant export, but up to about
  30 MB of disk per case at the clause limit, for every benchmark, exported
  or not.
- **Writing a rebuilt CNF whose hash does not match** (marked), or stopping
  the export at the first mismatch: a file the run never saw should not sit
  next to its results; one bad case should not cost the rest.
- **Computing features at export time** for benchmarks run before the
  cnf-features plan: greyed out instead (owner's choice).
- **The worker reading the SQLite file itself:** a `sat_core` job would need
  a second reader of the store, below the layer that owns it.
- **A switch and the checkboxes inside a drop-down menu:** a menu closes on
  every click, so ticking several boxes fights it.
- **Leaving out duplicate columns in the export** (instead of feature keys
  that start with `cnf_` and reuse the existing column): the owner chose
  `cnf_<key>` as the catalogue's own names, so the export needs no renaming.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| The cnf-features plan changes during its review or its tasks | MUST 3, 4, 5, 8 and the snapshot follow its current text: keys `cnf_<key>`, `cnf_features_version` on the benchmark job, features stored once per hash in the `cnf_features` table, rows holding only `cnf_sha256` | a change to it that touches these points edits this doc in the same pull request | no |
| A formula shared by benchmarks of two different `cnf_features_version` | its `instances.csv` row would need two sets of features | one row per hash and version; `instances.csv` gets a `cnf_features_version` column too | no |
| The row snapshot at the 200,000-run limit is about 1 GB on disk | an export of a huge benchmark needs that much free disk for a while | the estimate shows the snapshot size too; measured in the first task | no |
| A generator changed since the benchmark ran | its cases mismatch, and their CNF files are missing from the zip | that is MUST 7 doing its job; the manifest names the cases | no |
| Two exports of the same sources start at the same moment | two jobs do the same work | accepted: the second one is still correct; the match only checks done jobs | no |
| Export jobs fill the Jobs list | the list is harder to read | a filter by kind already exists if it is needed; not built here | no |

## Later: rerunning runs inside a benchmark (its own plan)

Written down here so it is not lost; a plan of its own, `benchmark-rerun-runs`,
after this one and the cnf-features plan:

- a visible tag on a run whose row lacks information (no features, an error,
  a missing stat);
- any run of a benchmark can be rerun, after a confirmation, and its row in
  the benchmark is replaced;
- open for that plan: whether the old row is kept as history, whether a rerun
  follows the benchmark's limit rules, whether a rerun reuses the case's
  stored features or computes them again, and how compared benchmarks and live
  pages update.

An export made before a rerun becomes outdated (MUST 14), which is all this
plan needs from it.

Dropped (2026-12-10, #409): a rerun of one run would put a time measured
later, under other conditions, next to the benchmark's other times. Failed
runs are rare, and the Rerun button of a whole benchmark gives a consistent
set. The visible tag on an incomplete run is kept as #437.

## Later: running a benchmark again from a manifest (its own plan)

Written down here so it is not lost; a plan of its own,
`benchmark-import-manifest`, after this one:

- on the Benchmarks page, a button that takes a `manifest.json` from an
  extended export and starts each benchmark it lists again, from the full
  request the manifest holds, so a colleague can repeat an experiment on
  their own machine;
- open for that plan: what happens when the request names a solver option or
  a problem field that no longer exists (the same question A3 met for
  ProbSAT's old options), whether the new benchmarks are compared with the
  original ones automatically, and how a manifest from a newer
  `format_version` is refused.

This plan only has to put the full request of each benchmark in the manifest
(MUST 9), which it does.
