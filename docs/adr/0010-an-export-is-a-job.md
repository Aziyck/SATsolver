# 0010. An extended export is a job

- **Status:** Accepted (2026-12-01, when the plan's pull request merges)
- **Decided by:** the repository owner
- **Plan:** [benchmark-export.md](../plans/done/benchmark-export.md)

## Context

The extended export of a benchmark rebuilds every case to check its CNF hash
and to write its CNF file. For a thousand cases this takes minutes, so it
needs a progress bar and a way to stop it, and the zip it makes should be
found again after the page is closed. The server already runs long work as
jobs: each in its own worker process, with progress events, Stop, a job slot
and a folder.

## Decision

The extended export runs as a job of a new kind, `export`. When it is
created, the server writes a snapshot of the source rows and of the CNF
feature entries of their hashes (stored once per formula,
[ADR 0011](0011-cnf-features-are-stored-once-per-formula.md)) into its
folder; the worker reads only that snapshot, writes the zip into the folder, and deletes
the snapshot when it ends. Export jobs are listed in the Jobs tab with their
download.

## Alternatives considered

- **A thread in the server** that builds the zip while the page polls for
  progress: a second kind of background work with its own progress, cancel
  and cleanup, and rebuilding cases inside the server's own process.
- **A plain download with a spinner:** no real progress, no Stop, nothing to
  find again.
- **The worker reading the SQLite store itself:** a second reader of the
  store in the layer below the one that owns it.

## Consequences

- Progress, Stop, queueing and deletion work as for every other job.
- A new job kind is stored in the database and shown in the Jobs list;
  removing it later means handling the export jobs already stored.
- The snapshot costs disk while the export runs: about 5 KB per row, about
  1 GB at the 200,000-run limit.
- Creating an export job changes `sat_web/manager.py`, a hard trigger.
