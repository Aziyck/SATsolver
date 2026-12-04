"""The option and log helpers the three solvers share (solvers/formula.py)."""

import random
import unittest

from sat_core.runtime import EVENT_LOG
from solvers.formula import (
    DebugLog,
    flag,
    log_settings,
    make_rng,
    occurrence_lists,
    positive_int,
    solver_result,
)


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


if __name__ == "__main__":
    unittest.main()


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
