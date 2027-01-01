import itertools
import random
import re
import unittest
from unittest import mock

import solvers.cdcl as cdcl_module
from solvers.cdcl import Clause, cdcl, clause_lbd, learned_clause_delete_key, learned_clauses_to_delete
from solvers.dpll import dpll
from solvers.formula import array_numbering
from problems import build_problem
from problems.encoding import color_var, readable_pair_var, sudoku_var
from problems.hamiltonian_path import hamiltonian_var
from problems.independent_set import slot_var
from problems.n_queens import n_queens_var
from problems.sudoku import sudoku_clauses
from sat_core.dimacs import load_dimacs
from sat_core.solver_registry import get_solver, run_solver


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
        # Checks: while the formula is read (no list yet), up to setup index 0
        # (all alive), at setup index 2048 (the pairs read so far are freed
        # already, #545), then in the search (none alive).
        self.assertEqual([count for count, _ in itertools.groupby(token.alive)][:3], [0, total, total - 2048])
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



class TargetPhaseTests(unittest.TestCase):
    """A decision tries the target phase, then the saved phase, then the initial phase (SOLT-6)."""

    @staticmethod
    def forced(clauses, decisions):
        """The values that the decisions force, by plain unit propagation: the solver's assignment when it opens its next level."""
        values = {abs(lit): lit > 0 for lit in decisions}
        changed = True
        while changed:
            changed = False
            for clause in clauses:
                if any(values.get(abs(lit)) == (lit > 0) for lit in clause):
                    continue
                free = [lit for lit in clause if abs(lit) not in values]
                if len(free) == 1:
                    values[abs(free[0])] = free[0] > 0
                    changed = True
        return values

    def check_decisions(self, clauses, options, seen):
        """Follow a run from its debug lines and its learned clauses alone, and check the value of each decision."""
        events = []

        def note_learned(lits, levels):
            events.append(list(lits))
            return clause_lbd(lits, levels)

        with mock.patch.object(cdcl_module, "clause_lbd", note_learned):
            cdcl(clauses, event_callback=lambda event: events.append(event.message), options={"mode": "debug", "verbose_limit": 10**6, "minimise_learned": False, **options})

        clauses = [list(clause) for clause in clauses]
        variables = {abs(lit) for clause in clauses for lit in clause}
        decisions, target, older_target = [], {}, {}
        # The last value of each variable, or None where only the solver knows it: propagation at the level of a conflict stops early.
        saved = {}
        for event in events:
            if isinstance(event, list):
                clauses.append(event)
                saved[abs(event[0])] = event[0] > 0  # assigned at once, also when a restart follows
            elif found := re.search(r"decision \d+ at level (\d+): (\d+)=(\w+)", event):
                saved.update(self.forced(clauses, decisions))
                level, var, value = int(found[1]), int(found[2]), found[3] == "True"
                self.assertEqual(level, len(decisions) + 1)
                expected = target.get(var, saved.get(var, True))
                if expected is not None:
                    self.assertEqual(value, expected, event)
                    seen["target"] += var in target and saved.get(var) == (not value)
                    seen["older target"] += var not in target and older_target.get(var) == (not value)
                    seen["initial"] += var not in target and var not in saved
                decisions.append(var if value else -var)
            elif found := re.search(r"conflict \d+ at level (\d+)", event):
                self.assertEqual(int(found[1]), len(decisions))
                if decisions:
                    assignment = self.forced(clauses, decisions[:-1])
                    if len(assignment) > len(target):
                        older_target.update(target)
                        target = assignment
                    known = {**assignment, abs(decisions[-1]): decisions[-1] > 0}
                    saved = {var: known.get(var) for var in variables}
            elif found := re.search(r"backjump to level (\d+)", event):
                del decisions[int(found[1]):]
            elif "debug: restart" in event:
                decisions.clear()

    def test_each_decision_follows_the_longest_assignment_without_a_conflict(self):
        rng = random.Random(884)
        seen = dict.fromkeys(("target", "older target", "initial"), 0)
        for case in range(40):
            clauses = [[rng.choice((-1, 1)) * var for var in rng.sample(range(1, 51), 3)] for _ in range(205)]
            for options in ({"target_phases": True}, {"target_phases": True, "restart_strategy": "fixed", "restart_interval": 7}):
                with self.subTest(case=case, **options):
                    self.check_decisions(clauses, options, seen)
        # The runs meet each case where a wrong rule would give the other value.
        self.assertGreater(min(seen.values()), 5, seen)

    def test_a_longest_assignment_of_one_variable_counts(self):
        clauses = [[-3, -1], [-2, 5, -3], [5, -4, -2], [-1, 4], [4, -2, 5], [-1, -4], [2, 5, 3], [1, -4, -5], [5, 1, 2]]
        events = []
        options = {"target_phases": True, "restart_strategy": "fixed", "restart_interval": 1, "mode": "debug"}
        cdcl(clauses, event_callback=lambda event: events.append(event.message), options=options)
        # Only 5=True was assigned before the first conflict. The second conflict sets 5 to False, and then 5 is free again.
        self.assertIn("decision 1 at level 1: 5=True", events[0])
        self.assertTrue(any("decision 4 at level 1: 5=True" in event for event in events), events)

    @staticmethod
    def search(problem, params, **options):
        result = run_solver(build_problem(problem, params).clauses, "cdcl", options)
        return result.stats["conflicts"], result.stats["propagations"]

    def test_the_option_does_nothing_where_the_value_is_chosen_in_another_way(self):
        formula = {"variables": 100, "ratio": 4.26, "mode": "random", "seed": 2}
        for options in ({"phase": "random", "random_seed": 5}, {"branching": "dlis"}):
            with self.subTest(**options):
                self.assertEqual(
                    self.search("random_3sat", formula, target_phases=True, **options),
                    self.search("random_3sat", formula, target_phases=False, **options),
                )

    def test_without_the_option_the_search_is_the_one_from_before_the_new_techniques(self):
        # Conflicts and propagations of the fast cases of scripts/solver_timings.py at commit d348697.
        def random_3sat(variables, ratio, seed):
            return "random_3sat", {"variables": variables, "ratio": ratio, "mode": "random", "seed": seed}

        coloring = {"graph_mode": "gnd", "nodes": 60, "average_degree": 4.5, "colors": 3, "seed": 2}
        for (problem, params), options, before in (
            (random_3sat(150, 4.26, 3), {}, (169, 6753)),
            (random_3sat(120, 5.5, 4), {}, (172, 5127)),
            (random_3sat(100, 4.26, 1), {"branching": "dlis"}, (25, 873)),
            (("graph_coloring", coloring), {}, (33, 2524)),
            (("n_queens", {"size": 40}), {}, (220, 14821)),
        ):
            with self.subTest(problem=problem, **params):
                self.assertEqual(self.search(problem, params, target_phases=False, minimise_learned=False, **options), before)

    def test_each_option_is_advanced_and_has_the_same_default_in_the_app_and_in_the_solver(self):
        params = {"variables": 150, "ratio": 4.26, "mode": "random", "seed": 3}
        for option, default in (("target_phases", True), ("minimise_learned", True), ("bump_reasons", False)):
            with self.subTest(option):
                same, other = (self.search("random_3sat", params, **{option: value}) for value in (default, not default))
                self.assertNotEqual(same, other)
                self.assertEqual(self.search("random_3sat", params), same)
                _, stats = cdcl(build_problem("random_3sat", params).clauses, return_stats=True)
                self.assertEqual((stats["conflicts"], stats["propagations"]), same)
                self.assertTrue(next(field.advanced for field in get_solver("cdcl").fields if field.name == option))


