"""The option and log helpers the three solvers share (solvers/formula.py)."""

import random
import unittest

from sat_core.runtime import EVENT_LOG
from solvers.cdcl import cdcl
from solvers.dpll import dpll
from solvers.walksat import walksat
from solvers.formula import (
    DebugLog,
    flag,
    log_settings,
    make_rng,
    occurrence_lists,
    positive_int,
    solver_result,
)




def _pigeons(pigeons, holes):
    """Each pigeon in a hole, no two in one hole: UNSAT when pigeons > holes."""

    def var(pigeon, hole):
        return holes * pigeon + hole + 1

    clauses = [[var(pigeon, hole) for hole in range(holes)] for pigeon in range(pigeons)]
    for hole in range(holes):
        for first in range(pigeons):
            clauses += [[-var(first, hole), -var(second, hole)] for second in range(first + 1, pigeons)]
    return clauses


# Five pigeons, four holes: enough conflicts for CDCL to restart and for DPLL to backtrack.
PIGEONS = _pigeons(5, 4)
# A satisfiable formula for local search.
FORMULA = [[1, 2, 3], [-1, -2], [-1, -3], [-2, -3], [1, -4], [2, 4], [-3, 4, 5], [-5, 1]]

SOLVERS = (
    ("cdcl", cdcl, PIGEONS, {"branching": "Random", "random_seed": 3, "restart_strategy": "fixed", "restart_interval": 1}),
    ("dpll", dpll, PIGEONS, {"mode": "periodic", "progress_interval": 1}),
    ("walksat", walksat, FORMULA, {"random_seed": 5, "max_tries": 2, "max_flips": 50}),
    ("probsat", walksat, FORMULA, {"random_seed": 5, "max_tries": 2, "max_flips": 50, "selection_mode": "probsat"}),
)


def _without_time(result):
    model, stats = result
    return model, {key: value for key, value in stats.items() if key != "elapsed"}


class OptionsKeywordTests(unittest.TestCase):
    """The solvers take options= (A25); the old name logging_options= still works."""

    def test_options_and_the_old_name_give_the_same_run(self):
        for name, solver, clauses, options in SOLVERS:
            with self.subTest(solver=name):
                new_events, old_events = [], []
                new = solver(clauses, return_stats=True, event_callback=new_events.append, options=dict(options))
                old = solver(clauses, return_stats=True, event_callback=old_events.append, logging_options=dict(options))
                self.assertEqual(_without_time(new), _without_time(old))
                self.assertEqual(len(new_events), len(old_events))

    def test_options_are_read(self):
        # Without its options, CDCL would branch by VSIDS and restart by Luby: the counts would differ.
        _model, stats = cdcl(PIGEONS, return_stats=True, options=dict(SOLVERS[0][3]))
        self.assertGreater(stats["conflicts"], 0)
        self.assertGreater(stats["restarts"], 0)
        _model, default = cdcl(PIGEONS, return_stats=True)
        self.assertNotEqual((stats["restarts"], stats["decisions"]), (default["restarts"], default["decisions"]))
        # On an UNSAT formula the default WalkSAT budget is 10 x 100,000 flips: one try of one flip shows the options.
        _model, stats = walksat([[1], [-1]], return_stats=True, options={"random_seed": 5, "max_tries": 1, "max_flips": 1})
        self.assertEqual(stats["flips"], 1)

    def test_both_names_at_once_are_refused(self):
        for name, solver, clauses, options in SOLVERS:
            with self.subTest(solver=name), self.assertRaises(TypeError):
                solver(clauses, options=dict(options), logging_options=dict(options))


