# 0020. A tag orders its benchmarks; it lives beside the request

- **Status:** Accepted (2026-12-21, when the pull request of the plan [tagged-benchmarks](../plans/done/tagged-benchmarks.md) merges)
- **Decided by:** the repository owner

## Context

The thesis needs several benchmarks run one after another and exported
together (#595). The queue starts a waiting job whenever a slot is free, so
waiting benchmarks run side by side and disturb each other's times.

## Decision

- A benchmark job can have one tag. Benchmarks with the same tag are a tag
  group; there is no other record of a group.
- At most one tagged benchmark runs at a time, whatever its tag. Untagged jobs
  are queued as before.
- The benchmarks of a tag group have one interpreter.
- The tag is a column of the `jobs` table, not a field of the request. It can
  change once the benchmark is finished.

## Alternatives considered

- **A group job** that runs several benchmarks in its own process. Its
  benchmarks would not be jobs that open, stop and rerun on their own.
- **The tag in the request.** No schema change, but a changed tag would change
  the record of how the data was made and mark exports as outdated.
- **An order per tag only.** Two tags would run side by side.

## Consequences

- The Results page, the export and Rerun keep working on single benchmarks.
- A label decides when a job starts, so the tag of an active benchmark is
  fixed.
- An untagged job can still run beside a tagged benchmark and disturb its
  times.
