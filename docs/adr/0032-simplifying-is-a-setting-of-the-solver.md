# 0032. Simplifying a formula is a setting of the solver

- **Status:** Accepted (2026-12-26, when the plan's pull request merges)
- **Decided by:** the repository owner
- **Plan:** [preprocessor](../plans/preprocessor.md)

## Context

A preprocessor makes a formula smaller before the search. It needs a place in the
app: the problem, like the encodings
([ADR 0014](0014-an-encoding-is-an-option-of-its-problem.md)), or the solver. The
place decides what a benchmark compares, which formula a stored row belongs to, and
where the time counts.

## Decision

- Simplifying is a setting of each solver, with defaults of its own per solver.
  `run_solver` applies it, for every solver in the same way.
- The formula of a case is the original. Its hash, its size and its CNF features on
  a benchmark row are those of the original.
- The time to simplify is part of the run's time and of its limit, and is also
  reported apart.
- A simplified formula is not stored with a benchmark. It can be made again from the
  case and the setting.

## Alternatives considered

- **An option of the problem.** It would need less code. But "with" and "without"
  would be different cases with different hashes, and all solvers of a case would
  share one setting.
- **A setting of the whole job.** One benchmark could then not compare both.

## Consequences

- "CDCL" and "CDCL with simplifying" are two solver entries on one case. The
  benchmark builder makes them from ticks before the solvers, so it looks like an
  encoding there.
- The same formula is simplified once per solver entry and repeat.
- Encode only has no solver, so it uses the setting of the selected one.
- The simplified formula must be the same on each machine and interpreter.
