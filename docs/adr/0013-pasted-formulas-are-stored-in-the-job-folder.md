# 0013. A pasted or dropped formula is stored in its job's folder

- **Status:** Accepted (2026-12-05)
- **Decided by:** the repository owner
- **Issue:** #255

## Context

A DIMACS job carries the formula the user pasted or dropped, and a DIMACS
benchmark carries one formula per dropped file. These texts were kept inside
the job's request, in the `request` column of the `jobs` table: a 6 MB file
made the database 12.5 MB for one job (#102). SQLite keeps the pages of
deleted data inside its file, so the database grew with every such job and
did not shrink when jobs were deleted. Edit, rerun and the benchmark row view
need the exact text back, so it has to be kept somewhere.

## Decision

When a job is submitted, each CNF text of its request is written unchanged
to `inputs/<n>.cnf` in the job's folder, and the stored request holds
`{name, text_length, file}` in its place. `JobManager.full_request` puts the
texts back for Edit, rerun and the row view. Jobs saved before this change
keep their text in the request, and the same function reads it there; nothing
moves them. When the folder cannot be written at submit, the text stays in
the request as before, so no text is lost. A job whose file was deleted by
hand answers Edit and rerun with an error that says so (409).

## Alternatives considered

- **Keep the text in the database** (as before): one place for everything,
  but the database grows with every pasted formula and the server reads
  every text at startup.
- **Move old jobs' texts into their folders at the first start:** every job
  stored the same way, but it rewrites the existing database, and an older
  version could no longer find those texts. Rejected by the owner for that
  one-way step.
- **Rebuild Edit's text from `instance.cnf`:** no extra file, but the worker
  rewrites that file from the parsed clauses (comments and formatting are
  lost), and a job that stopped before encoding has none (#102).

## Consequences

- The database stays small for new DIMACS jobs and benchmarks; the folder
  holds the text and is deleted with the job.
- A job's formula now depends on its folder: deleting `output/jobs/<id>/`
  by hand loses it, as it already lost the downloads.
- Shrinking a database that grew before this change is #259.
