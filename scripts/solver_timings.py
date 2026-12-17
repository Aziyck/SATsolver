"""
Time the solvers on a fixed set of instances.

Prints one line per run: status, time, conflicts, conflicts per second,
propagations and propagations per second. Run it before and after changing a
solver to see the effect:

    python scripts/solver_timings.py                  # 60 s limit per run
    python scripts/solver_timings.py 10               # 10 s limit per run
    python scripts/solver_timings.py 300 restarts=false   # an option on every CDCL case

A `name=value` argument after the time limit sets that option on the CDCL
cases only. The names are those of CDCL_FIELDS in sat_core/solver_registry.py
and the value is read as JSON (`true`, `7`, `"fixed"`).

The numbers in docs/guide/performance.md come from this script.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from problems import build_problem  # noqa: E402
from sat_core.solver_registry import run_solver  # noqa: E402

CASES = [
    ("3-SAT n=150 ratio 4.26", "random_3sat", {"variables": 150, "ratio": 4.26, "mode": "random", "seed": 3}, "cdcl", {}),
    ("3-SAT n=200 ratio 4.26", "random_3sat", {"variables": 200, "ratio": 4.26, "mode": "random", "seed": 1}, "cdcl", {}),
    ("3-SAT n=250 ratio 4.26", "random_3sat", {"variables": 250, "ratio": 4.26, "mode": "random", "seed": 2}, "cdcl", {}),
    ("3-SAT n=120 ratio 5.5", "random_3sat", {"variables": 120, "ratio": 5.5, "mode": "random", "seed": 4}, "cdcl", {}),
    ("Sudoku 16x16, 40% givens", "sudoku", {"source": "generated", "size": 16, "givens": 40, "seed": 1}, "cdcl", {}),
    ("Sudoku 25x25, 40% givens", "sudoku", {"source": "generated", "size": 25, "givens": 40, "seed": 1}, "cdcl", {}),
    ("40-Queens", "n_queens", {"size": 40}, "cdcl", {}),
    ("60-Queens", "n_queens", {"size": 60}, "cdcl", {}),
    ("3-coloring G(60, d=4.5)", "graph_coloring", {"graph_mode": "gnd", "nodes": 60, "average_degree": 4.5, "colors": 3, "seed": 2}, "cdcl", {}),
    ("3-SAT n=100, CDCL DLIS", "random_3sat", {"variables": 100, "ratio": 4.26, "mode": "random", "seed": 1}, "cdcl", {"branching": "dlis"}),
    ("3-SAT n=100, DPLL", "random_3sat", {"variables": 100, "ratio": 4.26, "mode": "random", "seed": 1}, "dpll", {}),
    ("25-Queens, DPLL", "n_queens", {"size": 25}, "dpll", {}),
]


def main() -> None:
    args = sys.argv[1:]
    timeout = float(args.pop(0)) if args and "=" not in args[0] else 60.0
    try:
        cdcl_options = {name: json.loads(value) for name, value in (arg.split("=", 1) for arg in args)}
    except ValueError as error:
        sys.exit(f"An option must look like name=value, with a JSON value: {error}")
    print(
        f"{'instance':28} {'solver':6} {'status':8} {'time':>9} {'conflicts':>10} {'per second':>11}"
        f" {'propagations':>13} {'per second':>11}"
    )
    for label, problem, params, solver, options in CASES:
        instance = build_problem(problem, params)
        if solver == "cdcl":
            options = {**options, **cdcl_options}
        result = run_solver(instance.clauses, solver, options, timeout=timeout)
        elapsed = result.elapsed
        conflicts = result.stats.get("conflicts") or 0
        propagations = result.stats.get("propagations") or 0
        print(
            f"{label:28} {solver:6} {result.status:8} {elapsed:8.2f}s {conflicts:10} {conflicts / elapsed if elapsed else 0:11.0f}"
            f" {propagations:13} {propagations / elapsed if elapsed else 0:11.0f}",
            flush=True,
        )


if __name__ == "__main__":
    main()
