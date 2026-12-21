import unittest

from solvers.cdcl import Clause, cdcl, clause_lbd, learned_clause_delete_key, learned_clauses_to_delete
from solvers.dpll import dpll
from problems import build_problem
from problems.encoding import color_var, readable_pair_var, sudoku_var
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

    def test_input_clauses_keep_the_cleaned_list_without_a_second_copy(self):
        # An input clause holds each literal once (OPT-7): its Clause keeps the
        # list that normalise_formula built, instead of a copy of it. At 110-Queens
        # the copies were about 170 MB. A learned clause still keeps its own copy.
        from unittest import mock

        import solvers.cdcl as cdcl_module

        cleaned_lists = []
        real_normalise = cdcl_module.normalise_formula

        def spy_normalise(clauses):
            result = real_normalise(clauses)
            cleaned_lists.extend(result[0])
            return result

        created = []
        real_clause = cdcl_module.Clause

        def spy_clause(*args, **kwargs):
            clause = real_clause(*args, **kwargs)
            created.append(clause)
            return clause

        # Pigeonhole 5 into 4: UNSAT, so conflicts happen and clauses are learned.
        clauses = [[p * 4 + h + 1 for h in range(4)] for p in range(5)]
        clauses += [[-(p * 4 + h + 1), -(q * 4 + h + 1)] for h in range(4) for p in range(5) for q in range(p + 1, 5)]
        with mock.patch.object(cdcl_module, "normalise_formula", spy_normalise), mock.patch.object(
            cdcl_module, "Clause", spy_clause
        ):
            _, stats = cdcl(clauses, return_stats=True)

        cleaned_ids = {id(lits) for lits in cleaned_lists}
        inputs = [clause for clause in created if not clause.learnt]
        learned = [clause for clause in created if clause.learnt]
        # Two-literal input clauses get no Clause object at all (OPT-3).
        self.assertEqual(len(inputs), sum(1 for clause in clauses if len(clause) != 2))
        self.assertGreater(len(learned), 0)
        self.assertTrue(all(id(clause.lits) in cleaned_ids for clause in inputs))
        self.assertFalse(any(id(clause.lits) in cleaned_ids for clause in learned))
        self.assertGreater(stats["conflicts"], 0)

    def test_search_does_not_keep_the_cleaned_two_literal_lists(self):
        # A two-literal input clause lives only as partner entries in
        # binary_watches (OPT-3), so its cleaned list must be freed after the
        # setup loop (#545): at 110-Queens the lists were about 150 MB.
        import gc
        import weakref
        from unittest import mock

        import solvers.cdcl as cdcl_module

        class Tracked(list):
            """A list that a weak reference can follow."""

        pairs = []
        real_normalise = cdcl_module.normalise_formula

        def spy_normalise(clauses):
            cleaned, variables, has_empty = real_normalise(clauses)
            tracked = [Tracked(lits) for lits in cleaned]
            pairs.extend(weakref.ref(lits) for lits in tracked if len(lits) == 2)
            return tracked, variables, has_empty

        class CountingToken:
            """Never stops the solve; counts the live pair lists at each check."""

            def __init__(self):
                self.alive = []

            def is_cancelled(self):
                return False

            timed_out = is_cancelled

            def skip_requested(self):
                # stop_requested() asks this once per check.
                gc.collect()
                self.alive.append(sum(1 for ref in pairs if ref() is not None))
                return False

        # Padding pairs on their own variables come first, more than one
        # CHECK_EVERY of them, so the setup loop checks the token after it has
        # read 2048 pairs. Pigeonhole 7 into 6 follows: UNSAT with many
        # propagations, so the search checks the token too.
        padding = [[-(100 + i), -(101 + i)] for i in range(2100)]
        clauses = padding + [[p * 6 + h + 1 for h in range(6)] for p in range(7)]
        clauses += [[-(p * 6 + h + 1), -(q * 6 + h + 1)] for h in range(6) for p in range(7) for q in range(p + 1, 7)]
        # Last, and longer than two: the loop variables of the setup still name the last clause.
        clauses.append([1, 2, 3])
        total = 2100 + 126
        token = CountingToken()
        with mock.patch.object(cdcl_module, "normalise_formula", spy_normalise):
            _, stats = cdcl(clauses, return_stats=True, cancel_token=token)

        self.assertEqual(len(pairs), total)
        self.assertEqual(stats["status"], "UNSAT")
        # Checks: before the formula is read and after its first 2048 clauses
        # (no list yet either time), after 2048 clauses of the starting scores
        # (#619; all alive), at setup index 0
        # (all alive), at setup index 2048 (the pairs read so far are freed
        # already, #545), then in the search (none alive).
        self.assertEqual(token.alive[:5], [0, 0, total, total, total - 2048])
        self.assertGreater(len(token.alive), 5)
        self.assertEqual(token.alive[-1], 0)

    def test_solving_never_changes_the_callers_clauses(self):
        # Sharing the cleaned list is safe only because it is never the caller's
        # list: propagation swaps literals inside a clause's list. The sparse
        # formula takes the renumbering path of array_numbering.
        dense = [[p * 4 + h + 1 for h in range(4)] for p in range(5)]
        dense += [[-(p * 4 + h + 1), -(q * 4 + h + 1)] for h in range(4) for p in range(5) for q in range(p + 1, 5)]
        sparse = [[10, -2000, 30000], [-10, 2000], [-30000, 2000, 10], [-2000, -10, 30000], [10, 10, -30000]]
        for clauses in (dense, sparse):
            before = [list(clause) for clause in clauses]
            cdcl(clauses)
            self.assertEqual(clauses, before)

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
        # A largest second value of exactly 100 needs three digits, or (2, 100) would be (3, 0).
        self.assertEqual(readable_pair_var(2, 100, 100), 2100)
        self.assertEqual(hamiltonian_var(1, 3, 10), 103)
        self.assertEqual(slot_var(2, 3, 10), 203)

        grid = [[0] * 4 for _ in range(4)]
        clauses = sudoku_clauses(grid)

        self.assertIn([sudoku_var(1, 1, 1), sudoku_var(1, 1, 2), sudoku_var(1, 1, 3), sudoku_var(1, 1, 4)], clauses)



