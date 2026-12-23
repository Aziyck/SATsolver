# 0023. Only changed parameters count in a derived solver seed

- **Status:** Accepted (2026-12-23, #669)
- **Decided by:** the repository owner
- **Replaces:** in [ADR 0019](0019-a-repeat-keeps-its-instance.md), what the
  seed of a solver entry without one is derived from. The rest of ADR 0019
  stays.

## Context

A solver entry without a random seed got a seed derived from all the case
parameters. Some of them do not change the formula. The file name of a loaded
formula counted, so the same formula under another name got another seed. A
field added to a problem later changed the seed of every run of that problem,
also at its default.

## Decision

- The seed is derived from the benchmark seed, the problem, the case
  parameters that differ from their default, and the repeat number.
- A loaded formula counts by its text, without its file name.
- The problem counts, because two graph problems at their defaults have the
  same changed parameters. Without it they would share a seed on one graph.

## Alternatives considered

- **Leave out only the file name.** A field added later still changes the
  seeds of its problem.
- **Keep the old rule and describe both limits in the guide.** Results made
  before an update cannot be repeated after it, and nothing says why.
- **Leave out the problem.** All graph problems of a suite then start local
  search from the same random numbers. To add the problem later would change
  every derived seed again.

## Consequences

- Every derived seed changed once. A benchmark made before this rule gets
  other seeds when it runs again; the `solver_seed` on its rows repeats each
  old run.
- A field added later changes no seed while it is at its default.
- A later change of a default changes the derived seeds of that problem.
