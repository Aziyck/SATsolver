# 0019. A repeat keeps its instance; each run gets a derived solver seed

- **Status:** Accepted (2026-12-21, with the plan [repeat-rule](../plans/done/repeat-rule.md));
  what the seed of an entry without one is derived from is superseded by
  [0023](0023-only-changed-parameters-count-in-a-derived-seed.md)
- **Decided by:** the repository owner

## Context

A repeat of a benchmark case derived a new instance seed, so repeat 2 of a
seeded case was another instance. The `seed` field already gives several
instances (`1..5`), and local search started without a fixed seed, so its
runs could not be reproduced. Several local-search runs on the same
instances needed each solver listed five times with five seeds (#594).

## Decision

- Every repeat of a case runs on the same instance.
- Each run of a solver with the `random_seed` option gets a seed: repeat 1
  keeps the seed of its solver entry, later repeats derive one from it; an
  entry without a seed gets one derived from the benchmark seed, the case
  parameters and the repeat number, not from its place in the solver list.
- Each row records its seed as `solver_seed`.
- One rule only: a stored request carries no marker of the rule it ran
  under. A stored row with a repeat above 1 and no `solver_seed` key is not
  rebuilt; the app says that it was made under the old rule.

## Alternatives considered

- **A version marker on the request**, so old requests keep the old rule.
  It keeps two rules in the engine for good.
- **Rebuild old rows with the old rule.** The owner rarely used repeats and
  clears the jobs before the change; the old rule is not worth keeping for
  them.
- **Keep the old rule** and list a local solver once per seed. Ten chart
  series in place of two, in every benchmark of that kind.

## Consequences

- The same request gives the same rows, local search included.
- More instances come from a wider seed range, never from repeats.
- A benchmark made before the change with repeats above 1 reruns on other
  instances from repeat 2 on, and the run details and **Download CNF** of
  those rows are refused.
