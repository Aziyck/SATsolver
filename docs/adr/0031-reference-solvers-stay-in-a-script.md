# 0031. Reference solvers stay in a script, outside the app

- **Status:** Accepted (2026-12-26)
- **Decided by:** the repository owner
- **Issue:** #593

## Context

The thesis needs a comparison of WizSAT's solvers with solvers used in
practice, such as CaDiCaL and MiniSat. Idea #593 proposed to register one of
them in the app, as an optional solver. They are written in C++, and the PySAT
library makes them available to Python.

## Decision

- The reference solvers run only in `scripts/compare_solvers.py`. The app does
  not list them, and `sat_core/solver_registry.py` does not know them.
- PySAT is a development dependency (`requirements-dev.txt`), not a dependency
  of the app.
- Each table with their times says that they are written in C or C++, and names
  their authors and versions.

## Alternatives considered

- **An optional solver in the registry.** Any problem could be compared in the
  app. But CaDiCaL blocks the Python process while it runs and cannot be
  interrupted, so Stop and the time limits need extra code. It does not run on
  PyPy. Its times would stand in the charts next to those of pure Python.
- **A one-time measurement.** It is less code, but the comparison is needed
  again after each change of the solvers.

## Consequences

- ADR 0018 stays true: the solvers of the app are plain Python.
- The comparison needs the command line, and its results are Markdown tables,
  not charts of the app.
- A later wish to see a reference solver in the app needs a new ADR.
