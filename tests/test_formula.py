"""The shared formula helpers in solvers/formula.py."""

import unittest

from solvers.formula import array_numbering


class ArrayNumberingTests(unittest.TestCase):
    """CDCL and DPLL renumber only when arrays sized by the largest number would cost more than a copy (#108)."""

    def test_a_huge_sparse_number_is_renumbered_in_order(self):
        formula, variables, original = array_numbering([[999_999], [-5, 70]], [5, 70, 999_999])
        self.assertEqual(formula, [[3], [-1, 2]])
        self.assertEqual(list(variables), [1, 2, 3])
        self.assertEqual(list(original), [5, 70, 999_999])

    def test_numbers_below_the_literal_count_are_kept(self):
        clauses = [[1, -6], [-1, 6], [6, 3]]
        formula, variables, original = array_numbering(clauses, [1, 3, 6])
        self.assertIs(formula, clauses)
        self.assertEqual(variables, [1, 3, 6])
        # The identity, so original[v - 1] == v for every kept number.
        self.assertEqual([original[v - 1] for v in variables], [1, 3, 6])

    def test_an_empty_formula_keeps_its_variables(self):
        # Only tautologies were left: the variables still get a value.
        formula, variables, original = array_numbering([], [4])
        self.assertEqual(formula, [])
        self.assertEqual([original[v - 1] for v in variables], [4])


if __name__ == "__main__":
    unittest.main()
