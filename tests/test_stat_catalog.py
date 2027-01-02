"""The catalog of solver statistics (ARCH-2): every key a solver reports is declared once."""

import unittest

from sat_core import export
from sat_core.solver_registry import STAT_SPECS, all_solvers, run_solver, stats_summary

SAT = [[1, 2], [-1, 2]]
UNSAT = [[1], [-1]]
# Pigeons: three need a hole each in two holes, a small formula where CDCL really learns and DPLL backtracks.
PIGEONS = [[1, 2], [3, 4], [5, 6], [-1, -3], [-1, -5], [-3, -5], [-2, -4], [-2, -6], [-4, -6]]


def option_variants(spec):
    """The defaults, and every boolean option flipped (adaptive noise adds statistics of its own)."""

    defaults = spec.default_options()
    variants = [{}]
    for field in spec.fields:
        if field.kind == "bool":
            variants.append({field.name: not defaults[field.name]})
    return variants


class CatalogTests(unittest.TestCase):
    def test_every_statistic_a_solver_reports_is_in_the_catalog(self):
        declared = {spec.key for spec in STAT_SPECS}
        for solver in all_solvers():
            for options in option_variants(solver):
                for name, clauses in (("sat", SAT), ("unsat", UNSAT), ("pigeons", PIGEONS)):
                    with self.subTest(solver=solver.key, options=options, formula=name):
                        # A small budget: local search uses all of it on the formulas without a solution.
                        budget = {"max_tries": 2, "max_flips": 200} if solver.key in ("walksat", "probsat") else {}
                        result = run_solver(clauses, solver.key, {**budget, **options}, timeout=5)
                        self.assertEqual(set(result.stats) - declared, set())

    def test_keys_are_unique_and_every_entry_is_described(self):
        keys = [spec.key for spec in STAT_SPECS]
        self.assertEqual(len(keys), len(set(keys)))
        for spec in STAT_SPECS:
            with self.subTest(key=spec.key):
                self.assertTrue(spec.label)
                self.assertTrue(spec.help)

    def test_the_memory_statistics_are_declared_and_say_what_they_measure(self):
        # Measured by solve_job (MEM-2) or by the solver child (MEM-3), not by a solver. The help names both
        # places, since a child is one run, not a job. MEM-6: all three are CSV columns; the peak memory and
        # the stored literals are also chart measures, the baseline only the subtrahend of the peak.
        specs = {spec.key: spec for spec in STAT_SPECS}
        for key, words, unit in (
            ("peak_memory_mb", "solver child", "MiB"),
            ("baseline_memory_mb", "solver had not started", "MiB"),
            ("peak_stored_literals", "literals", ""),
        ):
            with self.subTest(key=key):
                self.assertIn(key, specs)
                self.assertEqual(specs[key].unit, unit)
                self.assertIn(words, (specs[key].label + " " + specs[key].help).lower())
                self.assertTrue(specs[key].csv)
                self.assertEqual(specs[key].chart, key != "baseline_memory_mb")

    def test_the_settings_of_local_search_are_shown_with_decimals(self):
        # #983: 0.567 and 14.7, not 1 and 15. Every other statistic without a unit is a count.
        specs = {spec.key: spec for spec in STAT_SPECS}
        self.assertEqual({key: spec.decimals for key, spec in specs.items() if spec.decimals}, {"final_noise": 3, "cb": 2, "final_cb": 2})
        self.assertEqual([key for key in ("final_noise", "cb", "final_cb") if specs[key].chart], ["final_noise", "cb"])
        self.assertEqual(specs["cb"].to_dict()["decimals"], 2)
        types = {column.name: column.type for column in export._statistic_columns()}
        self.assertEqual((types["cb"], types["final_noise"], types["flips"]), ("number", "number", "integer"))

    def test_csv_columns_are_the_csv_entries_in_catalog_order(self):
        self.assertEqual(
            export.STAT_COLUMNS,
            (
                "decisions",
                "conflicts",
                "propagations",
                "learned_clauses",
                "restarts",
                "tries",
                "flips",
                "best_unsatisfied",
                "final_noise",
                "cb",
                "final_cb",
                "peak_stored_literals",
                "simplified_variables",
                "simplified_clauses",
                "simplify_seconds",
                "peak_memory_mb",
                "baseline_memory_mb",
            ),
        )
        self.assertEqual(export.STAT_COLUMNS, tuple(spec.key for spec in STAT_SPECS if spec.csv))

    def test_summary_lists_the_entries_with_a_short_name_in_catalog_order(self):
        stats = {
            "decisions": 1,
            "conflicts": 2,
            "propagations": 3,
            "learned_clauses": 4,
            "active_learned_clauses": 99,
            "deleted_learned_clauses": 5,
            "avg_lbd": 2.5,
            "restarts": 6,
            "reductions": 7,
            "max_depth": 8,
            "tries": 9,
            "flips": 10,
            "best_unsatisfied": 0,
            "termination_reason": "found",
            "final_noise": 0.5,
            "free_flips": 11,
            "noise_flips": 12,
            "greedy_flips": 13,
            "elapsed": 1.5,
            "last_break": None,
        }
        self.assertEqual(
            stats_summary(stats),
            "decisions=1, conflicts=2, propagations=3, learned=4, deleted learned=5, avg LBD=2.5, restarts=6, "
            "cleanups=7, max depth=8, tries=9, flips=10, best unsatisfied=0, reason=found, final noise=0.5, "
            "free=11, noise=12, greedy=13",
        )

    def test_a_statistic_nobody_declared_is_left_out_of_the_summary(self):
        self.assertEqual(stats_summary({"conflicts": 2, "made_up": 5}), "conflicts=2")


if __name__ == "__main__":
    unittest.main()