class HandOverTests(unittest.TestCase):
    """OPT-10: a caller that hands its list over gets it back empty; any other caller gets it back unchanged."""

    # A tautology, a duplicate literal and a 0 make normalise_formula build
    # new lists instead of returning the caller's.
    CLAUSES = [[1, 2, 0], [-1, 3, 3], [2, -2], [-3, -2], [1]]

    def test_a_caller_that_does_not_opt_in_gets_its_clauses_back_unchanged(self):
        for options in (None, {}, {"hand_over": False}):
            clauses = [list(clause) for clause in self.CLAUSES]
            inner = list(clauses)
            model = cdcl(clauses, logging_options=options)
            self.assertTrue(satisfies(self.CLAUSES, model))
            self.assertEqual(clauses, self.CLAUSES)
            # The same list objects, not equal copies put back.
            self.assertTrue(all(a is b for a, b in zip(clauses, inner)))

    def test_a_caller_that_hands_over_gets_an_empty_list_and_the_same_answer(self):
        clauses = [list(clause) for clause in self.CLAUSES]
        model, stats = cdcl(clauses, return_stats=True, logging_options={"hand_over": True})
        expected, expected_stats = cdcl([list(c) for c in self.CLAUSES], return_stats=True)
        self.assertEqual(clauses, [])
        self.assertEqual(model, expected)
        self.assertEqual(stats["conflicts"], expected_stats["conflicts"])
        self.assertEqual(stats["peak_stored_literals"], expected_stats["peak_stored_literals"])


if __name__ == "__main__":
    unittest.main()
