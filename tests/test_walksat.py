import random
import re
import unittest
from itertools import product
from unittest import mock

from problems import build_problem
from sat_core.runtime import EVENT_LOG, RunToken
from sat_core.solver_registry import get_solver, run_solver
from solvers.walksat import LocalSearchState, adaptive_cb_table, formula_cb, probsat_weights, walksat


def satisfies(clauses, model):
    if model is None:
        return False
    return all(any(model.get(abs(lit)) == (lit > 0) for lit in clause) for clause in clauses)


def unsatisfied_count(clauses, model):
    return sum(1 for clause in clauses if not any(model.get(abs(lit)) == (lit > 0) for lit in clause))


def brute_force_breaks(clauses, values, variable):
    """Clauses satisfied only by `variable`: the ones its flip would break."""
    count = 0
    for clause in clauses:
        true_vars = [abs(lit) for lit in clause if values[abs(lit)] == (lit > 0)]
        if true_vars == [variable]:
            count += 1
    return count


def adaptive_formula():
    """182 clauses that no assignment satisfies: [1], [-1] and 180 random 3-clauses."""
    rng = random.Random(8)
    return [[1], [-1]] + [[v * rng.choice((-1, 1)) for v in rng.sample(range(2, 42), 3)] for _ in range(180)]


def long_clause_formula():
    """3,602 clauses that no assignment satisfies: [1], [-1] and 3,600 random 7-clauses."""
    rng = random.Random(8)
    return [[1], [-1]] + [[v * rng.choice((-1, 1)) for v in rng.sample(range(2, 42), 7)] for _ in range(3600)]


def constant_formula():
    """48 clauses of 4 literals, every sign pattern on three groups of variables: each assignment leaves three false."""
    return [[a * v, b * (v + 1), c * (v + 2), d * (v + 3)] for v in (1, 5, 9) for a, b, c, d in product((1, -1), repeat=4)]


