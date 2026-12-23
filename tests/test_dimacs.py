import random
import tempfile
import unittest
from pathlib import Path

from sat_core.dimacs import (
    DimacsError,
    app_header_comment,
    canonical_dimacs,
    clauses_to_dimacs,
    load_dimacs,
    parse_dimacs,
    save_dimacs,
)


class DimacsParserTests(unittest.TestCase):
    def test_a_wizsat_header_with_an_escaped_lone_surrogate_is_ignored_with_a_warning(self):
        # #729: json.loads turns the plain text \\ud800 into a character no reply can hold.
        formula = parse_dimacs('c wizsat {"problem": "x", "params": {"a": "\\ud800"}}\np cnf 1 1\n1 0\n')
        self.assertIsNone(formula.app_header)
        self.assertEqual(formula.warnings, ["line 1: ignored unreadable wizsat header"])
        # Neither JSON the socket can send (NaN) nor readable by Python (a number of 5000 digits, 200,000 levels).
        for header in ('{"a": NaN}', '{"a": ' + "9" * 5000 + "}", "[" * 200_000):
            with self.subTest(header=header[:10]):
                formula = parse_dimacs(f"c wizsat {header}\n1 0\n")
                self.assertIsNone(formula.app_header)
                self.assertEqual(formula.warnings, ["line 1: ignored unreadable wizsat header"])
        # A whole pair is one valid character.
        formula = parse_dimacs('c wizsat {"problem": "\\ud83d\\ude00"}\n1 0\n')
        self.assertEqual(formula.app_header, {"problem": "\U0001f600"})

    def test_several_clauses_on_one_line(self):
        self.assertEqual(parse_dimacs("p cnf 3 2\n1 -2 0 3 0\n").clauses, [[1, -2], [3]])

    def test_clause_split_over_lines(self):
        self.assertEqual(parse_dimacs("p cnf 3 1\n1 -2\n3 0\n").clauses, [[1, -2, 3]])

    def test_satlib_end_marker(self):
        formula = parse_dimacs("c uf\np cnf 2 1\n1 2 0\n%\n0\n")

        self.assertEqual(formula.clauses, [[1, 2]])
        self.assertEqual(formula.warnings, [])

    def test_plain_clause_list_without_header(self):
        formula = parse_dimacs("1 2 0\n-1 0\n")

        self.assertEqual(formula.clauses, [[1, 2], [-1]])
        self.assertEqual(formula.variables, 2)

    def test_warnings_for_inconsistent_header_and_missing_terminator(self):
        formula = parse_dimacs("p cnf 2 3\n1 2 0\n-3\n")

        self.assertEqual(formula.clauses, [[1, 2], [-3]])
        self.assertEqual(formula.variables, 2)
        self.assertEqual(len(formula.warnings), 3)

    def test_empty_clause_is_kept(self):
        formula = parse_dimacs("p cnf 1 2\n1 0\n0\n")

        self.assertEqual(formula.clauses, [[1], []])
        self.assertTrue(any("empty clause" in warning for warning in formula.warnings))

    def test_errors_carry_line_numbers(self):
        with self.assertRaises(DimacsError) as context:
            parse_dimacs("p cnf 2 1\n1 x 0\n")
        self.assertEqual(context.exception.line, 2)
        for bad in ("p cnf 2\n", "p dnf 2 1\n", "p cnf 1 1\np cnf 1 1\n"):
            with self.subTest(bad=bad), self.assertRaises(DimacsError):
                parse_dimacs(bad)

    def test_app_header_round_trip(self):
        text = clauses_to_dimacs([[1, -2]], ["demo", app_header_comment("n_queens", {"size": 4})])
        formula = parse_dimacs(text)

        self.assertEqual(formula.app_header, {"problem": "n_queens", "params": {"size": 4}})
        self.assertEqual(formula.clauses, [[1, -2]])

    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "f.cnf"
            save_dimacs(path, [[1, 2], [-2]], ["multi\nline comment"])

            self.assertEqual(load_dimacs(path), [[1, 2], [-2]])
            self.assertTrue(path.read_text().startswith("c multi\nc line comment\np cnf 2 2\n"))

    def test_example_files_load(self):
        self.assertEqual(len(load_dimacs("input/examples/sudoku_4x4.cnf")) > 0, True)
        self.assertEqual(len(load_dimacs("input/examples/graph_coloring/gc_n10_p10_k2.cnf")) > 0, True)




class CanonicalDimacsTests(unittest.TestCase):
    """The text the CNF hash is taken of (ADR 0009)."""

    def test_literals_sorted_by_variable_negative_first_then_clauses_as_integer_sequences(self):
        clauses = [[3], [2, -1], [1], [-1, 2], [3, -1, -3], [2, -2], [1, 2]]

        self.assertEqual(
            canonical_dimacs(clauses),
            "p cnf 3 7\n-2 2 0\n-1 -3 3 0\n-1 2 0\n-1 2 0\n1 0\n1 2 0\n3 0\n",
        )

    def test_order_of_input_does_not_matter_but_a_changed_literal_does(self):
        clauses = [[1, -2, 3], [-1, 2], [4]]

        self.assertEqual(canonical_dimacs(clauses), canonical_dimacs([[4], [2, -1], [3, 1, -2]]))
        self.assertNotEqual(canonical_dimacs(clauses), canonical_dimacs([[1, -2, 3], [-1, 2], [-4]]))

    def test_header_uses_the_largest_variable_and_nothing_is_normalised(self):
        self.assertEqual(canonical_dimacs([[5, 5]]), "p cnf 5 1\n5 5 0\n")
        self.assertEqual(canonical_dimacs([[1], [1]]), "p cnf 1 2\n1 0\n1 0\n")

    def test_empty_formula_and_empty_clause(self):
        self.assertEqual(canonical_dimacs([]), "p cnf 0 0\n")
        self.assertEqual(canonical_dimacs([[], [1]]), "p cnf 1 2\n0\n1 0\n")

    def test_text_equals_the_rule_written_out_on_random_formulas(self):
        # The rule of ADR 0009 as plainly as it can be written, with duplicates, tautologies and empty clauses.
        rng = random.Random(5)
        for _ in range(300):
            clauses = [
                [rng.choice((-1, 1)) * rng.randint(1, 6) for _ in range(rng.choice((0, 1, 2, 3, 4)))]
                for _ in range(rng.randint(0, 10))
            ]
            ordered = sorted(sorted(clause, key=lambda lit: (abs(lit), lit > 0)) for clause in clauses)
            largest = max((abs(lit) for clause in clauses for lit in clause), default=0)
            expected = f"p cnf {largest} {len(clauses)}\n" + "".join(
                " ".join(map(str, (*clause, 0))) + "\n" for clause in ordered
            )

            self.assertEqual(canonical_dimacs(clauses), expected, clauses)

    def test_input_is_not_changed(self):
        clauses = [[3, -1], [2]]
        inner = clauses[0]

        canonical_dimacs(clauses)

        self.assertEqual(clauses, [[3, -1], [2]])
        self.assertIs(clauses[0], inner)

    def test_text_parses_back_to_the_same_clause_set(self):
        text = canonical_dimacs([[3, -1], [2], [-2, 1]])

        self.assertEqual(sorted(parse_dimacs(text).clauses), sorted([[-1, 3], [2], [1, -2]]))


if __name__ == "__main__":
    unittest.main()
