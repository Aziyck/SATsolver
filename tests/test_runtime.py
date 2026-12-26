import contextlib
import dataclasses
import gc
import itertools
import os
import re
import subprocess
import sys
import time
import unittest
from multiprocessing import get_context
from unittest import mock

from child_process_spy import replace_child_program
from problems import build_problem
from sat_core.runtime import EVENT_LOG, EVENT_PROGRESS, RunEvent, RunToken
from sat_core import solver_registry
from sat_core.solver_registry import all_solvers, get_solver, options_summary, run_solver
from sat_core.verify import check_assignment
from solvers.cdcl import Clause, cdcl
from solvers.dpll import dpll


@contextlib.contextmanager
def failing_solver(key):
    """Temporarily replace a solver by one that raises, to test the ERROR path."""

    def boom(*_args, **_kwargs):
        raise RecursionError("maximum recursion depth exceeded")

    broken = dataclasses.replace(get_solver(key), runner=boom)
    with mock.patch.dict(solver_registry._SOLVERS, {key: broken}):
        yield


def log_messages(events):
    return [event.message for event in events if event.type == EVENT_LOG]


# The solver runner (docs/plans/done/pypy-solver-runner.md): with this setting every
# run happens in a child process of that interpreter. The tests use their own
# interpreter, so no PyPy is needed.
IN_CHILD = {"WIZSAT_SOLVER_PYTHON": sys.executable}


@contextlib.contextmanager
def setting_unset():
    with mock.patch.dict(os.environ):
        os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
        yield