class LocalSearchStateTests(unittest.TestCase):
    def test_break_counts_stay_exact_after_many_flips(self):
        rng = random.Random(7)
        variables = list(range(1, 13))
        clauses = [[v * rng.choice((-1, 1)) for v in rng.sample(variables, 3)] for _ in range(50)]
        values = [False] + [rng.random() < 0.5 for _ in variables]
        state = LocalSearchState(clauses, variables, values)

        for _ in range(300):
            state.flip(rng.choice(variables))
            for variable in variables:
                self.assertEqual(state.breaks[variable], brute_force_breaks(clauses, values, variable))
            expected_unsat = {index for index, clause in enumerate(clauses) if not any(values[abs(lit)] == (lit > 0) for lit in clause)}
            self.assertEqual(set(state.unsat), expected_unsat)

    def test_make_and_break_of_a_small_example(self):
        clauses = [[1], [-1, 2], [-2]]
        state = LocalSearchState(clauses, [1, 2], [False, False, False])
        # x1=False, x2=False: [1] is unsatisfied, [-1, 2] and [-2] are satisfied.
        self.assertEqual(state.make_of(1), 1)       # flipping x1 satisfies [1]
        self.assertEqual(state.breaks[1], 1)        # ... and breaks [-1, 2], whose only true literal is -1
        self.assertEqual(state.breaks[2], 1)        # x2 alone satisfies [-2]

    def test_probsat_weights_fall_with_break(self):
        poly, family, cb = probsat_weights(3, 4)
        self.assertEqual((family, cb), ("poly", 2.06))
        self.assertTrue(all(a > b for a, b in zip(poly, poly[1:])))
        _exp, family, cb = probsat_weights(5, 4)
        self.assertEqual((family, cb), ("exp", 3.7))

    def test_the_published_cb_grows_with_the_clause_length(self):
        cases = ((7, None, 5.4), (25, None, 5.4), (6, None, 5.1), (3, None, 2.06), (25, 3.0, 3.0))
        for length, cb, expected in cases:
            with self.subTest(length=length, cb=cb):
                self.assertEqual(probsat_weights(length, 4, cb)[2], expected)

    def test_the_cb_of_a_formula_follows_its_numbers(self):
        # #980: 2 * longest clause / ((1 + mixed short clauses of a variable) * sixth root of the variables), from 3 to 20.
        cases = (
            ((16, 64, 0), 16.0),  # 2 * 16 / 2
            ((16, 64, 64), 8.0),  # one mixed clause for each variable
            ((16, 4096, 0), 8.0),  # 64 times the variables: half
            ((8, 64, 0), 8.0),  # half the length: half
            ((16, 64, 32), 10.7),  # 10.67, to one decimal, so that a user can type it
            ((16, 64, 6400), 3.0),  # the lowest
            ((100, 64, 0), 20.0),  # the highest
        )
        for numbers, expected in cases:
            with self.subTest(numbers=numbers):
                self.assertEqual(formula_cb(*numbers), expected)

    def chosen_cb(self, clauses, cb=None):
        options = {"selection_mode": "probsat", "random_seed": 1, "max_tries": 1, "max_flips": 1, "cb": cb}
        return walksat(clauses, return_stats=True, options=options)[1]["cb"]

    def test_only_short_clauses_with_both_signs_lower_the_cb(self):
        # 64 variables and a clause of 16: cb is 16 without mixed clauses, and 10.7 with 32 of them.
        formula = [list(range(1, 17)), *([-a, -a - 1] for a in range(1, 64, 2))] + [[-1, -2]] * 800
        half = range(33, 65)
        cases = (
            ([], 16.0),
            ([[-1, v] for v in half], 10.7),
            ([[v, -1] for v in half], 10.7),
            ([[-v, 1] for v in half], 10.7),  # variable 1 is the smallest number
            ([[-1, -2, v] for v in half], 10.7),
            ([[-1, 2, v] for v in half], 10.7),  # two positive literals are still one clause
            ([[-1, 2, 3, v] for v in half], 16.0),  # 4 literals is long
            ([[v] for v in half], 16.0),
            ([[-v] for v in half], 16.0),
            ([[1, v] for v in half], 16.0),
        )
        for extra, expected in cases:
            with self.subTest(extra=extra[:1]):
                self.assertEqual(self.chosen_cb(formula + extra), expected)

    def test_the_cb_does_not_depend_on_the_names_of_true_and_false(self):
        for encoding in ("pairwise", "product"):
            with self.subTest(encoding=encoding):
                clauses = build_problem("n_queens", {"size": 12, "amo_encoding": encoding}).clauses
                self.assertEqual(self.chosen_cb([[-lit for lit in clause] for clause in clauses]), self.chosen_cb(clauses))

    def test_implied_clauses_keep_the_cb(self):
        # Else a comparison of the option would measure another cb.
        for problem, params in (("n_queens", {"size": 20}), ("sudoku", {"source": "generated", "size": 9, "givens": 30, "seed": 1})):
            for encoding in ("pairwise", "sequential", "commander", "product", "binary"):
                with self.subTest(problem=problem, encoding=encoding):
                    off, on = (self.chosen_cb(build_problem(problem, {**params, "amo_encoding": encoding, "implied_clauses": value}).clauses) for value in ("off", "on"))
                    self.assertEqual(off, on)
                    self.assertNotEqual(on, 5.4)

    def test_variable_numbers_with_gaps_do_not_change_the_cb(self):
        clauses = build_problem("n_queens", {"size": 8, "amo_encoding": "product"}).clauses
        sparse = [[lit * 1000 for lit in clause] for clause in clauses]
        self.assertEqual(self.chosen_cb(sparse), self.chosen_cb(clauses))

    def test_only_a_formula_of_mostly_two_literal_clauses_gets_its_own_cb(self):
        pairs = [[-1, -2]] * 9
        self.assertEqual(self.chosen_cb([list(range(1, 8)), *pairs]), 10.1)  # 9 of 10; 2 * 7 / 7 ** (1 / 6)
        self.assertEqual(self.chosen_cb([list(range(1, 8)), *pairs[1:]]), 5.4)  # 8 of 9

    def test_a_stop_while_the_cb_is_computed_is_noticed(self):
        # The pass over the clauses for the cb comes after the occurrence lists and before the search.
        clauses = build_problem("n_queens", {"size": 30}).clauses
        token = RunToken()
        with mock.patch("solvers.walksat.LocalSearchState", side_effect=lambda *args: (token.cancel(), LocalSearchState(*args[:3]))[1]):
            with mock.patch("solvers.walksat.formula_cb") as rule:
                _solution, stats = walksat(clauses, return_stats=True, cancel_token=token, options={"selection_mode": "probsat"})
        self.assertEqual(stats["status"], "CANCELLED")
        rule.assert_not_called()

    def test_short_clauses_and_a_cb_of_the_user_keep_theirs(self):
        for length, expected in ((4, 3.0), (5, 3.7), (6, 5.1)):
            with self.subTest(length=length):
                self.assertEqual(self.chosen_cb([list(range(1, length + 1)), *[[-1, -2]] * 50]), expected)
        queens = build_problem("n_queens", {"size": 8}).clauses
        self.assertEqual(self.chosen_cb(queens, cb=5.43), 5.43)

    def test_random_7_sat_keeps_the_published_cb(self):
        rng = random.Random(3)
        self.assertEqual(self.chosen_cb([[v * rng.choice((-1, 1)) for v in rng.sample(range(1, 21), 7)] for _ in range(600)]), 5.4)

    def test_the_cb_of_each_encoding_and_of_a_sudoku(self):
        expected = {"pairwise": 14.7, "sequential": 4.5, "commander": 4.5, "product": 3.4, "binary": 3.0}  # 20-Queens
        found = {encoding: self.chosen_cb(build_problem("n_queens", {"size": 20, "amo_encoding": encoding}).clauses) for encoding in expected}
        self.assertEqual(found, expected)
        sudoku = build_problem("sudoku", {"source": "generated", "size": 16, "givens": 40, "seed": 1}).clauses
        self.assertEqual(self.chosen_cb(sudoku), 8.0)