class MinimiseLearnedTests(unittest.TestCase):
    """A learned clause loses each literal that its other literals imply (SOLT-8)."""

    @staticmethod
    def learned(clauses, minimise):
        """The learned clauses in order, each as its literals and its LBD, and the status."""
        found = []
        # The solver can renumber the variables 1..n.
        original = array_numbering([list(clause) for clause in clauses], sorted({abs(lit) for clause in clauses for lit in clause}), None)[2]

        def note_learned(lits, levels):
            found.append(([original[abs(lit) - 1] * (1 if lit > 0 else -1) for lit in lits], clause_lbd(lits, levels)))
            return found[-1][1]

        with mock.patch.object(cdcl_module, "clause_lbd", note_learned):
            _, stats = cdcl([list(clause) for clause in clauses], return_stats=True, options={"minimise_learned": minimise})
        return found, stats["status"]

    def check_first(self, clauses, full, minimised):
        for minimise, expected in ((False, full), (True, minimised)):
            with self.subTest(minimise=minimise):
                lits = self.learned(clauses, minimise)[0][0][0]
                self.assertEqual((lits[0], set(lits)), (expected[0], set(expected)))
                self.assertEqual(len(lits), len(expected))

    # Each formula starts with decisions in the order 1, 2, 3, ...: a variable that occurs more often goes first,
    # so pad() adds clauses that are true as soon as that variable is.
    @staticmethod
    def pad(*counts):
        extra = itertools.count(101)
        return [[var, next(extra), next(extra)] for var, count in enumerate(counts, 1) for _ in range(count)]

    def test_a_literal_goes_when_the_others_imply_it_through_two_literal_clauses(self):
        # 1 forces 11, and 11 forces 12. Then 2 forces 13, and the last clause forbids it: (-2 or -12 or -1).
        clauses = [[-1, 11], [-11, 12], [-2, -1, 13], [-2, -12, -13], *self.pad(20, 10)]
        self.check_first(clauses, [-2, -12, -1], [-2, -1])

    def test_a_literal_goes_when_the_others_imply_it_through_longer_clauses(self):
        # 1 forces 11 and 12. 2 forces 13 through (-2 or -11 or 13), and 14 through (-13 or -12 or 14).
        # 3 then meets 14, 11, 12 and 2. They imply 14: it goes. 2 and 11, 12 stay, as nothing leads back to the decision 1.
        clauses = [[-1, 11], [-1, 12], [-2, -11, 13], [-13, -12, 14], [-3, -14, -11, 15], [-3, -15, -2, -12], *self.pad(30, 20, 10)]
        self.check_first(clauses, [-3, -14, -11, -2, -12], [-3, -11, -2, -12])

    def test_a_failed_check_does_not_spoil_the_next_one(self):
        # Level 1: 1 forces 10, 10 forces 11 and 12, and 1 forces 20, 20 forces 21. Neither 11 nor 12 is implied:
        # both lead back through 10 to the decision 1, which is not in the clause. 21 is implied by 20, which is.
        clauses = [
            [-1, 10], [-10, 11], [-10, 12], [-1, 20], [-20, 21],
            [-2, -11, -12, 30], [-2, -30, -20, -21], *self.pad(30, 20),
        ]
        self.check_first(clauses, [-2, -11, -12, -20, -21], [-2, -11, -12, -20])

    def test_a_literal_stays_when_only_a_part_of_its_reason_is_implied(self):
        # 14 comes from 12 and 13. 10, which is in the clause, implies 12. But 13 comes from the decision 1, which is not.
        for reason in ([-12, -13, 14], [-13, -12, 14]):  # whichever of the two the check reads first
            clauses = [[-1, 10], [-10, 12], [-1, 13], reason, [-2, -10, 15], [-2, -15, -14], *self.pad(30, 20)]
            self.check_first(clauses, [-2, -10, -14], [-2, -10, -14])

    def test_a_literal_stays_when_it_needs_a_level_that_the_clause_does_not_have(self):
        # 12 comes from 2 and from 11, which level 1 forced. The clause has 2 and 12, but nothing of level 1.
        clauses = [[-1, 11], [-2, -11, 12], [-3, -2, 13], [-3, -12, -13], *self.pad(30, 20, 10)]
        self.check_first(clauses, [-3, -2, -12], [-3, -2, -12])

    def test_a_value_of_level_0_does_not_keep_a_literal(self):
        # 40 is a fact of the formula, so 1 alone forces 12.
        clauses = [[40], [-1, -40, 12], [-2, -1, 13], [-2, -12, -13], *self.pad(20, 10)]
        self.check_first(clauses, [-2, -12, -1], [-2, -1])

    def test_every_learned_clause_still_follows_from_the_clauses_before_it(self):
        def conflict_follows(clauses, lits):
            """Whether unit propagation finds a conflict when all of lits are false."""
            true = {-lit for lit in lits}
            while True:
                size = len(true)
                for clause in clauses:
                    if not any(lit in true for lit in clause):
                        free = [lit for lit in clause if -lit not in true]
                        if not free:
                            return True
                        if len(free) == 1:
                            true.add(free[0])
                if len(true) == size:
                    return False

        rng = random.Random(886)
        shorter = 0
        for case in range(40):
            clauses = [
                [rng.choice((-1, 1)) * var for var in rng.sample(range(1, 41), rng.choice((2, 3, 3, 3)))] for _ in range(140)
            ]
            on, off = (self.learned(clauses, minimise) for minimise in (True, False))
            with self.subTest(case=case):
                self.assertEqual(on[1], off[1])
                if on[0]:
                    # Until the first learned clause, both runs are the same.
                    (short, short_lbd), (full, full_lbd) = on[0][0], off[0][0]
                    self.assertEqual(short[0], full[0])
                    self.assertLessEqual(set(short), set(full))
                    self.assertEqual(short_lbd, full_lbd)
                    shorter += len(short) < len(full)
                known = [list(clause) for clause in clauses]
                for lits, _ in on[0]:
                    self.assertTrue(conflict_follows(known, lits), lits)
                    known.append(lits)
        self.assertGreater(shorter, 5)


