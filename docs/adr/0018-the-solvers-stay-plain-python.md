# 0018. The solvers stay plain Python, written as closures

- **Status:** Accepted (2026-12-18)
- **Decided by:** the repository owner
- **Issue:** #495 (closes the plan solver-optimisations, #101)

## Context

The solvers are hundreds of times slower than C solvers such as MiniSat.
The plan [solver-optimisations](../plans/done/solver-optimisations.md)
looked for speed that every user gets, on CPython and on PyPy, with no new
dependency and no build step. Its "Considered and rejected" section set
aside the compilers and a rewrite into classes on 2026-10-19. Its tasks
then tried MiniSat's own tricks in the pure Python solver
([Solver performance](../guide/performance.md)).

## Decision

- The solvers (`solvers/`) stay plain Python: no compiled code, no C
  extension and no runtime dependency.
- The hot loops stay one function with nested functions (closures), not
  methods of classes.
- A speed change must clear a bar set before it is measured, on CPython.
  A trick from a C solver is not taken because C solvers use it.
- PyPy is the way to more speed ([ADR 0007](0007-each-job-chooses-its-interpreter.md)).

## Alternatives considered

- **mypyc.** It gains little on closures, so the solvers would need a
  rewrite into typed classes. Each platform needs a C compiler or prebuilt
  wheels.
- **Cython.** C types in the hot loops can give large gains. But the
  solvers become a second dialect to maintain, and Windows users need a
  compiler.
- **Numba.** It is built for NumPy arrays and numeric loops. It does not
  handle lists of clauses, dictionaries, closures or classes well.
- **Classes for the heap or propagation.** An attribute lookup in the hot
  loop costs more on CPython than a closure variable.
- **Clauses in one flat `array('i')`.** Each read from an `array` makes a
  new Python int, so propagation would likely get slower on CPython.

## Consequences

- Any user can read, change and step through a solver with no build tools.
- Costs that are small in C can dominate in CPython: an object, a list
  write, a test in the loop. Three tasks of the plan built a MiniSat
  technique, measured it, and dropped it below its bar: blocker literals
  (OPT-1, OPT-12) and learned-clause minimisation (OPT-5). Their numbers
  are in [Solver performance](../guide/performance.md). Minimisation was
  measured again on more formulas in 2027, and is on since then (SOLT-8).
- The gains kept were cuts in objects and copies: slots on clause objects,
  two-literal clauses as partner lists, one copy of the formula, and the
  DPLL scan that skips satisfied clauses.
- A future speed plan starts from a profile on CPython, and reopens a
  rejected option only with a new reason.
