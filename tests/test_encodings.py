"""
Tests of the shared encodings in problems/encoding.py and of each problem that offers a choice of them.

The problem tests are tables: a problem that gains an encoding field, or a field
that adds or leaves out clauses, adds the field to ENCODING_FIELDS and its instances
to AGREEMENT_CASES and ENUMERABLE_CASES. Every test then runs on every combination
of the values of the problem's fields. A problem with symmetry_breaking also needs its
instances in SYMMETRY_CASES and the copies of an answer in COPIES_OF_AN_ANSWER. When
its decoder hides the difference between two copies, it also needs ANSWERS_WITH_COPIES.
"""

import hashlib
import itertools
import json
import unittest
from unittest import mock

from problems import get_problem
from problems.encoding import AMO_ENCODINGS, HelperVars, amo_encoding_field, at_most_one, at_most_one_size, exactly_k, exactly_k_size
from sat_core.params import ParamError
from sat_core.solver_registry import run_solver


PATH_5 = {"graph_mode": "manual", "nodes": 5, "edges": [[1, 2], [2, 3], [3, 4], [4, 5]]}
FIRST_ROW_ONLY = [[1, 2, 3, 4]] + [[0] * 4 for _ in range(3)]
CONTRADICTION = [[1, 1, 0, 0]] + [[0] * 4 for _ in range(3)]