class OptionParsingTests(unittest.TestCase):
    def test_positive_int_clamps_and_falls_back(self):
        self.assertEqual(positive_int("5", 9), 5)
        self.assertEqual(positive_int(2.9, 9), 2)
        self.assertEqual(positive_int(0, 9), 1)
        self.assertEqual(positive_int(-3, 9), 1)
        self.assertEqual(positive_int(None, 9), 9)
        self.assertEqual(positive_int("many", 9), 9)

    def test_flag_accepts_the_known_spellings(self):
        for yes in (True, 1, "1", "TRUE", " yes ", "on", "enabled"):
            self.assertIs(flag(yes, False), True, yes)
        for no in (False, 0, "0", "false", "no", "off", "", "disabled", "maybe"):
            self.assertIs(flag(no, True), False, no)
        self.assertIs(flag(None, True), True)
        self.assertIs(flag(None, False), False)

    def test_make_rng_is_seeded_only_when_given_a_seed(self):
        self.assertEqual(make_rng(3).random(), random.Random(3).random())
        self.assertEqual(make_rng("abc").random(), random.Random("abc").random())
        self.assertIsInstance(make_rng(None), random.Random)
        self.assertIsInstance(make_rng(""), random.Random)
        # Zero is a real seed, not "no seed".
        self.assertEqual(make_rng(0).random(), random.Random(0).random())


class LogSettingsTests(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(log_settings({}, 100), ("normal", 100, 120))

    def test_values_and_clamping(self):
        options = {"mode": "debug", "progress_interval": "7", "verbose_limit": 0}
        self.assertEqual(log_settings(options, 100), ("debug", 7, 1))

    def test_unknown_mode_is_normal(self):
        self.assertEqual(log_settings({"mode": "loud"}, 10)[0], "normal")


class DebugLogTests(unittest.TestCase):
    def collect(self, mode, limit):
        events = []
        return events, DebugLog("CDCL", mode, limit, events.append)

    def test_debug_mode_emits_prefixed_log_events_up_to_the_limit(self):
        events, log = self.collect("debug", 2)
        for text in ("a", "b", "c"):
            log(text)
        self.assertEqual([e.type for e in events], [EVENT_LOG, EVENT_LOG])
        self.assertEqual([e.message for e in events], ["      CDCL debug: a", "      CDCL debug: b"])
        self.assertEqual(log.emitted, 2)

    def test_other_modes_emit_nothing(self):
        for mode in ("normal", "periodic"):
            events, log = self.collect(mode, 5)
            log("a")
            self.assertEqual(events, [], mode)
            self.assertEqual(log.emitted, 0)

    def test_no_callback_is_fine(self):
        DebugLog("DPLL", "debug", 3, None)("a")


class SolverResultTests(unittest.TestCase):
    def test_shape_follows_return_stats(self):
        stats = {"status": "SAT"}
        self.assertEqual(solver_result({1: True}, stats, False), {1: True})
        self.assertEqual(solver_result({1: True}, stats, True), ({1: True}, stats))
        self.assertIsNone(solver_result(None, stats, False))


class OccurrenceListsTests(unittest.TestCase):
    def test_lists_are_indexed_by_offset_plus_literal(self):
        formula = [[1, -2], [2, 3], [-1, -2, 3]]
        occurs = occurrence_lists(formula, 3)
        self.assertEqual(len(occurs), 7)
        # Position max_var + lit holds the indices of the clauses with lit.
        self.assertEqual(occurs[3 + 1], [0])
        self.assertEqual(occurs[3 - 1], [2])
        self.assertEqual(occurs[3 - 2], [0, 2])
        self.assertEqual(occurs[3 + 2], [1])
        self.assertEqual(occurs[3 + 3], [1, 2])
        self.assertEqual(occurs[3 - 3], [])
        # Position max_var itself (literal 0) is never used.
        self.assertEqual(occurs[3], [])

    def test_max_var_above_the_largest_variable_gives_empty_lists(self):
        occurs = occurrence_lists([[1]], 4)
        self.assertEqual(len(occurs), 9)
        self.assertEqual(occurs[4 + 1], [0])
        self.assertEqual(sum(len(lst) for lst in occurs), 1)

    def test_no_clauses(self):
        self.assertEqual(occurrence_lists([], 0), [[]])


if __name__ == "__main__":
    unittest.main()
