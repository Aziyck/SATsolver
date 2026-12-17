import unittest

from solvers.cdcl import Clause, cdcl, clause_lbd, learned_clause_delete_key, learned_clauses_to_delete
from solvers.dpll import dpll
from problems import build_problem
from problems.encoding import color_var, sudoku_var
from problems.hamiltonian_path import hamiltonian_var
from problems.independent_set import slot_var
from problems.n_queens import n_queens_var
from problems.sudoku import sudoku_clauses
from sat_core.dimacs import load_dimacs


def satisfies(clauses, model):
    if model is None:
        return False

    for clause in clauses:
        clause_ok = False

        for lit in clause:
            value = model.get(abs(lit))
            if value is None:
                continue
            if (lit > 0 and value) or (lit < 0 and not value):
                clause_ok = True
                break

        if not clause_ok:
            return False

    return True


class CDCLTests(unittest.TestCase):
    def test_restarts_option_accepts_enabled_like_walksat_flags(self):
        # The shared flag parser knows "enabled" (WalkSAT's adaptive_noise did already).
        # Pigeonhole 5 into 4 is UNSAT and needs many conflicts, so a restart
        # every conflict shows in the count.
        clauses = [[p * 4 + h + 1 for h in range(4)] for p in range(5)]
        clauses += [[-(p * 4 + h + 1), -(q * 4 + h + 1)] for h in range(4) for p in range(5) for q in range(p + 1, 5)]
        options = {"restart_strategy": "fixed", "restart_interval": 1}
        _, stats = cdcl(clauses, return_stats=True, logging_options={**options, "restarts": "enabled"})
        self.assertGreater(stats["restarts"], 0)
        # Nothing reads a summary string of the options, so the solver builds none.
        self.assertNotIn("solver_options", stats)
        _, stats = cdcl(clauses, return_stats=True, logging_options={**options, "restarts": "disabled"})
        self.assertEqual(stats["restarts"], 0)

    def test_debug_lines_are_built_only_in_debug_mode(self):
        # Per decision and per conflict, CDCL builds no debug text unless the
        # mode is "debug": the f-string (and name()) would cost time on
        # every step only to be thrown away (#508).
        from unittest import mock

        import solvers.cdcl as cdcl_module
        from solvers.formula import DebugLog

        messages = []

        class CountingDebugLog(DebugLog):
            def __call__(self, message):
                messages.append(message)
                super().__call__(message)

        # Pigeonhole 5 into 4: no unit clauses, many decisions and conflicts.
        clauses = [[p * 4 + h + 1 for h in range(4)] for p in range(5)]
        clauses += [[-(p * 4 + h + 1), -(q * 4 + h + 1)] for h in range(4) for p in range(5) for q in range(p + 1, 5)]
        # No restarts and no cleanup, so every debug line is a decision or a conflict line.
        options = {"restarts": False, "clause_deletion": False}
        with mock.patch.object(cdcl_module, "DebugLog", CountingDebugLog):
            _, stats = cdcl(clauses, return_stats=True, logging_options=options)
            self.assertGreater(stats["decisions"], 0)
            self.assertGreater(stats["conflicts"], 0)
            self.assertEqual(messages, [])

            events = []
            cdcl(clauses, event_callback=events.append, logging_options={**options, "mode": "debug", "verbose_limit": 5})
        lines = [event.message for event in events if "debug:" in event.message]
        self.assertEqual(len(lines), 5)
        self.assertTrue(lines[0].endswith("CDCL debug: decision 1 at level 1: 1=True"), lines[0])
        # Past the limit, the messages stop being built too.
        self.assertEqual(len(messages), 5)

    def test_minimise_learned_drops_literals_the_others_imply(self):
        # Decisions x1 (level 1), then x3 (level 2). x1 forces x5, x5 forces
        # x2; x3 with x1 forces x4, and x3 with x2 forbids x4: a conflict.
        # First UIP learns (-3 or -2 or -1). -2 is implied by -1 through x5,
        # which is not in the clause, so only the recursive check removes it.
        # The decision -1 and the asserting literal -3 must stay (OPT-5).
        clauses = [[-1, 5], [-5, 2], [-3, -1, 4], [-3, -2, -4]]

        def first_learned_size(options):
            events = []
            cdcl(clauses, event_callback=events.append, logging_options={**options, "mode": "debug"})
            sizes = [event.message.split("learned clause size ")[1].split(";")[0]
                     for event in events if "learned clause size" in event.message]
            return int(sizes[0])

        self.assertEqual(first_learned_size({}), 3)
        self.assertEqual(first_learned_size({"minimise_learned": False}), 3)
        self.assertEqual(first_learned_size({"minimise_learned": True}), 2)

    def test_minimise_learned_option_reaches_the_solver(self):
        # The app's option changes the search: pigeonhole 6 into 5 needs a
        # different number of conflicts with minimisation on.
        from sat_core.solver_registry import CDCL_FIELDS, run_solver

        field = next(field for field in CDCL_FIELDS if field.name == "minimise_learned")
        self.assertIs(field.default, False)
        clauses = [[p * 5 + h + 1 for h in range(5)] for p in range(6)]
        clauses += [[-(p * 5 + h + 1), -(q * 5 + h + 1)] for h in range(5) for p in range(6) for q in range(p + 1, 6)]
        off = run_solver(clauses, "cdcl", {})
        on = run_solver(clauses, "cdcl", {"minimise_learned": True})
        self.assertEqual((off.status, on.status), ("UNSAT", "UNSAT"))
        self.assertNotEqual(off.stats["conflicts"], on.stats["conflicts"])

    def test_clause_has_no_attribute_dict(self):
        # slots=True drops the per-clause __dict__ (OPT-2): about 100 MB less on 110-Queens.
        clause = Clause([1, -2], learnt=True, created=1, lbd=2)

        self.assertFalse(hasattr(clause, "__dict__"))
        # A misspelled field must fail loudly, not create a new attribute.
        with self.assertRaises(AttributeError):
            clause.delted = True
        # Every field still reads and writes.
        clause.deleted = True
        clause.last_used = 7
        self.assertEqual((clause.lits, clause.learnt, clause.created, clause.lbd, clause.last_used, clause.deleted),
                         ([1, -2], True, 1, 2, 7, True))

    def test_lbd_counts_distinct_decision_levels(self):
        levels = [0, 8, 8, 5, 2]

        self.assertEqual(clause_lbd([1, -2, 3, -4], levels), 3)

    def test_lbd_delete_key_prefers_binary_and_low_lbd_clauses(self):
        binary = Clause([1, -2], learnt=True, created=1, lbd=2, last_used=1)
        low_lbd = Clause([1, -2, 3], learnt=True, created=2, lbd=2, last_used=1)
        high_lbd = Clause([1, -2, 3], learnt=True, created=3, lbd=5, last_used=1)

        ordered = sorted([high_lbd, binary, low_lbd], key=learned_clause_delete_key)

        self.assertEqual(ordered, [binary, low_lbd, high_lbd])

    def test_lbd_delete_key_prefers_recent_active_clauses_when_other_scores_match(self):
        old_clause = Clause([1, -2, 3], learnt=True, created=1, lbd=4, last_used=1)
        recent_clause = Clause([1, -2, 3], learnt=True, created=2, lbd=4, last_used=8)

        ordered = sorted([old_clause, recent_clause], key=learned_clause_delete_key)

        self.assertEqual(ordered, [recent_clause, old_clause])

    def test_lbd_pruning_keeps_locked_clauses(self):
        locked_bad_clause = Clause([1, -2, 3, -4, 5], learnt=True, created=1, lbd=5)
        low_lbd_clause = Clause([1, 2, 3], learnt=True, created=2, lbd=2)
        high_lbd_clause = Clause([1, -2, 3, -4], learnt=True, created=3, lbd=4)

        removed = learned_clauses_to_delete(
            [locked_bad_clause, low_lbd_clause, high_lbd_clause],
            {locked_bad_clause},
            learned_clause_limit=1,
        )

        self.assertNotIn(locked_bad_clause, removed)
        self.assertIn(high_lbd_clause, removed)

    def test_unit_sat(self):
        formula = [[1]]
        solution = cdcl(formula)

        self.assertIsNotNone(solution)
        self.assertTrue(solution[1])
        self.assertTrue(satisfies(formula, solution))

    def test_unit_unsat(self):
        self.assertIsNone(cdcl([[1], [-1]]))

    def test_implication_chain_sat(self):
        formula = [[1], [-1, 2], [-2, 3]]
        solution = cdcl(formula)

        self.assertIsNotNone(solution)
        self.assertTrue(solution[1])
        self.assertTrue(solution[2])
        self.assertTrue(solution[3])
        self.assertTrue(satisfies(formula, solution))

    def test_conflict_learning_unsat(self):
        # This formula has no unit clauses at the start. The solver must make
        # a decision, hit a conflict, learn, backjump, and then prove UNSAT.
        formula = [
            [1, 2],
            [1, -2],
            [-1, 2],
            [-1, -2],
        ]

        solution, stats = cdcl(formula, return_stats=True)

        self.assertIsNone(solution)
        self.assertEqual(stats["status"], "UNSAT")
        self.assertGreaterEqual(stats["learned_clauses"], 1)

    def test_graph_coloring_dimacs_matches_dpll(self):
        formula = load_dimacs("input/examples/graph_coloring/gc_n10_p10_k2.cnf")
        cdcl_solution = cdcl(formula)
        dpll_solution = dpll(formula)

        self.assertEqual(cdcl_solution is None, dpll_solution is None)
        if cdcl_solution is not None:
            self.assertTrue(satisfies(formula, cdcl_solution))

    def test_n_queens_sat_with_limited_conflicts(self):
        problem = build_problem("n_queens", {"size": 15})

        solution, stats = cdcl(problem.clauses, max_conflicts=500, return_stats=True)

        self.assertEqual(stats["status"], "SAT")
        self.assertTrue(satisfies(problem.clauses, solution))

    def test_branching_modes_solve_representative_formula(self):
        formula = [[1, 2], [-1, 2], [1, -2]]

        for branching in ("VSIDS", "Most frequent", "MOMS", "DLIS", "Random"):
            with self.subTest(branching=branching):
                solution, stats = cdcl(
                    formula,
                    return_stats=True,
                    logging_options={"branching": branching, "random_seed": 7},
                )
                self.assertEqual(stats["status"], "SAT")
                self.assertTrue(satisfies(formula, solution))

    def test_phase_modes_accept_seeded_runs(self):
        formula = [[1, 2], [-1, 2], [1, -2]]

        for phase in ("Positive first", "Negative first", "Polarity based", "Random"):
            with self.subTest(phase=phase):
                first, first_stats = cdcl(
                    formula,
                    return_stats=True,
                    logging_options={"initial_phase": phase, "random_seed": 11},
                )
                second, second_stats = cdcl(
                    formula,
                    return_stats=True,
                    logging_options={"initial_phase": phase, "random_seed": 11},
                )
                self.assertEqual(first_stats["status"], "SAT")
                self.assertEqual(second_stats["status"], "SAT")
                self.assertEqual(first, second)

    def test_restarts_and_learned_clause_limit_preserve_correctness(self):
        formula = [
            [1, 2],
            [1, -2],
            [-1, 2],
            [-1, -2],
        ]

        solution, stats = cdcl(
            formula,
            return_stats=True,
            logging_options={"restart_interval": 1, "learned_clause_limit": 1},
        )

        self.assertIsNone(solution)
        self.assertEqual(stats["status"], "UNSAT")
        self.assertIn("restarts", stats)
        self.assertIn("deleted_learned_clauses", stats)
        self.assertIn("avg_lbd", stats)

    def test_readable_variable_numbering_and_sudoku_clauses(self):
        self.assertEqual(sudoku_var(1, 2, 3), 10203)
        self.assertEqual(n_queens_var(1, 1, 4), 101)
        self.assertEqual(color_var(2, 3, 10), 203)
        self.assertEqual(color_var(2, 101, 101), 2101)
        self.assertEqual(hamiltonian_var(1, 3, 10), 103)
        self.assertEqual(slot_var(2, 3, 10), 203)

        grid = [[0] * 4 for _ in range(4)]
        clauses = sudoku_clauses(grid)

        self.assertIn([sudoku_var(1, 1, 1), sudoku_var(1, 1, 2), sudoku_var(1, 1, 3), sudoku_var(1, 1, 4)], clauses)


if __name__ == "__main__":
    unittest.main()
