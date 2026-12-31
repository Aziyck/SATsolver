"""
Randomised cross-check: every complete solver configuration must agree with
brute force on small random formulas, and every model it returns must satisfy
the formula. Local search (WalkSAT, ProbSAT) must find a model of every
satisfiable formula within a generous budget and never claim one for an
unsatisfiable formula. This catches subtle bugs in propagation, learning, clause
deletion and restarts that hand-written examples miss.

The steps of solvers/preprocess.py are here for the same check, and because CI
runs this file under PyPy too.
"""

import hashlib
import itertools
import os
import random
import unittest
from unittest import mock

from solvers.cdcl import cdcl
from solvers.dpll import dpll
from solvers.preprocess import simplify
from solvers.walksat import walksat
from sat_core.solver_registry import all_solvers, run_solver
from sat_core.verify import check_assignment


CDCL_CONFIGS = (
    {},
    {"branching": "moms"},
    {"branching": "dlis"},
    {"branching": "frequent"},
    {"branching": "random", "random_seed": 3},
    {"initial_phase": "negative"},
    {"restarts": False, "clause_deletion": False},
    {"target_phases": False},
    {"target_phases": True, "restart_strategy": "fixed", "restart_interval": 1},
    {"rephase": False},
    {"restart_strategy": "fixed", "restart_interval": 1, "learned_clause_limit": 1},
)


# No formula here reaches the 1,000 conflicts of the first rephasing: here it comes after 1, 3, 6, ... conflicts.
FREQUENT_REPHASING = mock.patch("solvers.cdcl.REPHASE_STEP", 1)


def brute_force_sat(clauses, variables):
    for bits in itertools.product((False, True), repeat=variables):
        if all(any(bits[abs(lit) - 1] == (lit > 0) for lit in clause) for clause in clauses):
            return True
    return False


def random_formula(rng):
    variables = rng.randint(1, 9)
    clauses = [
        [rng.choice((-1, 1)) * rng.randint(1, variables) for _ in range(rng.randint(1, 4))]
        for _ in range(rng.randint(1, 40))
    ]
    return clauses, variables


def binary_heavy_formula(rng):
    """Mostly two-literal clauses, as in the "at most one" encodings.

    CDCL propagates two-literal clauses on their own path (OPT-3), with the
    other literal as the reason; these formulas make most implications and
    conflicts go through it.
    """
    variables = rng.randint(2, 11)
    clauses = [
        [rng.choice((-1, 1)) * rng.randint(1, variables) for _ in range(2 if rng.random() < 0.75 else 3)]
        for _ in range(rng.randint(1, 45))
    ]
    return clauses, variables


def three_literal_formula(rng):
    """One or two clauses of two literals, the rest of three: Probing finds values in many, and often something is left."""
    variables, pairs = 11, rng.randint(1, 2)
    return [
        [rng.choice((-1, 1)) * var for var in rng.sample(range(1, variables + 1), 2 if index < pairs else 3)]
        for index in range(rng.randint(40, 70))
    ], variables


# The extra steps of simplify(): neither, each alone, and both.
SETTINGS = [{"probing": probing, "elimination": elimination} for elimination in (False, True) for probing in (False, True)]


