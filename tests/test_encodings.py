"""
Tests of the shared encodings in problems/encoding.py and of each problem that offers a choice of them.

The problem tests are tables: a problem that gains an encoding field adds its
instances to AGREEMENT_CASES and ENUMERABLE_CASES, and every test runs on it
for every choice of the field.
"""

import hashlib
import itertools
import json
import unittest

from problems import get_problem
from problems.encoding import AMO_ENCODINGS, HelperVars, amo_encoding_field, at_most_one, at_most_one_size, exactly_k, exactly_k_size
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
}

# (problem, name of its encoding field, the default choice)
ENCODING_FIELDS = [
    ("sudoku", "amo_encoding", "pairwise"),
    ("hamiltonian_path", "amo_encoding", "pairwise"),
    ("n_queens", "amo_encoding", "pairwise"),
    ("independent_set", "set_encoding", "slots"),
    ("clique", "set_encoding", "slots"),
]


def readable_variables(key, params, field_name, choice):
    """The variables a decoder reads. An at-most-one choice keeps those of the default; a set choice has its own."""

    if field_name == "set_encoding" and choice == "counter":
        from problems.independent_set import node_var

        return {node_var(node) for node in range(1, get_problem(key).parse(params)["nodes"] + 1)}
    default = next(default for k, f, default in ENCODING_FIELDS if (k, f) == (key, field_name))
    return variables_of(build(key, {**params, field_name: default})[1])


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
    def test_a_request_without_the_field_reads_as_the_default(self):
        for key, field_name, default in ENCODING_FIELDS:
            with self.subTest(problem=key):
                self.assertEqual(get_problem(key).parse({})[field_name], default)

    def test_every_choice_agrees_with_the_default_on_status_and_answers_check(self):
        for key, field_name, default in ENCODING_FIELDS:
            for params in AGREEMENT_CASES[key]:
                _spec, reference = build(key, {**params, field_name: default})
                for solver in ("cdcl", "dpll"):
                    expected = run_solver(reference.clauses, solver).status
                    self.assertIn(expected, ("SAT", "UNSAT"))
                    for choice in choices_of(key, field_name):
                        with self.subTest(problem=key, params=params, solver=solver, choice=choice):
                            spec, instance = build(key, {**params, field_name: choice})
                            result = run_solver(instance.clauses, solver)
                            self.assertEqual(result.status, expected)
                            if result.status == "SAT":
                                self.assertEqual(spec.check(instance, spec.decode(instance, result.solution)), [])

    def test_a_sat_answer_decodes_from_the_readable_variables_only(self):
        for key, field_name, _default in ENCODING_FIELDS:
            params = ENUMERABLE_CASES[key]
            for choice in choices_of(key, field_name):
                with self.subTest(problem=key, choice=choice):
                    readable = readable_variables(key, params, field_name, choice)
                    spec, instance = build(key, {**params, field_name: choice})
                    result = run_solver(instance.clauses, "cdcl")
                    readable_part = {var: value for var, value in result.solution.items() if var in readable}
                    decoded = spec.decode(instance, result.solution)
                    self.assertEqual(decoded, spec.decode(instance, readable_part))
                    self.assertEqual(spec.check(instance, decoded), [])

    def test_every_choice_has_the_same_decoded_answers(self):
        # Each choice lists its models on its own readable variables; the decoded answers must be the same set.
        for key, field_name, default in ENCODING_FIELDS:
            params = ENUMERABLE_CASES[key]
            answers = {}
            for choice in choices_of(key, field_name):
                spec, instance = build(key, {**params, field_name: choice})
                models = projected_models(instance, sorted(readable_variables(key, params, field_name, choice)))
                answers[choice] = {
                    json.dumps(spec.decode(instance, {abs(lit): lit > 0 for lit in model}), sort_keys=True) for model in models
                }
            self.assertGreater(len(answers[default]), 1)
            for choice, decoded in answers.items():
                with self.subTest(problem=key, choice=choice):
                    self.assertEqual(decoded, answers[default])

    def test_helper_numbers_are_above_every_readable_number(self):
        for key, field_name, default in ENCODING_FIELDS:
            for params in AGREEMENT_CASES[key]:
                for choice in choices_of(key, field_name):
                    with self.subTest(problem=key, params=params, choice=choice):
                        readable = readable_variables(key, params, field_name, choice)
                        spec, instance = build(key, {**params, field_name: choice})
                        variables = variables_of(instance)
                        helpers = variables - readable
                        # Every readable variable is in the formula, and nothing else sits among them.
                        self.assertEqual({var for var in variables if var <= max(readable)}, readable)
                        # Small groups are pairwise in commander and product, so a small board may have no helpers there.
                        if choice != default and spec.estimate(instance.params)["variables"] > len(readable):
                            self.assertTrue(helpers)
                        self.assertTrue(all(helper > max(readable) for helper in helpers))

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

    def test_each_choice_has_its_own_case_label(self):
        for key, field_name, _default in ENCODING_FIELDS:
            for params in AGREEMENT_CASES[key]:
                with self.subTest(problem=key, params=params):
                    spec = get_problem(key)
                    labels = {spec.case_label(spec.parse({**params, field_name: choice})) for choice in choices_of(key, field_name)}
                    self.assertEqual(len(labels), len(choices_of(key, field_name)))

    def test_estimate_equals_the_built_instance_or_is_at_most_5_percent_above(self):
        for key, field_name, _default in ENCODING_FIELDS:
            for params in AGREEMENT_CASES[key]:
                for choice in choices_of(key, field_name):
                    with self.subTest(problem=key, params=params, choice=choice):
                        spec = get_problem(key)
                        parsed = spec.parse({**params, field_name: choice})
                        instance = spec.build(parsed)
                        estimate = spec.estimate(parsed)
                        for measure, built in (("variables", instance.variable_count), ("clauses", instance.clause_count)):
                            self.assertGreaterEqual(estimate[measure], built, measure)
                            self.assertLessEqual(estimate[measure], built * 1.05, measure)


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
