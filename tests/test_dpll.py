"""
DPLL's variable choice (OPT-9, #520).

choose_variable starts its scan at the first clause that was unsatisfied
when the most recent open decision was made, instead of at clause 0. That
must skip only satisfied clauses, so the search stays the same: the pinned
counts below were measured before the change.
"""

import sys
import unittest

from problems import build_problem
from solvers.dpll import dpll


def counts(clauses):
    _solution, stats = dpll(clauses, return_stats=True)
    return stats["status"], stats["decisions"], stats["conflicts"], stats["propagations"]


class SameSearchTest(unittest.TestCase):
    def test_counts_match_the_full_scan(self):
        cases = [
            ("n_queens", {"size": 16}, ("SAT", 1842, 1833, 41426)),
            ("random_3sat", {"variables": 100, "ratio": 4.26, "mode": "random", "seed": 1}, ("SAT", 2566, 2549, 67299)),
            ("random_3sat", {"variables": 120, "ratio": 5.5, "mode": "random", "seed": 4}, ("UNSAT", 978, 979, 33393)),
        ]
        for problem, params, expected in cases:
            with self.subTest(problem=problem, params=params):
                self.assertEqual(counts(build_problem(problem, params).clauses), expected)


class StartIndexTest(unittest.TestCase):
    def watch_starts(self, clauses):
        """Run DPLL and return, for each call of choose_variable, its start
        index and whether every clause before it was satisfied."""
        seen = []

        def tracer(frame, event, _arg):
            if event == "call" and frame.f_code.co_name == "choose_variable":
                local = frame.f_locals
                start, true_count = local["start"], local["true_count"]
                seen.append((start, all(true_count[index] for index in range(start))))
            return None

        old = sys.gettrace()
        sys.settrace(tracer)
        try:
            dpll(clauses)
        finally:
            sys.settrace(old)
        return seen

    def test_start_never_lies_after_an_unsatisfied_clause(self):
        # Random 3-SAT shrinks clauses to 2 literals after the first
        # unsatisfied one, so a start taken from the chosen clause would
        # skip an unsatisfied clause. Queens has long and short clauses mixed.
        instances = [build_problem("n_queens", {"size": 10}).clauses] + [
            build_problem("random_3sat", {"variables": 50, "ratio": ratio, "mode": "random", "seed": seed}).clauses
            for seed in (1, 2, 3)
            for ratio in (4.26, 6.0)
        ]
        for number, clauses in enumerate(instances):
            with self.subTest(instance=number):
                seen = self.watch_starts(clauses)
                self.assertGreater(len(seen), 10)
                self.assertEqual([start for start, ok in seen if not ok], [])
                # The scan does skip clauses, else the test proves nothing.
                self.assertTrue(any(start > 0 for start, _ok in seen))


if __name__ == "__main__":
    unittest.main()