class WalkSATTests(unittest.TestCase):
    def test_walksat_finds_simple_sat_model(self):
        formula = [[1], [2, -1]]
        solution, stats = walksat(formula, return_stats=True, logging_options={"random_seed": 1, "max_tries": 5, "max_flips": 20})
        self.assertEqual(stats["status"], "SAT")
        self.assertTrue(satisfies(formula, solution))

    def test_both_strategies_solve_random_3sat(self):
        rng = random.Random(3)
        formula = [[v * rng.choice((-1, 1)) for v in rng.sample(range(1, 61), 3)] for _ in range(200)]
        for mode in ("walksat", "probsat"):
            with self.subTest(mode=mode):
                solution, stats = walksat(formula, return_stats=True, logging_options={"random_seed": 5, "selection_mode": mode})
                self.assertEqual(stats["status"], "SAT")
                self.assertTrue(satisfies(formula, solution))

    def test_walksat_makes_free_moves_first(self):
        # From x1=x2=False, clause [1, 2] is unsatisfied and neither flip breaks anything.
        _solution, stats = walksat([[1, 2]], return_stats=True, logging_options={"random_seed": 1, "noise": 1.0})
        self.assertEqual(stats["status"], "SAT")
        self.assertEqual(stats["noise_flips"], 0)

    def test_walksat_exhaustion_is_unknown_not_unsat(self):
        solution, stats = walksat([[1], [-1]], return_stats=True, logging_options={"random_seed": 1, "max_tries": 1, "max_flips": 1})
        self.assertIsNone(solution)
        self.assertEqual(stats["status"], "UNKNOWN")
        self.assertEqual(stats["termination_reason"], "budget_exhausted")

    def test_best_assignment_matches_best_unsatisfied_on_exhaustion(self):
        formula = [[1], [-1]]
        solution, stats = walksat(formula, return_stats=True, logging_options={"random_seed": 1, "max_tries": 1, "max_flips": 1})
        self.assertIsNone(solution)
        self.assertIsNotNone(stats["best_assignment"])
        self.assertEqual(unsatisfied_count(formula, stats["best_assignment"]), stats["best_unsatisfied"])

    def test_restart_stats_and_hard_clause_hits_are_recorded(self):
        _solution, stats = walksat([[1], [-1]], return_stats=True, logging_options={"random_seed": 2, "max_tries": 3, "max_flips": 2})
        self.assertEqual(stats["status"], "UNKNOWN")
        self.assertEqual(len(stats["restart_stats"]), 3)
        self.assertEqual(sum(stats["hard_clause_hits"].values()), stats["flips"])
        for restart in stats["restart_stats"]:
            self.assertEqual(set(restart), {"try", "best_unsatisfied", "flips_until_best", "final_unsatisfied"})

    def test_the_last_flip_of_a_try_can_find_the_model(self):
        # Seed 2 starts at x1 = false, so the only flip of the try solves [1].
        for mode in ("walksat", "probsat"):
            with self.subTest(mode=mode):
                options = {"random_seed": 2, "max_tries": 1, "max_flips": 1, "selection_mode": mode}
                model, stats = walksat([[1]], return_stats=True, options=options)
                self.assertEqual(model, {1: True})
                self.assertEqual([stats[key] for key in ("status", "flips", "best_unsatisfied")], ["SAT", 1, 0])
                self.assertEqual(stats["restart_stats"], [{"try": 1, "best_unsatisfied": 0, "flips_until_best": 1, "final_unsatisfied": 0}])

    def test_the_best_assignment_counts_the_last_flip_of_a_try(self):
        clauses = adaptive_formula()  # UNSAT, so each try spends its flips
        for mode in ("walksat", "probsat"):
            for seed in range(20):
                with self.subTest(mode=mode, seed=seed):
                    options = {"random_seed": seed, "max_tries": 3, "max_flips": 5, "selection_mode": mode}
                    _model, stats = walksat(clauses, return_stats=True, options=options)
                    self.assertEqual(stats["flips"], 15)
                    for row in stats["restart_stats"]:
                        self.assertLessEqual(row["best_unsatisfied"], row["final_unsatisfied"])
                    self.assertEqual(stats["best_unsatisfied"], min(row["best_unsatisfied"] for row in stats["restart_stats"]))
                    self.assertEqual(unsatisfied_count(clauses, stats["best_assignment"]), stats["best_unsatisfied"])

    def test_a_progress_line_counts_its_own_flip_in_the_best(self):
        events = []
        options = {"random_seed": 6, "max_tries": 1, "max_flips": 300, "mode": "periodic", "progress_interval": 1}
        walksat(adaptive_formula(), event_callback=events.append, options=options)
        counts = [re.search(r" unsatisfied=(\d+), best_unsatisfied=(\d+),", event.message) for event in events if "progress" in event.message]
        self.assertEqual(len(counts), 301)  # one for each flip, and the last line of the run
        for count in counts:
            self.assertLessEqual(int(count[2]), int(count[1]))

    def test_seeded_runs_are_reproducible(self):
        rng = random.Random(4)
        formula = [[v * rng.choice((-1, 1)) for v in rng.sample(range(1, 31), 3)] for _ in range(120)]
        for mode in ("walksat", "probsat"):
            with self.subTest(mode=mode):
                options = {"random_seed": 11, "selection_mode": mode}
                first = walksat(formula, return_stats=True, logging_options=options)
                second = walksat(formula, return_stats=True, logging_options=options)
                self.assertEqual(first[0], second[0])
                self.assertEqual(first[1]["flips"], second[1]["flips"])

    def test_periodic_logging_describes_the_strategy(self):
        events = []
        walksat(
            [[1], [-1]],
            return_stats=True,
            event_callback=events.append,
            logging_options={"random_seed": 1, "max_tries": 1, "max_flips": 2, "mode": "periodic", "progress_interval": 1, "adaptive_noise": True},
        )
        messages = [event.message for event in events if event.type == EVENT_LOG]
        self.assertTrue(any("WalkSAT options" in m and "strategy=walksat" in m for m in messages))
        self.assertTrue(any("WalkSAT progress" in m and "adaptive_noise=on" in m and "last_break=" in m for m in messages))

    def test_debug_logging_includes_probsat_weight(self):
        events = []
        walksat(
            [[1, 2], [-1], [-2]],
            return_stats=True,
            event_callback=events.append,
            logging_options={"random_seed": 1, "max_tries": 1, "max_flips": 2, "mode": "debug", "verbose_limit": 10, "selection_mode": "probsat"},
        )
        messages = [event.message for event in events if event.type == EVENT_LOG]
        self.assertTrue(any("probsat flip variable" in m and "weight=" in m for m in messages))

    def test_adaptive_noise_follows_the_rule_of_hoos(self):
        # Replays the rule from the log of each flip. [1] and [-1] make the
        # formula UNSAT, so every try spends its flips.
        clauses = adaptive_formula()
        for max_flips, limit, start_noise in ((1500, 30, 0.5), (400, 20, 0.9)):  # 182 clauses // 6, then max_flips // 20
            with self.subTest(max_flips=max_flips):
                events = []
                _solution, stats = walksat(
                    clauses,
                    return_stats=True,
                    event_callback=events.append,
                    options={
                        "random_seed": 6, "max_tries": 3, "max_flips": max_flips, "noise": start_noise, "adaptive_noise": True,
                        "mode": "debug", "verbose_limit": 10**6, "progress_interval": 1,
                    },
                )
                self.assertEqual(stats["stagnation_limit"], limit)
                noise, reference, waited, best, descending = start_noise, None, 0, len(clauses), True
                lowest, raised, lowered_without_a_new_best, flips = noise, 0, 0, 0
                for message in (event.message for event in events):
                    start = re.search(r"try \d+: random assignment with (\d+) unsatisfied", message)
                    if start:
                        noise, reference, waited, descending = start_noise, int(start[1]), 0, True
                        best = min(best, reference)
                    flip = re.search(r"progress: .* unsatisfied=(\d+), .* noise=([\d.e-]+),", message)
                    if flip is None or flips == stats["flips"]:  # the last line repeats the last flip
                        continue
                    flips += 1
                    waited += 1
                    unsatisfied = int(flip[1])
                    if unsatisfied < reference:
                        reference, waited = unsatisfied, 0
                        if not descending:
                            noise -= noise * 0.1
                            lowered_without_a_new_best += unsatisfied >= best
                    elif waited == limit:
                        noise += (1 - noise) * 0.2
                        reference, waited, descending = unsatisfied, 0, False
                        raised += 1
                    best = min(best, unsatisfied)
                    lowest = min(lowest, noise)
                    self.assertEqual(flip[2], f"{noise:.3g}", f"flip {flips}")
                self.assertEqual(flips, 3 * max_flips)
                self.assertAlmostEqual(stats["final_noise"], noise)
                self.assertLess(lowest, start_noise)
                self.assertGreater(raised, 0)
                self.assertGreater(lowered_without_a_new_best, 0)

    def test_adaptive_noise_logs_its_changes(self):
        events = []
        options = {"random_seed": 6, "max_tries": 1, "max_flips": 400, "noise": 0.5, "adaptive_noise": True, "mode": "debug"}
        walksat(adaptive_formula(), event_callback=events.append, options=options)
        messages = [event.message for event in events]
        changes = [m.split("adaptive noise ")[1] for m in messages if "adaptive noise " in m]
        # The first descent of a try keeps the noise, so the first change is a rise.
        self.assertEqual(changes[0], "increased to 0.6 after stagnation")
        self.assertTrue(any(c.startswith("reduced to ") and c.endswith(" after progress") for c in changes))

    def test_adaptive_noise_solves_a_large_random_formula_like_the_fixed_noise(self):
        # Its first descent is long. A noise that fell at each step of it left
        # the search greedy: UNKNOWN after all these flips.
        rng = random.Random(3001)
        planted = [rng.random() < 0.5 for _ in range(5001)]
        clauses = []
        while len(clauses) < 20_000:
            clause = [v * rng.choice((-1, 1)) for v in rng.sample(range(1, 5001), 3)]
            if any(planted[abs(lit)] == (lit > 0) for lit in clause):
                clauses.append(clause)
        options = {"random_seed": 1, "max_tries": 1, "max_flips": 40_000}
        for adaptive in (False, True):
            with self.subTest(adaptive=adaptive):
                model, _stats = walksat(clauses, return_stats=True, options={**options, "adaptive_noise": adaptive})
                self.assertTrue(satisfies(clauses, model))

    def test_a_tiny_formula_has_a_stagnation_limit_of_one_flip(self):
        options = {"random_seed": 4, "max_tries": 1, "max_flips": 3, "noise": 0.5, "adaptive_noise": True}
        _solution, stats = walksat([[1], [-1]], return_stats=True, options=options)
        self.assertEqual(stats["stagnation_limit"], 1)
        self.assertAlmostEqual(stats["final_noise"], 1 - 0.5 * 0.8**3)

    def test_each_try_starts_again_from_the_configured_noise(self):
        # Each pair [v], [-v] always has one false clause, so nothing is
        # progress: one rise every 2 flips, 20 in each try of 41 flips.
        clauses = [[sign * v] for v in range(1, 7) for sign in (1, -1)]
        options = {"random_seed": 4, "max_tries": 2, "max_flips": 41, "noise": 0.5, "adaptive_noise": True}
        _solution, stats = walksat(clauses, return_stats=True, options=options)
        self.assertEqual(stats["stagnation_limit"], 2)
        self.assertAlmostEqual(stats["final_noise"], 1 - 0.5 * 0.8**20, places=9)

    def test_without_adaptive_noise_a_seed_keeps_its_flips(self):
        # The numbers of the code before #921.
        options = {"random_seed": 6, "max_tries": 2, "max_flips": 1500, "adaptive_noise": False}
        _solution, stats = walksat(adaptive_formula(), return_stats=True, options=options)
        self.assertEqual(
            [stats[key] for key in ("flips", "free_flips", "noise_flips", "greedy_flips", "flip_break_total", "final_noise")],
            [3000, 42, 1628, 1330, 3054, 0.567],
        )
        self.assertEqual([row["flips_until_best"] for row in stats["restart_stats"]], [53, 180])

    def test_without_adaptive_cb_the_old_cb_keeps_the_flips_of_a_seed(self):
        # The numbers of the code before #969, where 5.4 was the default for every long clause, and before #970.
        options = {"selection_mode": "probsat", "random_seed": 6, "max_tries": 2, "max_flips": 1500, "cb": 5.4, "adaptive_cb": False}
        _solution, stats = walksat(long_clause_formula(), return_stats=True, options=options)
        self.assertEqual((stats["adaptive_cb"], stats["final_cb"]), (False, 5.4))
        self.assertEqual([stats["flips"], stats["flip_break_total"], stats["best_unsatisfied"]], [3000, 5408, 3])
        self.assertEqual([row["flips_until_best"] for row in stats["restart_stats"]], [916, 122])

    def test_adaptive_cb_falls_after_stagnation_and_rises_after_progress(self):
        # Replays the rule from the log of each flip, as the test of the noise above does.
        for max_flips, limit, start in ((6000, 150, None), (400, 20, 6.0)):  # 3,602 clauses // 24, then max_flips // 20
            with self.subTest(max_flips=max_flips):
                events = []
                _solution, stats = walksat(
                    long_clause_formula(),
                    return_stats=True,
                    event_callback=events.append,
                    options={
                        "selection_mode": "probsat", "random_seed": 6, "max_tries": 3, "max_flips": max_flips, "cb": start, "adaptive_cb": True,
                        "mode": "debug", "verbose_limit": 10**6, "progress_interval": 1,
                    },
                )
                start = start or 5.4
                self.assertEqual((stats["cb"], stats["stagnation_limit"], stats["adaptive_cb"]), (start, limit, True))
                # 0 is 4 times the start value, 1 is a quarter of it, in 20 equal steps of the exponent.
                randomness, reference, waited, descending, flips, seen = 0.5, None, 0, True, 0, []
                cb = start
                for message in (event.message for event in events):
                    first = re.search(r"try \d+: random assignment with (\d+) unsatisfied", message)
                    if first:
                        randomness, reference, waited, descending = 0.5, int(first[1]), 0, True
                        cb = start
                    choice = re.search(r"probsat flip .* break=(\d+) weight=(\S+) of", message)
                    if choice:  # the search uses the weights of this cb, not only reports it
                        self.assertEqual(choice[2], f"{cb ** -int(choice[1]):.4g}", f"flip {flips + 1}")
                    flip = re.search(r"progress: .* unsatisfied=(\d+), .* cb=([\d.e-]+),", message)
                    if flip is None or flips == stats["flips"]:  # the last line repeats the last flip
                        continue
                    flips += 1
                    waited += 1
                    unsatisfied = int(flip[1])
                    if unsatisfied < reference:
                        reference, waited = unsatisfied, 0
                        if not descending:
                            randomness -= randomness * 0.02
                    elif waited == limit:
                        randomness += (1 - randomness) * 0.04
                        reference, waited, descending = unsatisfied, 0, False
                    cb = start * 4 ** (1 - round(randomness * 20) / 10)
                    self.assertEqual(flip[2], f"{cb:.3g}", f"flip {flips}")
                    seen.append(cb)
                self.assertEqual(flips, 3 * max_flips)
                self.assertAlmostEqual(stats["final_cb"], cb)
                self.assertLess(min(seen), start)
                self.assertTrue(any(after > before for before, after in zip(seen, seen[1:])))

    def test_adaptive_cb_logs_its_changes(self):
        events = []
        options = {"selection_mode": "probsat", "random_seed": 6, "max_tries": 1, "max_flips": 3000, "adaptive_cb": True, "mode": "debug", "verbose_limit": 10**6}
        walksat(long_clause_formula(), event_callback=events.append, options=options)
        changes = [event.message.split("adaptive cb ")[1] for event in events if "adaptive cb " in event.message]
        self.assertEqual(changes[0], "increased to 6.2 after progress")  # 5.4 * 4 ** 0.1
        self.assertIn("reduced to 5.4 after stagnation", changes)
        # Most steps of the rule stay on the same weight table: they change nothing, so the log leaves them out.
        values = [re.search(r"to ([\d.]+) after", change)[1] for change in changes]
        self.assertTrue(all(a != b for a, b in zip(values, values[1:])))

    def test_the_first_log_line_shows_the_stagnation_limit_only_when_cb_adapts(self):
        for mode, adaptive, expected in (
            ("probsat", True, "cb=5.4, adaptive_cb=on, stagnation_limit=5"),
            ("probsat", False, "cb=5.4321, adaptive_cb=off"),  # not rounded
            ("walksat", False, "adaptive_noise=on, stagnation_limit=5"),
        ):
            with self.subTest(mode=mode, adaptive=adaptive):
                events = []
                options = {"selection_mode": mode, "random_seed": 6, "max_tries": 1, "max_flips": 100, "cb": None if adaptive else 5.4321, "adaptive_cb": adaptive, "mode": "periodic"}
                walksat(long_clause_formula(), event_callback=events.append, options=options)
                self.assertTrue(events[0].message.endswith(expected), events[0].message)

    def test_each_try_starts_again_from_the_configured_cb(self):
        # Nothing is progress there: one step down every 2 flips, 20 in each try of 41 flips.
        options = {"selection_mode": "probsat", "random_seed": 4, "max_flips": 41, "cb": 8, "adaptive_cb": True}
        finals = [walksat(constant_formula(), return_stats=True, options={**options, "max_tries": tries})[1]["final_cb"] for tries in (1, 2)]
        randomness = 1 - 0.5 * 0.96**20
        self.assertAlmostEqual(finals[0], 8 * 4 ** (1 - round(randomness * 20) / 10))
        self.assertEqual(finals[0], finals[1])

    def test_adaptive_cb_never_prefers_the_flips_that_break_most(self):
        # Below 1, cb ** -break would grow with break. The published 3.0 of 4-literal clauses, divided by 4, is 0.75.
        options = {"selection_mode": "probsat", "random_seed": 4, "max_tries": 1, "max_flips": 1000, "adaptive_cb": True}
        self.assertEqual(walksat(constant_formula(), return_stats=True, options=options)[1]["final_cb"], 1.0)
        _solution, stats = walksat(constant_formula(), return_stats=True, options={**options, "cb": 0.5})  # a cb that the user set there stays
        self.assertEqual((stats["cb"], stats["final_cb"]), (0.5, 0.5))

    def test_the_greediest_adaptive_weights_stay_above_0(self):
        # With only zeros, ProbSAT would always flip the first literal. 40 ** -b is 0.0 from b = 202 on.
        cb, weights = adaptive_cb_table(0.0, 7, 1000, 10.0)
        self.assertEqual(cb, 40.0)
        self.assertGreater(min(weights), 0)
        self.assertEqual(weights[:3], [1.0, 40.0**-1, 40.0**-2])

    def test_adaptive_cb_makes_a_table_only_when_it_is_needed(self):
        # A table has one weight for each clause of the busiest variable, so 21 of them can take hundreds of MB.
        with mock.patch("solvers.walksat.adaptive_cb_table", wraps=adaptive_cb_table) as make:
            options = {"selection_mode": "probsat", "random_seed": 4, "max_tries": 3, "max_flips": 41, "adaptive_cb": True}
            walksat(constant_formula(), options=options)
        steps = [round(call.args[0] * 20) for call in make.call_args_list]
        self.assertEqual(steps, [10, 11, 12, 13, 14, 15, 16])

    def test_adaptive_cb_does_nothing_for_clauses_of_at_most_3_literals(self):
        options = {"selection_mode": "probsat", "random_seed": 6, "max_tries": 2, "max_flips": 1500}
        runs = [walksat(adaptive_formula(), return_stats=True, options={**options, "adaptive_cb": on})[1] for on in (True, False)]
        for stats in runs:
            stats.pop("elapsed")
            self.assertEqual((stats["adaptive_cb"], stats["final_cb"]), (False, 2.06))
        self.assertEqual(*runs)

    def test_cancellation_and_timeout_statuses(self):
        cancelled = RunToken()
        cancelled.cancel()
        self.assertEqual(walksat([[1]], return_stats=True, cancel_token=cancelled)[1]["status"], "CANCELLED")
        timed_out = RunToken(timeout_seconds=0)
        self.assertEqual(walksat([[1]], return_stats=True, cancel_token=timed_out)[1]["status"], "TIMEOUT")

    def test_stop_between_tries_keeps_the_best_assignment_of_earlier_tries(self):
        # [1] and [-1] make it UNSAT, so no try ends the run with a model.
        rng = random.Random(5)
        formula = [[1], [-1]] + [[v * rng.choice((-1, 1)) for v in rng.sample(range(2, 16), 3)] for _ in range(60)]
        for mode in ("walksat", "probsat"):
            with self.subTest(mode=mode):
                # Fewer flips than CHECK_EVERY: try 1 runs whole, and the next
                # stop check is the one at the start of try 2.
                options = {"random_seed": 3, "selection_mode": mode, "max_flips": 40, "mode": "debug"}
                _, one_try = walksat(formula, return_stats=True, logging_options={**options, "max_tries": 1})

                token = RunToken()

                def skip_during_try_one(event, token=token):
                    if "try 1:" in event.message:
                        token.skip()

                _, stopped = walksat(
                    formula,
                    return_stats=True,
                    cancel_token=token,
                    event_callback=skip_during_try_one,
                    logging_options={**options, "max_tries": 5},
                )
                self.assertEqual(stopped["status"], "SKIPPED")
                self.assertEqual(stopped["tries"], 1)
                self.assertIsNotNone(one_try["best_assignment"])
                self.assertEqual(stopped["best_assignment"], one_try["best_assignment"])
                self.assertTrue(one_try["hard_clause_hits"])
                self.assertEqual(stopped["hard_clause_hits"], one_try["hard_clause_hits"])

    def test_stop_before_the_first_try_reports_no_best_assignment(self):
        token = RunToken()

        def skip_before_try_one(event):
            if "WalkSAT options" in event.message:
                token.skip()

        _, stats = walksat(
            [[1], [-1], [1, 2]],
            return_stats=True,
            cancel_token=token,
            event_callback=skip_before_try_one,
            logging_options={"random_seed": 3, "mode": "periodic"},
        )
        self.assertEqual(stats["status"], "SKIPPED")
        self.assertEqual(stats["tries"], 0)
        self.assertIsNone(stats["best_assignment"])
        self.assertEqual(stats["hard_clause_hits"], {})

    def test_timeout_stops_a_long_search(self):
        token = RunToken(timeout_seconds=0.2)
        _solution, stats = walksat([[1], [-1]], return_stats=True, cancel_token=token, logging_options={"max_tries": 10**6, "max_flips": 10**6})
        self.assertEqual(stats["status"], "TIMEOUT")
        self.assertLess(stats["elapsed"], 2)