class InChildProcess:
    """Runs a test class again with the setting on (RUNNER-2)."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, IN_CHILD)
        patcher.start()
        self.addCleanup(patcher.stop)


class RunTokenTests(unittest.TestCase):
    def test_run_event_serializes(self):
        data = RunEvent(EVENT_PROGRESS, "halfway", current=1, total=2).as_dict()

        self.assertEqual(data["type"], EVENT_PROGRESS)
        self.assertEqual(data["message"], "halfway")
        self.assertEqual((data["current"], data["total"]), (1, 2))
        self.assertIn("created_at", data)

    def test_child_token_sees_parent_cancel_and_skip(self):
        parent = RunToken()
        child = RunToken(timeout_seconds=60, parent=parent)
        self.assertFalse(child.is_cancelled())

        parent.skip()
        self.assertTrue(child.skip_requested())
        self.assertFalse(child.is_cancelled())
        parent.cancel()
        self.assertTrue(child.is_cancelled())

    def test_a_skip_is_for_the_cases_that_started_before_it(self):
        # #850: the skip flag did not say when the user pressed Skip.
        job = RunToken()
        job.skip()
        running = job.for_case()
        run = RunToken(timeout_seconds=60, parent=running)
        self.assertFalse(running.skip_requested())

        job.skip()
        started_later = job.for_case()

        self.assertTrue(running.skip_requested())
        self.assertTrue(run.skip_requested())
        # A run that starts after the press is skipped too: its case ran at the press.
        self.assertTrue(RunToken(timeout_seconds=60, parent=running).skip_requested())
        self.assertFalse(started_later.skip_requested())
        self.assertFalse(RunToken(timeout_seconds=60, parent=started_later).skip_requested())

    def test_a_case_sees_the_cancel_and_the_deadline_of_the_job(self):
        job = RunToken()
        case = job.for_case()
        self.assertFalse(case.is_cancelled())
        job.cancel()
        self.assertTrue(case.is_cancelled())
        self.assertTrue(RunToken(timeout_seconds=0).for_case().timed_out())

    def test_every_process_reads_the_same_clock(self):
        # Skip compares the time of the press, from the server, with the start of a case in a pool worker.
        with get_context("spawn").Pool(1) as pool:
            for _ in range(20):
                before = time.perf_counter()
                other = pool.apply(time.perf_counter)
                self.assertLessEqual(before, other)
                self.assertLessEqual(other, time.perf_counter())

    def test_zero_timeout_expires_immediately(self):
        self.assertTrue(RunToken(timeout_seconds=0).timed_out())


class RunSolverTests(unittest.TestCase):
    def test_registry_lists_four_solvers(self):
        self.assertEqual([spec.key for spec in all_solvers()], ["cdcl", "dpll", "walksat", "probsat"])
        self.assertEqual(get_solver("CDCL").key, "cdcl")
        self.assertEqual(get_solver("Prob SAT").key, "probsat")
        with self.assertRaises(ValueError):
            get_solver("minisat")

    def test_every_solver_finds_a_model(self):
        formula = [[1, 2], [-1, 2], [-2, 3]]
        for spec in all_solvers():
            with self.subTest(solver=spec.key):
                result = run_solver(formula, spec.key, {"random_seed": 1} if spec.key != "dpll" else None)
                self.assertEqual(result.status, "SAT")
                self.assertTrue(result.solution[2] and result.solution[3])

    def test_complete_solvers_prove_unsat(self):
        for key in ("cdcl", "dpll"):
            with self.subTest(solver=key):
                self.assertEqual(run_solver([[1, 2], [1, -2], [-1, 2], [-1, -2]], key).status, "UNSAT")

    def test_cancel_before_start(self):
        for key in ("cdcl", "dpll", "walksat"):
            token = RunToken()
            token.cancel()
            with self.subTest(solver=key):
                self.assertEqual(run_solver([[1]], key, cancel_token=token).status, "CANCELLED")

    def test_timeout_before_start(self):
        events = []
        result = run_solver([[1]], "cdcl", timeout=0, event_callback=events.append)

        self.assertEqual(result.status, "TIMEOUT")
        self.assertTrue(any("timed out" in message for message in log_messages(events)))

    def test_skip_before_start(self):
        token = RunToken()
        token.skip()

        self.assertEqual(run_solver([[1]], "cdcl", cancel_token=token).status, "SKIPPED")

    def test_normal_logging_reports_start_finish_and_stats(self):
        events = []
        run_solver([[1]], "cdcl", event_callback=events.append)
        messages = log_messages(events)

        self.assertTrue(any("Solving with CDCL" in message for message in messages))
        self.assertTrue(any("CDCL finished: SAT" in message for message in messages))
        self.assertTrue(any("CDCL stats" in message for message in messages))

    def test_periodic_and_debug_logging(self):
        events = []
        run_solver([[1, 2], [-1, 2]], "cdcl", log_level="periodic", progress_interval=1, event_callback=events.append)
        self.assertTrue(any("CDCL progress" in message for message in log_messages(events)))

        events = []
        run_solver([[1, 2], [-1, 2]], "dpll", log_level="debug", progress_interval=1, event_callback=events.append)
        self.assertTrue(any("DPLL debug" in message for message in log_messages(events)))

        with self.assertRaises(ValueError):
            run_solver([[1]], "cdcl", log_level="chatty")

    def test_solver_exceptions_become_error_status(self):
        with failing_solver("dpll"):
            result = run_solver([[1, 2]], "dpll")

        self.assertEqual(result.status, "ERROR")
        self.assertIn("recursion limit", result.error)

    def test_dpll_has_no_recursion_limit(self):
        # 1,500 independent 2-clauses need 1,500 nested decisions; the old
        # recursive DPLL failed here, the iterative one does not.
        clauses = [[2 * i + 1, 2 * i + 2] for i in range(1500)]

        result = run_solver(clauses, "dpll")

        self.assertEqual(result.status, "SAT")
        self.assertEqual(result.stats["max_depth"], 1500)
        self.assertEqual(run_solver(clauses, "cdcl").status, "SAT")

    def test_cdcl_options_are_applied(self):
        formula = [[1, 2], [-1, 2], [1, -2]]
        for branching in ("vsids", "frequent", "moms", "dlis", "random"):
            with self.subTest(branching=branching):
                result = run_solver(formula, "cdcl", {"branching": branching, "random_seed": 3})
                self.assertEqual(result.status, "SAT")

        spec = get_solver("cdcl")
        options = spec.parse_options({"branching": "moms", "restarts": False, "restart_interval": 5})
        self.assertEqual(options_summary(spec, options), "branching=MOMS; restarts=off")
        self.assertEqual(options_summary(spec, spec.default_options()), "defaults")

    def test_public_stats_are_small_scalars(self):
        result = run_solver([[1, 2], [-1, 2]], "walksat", {"random_seed": 2})

        self.assertTrue(all(isinstance(value, (int, float, str, bool, type(None))) for value in result.stats.values()))


class SparseNumberingTests(unittest.TestCase):
    """The cost of a run follows the number of variables, not the largest variable number (audit A2)."""

    # Wall-clock time a run may spend before the solver starts.
    START_UP_SECONDS = 0.0

    def test_one_huge_variable_number_is_solved_at_once(self):
        formula = [[10_000_000], [-5]]
        for spec in all_solvers():
            with self.subTest(solver=spec.key):
                events = []
                started = time.perf_counter()
                result = run_solver(formula, spec.key, event_callback=events.append)
                elapsed = time.perf_counter() - started
                self.assertEqual(result.status, "SAT")
                self.assertEqual(result.solution, {5: False, 10_000_000: True})
                self.assertLess(elapsed, 1.0 + self.START_UP_SECONDS)
                # Every solver renumbers by itself and logs the original numbers.
                self.assertFalse(any("renumbered" in message for message in log_messages(events)))

    def test_renumbered_formulas_keep_every_outcome(self):
        big = 10_000_000
        for key in ("cdcl", "dpll"):
            with self.subTest(solver=key):
                self.assertEqual(run_solver([[big], [-big]], key).status, "UNSAT")
                self.assertEqual(run_solver([[big, 7], [-big, 7], [big, -7], [-big, -7]], key).status, "UNSAT")
                self.assertEqual(run_solver([[big], [-5]], key, timeout=0).status, "TIMEOUT")
                # A variable that only appears in a tautology still gets a value.
                self.assertEqual(sorted(run_solver([[big, -big], [-5]], key).solution), [5, big])

    def test_far_apart_numbers_give_the_same_search_as_compact_ones(self):
        compact = build_problem("random_3sat", {"variables": 50, "ratio": 4.26, "mode": "random", "seed": 1}).clauses
        # Same order of the variables, largest number 2,501,050.
        spread = [[lit * 50_021 for lit in clause] for clause in compact]
        seeded = {"branching": "random", "phase": "random", "random_seed": 3}
        runs = [("cdcl", None), ("cdcl", seeded), ("cdcl", {"branching": "moms"}), ("cdcl", {"branching": "dlis"}), ("dpll", None)]
        runs += [(key, {"random_seed": 5}) for key in ("walksat", "probsat")]
        for solver, options in runs:
            with self.subTest(solver=solver, options=options):
                near = run_solver(compact, solver, options)
                far = run_solver(spread, solver, options)
                self.assertEqual(far.status, near.status)
                for key in ("decisions", "conflicts", "propagations", "flips"):
                    self.assertEqual(far.stats.get(key), near.stats.get(key), key)
                if near.solution is not None:
                    self.assertEqual(far.solution, {var * 50_021: value for var, value in near.solution.items()})
                    self.assertTrue(check_assignment(spread, far.solution))

    def test_direct_callers_solve_a_sparse_formula_at_once(self):
        # cdcl() and dpll() renumber by themselves (#108): no threshold, no help from run_solver.
        for name, solve in (("cdcl", cdcl), ("dpll", dpll)):
            with self.subTest(solver=name):
                started = time.perf_counter()
                solution = solve([[999_999], [-5]])
                elapsed = time.perf_counter() - started
                self.assertEqual(solution, {5: False, 999_999: True})
                self.assertLess(elapsed, 0.2)

    def test_debug_lines_show_the_original_numbers(self):
        # The solvers work on 1..n but translate each number back for the log.
        formula = [[90_909, 70_007], [-90_909, 70_007], [-70_007, -5], [5, 31, 90_909]]
        for key in ("cdcl", "dpll"):
            with self.subTest(solver=key):
                events = []
                result = run_solver(formula, key, log_level="debug", event_callback=events.append)
                self.assertEqual(result.status, "SAT")
                debug = " ".join(message for message in log_messages(events) if " debug: " in message)
                # Variable numbers follow "forces", "variable", "try", "values of" or a level's colon.
                named = {abs(int(number)) for number in re.findall(r"(?:forces |: |variable |try |values of )(-?\d+)\b", debug)}
                self.assertTrue(named)
                self.assertLessEqual(named, {90_909, 70_007, 5, 31})
                self.assertFalse(any("renumbered" in message for message in log_messages(events)))


def tracked_ids():
    """Ids of the objects the cyclic collector scans: gc.get_objects() leaves frozen ones out."""

    return {id(obj) for obj in gc.get_objects()}


class CollectorToken(RunToken):
    """Looks at the collector each time a solver asks whether to stop."""

    def __init__(self, clauses=(), stop_when_off=False):
        super().__init__()
        self.formula = {frozenset(clause) for clause in clauses}
        self.stop_when_off = stop_when_off
        self.enabled = []
        self.scanned = 0

    def is_cancelled(self):
        self.enabled.append(gc.isenabled())
        # How many input clauses, and copies the solver made of them, the collector scans now; the last look is in the search.
        self.scanned = sum(
            1
            for obj in gc.get_objects()
            if (type(obj) is Clause and not obj.learnt)
            or (type(obj) is list and len(obj) == 3 and all(type(lit) is int for lit in obj) and frozenset(obj) in self.formula)
        )
        return self.stop_when_off and not gc.isenabled()


@unittest.skipUnless(hasattr(gc, "freeze"), "gc.freeze is CPython's")
class FrozenFormulaTests(unittest.TestCase):
    """The collector does not rescan the formula while a solver runs (F13)."""

    @contextlib.contextmanager
    def solver_that_looks(self, key, then_raise=False):
        """Replace a solver by one that records whether the clauses it was given are scanned."""

        seen = {}

        def look(clauses, *_args, **_kwargs):
            scanned = tracked_ids()
            seen["scanned"] = [clause for clause in clauses if id(clause) in scanned]
            seen["clauses"] = len(clauses)
            if then_raise:
                raise ValueError("broken")
            return None, {}

        with setting_unset(), mock.patch.dict(solver_registry._SOLVERS, {key: dataclasses.replace(get_solver(key), runner=look)}):
            yield seen

    def test_the_clauses_are_frozen_during_the_run_and_unfrozen_after(self):
        formula = [[1, 2], [-1, 2], [1, -2]]
        with self.solver_that_looks("cdcl") as seen:
            run_solver(formula, "cdcl")

        self.assertEqual(seen["clauses"], 3)
        self.assertEqual(seen["scanned"], [])
        self.assertEqual(gc.get_freeze_count(), 0)
        self.assertTrue(all(id(clause) in tracked_ids() for clause in formula))

    def test_a_solver_that_raises_leaves_nothing_frozen(self):
        with self.solver_that_looks("dpll", then_raise=True) as seen:
            result = run_solver([[1, 2]], "dpll")

        self.assertEqual(result.status, "ERROR")
        self.assertEqual(seen["scanned"], [])
        self.assertEqual(gc.get_freeze_count(), 0)
        self.assertTrue(gc.isenabled())

    def test_a_freeze_made_by_the_caller_is_left_in_place(self):
        kept = [[1, 2]]
        gc.freeze()
        self.addCleanup(gc.unfreeze)

        with self.solver_that_looks("cdcl"):
            run_solver([[1, 2], [-1, 2]], "cdcl")

        # Frozen objects that die are still freed, so the count may drop; the caller's own stay frozen.
        self.assertGreater(gc.get_freeze_count(), 0)
        self.assertNotIn(id(kept[0]), tracked_ids())

    # Three literals in every clause, and a search long enough to ask the token.
    SEARCHES = {
        "cdcl": {"variables": 150, "ratio": 4.26, "mode": "random", "seed": 3},
        "dpll": {"variables": 100, "ratio": 4.26, "mode": "random", "seed": 1},
        "walksat": {"variables": 150, "ratio": 4.26, "mode": "random", "seed": 3},
        "probsat": {"variables": 150, "ratio": 4.26, "mode": "random", "seed": 3},
    }

    def test_the_collector_is_off_during_the_setup_and_skips_the_solver_s_copy_in_the_search(self):
        # F14: a new solver that never calls search_starts() fails here.
        self.assertEqual(set(self.SEARCHES), {spec.key for spec in all_solvers()})
        for key, params in self.SEARCHES.items():
            with self.subTest(solver=key), setting_unset():
                clauses = build_problem("random_3sat", params).clauses
                token = CollectorToken(clauses)
                run_solver(clauses, key, cancel_token=token)

                # run_solver asks once before the solver starts, then the setup, then the search.
                self.assertEqual([on for on, _ in itertools.groupby(token.enabled)], [True, False, True])
                # A whole copy is hundreds of clauses; a scratch list of WalkSAT can equal one by chance.
                self.assertLess(token.scanned, 10)
                self.assertTrue(gc.isenabled())
                self.assertEqual(gc.get_freeze_count(), 0)

    def test_a_stop_during_the_setup_turns_the_collector_on_again(self):
        for key in self.SEARCHES:
            with self.subTest(solver=key), setting_unset():
                result = run_solver([[1, 2], [-1, 2]], key, cancel_token=CollectorToken(stop_when_off=True))

                self.assertEqual(result.status, "CANCELLED")
                self.assertTrue(gc.isenabled())
                self.assertEqual(gc.get_freeze_count(), 0)

    def test_a_collector_the_caller_turned_off_stays_off(self):
        gc.disable()
        self.addCleanup(gc.enable)
        token = CollectorToken()

        with setting_unset():
            run_solver([[1, 2], [-1, 2]], "walksat", cancel_token=token)
        cdcl([[1, 2], [-1, 2]])

        self.assertEqual(set(token.enabled), {False})
        self.assertFalse(gc.isenabled())

    def test_the_child_freezes_its_clauses_as_well(self):
        replace_child_program(self, script=FREEZE_REPORTING_CHILD)

        with mock.patch.dict(os.environ, IN_CHILD):
            result = run_solver([[1, 2], [-1, 2]], "dpll")

        self.assertEqual(result.error, "DPLL failed: RuntimeError: scanned clauses: 0 of 2")


# The child's own program, with DPLL replaced by one that reports how many of its clauses the collector scans.
FREEZE_REPORTING_CHILD = (
    "import dataclasses, gc, sys\n"
    "from sat_core import solver_process, solver_registry\n"
    "def report(clauses, *args, **kwargs):\n"
    "    scanned = {id(obj) for obj in gc.get_objects()}\n"
    "    count = sum(id(clause) in scanned for clause in clauses)\n"
    "    raise RuntimeError(f'scanned clauses: {count} of {len(clauses)}')\n"
    "spec = solver_registry.get_solver('dpll')\n"
    "solver_registry._SOLVERS['dpll'] = dataclasses.replace(spec, runner=report)\n"
    "sys.stdin.reconfigure(encoding='utf-8')\n"
    "sys.exit(solver_process.main(lifeline=True))\n"
)


# The child's own program, with DPLL replaced by one that raises (as failing_solver does in this process).
FAILING_DPLL_CHILD = (
    "import dataclasses, sys\n"
    "from sat_core import solver_process, solver_registry\n"
    "def boom(*args, **kwargs):\n"
    "    raise RecursionError('maximum recursion depth exceeded')\n"
    "spec = solver_registry.get_solver('dpll')\n"
    "solver_registry._SOLVERS['dpll'] = dataclasses.replace(spec, runner=boom)\n"
    "sys.stdin.reconfigure(encoding='utf-8')\n"
    "sys.exit(solver_process.main(lifeline=True))\n"
)


class RunSolverInChildTests(InChildProcess, RunSolverTests):
    def test_solver_exceptions_become_error_status(self):
        # A patch in this process does not reach the child, so the child patches itself.
        replace_child_program(self, script=FAILING_DPLL_CHILD)

        result = run_solver([[1, 2]], "dpll")

        self.assertEqual(result.status, "ERROR")
        self.assertIn("recursion limit", result.error)


class SparseNumberingInChildTests(InChildProcess, SparseNumberingTests):
    # A fresh interpreter and its imports: about 0.25 s, more on a busy CI machine.
    START_UP_SECONDS = 2.0


class SolverPythonSettingTests(unittest.TestCase):
    """What WIZSAT_SOLVER_PYTHON switches, and what it leaves alone (RUNNER-2)."""

    def test_without_the_setting_no_process_is_started(self):
        with setting_unset(), mock.patch("subprocess.Popen") as popen:
            result = run_solver([[1, 2], [-1, 2]], "cdcl")

        popen.assert_not_called()
        self.assertEqual(result.status, "SAT")

    def test_with_the_setting_the_run_happens_in_a_child_of_that_interpreter(self):
        events = []
        with mock.patch.dict(os.environ, IN_CHILD), mock.patch("subprocess.Popen", wraps=subprocess.Popen) as popen:
            result = run_solver([[1, 2], [-1, 2], [-2, 3]], "cdcl", event_callback=events.append)

        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0], [sys.executable, "-m", "sat_core.solver_process"])
        # The child runs the solver itself and does not start a child of its own.
        self.assertNotIn("WIZSAT_SOLVER_PYTHON", popen.call_args.kwargs["env"])
        self.assertEqual((result.solver, result.status), ("cdcl", "SAT"))
        self.assertEqual(result.solution, {1: True, 2: True, 3: True})
        self.assertEqual(result.clauses, 3)
        self.assertIn("conflicts", result.stats)
        messages = log_messages(events)
        self.assertEqual(messages[0], "Solving with CDCL...")
        self.assertTrue(any("CDCL finished: SAT" in message for message in messages))

    def test_a_benchmark_label_reaches_the_child_logs(self):
        events = []
        with mock.patch.dict(os.environ, IN_CHILD):
            run_solver([[1]], "cdcl", event_callback=events.append, label="CDCL (MOMS)")

        self.assertEqual(log_messages(events)[0], "Solving with CDCL (MOMS)...")

    def test_mistakes_in_the_request_raise_before_a_child_starts(self):
        mistakes = {
            "unknown solver": dict(solver="minisat"),
            "invalid option": dict(solver="cdcl", options={"branching": "nope"}),
            "unknown log level": dict(solver="cdcl", log_level="chatty"),
        }
        for name, request in mistakes.items():
            with self.subTest(name), mock.patch.dict(os.environ, IN_CHILD), mock.patch("subprocess.Popen") as popen:
                with self.assertRaises(ValueError):
                    run_solver([[1]], **request)
                popen.assert_not_called()

    def test_a_run_stopped_before_it_starts_starts_no_child(self):
        token = RunToken()
        token.cancel()
        with mock.patch.dict(os.environ, IN_CHILD), mock.patch("subprocess.Popen") as popen:
            self.assertEqual(run_solver([[1]], "cdcl", cancel_token=token).status, "CANCELLED")
            self.assertEqual(run_solver([[1]], "cdcl", timeout=0).status, "TIMEOUT")

        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
