# Rules for `solvers/`

Solvers know nothing about problems, files or the web. They take
`list[list[int]]` clauses and return `(solution | None, stats)`.

- A change to the `dpll()`, `cdcl()` or `walksat()` signature updates the
  registry, the tests and the docs in the same change.
- Solver hot loops are performance-sensitive (`docs/guide/performance.md`):
  check the cancel token every few thousand steps, not on every step; avoid
  scanning all clauses or variables per conflict or decision; measure with
  `scripts/solver_timings.py` before and after. Its conflicts column must not
  move for a change that claims to keep the search.
- Variable numbers can be sparse (encoders number them on purpose, see
  `problems/AGENTS.md`). A solver that keeps per-variable arrays renumbers
  1..n itself (`solvers/formula.py`: `array_numbering` in CDCL and DPLL,
  which skips the copy when it costs more than the arrays; `compact_numbering`
  in WalkSAT), and maps the model and its debug lines back.
- Option parsing, the seeded generator and the debug-line limit are shared in
  `solvers/formula.py` (`positive_int`, `flag`, `make_rng`, `log_settings`,
  `DebugLog`, `solver_result`); a solver does not parse them itself. DPLL and
  WalkSAT build their occurrence lists with `occurrence_lists` there. The
  per-step debug guards (each flip in `walksat()`, each decision and conflict
  in `cdcl()`) check `log_mode` and `log_debug.emitted` first on purpose, to
  skip building the message on every step.
- A solver calls `search_starts()` (`sat_core/runtime.py`) once, between the
  setup and the search: `run_solver` keeps the garbage collector off until
  then ([why](../docs/guide/performance.md#the-garbage-collector-and-big-formulas)).
- Every solver is in `tests/test_solver_agreement.py`: complete solvers must
  agree with brute force; incomplete ones must find every model and never
  claim one for an UNSAT formula (give them a small budget there).
- Every new stat key is declared once as a `StatSpec` in `STAT_SPECS`
  (`sat_core/solver_registry.py`): label, log name, one-line explanation, CSV
  and chart flags, and `decimals` for a number without a unit that is not a count.
  The frontend reads them from `GET /api/catalog`; it keeps
  no list of statistic keys, so nothing else needs an entry.
- `solvers/preprocess.py` gives the same formula on CPython and PyPy: each order
  goes by variable number or by position, and no code iterates a set. Make a
  set with `set()`, so that the test sees it. The work limit of a step counts
  the clauses and literals it reads, never seconds, and leaves a valid formula.
  `_Work` counts them and asks the token: read clauses through it, also in a
  pass that looks short.
  `tests/test_solver_agreement.py` holds one digest per setting for both
  interpreters: change it only when the result has to change.
- A new solver: follow `docs/guide/adding-a-problem.md`.
