# 0011. CNF features are stored once per formula, keyed by the CNF hash

- **Status:** Accepted (2026-11-30, when the plan's pull request merges)
- **Decided by:** the repository owner
- **Plan:** [cnf-features.md](../plans/done/cnf-features.md)

## Context

Every encoded instance gets a set of CNF features for statistical analysis,
and a CNF hash that identifies its formula
([ADR 0009](0009-cnf-hash-is-sha256-of-canonical-dimacs.md)). A benchmark
runs several solver entries on each case, and repeats or later benchmarks
often meet the same formula again. Stored on each row, the same features
would be copied once per run, in the database and in the server's memory
(issue #104). More expensive features (Tier 2 in the plan) are planned, and
they should be computed once per formula, not once per run.

## Decision

The features live in their own SQLite table, `cnf_features`, with one entry
per hash and features version. Benchmark rows and the stored instance of a
Solve or encode job carry only `cnf_sha256`; readers join on it. The job
process computes the features and sends them in its events; the server's
store inserts an entry only when the hash and version are new, or when the
stored entry is an error and the new one is not. Deleting a job does not
delete entries, since other jobs may share them.

## Alternatives considered

- **The features on each row and on the instance summary:** no new table,
  and each row is self-contained. Rejected for the copy per run and because
  Tier 2 would need a per-formula home anyway.
- **A cache in the job process only** (skip recomputing a hash seen before
  in the same job): saves time within one job but leaves the storage
  question open.

## Consequences

- Grouping runs by formula is a join on one column, and Tier 2 features can
  be added to the same entries.
- The table and the manager's new event are hard-rated work (stored data,
  concurrency).
- Every reader of features (API, export, views) joins rows to entries by
  hash; a row whose entry is missing shows features as not stored.
- Entries are never deleted with jobs; a later clean-up may remove the ones
  no job refers to.
