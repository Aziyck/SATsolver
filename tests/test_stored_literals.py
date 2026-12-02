"""Peak stored literals (MEM-5): the solver's own memory measure, independent of Python.

The count is taken after the solver's normalisation (repeated literals and
tautologies dropped), the same in every solver, so all of them report the same
number for the same input. Only CDCL stores more: its learned clauses.
"""

import unittest

from solvers.cdcl import cdcl
from solvers.dpll import dpll
from solvers.walksat import walksat


def pigeonhole(pigeons, holes):
    """Every pigeon in a hole, no two in the same one: UNSAT when pigeons > holes."""

    def var(p, h):
        return p * holes + h + 1

    clauses = [[var(p, h) for h in range(holes)] for p in range(pigeons)]
    for h in range(holes):
        for p in range(pigeons):
            for q in range(p + 1, pigeons):
                clauses.append([-var(p, h), -var(q, h)])
    return clauses


def literal_count(clauses):
    return sum(len(clause) for clause in clauses)


SAT = [[1, 2, 3], [-1, 2], [-2, 3], [1, -3, 4]]
PHP_4_3 = pigeonhole(4, 3)


def run_dpll(clauses):
    return dpll(clauses, return_stats=True)[1]


def run_cdcl(clauses, **options):
    max_conflicts = options.pop("max_conflicts", None)
    return cdcl(clauses, max_conflicts=max_conflicts, return_stats=True, logging_options=options)[1]


def run_walksat(clauses):
    return walksat(clauses, max_tries=2, max_flips=200, return_stats=True, logging_options={"random_seed": 1})[1]


def run_probsat(clauses):
    return walksat(
        clauses,
        max_tries=2,
        max_flips=200,
        return_stats=True,
        logging_options={"random_seed": 1, "selection_mode": "probsat"},
    )[1]


NON_LEARNING = (("dpll", run_dpll), ("walksat", run_walksat), ("probsat", run_probsat))


class InputCountTests(unittest.TestCase):
    def test_solvers_that_learn_nothing_report_the_input_literal_count(self):
        for name, run in NON_LEARNING:
            for formula_name, clauses in (("sat", SAT), ("pigeons", PHP_4_3)):
                with self.subTest(solver=name, formula=formula_name):
                    self.assertEqual(run(clauses)["peak_stored_literals"], literal_count(clauses))

    def test_repeated_literals_and_tautologies_are_not_stored(self):
        # (1 or 1 or 2) stores two literals, (1 or -1) none, (-2 or 3) two.
        clauses = [[1, 1, 2], [1, -1], [-2, 3]]
        for name, run in NON_LEARNING + (("cdcl", run_cdcl),):
            with self.subTest(solver=name):
                self.assertEqual(run(clauses)["peak_stored_literals"], 4)

    def test_an_empty_clause_leaves_the_count_of_the_other_clauses(self):
        clauses = [[1, 2], [], [-1]]
        for name, run in NON_LEARNING + (("cdcl", run_cdcl),):
            with self.subTest(solver=name):
                self.assertEqual(run(clauses)["peak_stored_literals"], 3)


class CdclTests(unittest.TestCase):
    def test_without_conflicts_cdcl_stores_only_the_input(self):
        stats = run_cdcl(SAT)
        self.assertEqual(stats["conflicts"], 0)
        self.assertEqual(stats["peak_stored_literals"], literal_count(SAT))

    def test_learned_clauses_raise_the_peak_above_the_input(self):
        stats = run_cdcl(PHP_4_3)
        self.assertGreater(stats["learned_clauses"], 0)
        self.assertGreater(stats["peak_stored_literals"], literal_count(PHP_4_3))

    def test_without_cleanup_every_learned_literal_stays(self):
        # No deletion: the peak is the input plus every learned literal, and
        # each learned clause has at least one.
        stats = run_cdcl(PHP_4_3, clause_deletion=False)
        self.assertEqual(stats["deleted_learned_clauses"], 0)
        self.assertGreaterEqual(
            stats["peak_stored_literals"], literal_count(PHP_4_3) + stats["learned_clauses"]
        )

    def test_the_peak_never_falls_when_the_search_goes_on(self):
        # The search is deterministic, so a run cut at n conflicts is a prefix
        # of the run cut at n + 1. Cleanups delete learned clauses on the way;
        # a count of what is stored now, instead of the most ever stored,
        # would fall after each of them.
        clauses = pigeonhole(5, 4)
        peaks = [
            run_cdcl(clauses, max_conflicts=n, learned_clause_limit=4)["peak_stored_literals"]
            for n in range(1, 80)
        ]
        self.assertEqual(peaks, sorted(peaks))
        self.assertGreater(run_cdcl(clauses, learned_clause_limit=4)["deleted_learned_clauses"], 0)

    def test_deleted_learned_clauses_leave_the_count(self):
        # With a cap of 4 learned clauses, at most the cap, the one just
        # learned and the clauses locked as reasons (one per variable) are
        # stored at once, each with at most one literal per variable. A count
        # that never subtracted deletions would exceed that bound here.
        clauses = pigeonhole(7, 6)
        variables = 7 * 6
        stats = run_cdcl(clauses, learned_clause_limit=4)
        bound = literal_count(clauses) + (4 + 1 + variables) * variables
        self.assertGreater(stats["learned_clauses"], bound - literal_count(clauses))
        self.assertLessEqual(stats["peak_stored_literals"], bound)


if __name__ == "__main__":
    unittest.main()