class BumpReasonsTests(unittest.TestCase):
    """After a conflict, VSIDS also raises the variables up to two steps behind the learned clause (SOLT-9)."""

    # The decision 50 forces 9, and 9 forces 6, 7 and 8. 7 and 8 force 5, 5 and 6 force 1 and 2, and 1 and 2
    # force 20. 20 forces 21, and the last clause forbids it: the solver learns (-20). One step behind 20 are 1 and 2,
    # two steps behind it are 5 and 6, and three steps behind it are 7, 8 and 9.
    CHAIN = [
        [-50, 9], [-9, 6], [-9, 7], [-9, 8], [-7, -8, 5], [-5, -6, 1], [-5, -6, 2], [-1, -2, 20], [-20, 21], [-20, -21],
    ]

    @staticmethod
    def first_decision_after_a_restart(clauses, counts, bump_reasons=True):
        """
        The decision after the first conflict and a restart. counts says how often a variable occurs, which is its first score.

        The first conflict raises a score by 1. On a tie, the smaller variable goes first.
        """
        extra = itertools.count(101)
        pads = [
            [var, next(extra), next(extra)]
            for var, count in counts.items() for _ in range(count - sum(var == abs(lit) for clause in clauses for lit in clause))
        ]
        events = []
        cdcl(
            clauses + pads,
            max_conflicts=2,
            event_callback=lambda event: events.append(event.message),
            options={"mode": "debug", "restart_strategy": "fixed", "restart_interval": 1, "bump_reasons": bump_reasons},
        )
        conflict = next(index for index, event in enumerate(events) if "conflict 1 " in event)
        return int(re.search(r": (\d+)=", next(event for event in events[conflict:] if "decision" in event))[1])

    def test_the_variables_up_to_two_steps_behind_the_clause_go_up_and_no_others(self):
        for var, steps in ((1, 1), (2, 1), (5, 2), (6, 2), (7, 3), (8, 3), (9, 3)):
            with self.subTest(var=var, steps=steps):
                counts = {50: 21, var: 20}
                self.assertEqual(self.first_decision_after_a_restart(self.CHAIN, counts), var if steps <= 2 else 50)
                self.assertEqual(self.first_decision_after_a_restart(self.CHAIN, counts, bump_reasons=False), 50)

    def test_a_variable_goes_up_once_for_each_conflict(self):
        # 5 and 6 are in the reasons of 1 and 2. Raised twice, they would reach 50.
        for var in (5, 6):
            with self.subTest(var=var):
                self.assertEqual(self.first_decision_after_a_restart(self.CHAIN, {50: 22, var: 20}), 50)

    def test_every_literal_of_the_minimised_clause_counts_and_a_removed_literal_is_followed_when_it_is_behind_one(self):
        # Level 1: 90 forces 61, 62, 40, 10 and 11 in a row. Level 2: 50 forces 1, and 1, 11 and 40 force 20. The
        # solver finds (-20 or -40 or -11), and 40 implies 11, so it learns (-20 or -40). 62 and 61 are behind 40.
        # 11 is behind 20, and 10 is behind 11. 90 is three steps behind 40.
        clauses = [
            [-90, 61], [-61, 62], [-62, 40], [-40, 10], [-10, 11],
            [-50, 1], [-1, -11, -40, 20], [-20, 21], [-20, -40, -11, -21],
        ]
        for var, without in ((62, 90), (61, 90), (10, 90), (40, 40), (11, 11)):
            with self.subTest(var=var):
                self.assertEqual(self.first_decision_after_a_restart(clauses, {90: 21, 50: 15, var: 20}), var)
                self.assertEqual(self.first_decision_after_a_restart(clauses, {90: 21, 50: 15, var: 20}, bump_reasons=False), without)
                # Once, also when the conflict analysis raised it already.
                self.assertEqual(self.first_decision_after_a_restart(clauses, {90: 22, 50: 15, var: 20}), 90)

    def test_the_option_does_nothing_without_vsids(self):
        formula = {"variables": 60, "ratio": 4.26, "mode": "random", "seed": 2}
        for branching in ("frequent", "moms", "dlis", "random"):
            with self.subTest(branching):
                on, off = (
                    TargetPhaseTests.search("random_3sat", formula, bump_reasons=value, branching=branching, random_seed=5)
                    for value in (True, False)
                )
                self.assertEqual(on, off)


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
