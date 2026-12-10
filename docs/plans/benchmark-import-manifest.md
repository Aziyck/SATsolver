# Plan: run a benchmark again from an export manifest

- **Written:** 2026-12-10
- **Related:** [benchmark-export.md](done/benchmark-export.md) (the manifest
  and its full requests, MUST 9; the idea in its section "Later"),
  idea issue [#410](https://github.com/Aziyck/SATsolver/issues/410),
  [Benchmarking](../guide/benchmarking.md) ("Extended export"),
  [API](../guide/api.md) (`POST /api/jobs/{id}/rerun` drops removed solver
  options), audit item A3 (ProbSAT's old options)
- **Issues:** none yet

## Problem statement

An extended export holds a `manifest.json` with the full request of each
benchmark, pasted formulas included. Nothing reads it back. A thesis
colleague who wants to repeat an experiment on their own machine must
rebuild each benchmark by hand in the builder, and can get a setting wrong
without noticing. The owner also wants to prepare an experiment for the
colleague as a file, by hand, by an agent or from the builder. The result
needed: a manifest, from an export or written by hand, opens each of its
benchmarks in the builder, filled in and editable. Settings that this copy of
WizSAT no longer knows are dropped with a visible note, and the new benchmark
records where it came from and what was dropped.

## Requirements

### MUST

1. The Benchmarks page has an "Import manifest" button that takes a
   `manifest.json` file and shows the list of its benchmarks, each with its
   label and its notes.
2. A new endpoint `POST /api/benchmarks/manifest` takes a manifest and
   returns, for each benchmark, its label, the cleaned request, the list of
   dropped settings, and a blocking reason or none. It starts no job.
3. A manifest without `format_version`, or with a `format_version` higher
   than `EXPORT_FORMAT_VERSION`, gets a 422 whose message names the version
   and, for a newer one, says "This file was made by a newer WizSAT (format
   N). Update WizSAT to load it." Nothing is listed.
4. A file that is not JSON, or JSON without a `benchmarks` list, gets one
   clear message (422 from the endpoint, shown on the page). Nothing is
   listed.
5. The minimal manifest `{"format_version": 1, "benchmarks": [{"label": ...,
   "request": {...}}]}` is accepted. Every other key of an export's
   manifest is optional and ignored by the import.
6. A key of a request that this app does not know (a top-level key, a field
   in a segment, a solver option) is removed from the cleaned request and
   named in that benchmark's dropped list, for example
   `solvers.1.options.noise`. The same rule as Rerun's
   `without_removed_options`, widened to every part of the request, in one
   place in Python.
7. A request that names a solver or a problem this app does not have is
   blocked: its list entry says which name is unknown, and it cannot be
   opened. The other benchmarks of the same file stay usable.
8. A request that is still invalid after the cleaning (a value out of range)
   is blocked with the validation message, the same message the builder
   would show.
9. Clicking a benchmark that is not blocked opens the builder filled with its
   cleaned request (`draftFromRequest`), with the label as title and the
   dropped list shown above the form. The user can change every setting
   before starting it. The list stays reachable for the next benchmark.
10. A benchmark started from an import stores
    `imported_from: {label, id, exported_at, fingerprint, dropped}` in its
    request. `id`, `exported_at` and `fingerprint` are null when the
    manifest lacks them. An import replaces any `imported_from` the source
    request already had; it is never nested.
11. The results page of such a benchmark shows one line: "Imported from
    <label> (J<id>, export of <date>)", and "dropped: ..." when the list is
    not empty.
12. Docs: "Writing a manifest by hand" in `docs/guide/benchmarking.md` (the
    minimal shape, where the valid fields are listed: `GET /api/catalog`,
    and how to check a file with one `curl` to the new endpoint); the
    endpoint and `imported_from` in `docs/guide/api.md`; the button in
    `docs/guide/user-guide.md`; a commented example
    `input/examples/manifest_minimal.json` with two small benchmarks that
    the endpoint accepts with an empty dropped list (a test checks it).

### SHOULD

1. The builder has a "Save as manifest" button that downloads the current
   form as a minimal manifest (one benchmark), without starting it. Loading
   that file back gives the same form.

### MUST NOT

1. The import starts no benchmark by itself.
2. A new request sent to `POST /api/jobs` is not cleaned: a mistyped option
   there stays an error. Only the import and Rerun drop unknown settings.
3. No database migration: `imported_from` lives in the stored request JSON.

## Non-goals

- **Comparing with the original automatically.** The colleague's machine has
  the manifest, not the original rows; they are in the export's `runs.csv`.
  Comparing means importing rows, a much larger feature. Export the new
  benchmark and compare the two zips instead.
- **"Start all" for a manifest with several benchmarks.** The builder edits
  one benchmark at a time; one click per benchmark is enough for a thesis
  experiment.
- **A migration table of renamed settings** (old name to new name). Only one
  rename is known (ProbSAT's `noise`); dropping with a note covers it and
  every rename nobody wrote an entry for.
- **Importing the formulas of the `cnf/` folder or the rows.** The request
  already holds the pasted formulas, and generated instances are rebuilt
  from their seeds.
- **A minimum reader version in the export.** A newer manifest is refused,
  not read in part.

## Architecture and contracts

The endpoint's answer (one entry per benchmark of the manifest, in order):

```json
{
  "format_version": 1,
  "benchmarks": [
    {
      "label": "Sudoku sweep",
      "request": { "problems": ["sudoku"], "segments": [...], "solvers": [...] },
      "dropped": ["solvers.1.options.noise"],
      "blocked": null
    }
  ]
}
```

`blocked` is a message, or null. `request` is the cleaned request, already
carrying `imported_from`; for a blocked entry it is the request as given.

- The cleaning lives in Python, beside `without_removed_options` (which it
  replaces or extends), and is tested as a pure function.
- `validate_job` accepts `imported_from` on a benchmark request and checks
  its shape. The builder keeps it in the draft while the form is edited and
  sends it with the request.
- The frontend reads the file in the browser and posts its JSON; no upload
  of a file to the server.

## Main flow and failures

1. The user clicks "Import manifest" and picks a file.
2. The browser parses it and posts it to `POST /api/benchmarks/manifest`.
3. The server checks `format_version`, then cleans and validates each
   request, and returns the list.
4. The page shows the list. The user clicks a benchmark that is not
   blocked.
5. The builder opens, filled in, with the dropped list above the form. The
   user edits and starts it.
6. **Success point:** the new benchmark job exists, and its request holds
   `imported_from`. Its results page shows the origin line.

Failure paths:

- **The file is not JSON, or not a manifest** (step 2 or 3): one message on
  the page, nothing is listed, nothing changes.
- **The manifest is from a newer WizSAT** (step 3): 422 with the "update
  WizSAT" message; nothing is listed.
- **Every benchmark is blocked** (step 4): the list shows the reason of each;
  no builder opens. The user learns which solver or problem is missing.
- **The user's edits make the request invalid** (step 5): the builder's usual
  check refuses it, as for any benchmark; the import list is still there.
- **The server stops between step 3 and step 5**: the list is gone with the
  page's state at the next load; the user loads the file again. Nothing was
  stored, so nothing is half done.

## Solutions and decision

**A. The server cleans (chosen).** A new endpoint applies one Python rule,
beside Rerun's, and the builder opens from its answer.

**B. The browser cleans.** The page compares the manifest with the catalog
it already holds (`GET /api/catalog`) and opens the builder directly;
`draftFromRequest` already skips problem fields it does not know.

Decision: **A**. The deciding reason is one owner for one rule: Rerun
already drops removed options in Python, and a second copy in TypeScript
would drift. A also lets an agent check a hand-written manifest with one
`curl`, without a browser, which the owner wants for preparing experiments.
The cost of A: one more endpoint and a round trip before the list shows,
and the builder must carry `imported_from` through the draft.

Where the origin is stored: in the request (`imported_from`, chosen) or in a
new job column. The request needs no migration and goes into later exports
on its own; a column would need a schema change (a hard trigger) for one
line of text.

## Considered and rejected

- **Refusing any unknown setting.** Old exports would stop loading at the
  first renamed option.
- **Dropping without a note.** The rerun would quietly be a different
  experiment; the note and `imported_from` make the difference visible.
- **A preview dialog separate from the builder.** The filled builder with
  the notes above it shows the same and lets the user fix the settings at
  once.
- **Keeping a history of dropped settings across imports.** The dropped
  list is worked out at each import against the current app; a chain of
  origins would grow with every round trip and says nothing more.

## Risks and open questions

| Risk or question | Effect | Response | Blocks the decision |
|---|---|---|---|
| A dropped problem field changes the instances (a renamed size field falls back to its default) | the new benchmark measures other formulas than the original | the dropped list names the field above the form; the user sets it again | no |
| A manifest with many pasted formulas is large (several MB) | a slow post and a large builder draft | the app is local and has no body limit; measure on the largest export at hand during the endpoint task | no |
| `draftFromRequest` keeps solver options it does not know in the draft | the form could hold a value the server then refuses | the builder opens from the cleaned request only, so nothing unknown reaches it | no |
| `imported_from` in a later export's manifest | an export of an imported benchmark shows its origin | intended: replaced on the next import, never nested (MUST 10) | no |