class RegistryTests(unittest.TestCase):
    def test_run_solver_maps_walksat_options(self):
        result = run_solver([[1], [-1]], "walksat", {"random_seed": 9, "max_tries": 2, "max_flips": 3, "noise": 0.25, "adaptive_noise": True})
        self.assertEqual(result.status, "UNKNOWN")
        self.assertEqual(result.stats["tries"], 2)
        self.assertEqual(result.stats["flips"], 6)
        self.assertEqual(result.stats["selection_mode"], "walksat")
        self.assertTrue(result.stats["adaptive_noise"])
        self.assertNotIn("best_assignment", result.stats)
        self.assertNotIn("hard_clause_hits", result.stats)

    def test_run_solver_maps_probsat_options(self):
        result = run_solver([[1], [-1]], "ProbSAT", {"random_seed": 11, "max_tries": 4, "max_flips": 5, "cb": 3})
        self.assertEqual(result.solver, "probsat")
        self.assertEqual(result.stats["flips"], 20)
        self.assertEqual(result.stats["selection_mode"], "probsat")
        self.assertEqual(result.stats["cb"], 3)

    def test_only_probsat_selects_probsat(self):
        # Old spellings ("prob_sat", "probabilistic") had no sender; they now mean WalkSAT.
        for value, expected in (("probsat", "probsat"), ("prob_sat", "walksat"), ("probabilistic", "walksat"), (None, "walksat")):
            with self.subTest(value=value):
                _, stats = walksat([[1, 2]], return_stats=True, logging_options={"selection_mode": value})
                self.assertEqual(stats["selection_mode"], expected)

    def test_defaults_follow_the_measurements(self):
        # #969: docs/guide/performance.md, "The defaults of local search".
        budget = {"max_tries": 5, "max_flips": 1_000_000}
        walksat_defaults, probsat_defaults = (get_solver(name).default_options() for name in ("walksat", "probsat"))
        self.assertLessEqual({**budget, "noise": 0.567, "adaptive_noise": True}.items(), walksat_defaults.items())
        self.assertLessEqual({**budget, "cb": None}.items(), probsat_defaults.items())
        # #970: off, because Sudoku 25x25 loses more than 5% of its solved runs. The function called alone agrees.
        self.assertIs(probsat_defaults["adaptive_cb"], False)
        _solution, stats = walksat(long_clause_formula(), return_stats=True, options={"selection_mode": "probsat", "max_tries": 1, "max_flips": 1})
        self.assertIs(stats["adaptive_cb"], False)

    def test_walksat_called_without_options_runs_with_the_defaults_of_the_form(self):
        # A third of a million unit clauses on one variable: the stagnation limit is then a twentieth of max_flips.
        _solution, stats = walksat([[1], [-1]] * 170_000 + [[]], return_stats=True)
        self.assertEqual(stats["stagnation_limit"], 50_000)
        self.assertTrue(stats["adaptive_noise"])
        tries = []
        walksat([[1], [-1]], event_callback=lambda event: tries.append(event.message), options={"max_flips": 1, "mode": "debug"})
        self.assertEqual(sum(": random assignment" in message for message in tries), 5)

    def test_run_solver_rejects_invalid_options(self):
        with self.assertRaises(ValueError):
            run_solver([[1]], "walksat", {"noise": 1.5})
        with self.assertRaises(ValueError):
            run_solver([[1]], "probsat", {"noise": 0.3})  # ProbSAT has no noise


if __name__ == "__main__":
    unittest.main()