class SolverAgreementTests(unittest.TestCase):
    @FREQUENT_REPHASING
    def test_complete_solvers_agree_with_brute_force(self):
        rng = random.Random(2024)
        for case in range(400):
            clauses, variables = random_formula(rng)
            expected = brute_force_sat(clauses, variables)
            runs = [("dpll", dpll(clauses))] + [(f"cdcl {config}", cdcl(clauses, logging_options=config)) for config in CDCL_CONFIGS]
            for name, model in runs:
                with self.subTest(case=case, solver=name):
                    self.assertEqual(model is not None, expected, clauses)
                    if model is not None:
                        self.assertTrue(check_assignment(clauses, model), clauses)
                        # Every variable of the input gets a value.
                        mentioned = {abs(lit) for clause in clauses for lit in clause}
                        self.assertTrue(mentioned <= set(model), clauses)

    @FREQUENT_REPHASING
    def test_cdcl_agrees_with_brute_force_on_binary_heavy_formulas(self):
        rng = random.Random(151)
        for case in range(300):
            clauses, variables = binary_heavy_formula(rng)
            expected = brute_force_sat(clauses, variables)
            for config in CDCL_CONFIGS:
                with self.subTest(case=case, config=config):
                    model = cdcl(clauses, logging_options=config)
                    self.assertEqual(model is not None, expected, clauses)
                    if model is not None:
                        self.assertTrue(check_assignment(clauses, model), clauses)

    def test_local_search_finds_models_and_never_claims_unsat_ones(self):
        rng = random.Random(77)
        for case in range(200):
            clauses, variables = random_formula(rng)
            expected = brute_force_sat(clauses, variables)
            for mode in ("walksat", "probsat"):
                with self.subTest(case=case, mode=mode):
                    model, stats = walksat(
                        clauses,
                        return_stats=True,
                        logging_options={"selection_mode": mode, "random_seed": case, "max_tries": 5, "max_flips": 1000},
                    )
                    if expected:
                        self.assertEqual(stats["status"], "SAT", clauses)
                        self.assertTrue(check_assignment(clauses, model), clauses)
                        mentioned = {abs(lit) for clause in clauses for lit in clause}
                        self.assertTrue(mentioned <= set(model), clauses)
                    else:
                        self.assertIsNone(model)
                        self.assertEqual(stats["status"], "UNKNOWN")

    def test_a_simplified_formula_has_the_answer_of_its_original(self):
        for setting in SETTINGS:
            with self.subTest(**setting):
                self.check_simplified_formulas(setting)

    def check_simplified_formulas(self, setting):
        rng = random.Random(900)
        decided = {"SAT": 0, "UNSAT": 0, None: 0}
        eliminated = 0  # formulas where Elimination removed a variable and left something to solve
        shapes = [binary_heavy_formula, random_formula] * 300 + [three_literal_formula] * 300
        for case, shape in enumerate(shapes):
            clauses, variables = shape(rng)
            if case % 100 == 0:
                clauses.append([])
            with self.subTest(case=case):
                simplified = simplify(clauses, **setting)
                decided[simplified.status] += 1
                if setting["elimination"] and simplified.status is None:
                    eliminated += simplified.steps["elimination"]["variables"] > 0
                expected = brute_force_sat(clauses, variables)
                self.assertEqual(brute_force_sat(simplified.clauses, variables), expected, clauses)
                if simplified.status is not None:
                    self.assertEqual(simplified.status, "SAT" if expected else "UNSAT", clauses)
                    self.assertEqual(simplified.clauses, [] if expected else [[]])
                else:
                    # Nothing is left for the step to do: no unit clause and no pure literal.
                    self.assertGreater(min(map(len, simplified.clauses)), 1)
                    left = {lit for clause in simplified.clauses for lit in clause}
                    self.assertEqual(left, {-lit for lit in left}, clauses)
                if expected:
                    model = simplified.restore(dpll(simplified.clauses))
                    self.assertTrue(check_assignment(clauses, model), clauses)
                    self.assertEqual(set(model), {abs(lit) for clause in clauses for lit in clause})
        self.assertGreater(min(decided.values()), 30, decided)
        self.assertEqual(eliminated > 20, setting["elimination"], eliminated)

    # In this interpreter: with the setting, each of the runs would start a child process.
    @mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": ""})
    def test_every_solver_agrees_with_brute_force_when_it_simplifies_first(self):
        rng = random.Random(901)
        formulas = [
            ([], 1),
            ([[]], 1),
            ([[1], []], 1),
            ([[1, -1]], 1),
            ([[1, -1], []], 1),
            ([[1, 1], [-1, -1]], 1),
            ([[2, 2, -1], [1], [3, -3, 2]], 3),
        ]
        formulas += [(random_formula if case % 2 else binary_heavy_formula)(rng) for case in range(800)]
        formulas += [three_literal_formula(rng) for _ in range(300)]
        budgets = {"walksat": {"max_tries": 5, "max_flips": 1000}, "probsat": {"max_tries": 5, "max_flips": 1000}}
        started = dict.fromkeys(itertools.product(range(len(SETTINGS)), ("SAT", "UNSAT")), 0)
        for case, (clauses, variables) in enumerate(formulas):
            expected = "SAT" if brute_force_sat(clauses, variables) else "UNSAT"
            decided_with = [simplify(clauses, **setting).status is not None for setting in SETTINGS]
            for number, decided in enumerate(decided_with):
                started[number, expected] += not decided
            for (setting, decided), spec in itertools.product(zip(SETTINGS, decided_with), all_solvers()):
                options = {"simplify": True, **{f"simplify_{step}": on for step, on in setting.items()}, **budgets.get(spec.key, {})}
                if spec.key in budgets:
                    options["random_seed"] = case
                with self.subTest(case=case, solver=spec.key, **setting):
                    result = run_solver(clauses, spec.key, options)
                    # Local search proves UNSAT only when simplifying decided it.
                    gives_up = expected == "UNSAT" and not decided and not spec.complete
                    self.assertEqual(result.status, "UNKNOWN" if gives_up else expected, clauses)
                    if expected == "SAT":
                        self.assertTrue(check_assignment(clauses, result.solution), clauses)
                        self.assertEqual(set(result.solution), {abs(lit) for clause in clauses for lit in clause})
        self.assertGreater(min(started.values()), 20, started)

    def test_simplifying_gives_the_same_formula_on_every_python(self):
        # One digest per setting, for CPython and PyPy. It changes only when a change of a step changes its result.
        digests = [
            "cee3e2b8dc4dfe3bfec994f8e761c6fc1989a52dcf2f1f54e262db237536f96f",
            "b45c36f5e6006847460cbced2ed0a146b9d0d986173a1215e6821d6725c8b532",
            "f35940261115228a3f95efc0c7bddf27dd193cf89e01873b391e085d660e87a4",
            "15651ce77cb668c6da65e7161b311cd22e42ed239d4e3547ff3859be8bf59ce3",
        ]
        for setting, expected in zip(SETTINGS, digests, strict=True):
            with self.subTest(**setting):
                self.assertEqual(self.digest_of_simplified_formulas(setting), expected)

    def digest_of_simplified_formulas(self, setting):
        rng = random.Random(17)
        digest = hashlib.sha256()
        undecided = 0
        # Elimination decides nearly all formulas of the first shape.
        clause_count, lengths = (150, (3, 3, 4, 4)) if setting["elimination"] else (90, (2, 3, 3, 4))
        for _ in range(200):
            clauses = [
                [rng.choice((-1, 1)) * 10203 * rng.randint(1, 40) for _ in range(rng.choice(lengths) if index > 3 else 1)]
                for index in range(clause_count)
            ]
            simplified = simplify(clauses, **setting)
            changed = simplified.steps["elimination"]["variables"] if setting["elimination"] else simplified.removed
            undecided += simplified.status is None and bool(changed)
            digest.update(repr((simplified.clauses, simplified.status, simplified.removed)).encode())
        self.assertGreater(undecided, 80)
        return digest.hexdigest()


if __name__ == "__main__":
    unittest.main()
