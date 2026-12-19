import random
import time
import unittest

from sat_core.models import ProblemInstance


def instance(clauses, **metadata):
    return ProblemInstance(name="t", problem_type="test", clauses=clauses, metadata=metadata)


class InstanceSizeTests(unittest.TestCase):
    def test_counts_distinct_and_largest_variable(self):
        formula = instance([[1, -3], [3, 7], [-1]])
        self.assertEqual(formula.variable_count, 3)
        self.assertEqual(formula.max_variable, 7)

    def test_empty_formula_has_no_variables(self):
        formula = instance([])
        self.assertEqual((formula.variable_count, formula.max_variable, formula.size_variables), (0, 0, 0))

    def test_size_variables_prefers_the_declared_count(self):
        self.assertEqual(instance([[1, 2]], variables=10).size_variables, 10)
        self.assertEqual(instance([[1, 2]]).size_variables, 2)
        self.assertEqual(instance([[1, 2]], variables=0).size_variables, 2)  # a declared 0 is no size

    def test_a_second_read_does_not_walk_the_clauses_again(self):
        # A benchmark case reads these once per solver entry (A24); each read of a big formula took seconds.
        rng = random.Random(1)
        clauses = [[rng.choice((-1, 1)) * rng.randint(1, 50_000) for _ in range(3)] for _ in range(400_000)]
        formula = instance(clauses)
        first = (formula.variable_count, formula.max_variable, formula.size_variables)
        for name in ("variable_count", "max_variable", "size_variables"):
            best = min(self.time_read(formula, name) for _ in range(3))
            self.assertLess(best, 0.005, f"{name} walks the clauses on every read ({best:.4f}s)")
        self.assertEqual(first, (formula.variable_count, formula.max_variable, formula.size_variables))

    @staticmethod
    def time_read(formula, name):
        started = time.perf_counter()
        getattr(formula, name)
        return time.perf_counter() - started


if __name__ == "__main__":
    unittest.main()
