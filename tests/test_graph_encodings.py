"""
Randomised cross-check of the graph encodings. On small random graphs, CDCL must
agree with a brute-force answer, for every choice of the encoding fields. The
brute force uses no code from problems/, so a mistake that all the encodings of a
problem share cannot hide.
"""

import itertools
import random
import unittest

from problems import all_problems, get_problem
from sat_core.solver_registry import run_solver


SEED = 788
GRAPHS = 150  # per problem


# Each takes the edges as a set of (u, v) with u < v.
def has_clique(nodes, edges, params):
    return any(
        all(pair in edges for pair in itertools.combinations(chosen, 2))
        for chosen in itertools.combinations(range(1, nodes + 1), params["target"])
    )


def has_independent_set(nodes, edges, params):
    return any(
        not any(pair in edges for pair in itertools.combinations(chosen, 2))
        for chosen in itertools.combinations(range(1, nodes + 1), params["target"])
    )


def has_coloring(nodes, edges, params):
    return any(
        all(colors[u - 1] != colors[v - 1] for u, v in edges)
        for colors in itertools.product(range(params["colors"]), repeat=nodes)
    )


def has_hamiltonian_path(nodes, edges, params):
    return any(
        all((min(pair), max(pair)) in edges for pair in zip(path, path[1:]))
        for path in itertools.permutations(range(1, nodes + 1))
    )


class GraphEncodingTests(unittest.TestCase):
    def agrees_with_brute_force(self, key, brute_force, draw_params):
        rng = random.Random(f"{SEED} {key}")
        spec = get_problem(key)
        # Every choice field that does not describe the graph is an encoding field.
        fields = [field for field in spec.fields if field.kind == "choice" and field.group != "graph"]
        seen = set()
        for _ in range(GRAPHS):
            nodes, density = rng.randint(1, 8), rng.random()
            edges = [pair for pair in itertools.combinations(range(1, nodes + 1), 2) if rng.random() < density]
            params = {"graph_mode": "manual", "nodes": nodes, "edges": edges, **draw_params(rng, nodes)}
            expected = "SAT" if brute_force(nodes, set(edges), params) else "UNSAT"
            seen.add(expected)
            for choices in itertools.product(*(field.choice_values() for field in fields)):
                case = {**params, **{field.name: choice for field, choice in zip(fields, choices)}}
                with self.subTest(problem=key, **case):
                    instance = spec.build(spec.parse(case))
                    result = run_solver(instance.clauses, "cdcl")
                    self.assertEqual(result.status, expected)
                    if result.status == "SAT":
                        self.assertEqual(spec.check(instance, spec.decode(instance, result.solution)), [])
        self.assertEqual(seen, {"SAT", "UNSAT"})

    def test_every_graph_problem_is_covered(self):
        covered = {name.removeprefix("test_") for name in dir(self) if name.startswith("test_")} - {"every_graph_problem_is_covered"}
        self.assertEqual({spec.key for spec in all_problems() if spec.graph_based}, covered)

    def test_clique(self):
        self.agrees_with_brute_force("clique", has_clique, lambda rng, nodes: {"target": rng.randint(1, nodes)})

    def test_independent_set(self):
        self.agrees_with_brute_force("independent_set", has_independent_set, lambda rng, nodes: {"target": rng.randint(1, nodes)})

    def test_graph_coloring(self):
        self.agrees_with_brute_force("graph_coloring", has_coloring, lambda rng, nodes: {"colors": rng.randint(1, 4)})

    def test_hamiltonian_path(self):
        self.agrees_with_brute_force("hamiltonian_path", has_hamiltonian_path, lambda rng, nodes: {})


if __name__ == "__main__":
    unittest.main()
