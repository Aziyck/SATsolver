"""scripts/solver_timings.py: the columns it prints and the `name=value` options (#540)."""

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "solver_timings.py"

# A tiny pair of cases: one CDCL, one DPLL, so the options can be seen to reach only CDCL.
CASES = [
    ("cdcl case", "random_3sat", {"variables": 20, "ratio": 4.0, "mode": "random", "seed": 1}, "cdcl", {"branching": "dlis"}),
    ("dpll case", "random_3sat", {"variables": 20, "ratio": 4.0, "mode": "random", "seed": 1}, "dpll", {}),
]


def load():
    spec = importlib.util.spec_from_file_location("solver_timings", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_main(*args):
    """Run main() on CASES; return its output lines and the options given to each solver."""
    module = load()
    given = []
    real_run_solver = module.run_solver

    def recording_run_solver(clauses, solver, options, timeout):
        given.append((solver, dict(options), timeout))
        return real_run_solver(clauses, solver, options, timeout=timeout)

    out = io.StringIO()
    with (
        mock.patch.object(module, "CASES", CASES),
        mock.patch.object(module, "run_solver", recording_run_solver),
        mock.patch.object(sys, "argv", ["solver_timings.py", *args]),
        contextlib.redirect_stdout(out),
    ):
        module.main()
    return out.getvalue().splitlines(), given


class SolverTimingsTests(unittest.TestCase):
    def test_prints_propagations_and_propagations_per_second(self):
        from problems import build_problem
        from sat_core.solver_registry import run_solver

        lines, _ = run_main("5")
        self.assertTrue(lines[0].rstrip().endswith("propagations  per second"), lines[0])
        name, problem, params, solver, options = CASES[0]
        stats = run_solver(build_problem(problem, params).clauses, solver, options, timeout=5).stats
        self.assertGreater(stats["propagations"], 0)
        fields = lines[1].split()
        self.assertEqual(int(fields[-2]), stats["propagations"])
        self.assertTrue(fields[-1].isdigit(), lines[1])

    def test_options_after_the_time_limit_reach_only_cdcl_cases(self):
        _, given = run_main("5", "restarts=false", "restart_interval=7")
        self.assertEqual(given[0], ("cdcl", {"branching": "dlis", "restarts": False, "restart_interval": 7}, 5.0))
        self.assertEqual(given[1], ("dpll", {}, 5.0))

    def test_the_time_limit_is_optional_and_defaults_to_60_seconds(self):
        _, given = run_main("restarts=false")
        self.assertEqual(given[0][2], 60.0)
        _, given = run_main()
        self.assertEqual(given[0], ("cdcl", {"branching": "dlis"}, 60.0))


if __name__ == "__main__":
    unittest.main()