# Small instances, SAT and UNSAT, on which every choice must agree with the default.
AGREEMENT_CASES = {
    "sudoku": [
        {"size": 4, "grid": FIRST_ROW_ONLY},
        {"size": 4, "grid": CONTRADICTION},
        {"source": "generated", "size": 4, "givens": 25, "seed": 3},
        {"source": "generated", "size": 9, "givens": 40, "seed": 2},
        {},
    ],
    "independent_set": [
        {**PATH_5, "target": 2},
        {**PATH_5, "target": 3},
        {**PATH_5, "target": 4},
        {"graph_mode": "manual", "nodes": 4, "edges": [[1, 2], [2, 3], [3, 4], [4, 1], [1, 3]], "target": 2},
        {"graph_mode": "gnm", "nodes": 9, "edge_count": 12, "target": 3, "seed": 4},
        {"graph_mode": "gnm", "nodes": 12, "edge_count": 30, "target": 5, "seed": 1},
    ],
    "clique": [
        {**PATH_5, "target": 2},
        {**PATH_5, "target": 3},  # UNSAT, a path has no triangle
        {"graph_mode": "manual", "nodes": 4, "edges": [[1, 2], [2, 3], [3, 4], [4, 1], [1, 3]], "target": 3},
        {"graph_mode": "manual", "nodes": 4, "edges": [[1, 2], [2, 3], [3, 4], [4, 1], [1, 3]], "target": 4},
        {"graph_mode": "gnm", "nodes": 9, "edge_count": 24, "target": 4, "seed": 4},
        {"graph_mode": "gnm", "nodes": 12, "edge_count": 45, "target": 5, "seed": 1},
    ],
    "hamiltonian_path": [
        {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 2-3, 3-4, 4-1"},  # SAT, a cycle
        {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 1-3, 1-4"},  # UNSAT, a star
        {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 2-3"},  # UNSAT, node 4 has no edge
        {"graph_mode": "gnm", "nodes": 6, "edge_count": 8, "seed": 1},
        {"graph_mode": "gnm", "nodes": 10, "edge_count": 15, "seed": 2},
    ],
    "graph_coloring": [
        {"graph_mode": "gnm", "nodes": 1, "edge_count": 0, "colors": 1},  # SAT, one node
        {"graph_mode": "gnm", "nodes": 4, "edge_count": 0, "colors": 1},  # SAT, no edge
        {"graph_mode": "manual", "nodes": 2, "edges": "1-2", "colors": 1},  # UNSAT
        {"graph_mode": "manual", "nodes": 3, "edges": "1-2, 2-3, 1-3", "colors": 2},  # UNSAT, a triangle
        {"graph_mode": "manual", "nodes": 3, "edges": "1-2, 2-3, 1-3", "colors": 5},  # SAT, more colors than nodes
        {"graph_mode": "manual", "nodes": 5, "edges": "1-2, 2-3, 3-4, 4-5, 5-1", "colors": 2},  # UNSAT, an odd cycle has no triangle
        {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 2-3, 3-4, 4-1", "colors": 3},
        {"graph_mode": "gnm", "nodes": 12, "edge_count": 30, "colors": 4, "seed": 1},
    ],
    # 3 and 2 are UNSAT; 3 is the smallest board whose rows reach 3 literals.
    "n_queens": [{"size": 3}, {"size": 4}, {"size": 5}, {"size": 6}, {"size": 8}],
}

# Instances with few enough models to list them all.
ENUMERABLE_CASES = {
    "sudoku": {"size": 4, "grid": FIRST_ROW_ONLY},  # 12 solutions
    "independent_set": {**PATH_5, "target": 2},  # 6 node sets
    "clique": {**PATH_5, "target": 2},  # 4 node sets, the edges
    "hamiltonian_path": {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 2-3, 3-4, 4-1"},  # 8 paths
    "n_queens": {"size": 6},  # 4 solutions
    "graph_coloring": {**PATH_5, "colors": 3},  # 48 colorings
}

COMPLETE_4 = {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 1-3, 1-4, 2-3, 2-4, 3-4"}

# Instances with few answers, for the problems with symmetry_breaking: which answers does "on" remove?
SYMMETRY_CASES = {
    "graph_coloring": [
        {**PATH_5, "colors": 3},
        {"graph_mode": "gnm", "nodes": 1, "edge_count": 0, "colors": 1},
        {"graph_mode": "gnm", "nodes": 1, "edge_count": 0, "colors": 3},
        {"graph_mode": "gnm", "nodes": 3, "edge_count": 0, "colors": 1},  # no edge, k = 1
        {"graph_mode": "gnm", "nodes": 3, "edge_count": 0, "colors": 3},  # no edge
        {"graph_mode": "manual", "nodes": 2, "edges": "1-2", "colors": 1},  # UNSAT, k = 1
        {**COMPLETE_4, "colors": 3},  # UNSAT, the clique is larger than k
        {**COMPLETE_4, "colors": 4},
        {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 2-3, 1-3, 3-4", "colors": 3},  # a triangle and a tail
        {"graph_mode": "gnm", "nodes": 5, "edge_count": 6, "colors": 3, "seed": 1},
    ],
    "hamiltonian_path": [
        {"graph_mode": "gnm", "nodes": 1, "edge_count": 0},  # SAT, one node
        {"graph_mode": "manual", "nodes": 2, "edges": "1-2"},
        {"graph_mode": "manual", "nodes": 3, "edges": "1-2, 1-3"},  # node 1 in the middle of both paths
        {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 2-3, 3-4, 4-1"},
        {"graph_mode": "manual", "nodes": 4, "edges": "1-2, 1-3, 1-4"},  # UNSAT, a star
        {"graph_mode": "manual", "nodes": 5, "edges": "1-2, 2-3, 3-4, 4-5, 5-1"},  # odd n
        {"graph_mode": "gnm", "nodes": 6, "edge_count": 8, "seed": 1},
    ],
    # 2 and 3 are UNSAT; 5 has queens of row 1 in the middle column.
    "n_queens": [{"size": size} for size in range(1, 7)],
    "independent_set": [
        {"graph_mode": "gnm", "nodes": 1, "edge_count": 0, "target": 1},  # one slot, nothing to order
        {"graph_mode": "gnm", "nodes": 3, "edge_count": 0, "target": 3},  # every node: one set, 6 orders
        {**PATH_5, "target": 1},
        {**PATH_5, "target": 2},
        {**PATH_5, "target": 3},  # one set, 1-3-5
        {**PATH_5, "target": 4},  # UNSAT
        {**COMPLETE_4, "target": 2},  # UNSAT
        {"graph_mode": "gnm", "nodes": 6, "edge_count": 6, "target": 3, "seed": 1},
    ],
    "clique": [
        {"graph_mode": "gnm", "nodes": 1, "edge_count": 0, "target": 1},
        {"graph_mode": "gnm", "nodes": 3, "edge_count": 0, "target": 2},  # UNSAT, no edge
        {**PATH_5, "target": 2},
        {**PATH_5, "target": 3},  # UNSAT, a path has no triangle
        {**COMPLETE_4, "target": 3},
        {**COMPLETE_4, "target": 4},  # every node: one set, 24 orders
        {"graph_mode": "gnm", "nodes": 6, "edge_count": 11, "target": 3, "seed": 1},
    ],
}


def renamed_colorings(answer, params):
    """The coloring with its colors renamed in every way."""

    return [
        {**answer, "coloring": [names[color - 1] for color in answer["coloring"]]}
        for names in itertools.permutations(range(1, params["colors"] + 1))
    ]


def reversed_paths(answer, params):
    return [answer, {**answer, "path": answer["path"][::-1]}]


def mirrored_boards(answer, params):
    return [answer, {**answer, "queens": [[row, params["size"] + 1 - col] for row, col in answer["queens"]]}]


def reordered_slots(answer, params):
    return [{"slots": list(order)} for order in itertools.permutations(answer["slots"])]


# The copies of an answer, which symmetry_breaking may remove as long as it keeps one of them.
COPIES_OF_AN_ANSWER = {
    "graph_coloring": renamed_colorings,
    "hamiltonian_path": reversed_paths,
    "n_queens": mirrored_boards,
    "independent_set": reordered_slots,
    "clique": reordered_slots,
}

# (problem, name of a field that changes its clauses, the default choice)
ENCODING_FIELDS = [
    ("sudoku", "amo_encoding", "pairwise"),
    ("sudoku", "implied_clauses", "off"),
    ("hamiltonian_path", "amo_encoding", "pairwise"),
    ("hamiltonian_path", "symmetry_breaking", "off"),
    ("n_queens", "amo_encoding", "pairwise"),
    ("n_queens", "implied_clauses", "off"),
    ("n_queens", "symmetry_breaking", "off"),
    ("independent_set", "set_encoding", "slots"),
    ("independent_set", "symmetry_breaking", "off"),
    ("clique", "set_encoding", "slots"),
    ("clique", "symmetry_breaking", "off"),
    ("graph_coloring", "symmetry_breaking", "off"),
    ("graph_coloring", "node_colors", "exactly_one"),
]


def defaults_of(key):
    return {field_name: default for problem, field_name, default in ENCODING_FIELDS if problem == key}


def combinations_of(key):
    """Every combination of the values of the problem's fields in ENCODING_FIELDS, as params. A hidden field has only its default."""

    defaults = defaults_of(key)
    spec = get_problem(key)
    combinations = [dict(zip(defaults, values)) for values in itertools.product(*(choices_of(key, name) for name in defaults))]
    return [
        options
        for options in combinations
        if all(value == defaults[name] or spec.field(name).visible(options) for name, value in options.items())
    ]


def readable_variables(key, params, options):
    """The variables a decoder reads: those of the default, except that the counter of a set has its own."""

    if options.get("set_encoding") == "counter":
        from problems.independent_set import node_var

        return {node_var(node) for node in range(1, get_problem(key).parse(params)["nodes"] + 1)}
    return variables_of(build(key, {**params, **defaults_of(key)})[1])


def choices_of(key, field_name):
    field = next(field for field in get_problem(key).fields if field.name == field_name)
    return field.choice_values()


def build(key, params):
    spec = get_problem(key)
    return spec, spec.build(spec.parse(params))


def variables_of(instance):
    return {abs(literal) for clause in instance.clauses for literal in clause}


def projected_models(instance, readable):
    """Every model of the instance, cut down to the readable variables (a blocking clause per model)."""

    clauses = [clause[:] for clause in instance.clauses]
    models = set()
    while True:
        result = run_solver(clauses, "cdcl")
        if result.status != "SAT":
            return models
        model = frozenset(var if result.solution.get(var, False) else -var for var in readable)
        models.add(model)
        clauses.append([-literal for literal in model])


def decoded_answers(key, params, options):
    """Every decoded answer of the instance, as JSON texts."""

    spec, instance = build(key, {**params, **options})
    models = projected_models(instance, sorted(readable_variables(key, params, options)))
    decoded = [spec.decode(instance, {abs(lit): lit > 0 for lit in model}) for model in models]
    # An optional key describes the model, not the answer: a second color of a node changes no coloring.
    return {
        json.dumps({name: value for name, value in answer.items() if name not in spec.optional_answer_keys}, sort_keys=True)
        for answer in decoded
    }


def slot_answers(key, params, options):
    """The nodes of the slots of every model, in slot order: decode_selection sorts them, which hides the order."""

    _spec, instance = build(key, {**params, **options})
    models = projected_models(instance, sorted(readable_variables(key, params, options)))
    # x(slot, node) has the number slot * 100 + node, so the sorted true variables are in slot order.
    return {json.dumps({"slots": [var % 100 for var in sorted(model) if var > 0]}) for model in models}


# How to list the answers of a problem whose decoder hides the difference between two copies.
ANSWERS_WITH_COPIES = {"independent_set": slot_answers, "clique": slot_answers}


class AtMostOneTests(unittest.TestCase):
    def test_every_encoding_allows_exactly_the_assignments_with_at_most_one_true(self):
        # For each assignment of the group, some helper values must satisfy the clauses
        # exactly when at most one literal is true. Negative literals are in the group too.
        for encoding in AMO_ENCODINGS:
            for n in range(0, 6):
                with self.subTest(encoding=encoding, n=n):
                    group = [(i + 1) if i % 2 == 0 else -(i + 1) for i in range(n)]
                    helpers = HelperVars(n)
                    clauses = at_most_one(group, encoding, helpers)
                    helper_vars = list(range(n + 1, helpers.last + 1))
                    for values in itertools.product((False, True), repeat=n):
                        truth = {i + 1: values[i] for i in range(n)}
                        true_literals = sum(1 for lit in group if truth[abs(lit)] == (lit > 0))
                        satisfiable = any(
                            all(any((lit > 0) == {**truth, **dict(zip(helper_vars, extra))}[abs(lit)] for lit in clause) for clause in clauses)
                            for extra in itertools.product((False, True), repeat=len(helper_vars))
                        )
                        self.assertEqual(satisfiable, true_literals <= 1, values)

    def test_larger_groups_refuse_every_pair_and_allow_every_single_literal(self):
        # n = 10, 17 and 26 reach the second and third level of commander; product recurses
        # into a group that is not pairwise only from n = 37, so n = 50 covers it.
        for encoding in AMO_ENCODINGS:
            for n in (10, 17, 26, 50):
                with self.subTest(encoding=encoding, n=n):
                    clauses = at_most_one(list(range(1, n + 1)), encoding, HelperVars(n))
                    none_true = [[-literal] for literal in range(1, n + 1)]
                    self.assertEqual(run_solver(clauses + none_true, "cdcl").status, "SAT")
                    for first in range(1, n + 1):
                        self.assertEqual(run_solver(clauses + [[first]], "cdcl").status, "SAT")
                        for second in range(first + 1, n + 1):
                            self.assertEqual(run_solver(clauses + [[first], [second]], "cdcl").status, "UNSAT", (first, second))

    def test_size_matches_the_clauses_and_helpers_produced(self):
        for encoding in AMO_ENCODINGS:
            for n in range(0, 30):
                with self.subTest(encoding=encoding, n=n):
                    helpers = HelperVars(1000)
                    clauses = at_most_one(list(range(1, n + 1)), encoding, helpers)
                    self.assertEqual(at_most_one_size(n, encoding), (helpers.last - 1000, len(clauses)))

    def test_groups_of_at_most_two_are_pairwise_whatever_the_choice(self):
        for encoding in AMO_ENCODINGS:
            for group in ([], [5], [5, -7]):
                with self.subTest(encoding=encoding, group=group):
                    helpers = HelperVars(10)
                    self.assertEqual(at_most_one(group, encoding, helpers), at_most_one(group, "pairwise", helpers))
                    self.assertEqual(helpers.last, 10)

    def test_helpers_start_above_the_highest_readable_number(self):
        helpers = HelperVars(90909)
        self.assertEqual([helpers.new(), helpers.new()], [90910, 90911])

    def test_an_unknown_encoding_is_refused(self):
        with self.assertRaises(ValueError):
            at_most_one([1, 2, 3], "magic", HelperVars(3))
        with self.assertRaises(ValueError):
            at_most_one_size(3, "magic")

    def test_every_encoding_is_a_choice_of_the_field(self):
        self.assertEqual(amo_encoding_field().choice_values(), tuple(AMO_ENCODINGS))

    def test_the_field_offers_the_five_encodings_each_with_a_one_line_help(self):
        field = amo_encoding_field()
        self.assertEqual(field.choice_values(), ("pairwise", "sequential", "commander", "product", "binary"))
        for choice in field.choices:
            with self.subTest(choice=choice.value):
                self.assertTrue(choice.help)
                self.assertNotIn("\n", choice.help)

    def test_no_encoding_writes_more_clauses_than_pairwise_or_helpers_for_nothing(self):
        # Commander and product stop at a group where pairwise is not larger (#395).
        for encoding in ("commander", "product"):
            for n in range(0, 31):
                with self.subTest(encoding=encoding, n=n):
                    helpers, clauses = at_most_one_size(n, encoding)
                    _none, pairwise = at_most_one_size(n, "pairwise")
                    self.assertLessEqual(clauses, pairwise)
                    if clauses == pairwise:
                        self.assertEqual(helpers, 0)

    def test_sizes_of_groups_of_9_25_and_50(self):
        # (helper variables, clauses). These are the numbers of docs/algorithms/encodings.md.
        expected = {
            9: {"pairwise": (0, 36), "sequential": (8, 23), "commander": (3, 21), "product": (6, 24), "binary": (4, 36)},
            25: {"pairwise": (0, 300), "sequential": (24, 71), "commander": (11, 69), "product": (10, 70), "binary": (5, 125)},
            50: {"pairwise": (0, 1225), "sequential": (49, 146), "commander": (25, 145), "product": (27, 142), "binary": (6, 300)},
        }
        for n, sizes in expected.items():
            for encoding, size in sizes.items():
                with self.subTest(n=n, encoding=encoding):
                    self.assertEqual(at_most_one_size(n, encoding), size)


class ProblemEncodingTests(unittest.TestCase):
    def test_every_problem_with_a_field_is_in_both_case_tables(self):
        # The other tests loop over the case tables, so a problem missing there would pass unchecked.
        problems = {key for key, _field, _default in ENCODING_FIELDS}
        self.assertEqual(set(AGREEMENT_CASES), problems)
        self.assertEqual(set(ENUMERABLE_CASES), problems)
        with_symmetry = {key for key, field_name, _default in ENCODING_FIELDS if field_name == "symmetry_breaking"}
        self.assertEqual(set(SYMMETRY_CASES), with_symmetry)
        self.assertEqual(set(COPIES_OF_AN_ANSWER), with_symmetry)

    def test_a_request_without_the_field_reads_as_the_default(self):
        for key, field_name, default in ENCODING_FIELDS:
            with self.subTest(problem=key):
                self.assertEqual(get_problem(key).parse({})[field_name], default)

    def test_every_combination_agrees_with_the_default_on_status_and_answers_check(self):
        for key, cases in AGREEMENT_CASES.items():
            for params in cases:
                _spec, reference = build(key, {**params, **defaults_of(key)})
                for solver in ("cdcl", "dpll"):
                    expected = run_solver(reference.clauses, solver).status
                    self.assertIn(expected, ("SAT", "UNSAT"))
                    for options in combinations_of(key):
                        with self.subTest(problem=key, params=params, solver=solver, options=options):
                            spec, instance = build(key, {**params, **options})
                            result = run_solver(instance.clauses, solver)
                            self.assertEqual(result.status, expected)
                            if result.status == "SAT":
                                self.assertEqual(spec.check(instance, spec.decode(instance, result.solution)), [])

    def test_a_sat_answer_decodes_from_the_readable_variables_only(self):
        for key, params in ENUMERABLE_CASES.items():
            for options in combinations_of(key):
                with self.subTest(problem=key, options=options):
                    readable = readable_variables(key, params, options)
                    spec, instance = build(key, {**params, **options})
                    result = run_solver(instance.clauses, "cdcl")
                    readable_part = {var: value for var, value in result.solution.items() if var in readable}
                    decoded = spec.decode(instance, result.solution)
                    self.assertEqual(decoded, spec.decode(instance, readable_part))
                    self.assertEqual(spec.check(instance, decoded), [])

    def test_every_combination_has_the_same_decoded_answers(self):
        # Each combination lists its models on its own readable variables; the decoded answers must be the same set.
        # Symmetry breaking removes answers: test_symmetry_breaking_keeps_a_copy_of_every_answer checks which.
        for key, params in ENUMERABLE_CASES.items():
            expected = None  # the first combination is the defaults
            for options in combinations_of(key):
                if options.get("symmetry_breaking") == "on":
                    continue
                with self.subTest(problem=key, options=options):
                    answers = decoded_answers(key, params, options)
                    if expected is None:
                        self.assertEqual(options, defaults_of(key))
                        self.assertGreater(len(answers), 1)
                        expected = answers
                    self.assertEqual(answers, expected)

    def test_symmetry_breaking_keeps_a_copy_of_every_answer(self):
        for key, cases in SYMMETRY_CASES.items():
            removed = 0
            answers_of = ANSWERS_WITH_COPIES.get(key, decoded_answers)
            for params in cases:
                for options in combinations_of(key):
                    if options["symmetry_breaking"] == "off":
                        continue
                    with self.subTest(problem=key, params=params, options=options):
                        every = answers_of(key, params, {**options, "symmetry_breaking": "off"})
                        kept = answers_of(key, params, options)
                        copies = {json.dumps(copy, sort_keys=True) for answer in kept for copy in COPIES_OF_AN_ANSWER[key](json.loads(answer), params)}
                        self.assertLessEqual(kept, every)
                        self.assertEqual(copies, every)
                        removed += len(every - kept)
            self.assertGreater(removed, 0, key)

    def test_implied_clauses_keep_the_set_of_models(self):
        # Stricter than the decoded answers: a decoder could give two different models the same answer.
        for key, params in ENUMERABLE_CASES.items():
            if "implied_clauses" not in defaults_of(key):
                continue
            for options in combinations_of(key):
                if options["implied_clauses"] == "off":
                    continue
                with self.subTest(problem=key, options=options):
                    _spec, without = build(key, {**params, **options, "implied_clauses": "off"})
                    _spec, with_implied = build(key, {**params, **options})
                    readable = sorted(readable_variables(key, params, options))
                    self.assertEqual(projected_models(with_implied, readable), projected_models(without, readable))

    def test_helper_numbers_are_above_every_readable_number(self):
        for key, cases in AGREEMENT_CASES.items():
            for params in cases:
                for options in combinations_of(key):
                    with self.subTest(problem=key, params=params, options=options):
                        readable = readable_variables(key, params, options)
                        spec, instance = build(key, {**params, **options})
                        variables = variables_of(instance)
                        helpers = variables - readable
                        # Every readable variable is in the formula, and nothing else sits among them.
                        self.assertEqual({var for var in variables if var <= max(readable)}, readable)
                        # Small groups are pairwise in commander and product, so a small board may have no helpers there.
                        if options != defaults_of(key) and spec.estimate(instance.params)["variables"] > len(readable):
                            self.assertTrue(helpers)
                        self.assertTrue(all(helper > max(readable) for helper in helpers))

    def test_sudoku_implied_clauses_come_after_all_the_others(self):
        # The oracle is written from the rule itself: each digit has a cell in each row, column and box.
        for params in AGREEMENT_CASES["sudoku"]:
            for encoding in AMO_ENCODINGS:
                with self.subTest(params=params, encoding=encoding):
                    _spec, without = build("sudoku", {**params, "amo_encoding": encoding})
                    _spec, with_implied = build("sudoku", {**params, "amo_encoding": encoding, "implied_clauses": "on"})
                    n = without.metadata["size"]
                    k = without.metadata["box_size"]
                    cells = list(itertools.product(range(1, n + 1), repeat=2))
                    units = [[("row", r), ("column", c), ("box", (r - 1) // k, (c - 1) // k)] for r, c in cells]
                    expected = {
                        frozenset(r * 10_000 + c * 100 + value for (r, c), names in zip(cells, units) if unit in names)
                        for value in range(1, n + 1)
                        for unit in set(itertools.chain(*units))
                    }
                    self.assertEqual(with_implied.clauses[: len(without.clauses)], without.clauses)
                    added = with_implied.clauses[len(without.clauses):]
                    self.assertEqual(len(added), 3 * n * n)
                    self.assertEqual({frozenset(clause) for clause in added}, expected)

    def test_n_queens_implied_clauses_come_after_all_the_others(self):
        for params in AGREEMENT_CASES["n_queens"]:
            for encoding in AMO_ENCODINGS:
                with self.subTest(params=params, encoding=encoding):
                    _spec, without = build("n_queens", {**params, "amo_encoding": encoding})
                    _spec, with_implied = build("n_queens", {**params, "amo_encoding": encoding, "implied_clauses": "on"})
                    n = params["size"]
                    self.assertEqual(with_implied.clauses[: len(without.clauses)], without.clauses)
                    self.assertEqual(
                        with_implied.clauses[len(without.clauses):],
                        [[r * 100 + c for r in range(1, n + 1)] for c in range(1, n + 1)],
                    )

    def test_symmetry_breaking_of_a_path_and_a_board_adds_unit_clauses_after_all_the_others(self):
        # (n, the positions of node 1 and the columns of the row 1 queen that "on" forbids)
        for n, forbidden in ((1, []), (2, [2]), (3, [3]), (4, [3, 4]), (5, [4, 5]), (8, [5, 6, 7, 8])):
            for key, params, variable in (
                ("hamiltonian_path", {"graph_mode": "gnm", "nodes": n, "edge_count": 0}, lambda i: i * 100 + 1),
                ("n_queens", {"size": n}, lambda col: 100 + col),
            ):
                for encoding in AMO_ENCODINGS:
                    with self.subTest(problem=key, n=n, encoding=encoding):
                        _spec, without = build(key, {**params, "amo_encoding": encoding})
                        spec, on = build(key, {**params, "amo_encoding": encoding, "symmetry_breaking": "on"})
                        self.assertEqual(on.clauses, without.clauses + [[-variable(i)] for i in forbidden])

    def test_symmetry_breaking_of_the_slots_keeps_only_the_rising_order(self):
        for key in ("independent_set", "clique"):
            for params in SYMMETRY_CASES[key]:
                with self.subTest(problem=key, params=params):
                    kept = [json.loads(answer)["slots"] for answer in slot_answers(key, params, {"symmetry_breaking": "on"})]
                    self.assertEqual(kept, [sorted(slots) for slots in kept])

    def test_symmetry_breaking_of_the_slots_adds_the_order_clauses_after_all_the_others(self):
        for key in ("independent_set", "clique"):
            for params in AGREEMENT_CASES[key] + SYMMETRY_CASES[key]:
                with self.subTest(problem=key, params=params):
                    _spec, without = build(key, params)
                    spec, on = build(key, {**params, "symmetry_breaking": "on"})
                    n, k = params["nodes"], params["target"]
                    # Forbidden: slot s holds the higher node of a pair and slot s+1 the lower one.
                    expected = {
                        frozenset((-(slot * 100 + high), -((slot + 1) * 100 + low)))
                        for slot in range(1, k)
                        for low, high in itertools.combinations(range(1, n + 1), 2)
                    }
                    added = on.clauses[len(without.clauses):]
                    self.assertEqual(on.clauses[: len(without.clauses)], without.clauses)
                    self.assertEqual(len(added), (k - 1) * n * (n - 1) // 2)
                    self.assertEqual({frozenset(clause) for clause in added}, expected)
                    estimates = [spec.estimate(spec.parse({**params, "symmetry_breaking": value})) for value in ("off", "on")]
                    self.assertEqual(estimates[1], {**estimates[0], "clauses": estimates[0]["clauses"] + len(added)})

    def test_the_counter_ignores_symmetry_breaking(self):
        # The field is hidden there, so a request that still names it reads as the default.
        for key in ("independent_set", "clique"):
            with self.subTest(problem=key):
                spec = get_problem(key)
                counter = {**PATH_5, "target": 2, "set_encoding": "counter"}
                self.assertEqual(spec.parse({**counter, "symmetry_breaking": "on"}), spec.parse(counter))

    def test_the_set_label_names_symmetry_breaking_only_when_it_is_on(self):
        for key in ("independent_set", "clique"):
            with self.subTest(problem=key):
                spec = get_problem(key)
                default = spec.case_label(spec.parse({}))
                self.assertNotIn("symmetry", default)
                self.assertEqual(spec.case_label(spec.parse({"symmetry_breaking": "on"})), default + " symmetry=on")
                self.assertEqual(spec.case_label(spec.parse({"set_encoding": "counter"})), default + " set=counter")

    def test_an_invalid_value_is_refused_with_the_field_and_the_valid_values(self):
        for key, field_name, _default in ENCODING_FIELDS:
            with self.subTest(problem=key, field=field_name):
                with self.assertRaises(ParamError) as caught:
                    get_problem(key).parse({field_name: "maybe"})
                self.assertEqual(caught.exception.errors, {field_name: f"must be one of: {', '.join(choices_of(key, field_name))}"})

    def test_the_size_guard_counts_the_implied_clauses(self):
        spec = get_problem("sudoku")
        off, on = (spec.parse({"implied_clauses": value}) for value in ("off", "on"))
        with mock.patch("problems.base.MAX_CLAUSES", spec.estimate(off)["clauses"]):
            spec.check_size(off)
            with self.assertRaises(ParamError):
                spec.check_size(on)

    def test_at_least_one_leaves_out_only_the_at_most_one_color_clauses(self):
        for params in AGREEMENT_CASES["graph_coloring"]:
            with self.subTest(params=params):
                _spec, full = build("graph_coloring", params)
                spec, short = build("graph_coloring", {**params, "node_colors": "at_least_one"})
                nodes, colors = params["nodes"], params["colors"]
                left_out = [
                    [-((v * 100) + a), -((v * 100) + b)]
                    for v in range(1, nodes + 1)
                    for a, b in itertools.combinations(range(1, colors + 1), 2)
                ]
                self.assertEqual(len(full.clauses) - len(short.clauses), nodes * colors * (colors - 1) // 2)
                self.assertEqual(short.clauses, [clause for clause in full.clauses if clause not in left_out])
                self.assertEqual(variables_of(short), variables_of(full))

    def test_coloring_symmetry_breaking_fixes_the_colors_of_a_greedy_clique_after_all_the_other_clauses(self):
        # (edges, nodes, k, the nodes that get the colors 1, 2, 3, ...)
        for edges, nodes, colors, clique in (
            ("", 3, 2, [1]),  # no edge: the lowest number
            ("1-2, 2-3, 3-4, 4-5", 5, 3, [2, 3]),  # equal degrees: the lower number first
            ("1-2, 3-4, 3-5, 4-5, 3-6", 6, 4, [3, 4, 5]),  # the highest degree first, not node 1
            ("1-6, 2-6, 3-6, 4-5, 4-6", 6, 3, [6, 4]),  # node 5 is refused: it is adjacent to 4, not to 6
            ("1-2, 1-3, 1-4, 2-3, 2-4, 3-4", 4, 2, [1, 2]),  # a clique larger than k: only the first k
            ("1-2, 1-3, 1-4, 2-3, 2-4, 3-4", 4, 1, [1]),
        ):
            for node_colors in choices_of("graph_coloring", "node_colors"):
                with self.subTest(edges=edges, colors=colors, node_colors=node_colors):
                    graph = {"graph_mode": "manual", "edges": edges} if edges else {"graph_mode": "gnm", "edge_count": 0}
                    params = {**graph, "nodes": nodes, "colors": colors, "node_colors": node_colors}
                    _spec, without = build("graph_coloring", params)
                    _spec, with_colors = build("graph_coloring", {**params, "symmetry_breaking": "on"})
                    units = [[node * 100 + color] for color, node in enumerate(clique, start=1)]
                    self.assertEqual(with_colors.clauses, without.clauses + units)

    def test_the_coloring_estimate_counts_one_unit_clause_per_color_or_node(self):
        spec = get_problem("graph_coloring")
        for nodes, colors, added in ((10, 3, 3), (2, 5, 2), (1, 1, 1)):
            with self.subTest(nodes=nodes, colors=colors):
                off, on = (spec.estimate(spec.parse({"nodes": nodes, "colors": colors, "symmetry_breaking": value})) for value in ("off", "on"))
                self.assertEqual(on, {**off, "clauses": off["clauses"] + added})

    def test_the_coloring_label_names_only_values_that_are_not_the_default(self):
        spec = get_problem("graph_coloring")
        default = spec.case_label(spec.parse({}))
        self.assertNotIn("node_colors", default)
        self.assertNotIn("symmetry", default)
        for options, added in (
            ({"node_colors": "at_least_one"}, " node_colors=at_least_one"),
            ({"symmetry_breaking": "on"}, " symmetry=on"),
            ({"node_colors": "at_least_one", "symmetry_breaking": "on"}, " symmetry=on node_colors=at_least_one"),
        ):
            with self.subTest(options=options):
                self.assertEqual(spec.case_label(spec.parse(options)), default + added)

    def test_the_texts_of_an_added_field_name_their_problem(self):
        # A benchmark with several problems shows one text per field, that of the first problem.
        for key, field_name, _default in ENCODING_FIELDS:
            if field_name in ("amo_encoding", "set_encoding"):  # one text for every problem
                continue
            spec = get_problem(key)
            field = spec.field(field_name)
            for text in (field.help, *(choice.help for choice in field.choices)):
                with self.subTest(problem=key, field=field_name, text=text):
                    self.assertTrue(text.startswith(f"{spec.title}: "))

    def test_the_default_gives_the_clauses_of_the_fixed_encoding(self):
        # Sorted, so a change of clause order alone does not fail it.
        for params in AGREEMENT_CASES["sudoku"]:
            with self.subTest(params=params):
                spec, instance = build("sudoku", params)
                grid, _solution = spec.puzzle_for(spec.parse(params))
                self.assertEqual(sorted(instance.clauses), sorted(fixed_sudoku_clauses(grid)))

    def test_n_queens_default_gives_the_clauses_of_the_fixed_encoding(self):
        # Sorted: the diagonals are now written group by group, so their clause order changed.
        for params in AGREEMENT_CASES["n_queens"]:
            with self.subTest(params=params):
                _spec, instance = build("n_queens", params)
                self.assertEqual(sorted(instance.clauses), sorted(fixed_n_queens_clauses(params["size"])))

    def test_the_default_keeps_the_clause_order_of_the_fixed_encoding(self):
        # The order steers the solvers, so the CNF hash and the timings depend on it.
        spec, instance = build("sudoku", {})
        grid, _solution = spec.puzzle_for(spec.parse({}))
        self.assertEqual(
            instance.clauses,
            fixed_sudoku_clauses(grid),
            "the default's clause order changed: run scripts/solver_timings.py, update docs/guide/performance.md, then this test",
        )

    def test_independent_set_slots_give_the_clauses_of_the_fixed_encoding(self):
        for params in AGREEMENT_CASES["independent_set"]:
            with self.subTest(params=params):
                spec, instance = build("independent_set", params)
                graph = spec.graph_of(instance)
                self.assertEqual(instance.clauses, fixed_independent_set_clauses(graph.nodes, graph.edges, params["target"]))

    def test_clique_slots_give_the_clauses_of_the_fixed_encoding(self):
        # Sorted, so a change of clause order alone does not fail it. The params name no set_encoding: it reads as slots.
        for params in AGREEMENT_CASES["clique"]:
            with self.subTest(params=params):
                spec, instance = build("clique", params)
                graph = spec.graph_of(instance)
                self.assertEqual(sorted(instance.clauses), sorted(fixed_clique_clauses(graph.nodes, graph.edges, params["target"])))

    def test_the_hamiltonian_default_gives_the_clauses_of_the_fixed_encoding(self):
        for params in AGREEMENT_CASES["hamiltonian_path"]:
            with self.subTest(params=params):
                spec, instance = build("hamiltonian_path", params)
                self.assertEqual(sorted(instance.clauses), sorted(fixed_hamiltonian_clauses(spec.graph_of(instance))))

    def test_the_hamiltonian_default_keeps_the_clause_order_of_the_fixed_encoding(self):
        spec, instance = build("hamiltonian_path", {})
        self.assertEqual(
            instance.clauses,
            fixed_hamiltonian_clauses(spec.graph_of(instance)),
            "the default's clause order changed: run scripts/solver_timings.py, update docs/guide/performance.md, then this test",
        )

    def test_pairwise_at_most_one_loops_keep_their_clauses_and_order(self):
        # Hashes recorded before these loops called pairwise_at_most_one (A9, #106). The order steers the solvers.
        recorded = {
            "graph_coloring": (
                {"graph_mode": "gnm", "nodes": 12, "edge_count": 30, "colors": 4, "seed": 1},
                "c739ded38819e6dfb329342095e848e1db939ad465d6a27952eac2a6edb474bc",
            ),
            "independent_set": (
                {"graph_mode": "gnm", "nodes": 12, "edge_count": 30, "target": 5, "seed": 1, "set_encoding": "slots"},
                "44990ff4cd80b714a2361db55f191ed14f3534692ff0f2630cb902454ef439e2",
            ),
            "clique": (
                {"graph_mode": "gnm", "nodes": 12, "edge_count": 45, "target": 5, "seed": 1, "set_encoding": "slots"},
                "9ba171144bdf368329bf534e727b178d792ac6b610f6add62b27aa6065a0d1df",
            ),
        }
        for key, (params, expected) in recorded.items():
            with self.subTest(problem=key):
                _spec, instance = build(key, params)
                self.assertEqual(hashlib.sha256(json.dumps(instance.clauses).encode()).hexdigest(), expected)

    def test_each_combination_has_its_own_case_label(self):
        for key, cases in AGREEMENT_CASES.items():
            for params in cases:
                with self.subTest(problem=key, params=params):
                    spec = get_problem(key)
                    combinations = combinations_of(key)
                    labels = {spec.case_label(spec.parse({**params, **options})) for options in combinations}
                    self.assertEqual(len(labels), len(combinations))

    def test_the_sudoku_label_names_only_values_that_are_not_the_default(self):
        spec = get_problem("sudoku")
        for options, label in (
            ({}, "9x9 manual, 30 givens"),
            ({"implied_clauses": "on"}, "9x9 manual, 30 givens implied=on"),
            ({"amo_encoding": "binary", "implied_clauses": "on"}, "9x9 manual, 30 givens amo=binary implied=on"),
        ):
            with self.subTest(options=options):
                self.assertEqual(spec.case_label(spec.parse(options)), label)

    def test_the_n_queens_label_names_only_values_that_are_not_the_default(self):
        spec = get_problem("n_queens")
        for options, label in (
            ({}, "n=8"),
            ({"implied_clauses": "on"}, "n=8 implied=on"),
            ({"amo_encoding": "binary", "implied_clauses": "on"}, "n=8 amo=binary implied=on"),
            ({"symmetry_breaking": "on"}, "n=8 symmetry=on"),
            ({"amo_encoding": "binary", "implied_clauses": "on", "symmetry_breaking": "on"}, "n=8 amo=binary implied=on symmetry=on"),
        ):
            with self.subTest(options=options):
                self.assertEqual(spec.case_label(spec.parse(options)), label)

    def test_the_path_label_names_symmetry_breaking_after_the_encoding(self):
        spec = get_problem("hamiltonian_path")
        default = spec.case_label(spec.parse({}))
        self.assertNotIn("symmetry", default)
        label = spec.case_label(spec.parse({"amo_encoding": "binary", "symmetry_breaking": "on"}))
        self.assertEqual(label, default + " amo=binary symmetry=on")

    def test_estimate_equals_the_built_instance_or_is_at_most_5_percent_above(self):
        # The clique of a coloring is known only once the graph is built, so there the estimate
        # may be min(k, n) - 1 clauses above: a clique has at least one node.
        for key, cases in AGREEMENT_CASES.items():
            for params in cases:
                for options in combinations_of(key):
                    with self.subTest(problem=key, params=params, options=options):
                        spec = get_problem(key)
                        parsed = spec.parse({**params, **options})
                        instance = spec.build(parsed)
                        estimate = spec.estimate(parsed)
                        for measure, built in (("variables", instance.variable_count), ("clauses", instance.clause_count)):
                            self.assertGreaterEqual(estimate[measure], built, measure)
                            unknown = 0
                            if measure == "clauses" and key == "graph_coloring" and options["symmetry_breaking"] == "on":
                                unknown = min(params["colors"], params["nodes"]) - 1
                            self.assertLessEqual(estimate[measure], max(built * 1.05, built + unknown), measure)

    def test_estimate_counts_exactly_the_clauses_that_an_option_adds_or_leaves_out(self):
        # The 5 percent of the test above would hide a wrong count: 4n^2 for 3n^2 in Sudoku.
        options = {"implied_clauses": "on", "symmetry_breaking": "on", "node_colors": "at_least_one"}
        for key, cases in AGREEMENT_CASES.items():
            spec = get_problem(key)
            for field, value in options.items():
                if field not in {item.name for item in spec.fields} or (key, field) == ("graph_coloring", "symmetry_breaking"):
                    continue  # the size of the clique is known only once the graph is built
                for params in cases:
                    with self.subTest(problem=key, field=field, params=params):
                        default, changed = spec.parse(params), spec.parse({**params, field: value})
                        built = spec.build(changed).clause_count - spec.build(default).clause_count
                        self.assertEqual(spec.estimate(changed)["clauses"] - spec.estimate(default)["clauses"], built)


class ExactlyKTests(unittest.TestCase):
    def test_allows_exactly_the_assignments_with_k_true_and_fixes_the_helpers(self):
        # Negative literals are in the group too. Each allowed assignment has exactly one helper assignment.
        for n in range(1, 7):
            for k in range(0, n + 1):
                with self.subTest(n=n, k=k):
                    group = [(i + 1) if i % 3 else -(i + 1) for i in range(n)]
                    helpers = HelperVars(n)
                    clauses = exactly_k(group, k, helpers)
                    helper_vars = list(range(n + 1, helpers.last + 1))
                    for values in itertools.product((False, True), repeat=n):
                        fixed = clauses + [[i + 1] if values[i] else [-(i + 1)] for i in range(n)]
                        true_literals = sum(1 for lit in group if values[abs(lit) - 1] == (lit > 0))
                        result = run_solver(fixed, "cdcl")
                        self.assertEqual(result.status, "SAT" if true_literals == k else "UNSAT", values)
                        if result.status == "SAT" and helper_vars:
                            other = [-var if result.solution.get(var, False) else var for var in helper_vars]
                            self.assertEqual(run_solver(fixed + [other], "cdcl").status, "UNSAT", values)

    def test_larger_groups_count_with_cdcl(self):
        n = 20
        for k in (1, 5, 19):
            with self.subTest(k=k):
                clauses = exactly_k(list(range(1, n + 1)), k, HelperVars(n))
                exact = [[lit] for lit in range(1, k + 1)] + [[-lit] for lit in range(k + 1, n + 1)]
                self.assertEqual(run_solver(clauses + exact, "cdcl").status, "SAT")
                self.assertEqual(run_solver(clauses + [[lit] for lit in range(1, k + 2)], "cdcl").status, "UNSAT")
                self.assertEqual(run_solver(clauses + [[-lit] for lit in range(1, n - k + 2)], "cdcl").status, "UNSAT")

    def test_size_matches_the_clauses_and_helpers_produced(self):
        for n in range(1, 25):
            for k in range(0, n + 1):
                with self.subTest(n=n, k=k):
                    helpers = HelperVars(1000)
                    clauses = exactly_k(list(range(1, n + 1)), k, helpers)
                    self.assertEqual(exactly_k_size(n, k), (helpers.last - 1000, len(clauses)))

    def test_k_above_the_group_size_is_refused(self):
        with self.assertRaises(ValueError):
            exactly_k([1, 2], 3, HelperVars(2))


def fixed_independent_set_clauses(nodes, edges, target):
    """The Independent Set clauses as written before the encoding became a choice: k slots."""

    from problems.encoding import readable_pair_var

    def x(slot, node):
        return readable_pair_var(slot, node, nodes)

    clauses = []
    for s in range(1, target + 1):
        clauses.append([x(s, v) for v in range(1, nodes + 1)])
        clauses += [[-x(s, v1), -x(s, v2)] for v1 in range(1, nodes + 1) for v2 in range(v1 + 1, nodes + 1)]
    for v in range(1, nodes + 1):
        clauses += [[-x(s1, v), -x(s2, v)] for s1 in range(1, target + 1) for s2 in range(s1 + 1, target + 1)]
    for u, v in edges:
        clauses += [[-x(s1, u), -x(s2, v)] for s1 in range(1, target + 1) for s2 in range(1, target + 1)]
    return clauses


def fixed_clique_clauses(nodes, edges, target):
    """The Clique clauses as written before the encoding became a choice: the slots of Independent Set, non-edges forbidden."""

    from problems.encoding import readable_pair_var

    adjacent = {frozenset(edge) for edge in edges}
    clauses = fixed_independent_set_clauses(nodes, [], target)
    for u, v in itertools.combinations(range(1, nodes + 1), 2):
        if frozenset((u, v)) not in adjacent:
            clauses += [
                [-readable_pair_var(s1, u, nodes), -readable_pair_var(s2, v, nodes)]
                for s1 in range(1, target + 1)
                for s2 in range(1, target + 1)
                if s1 != s2
            ]
    return clauses


def fixed_sudoku_clauses(grid):
    """The Sudoku clauses as written before the encoding became a choice: pairwise at-most-one groups."""

    from problems.encoding import sudoku_var
    from problems.sudoku import box_size

    n, k = len(grid), box_size(len(grid))
    clauses = []
    for r in range(1, n + 1):
        for c in range(1, n + 1):
            clauses.append([sudoku_var(r, c, v) for v in range(1, n + 1)])
            clauses += [[-sudoku_var(r, c, v1), -sudoku_var(r, c, v2)] for v1 in range(1, n + 1) for v2 in range(v1 + 1, n + 1)]
    for v in range(1, n + 1):
        for r in range(1, n + 1):
            clauses += [[-sudoku_var(r, c1, v), -sudoku_var(r, c2, v)] for c1 in range(1, n + 1) for c2 in range(c1 + 1, n + 1)]
        for c in range(1, n + 1):
            clauses += [[-sudoku_var(r1, c, v), -sudoku_var(r2, c, v)] for r1 in range(1, n + 1) for r2 in range(r1 + 1, n + 1)]
        for box_row in range(k):
            for box_col in range(k):
                cells = [(r, c) for r in range(box_row * k + 1, box_row * k + k + 1) for c in range(box_col * k + 1, box_col * k + k + 1)]
                clauses += [[-sudoku_var(*cells[i], v), -sudoku_var(*cells[j], v)] for i in range(len(cells)) for j in range(i + 1, len(cells))]
    clauses += [[sudoku_var(r + 1, c + 1, grid[r][c])] for r in range(n) for c in range(n) if grid[r][c]]
    return clauses



def fixed_n_queens_clauses(size):
    """The N-Queens clauses as written before the encoding became a choice: every attacking pair forbidden."""

    from problems.n_queens import n_queens_var

    clauses = []
    for row in range(1, size + 1):
        clauses.append([n_queens_var(row, col, size) for col in range(1, size + 1)])
        for c1 in range(1, size + 1):
            for c2 in range(c1 + 1, size + 1):
                clauses.append([-n_queens_var(row, c1, size), -n_queens_var(row, c2, size)])
    for col in range(1, size + 1):
        for r1 in range(1, size + 1):
            for r2 in range(r1 + 1, size + 1):
                clauses.append([-n_queens_var(r1, col, size), -n_queens_var(r2, col, size)])
    for r1 in range(1, size + 1):
        for c1 in range(1, size + 1):
            for r2 in range(r1 + 1, size + 1):
                delta = r2 - r1
                for c2 in (c1 - delta, c1 + delta):
                    if 1 <= c2 <= size:
                        clauses.append([-n_queens_var(r1, c1, size), -n_queens_var(r2, c2, size)])
    return clauses


def fixed_hamiltonian_clauses(graph):
    """The Hamiltonian Path clauses as written before the encoding became a choice: pairwise exactly-one groups."""

    from problems.hamiltonian_path import hamiltonian_var

    n = graph.nodes
    adjacency = graph.adjacency()
    clauses = []
    for i in range(1, n + 1):
        clauses.append([hamiltonian_var(i, v, n) for v in range(1, n + 1)])
        clauses += [[-hamiltonian_var(i, v1, n), -hamiltonian_var(i, v2, n)] for v1 in range(1, n + 1) for v2 in range(v1 + 1, n + 1)]
    for v in range(1, n + 1):
        clauses.append([hamiltonian_var(i, v, n) for i in range(1, n + 1)])
        clauses += [[-hamiltonian_var(i1, v, n), -hamiltonian_var(i2, v, n)] for i1 in range(1, n + 1) for i2 in range(i1 + 1, n + 1)]
    for i in range(1, n):
        clauses += [[-hamiltonian_var(i, u, n), -hamiltonian_var(i + 1, v, n)] for u in range(1, n + 1) for v in range(1, n + 1) if u != v and v not in adjacency[u]]
    return clauses


if __name__ == "__main__":
    unittest.main()
