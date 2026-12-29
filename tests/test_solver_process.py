"""
The child process of the solver runner (docs/plans/done/pypy-solver-runner.md).

sat_core.solver_process runs one solver on one JSON request. These tests start
it with the interpreter that runs the tests, so the protocol is checked
without PyPy installed.
"""

import contextlib
import dataclasses
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from child_process_spy import replace_child_program
import process_table
from slow_count import COUNT_SECONDS, SlowToCount
from problems import build_problem
from sat_core import solver_process, solver_registry
from sat_core.runtime import EVENT_LOG, RunToken
from sat_core.solver_process import SolverProcessError, run_in_child
from sat_core.solver_registry import all_solvers, get_solver, run_solver

ROOT = Path(__file__).resolve().parents[1]

SAT_CLAUSES = [[1, 2], [-1, 2], [1, -2]]
UNSAT_CLAUSES = [[1, 2], [-1, 2], [1, -2], [-1, -2]]
# Small budgets: a local-search solver gives up on the UNSAT formula quickly.
LOCAL_SEARCH_OPTIONS = {"random_seed": 1, "max_tries": 2, "max_flips": 500}


def options_for(solver):
    if solver in ("walksat", "probsat"):
        return dict(LOCAL_SEARCH_OPTIONS)
    return {"random_seed": 1} if solver == "cdcl" else {}


def request_for(solver, clauses, **extra):
    request = {
        "clauses": clauses,
        "solver": solver,
        "options": options_for(solver),
        "log_level": "normal",
        "progress_interval": 1000,
        "timeout": None,
    }
    request.update(extra)
    return request


def start_child(request):
    """Run the child on one request; return (exit code, parsed stdout lines, stderr)."""

    # Not subprocess.run(input=...): it closes stdin after the request, and
    # stdin is the child's lifeline. It stays open until the child has ended.
    child = subprocess.Popen(
        [sys.executable, "-m", "sat_core.solver_process"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=ROOT,
    )
    stdout, stderr = [], []
    readers = [
        threading.Thread(target=lambda: stdout.append(child.stdout.read()), daemon=True),
        threading.Thread(target=lambda: stderr.append(child.stderr.read()), daemon=True),
    ]
    for reader in readers:
        reader.start()
    try:
        child.stdin.write(json.dumps(request) + "\n")
        child.stdin.flush()
        # A child that hangs fails its test instead of the whole test run.
        code = child.wait(timeout=120)
        for reader in readers:
            reader.join(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdin.close()
        for reader in readers:
            reader.join(timeout=10)
        child.stdout.close()
        child.stderr.close()
    lines = [json.loads(line) for line in "".join(stdout).splitlines()]
    return code, lines, "".join(stderr)


def child_result(lines):
    results = [line for line in lines if line["type"] == "result"]
    assert len(results) == 1, lines
    return results[0]


class ChildMatchesInProcessTests(unittest.TestCase):
    def test_every_solver_gives_the_same_answer_as_run_solver(self):
        for spec in all_solvers():
            for name, clauses in (("sat", SAT_CLAUSES), ("unsat", UNSAT_CLAUSES)):
                with self.subTest(solver=spec.key, formula=name):
                    request = request_for(spec.key, clauses)
                    code, lines, stderr = start_child(request)
                    expected = run_solver(clauses, spec.key, request["options"])

                    self.assertEqual(code, 0, stderr)
                    result = child_result(lines)
                    self.assertEqual(result["status"], expected.status)
                    self.assertIsNone(result["error"])
                    # JSON object keys are strings; the model's variables are ints.
                    model = result["solution"]
                    if expected.solution is None:
                        self.assertIsNone(model)
                    else:
                        self.assertEqual({int(var): value for var, value in model.items()}, expected.solution)
                    # Everything but the wall-clock time and the memory is the same work; only the
                    # child measures memory, because it is a process of its own (MEM-3).
                    measured = ("elapsed", "baseline_memory_mb", "peak_memory_mb")
                    self.assertEqual(
                        {key: value for key, value in result["stats"].items() if key not in measured},
                        {key: value for key, value in expected.stats.items() if key not in measured},
                    )
                    self.assertIn("peak_memory_mb", result["stats"])
                    self.assertIn("elapsed", result)

    def test_sat_and_unsat_statuses_are_as_expected(self):
        # Guards the comparison above against two solvers that both answer wrongly.
        for solver in ("cdcl", "dpll"):
            _, sat_lines, _ = start_child(request_for(solver, SAT_CLAUSES))
            _, unsat_lines, _ = start_child(request_for(solver, UNSAT_CLAUSES))
            self.assertEqual(child_result(sat_lines)["status"], "SAT")
            self.assertEqual(child_result(unsat_lines)["status"], "UNSAT")
        _, lines, _ = start_child(request_for("walksat", UNSAT_CLAUSES))
        self.assertEqual(child_result(lines)["status"], "UNKNOWN")

    def test_renumbering_is_undone_in_the_model(self):
        # CDCL renumbers a sparse formula itself; the child must send the original numbers.
        clauses = [[1, 5_000_000], [-1, 5_000_000], [1, -5_000_000]]
        _, lines, _ = start_child(request_for("cdcl", clauses))

        model = child_result(lines)["solution"]
        self.assertEqual({int(var) for var in model}, {1, 5_000_000})

    def test_a_timeout_is_enforced_by_the_child(self):
        # A budget that would run for minutes: only the timeout can stop it, in the middle of the search.
        huge = {"random_seed": 1, "max_tries": 1_000_000, "max_flips": 1_000_000_000}
        _, lines, _ = start_child(request_for("walksat", UNSAT_CLAUSES, options=huge, timeout=0.3))

        result = child_result(lines)
        self.assertEqual(result["status"], "TIMEOUT")
        self.assertIsNone(result["solution"])
        # elapsed is the solver's own clock, which starts a moment after the timeout's clock.
        self.assertGreater(result["elapsed"], 0.2)
        self.assertLess(result["elapsed"], 5)


class HandOverTests(unittest.TestCase):
    """OPT-10: the child holds the formula once, so its request's list goes to CDCL."""

    CLAUSES = [[1, 2], [-1, 3], [-3, -2], [2, 3, 4]]

    def test_serve_hands_the_request_clauses_over_to_cdcl(self):
        request = request_for("cdcl", [list(clause) for clause in self.CLAUSES])
        out = io.StringIO()
        solver_process.serve(request, out)
        result = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual(result["status"], "SAT")
        self.assertEqual(request["clauses"], [])

    def test_a_handed_over_run_still_reports_its_clause_count(self):
        clauses = [list(clause) for clause in self.CLAUSES]
        result = run_solver(clauses, "cdcl", hand_over=True)
        self.assertEqual(clauses, [])
        self.assertEqual((result.status, result.clauses), ("SAT", 4))

    def test_hand_over_is_a_runner_argument_not_a_log_option(self):
        real = get_solver("cdcl")
        seen = []

        def spy(clauses, options, log_options, event_callback, token, hand_over=False):
            seen.append((dict(log_options), hand_over))
            return real.runner(clauses, options, log_options, event_callback, token, hand_over=hand_over)

        with mock.patch.dict(solver_registry._SOLVERS, {"cdcl": dataclasses.replace(real, runner=spy)}):
            run_solver([list(clause) for clause in self.CLAUSES], "cdcl", hand_over=True)
            run_solver([list(clause) for clause in self.CLAUSES], "cdcl")

        self.assertEqual([hand_over for _, hand_over in seen], [True, False])
        for log_options, _ in seen:
            self.assertEqual(set(log_options), {"mode"})

    def test_the_other_solvers_ignore_the_opt_in_and_keep_the_list(self):
        for solver in ("dpll", "walksat", "probsat"):
            clauses = [list(clause) for clause in self.CLAUSES]
            result = run_solver(clauses, solver, options_for(solver), hand_over=True)
            self.assertEqual(clauses, self.CLAUSES, solver)
            self.assertEqual(result.status, "SAT", solver)

    def test_run_solver_keeps_the_list_without_the_opt_in(self):
        for solver in ("cdcl", "dpll"):
            clauses = [list(clause) for clause in self.CLAUSES]
            run_solver(clauses, solver, options_for(solver))
            self.assertEqual(clauses, self.CLAUSES)


class RunSolverDoesNotWalkTheFormulaTests(unittest.TestCase):
    """F6 (#139): one walk takes seconds at the clause limit, so only the solver and the request's encoder do it."""

    class Unwalkable(list):
        def __iter__(self):
            raise AssertionError("run_solver walked the formula")

    def test_in_process(self):
        spec = dataclasses.replace(get_solver("cdcl"), runner=lambda *args, **kwargs: ({1: True}, {}))
        with mock.patch.dict(solver_registry._SOLVERS, {"cdcl": spec}):
            result = run_solver(self.Unwalkable(SAT_CLAUSES), "cdcl")

        self.assertEqual((result.status, result.error, result.clauses), ("SAT", None, 3))

    def test_with_a_child_finished_or_killed(self):
        finished = {"status": "SAT", "solution": {1: True}, "stats": {}, "error": None, "elapsed": 0.1}
        killed = {"status": "CANCELLED", "solution": None, "stats": {}, "error": None, "elapsed": 0.1, "killed": "token"}
        for line in (finished, killed):
            with (
                self.subTest(line["status"]),
                mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": sys.executable}),
                mock.patch.object(solver_process, "run_in_child", return_value=line),
            ):
                result = run_solver(self.Unwalkable(SAT_CLAUSES), "cdcl")

                self.assertEqual((result.status, result.clauses), (line["status"], 3))


class ChildMemoryTests(unittest.TestCase):
    """Each run measures its own memory in its own child (MEM-3, docs/plans/done/memory-measurement.md)."""

    SMALL = [[1, 2], [-1, 2]]
    # 300,000 clauses: tens of MiB more in the child; a tiny WalkSAT budget keeps it at about a second.
    LARGE = [[i, i + 1, -(i + 2)] for i in range(1, 300_001)]
    OPTIONS = {"random_seed": 1, "max_tries": 1, "max_flips": 10}

    def run_in_a_child(self, clauses):
        with mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": sys.executable}):
            stats = run_solver(clauses, "walksat", self.OPTIONS).stats
        self.assertGreater(stats["baseline_memory_mb"], 0)
        self.assertGreaterEqual(stats["peak_memory_mb"], stats["baseline_memory_mb"])
        return stats["peak_memory_mb"]

    def test_a_small_run_after_a_large_one_reports_its_own_peak(self):
        # A peak read in a process that ran the large case would stay at the large case's (the
        # bug this design avoids); this parent's own peak does rise with the large formula.
        first = self.run_in_a_child(self.SMALL)
        large = self.run_in_a_child(self.LARGE)
        again = self.run_in_a_child(self.SMALL)

        self.assertGreater(large, first + 20)
        self.assertLess(abs(again - first), 5, (first, large, again))


class ChildProtocolTests(unittest.TestCase):
    def test_debug_log_lines_arrive_before_the_result(self):
        clauses = build_problem("random_3sat", {"variables": 20, "ratio": 4.0, "mode": "random", "seed": 1}).clauses
        code, lines, stderr = start_child(request_for("cdcl", clauses, log_level="debug", progress_interval=1))

        self.assertEqual(code, 0, stderr)
        logs = [line for line in lines if line["type"] == "log"]
        self.assertGreater(len(logs), 3)
        self.assertEqual(lines[-1]["type"], "result")
        self.assertTrue(all(line["type"] == "log" for line in lines[:-1]))
        self.assertTrue(all(isinstance(line["message"], str) for line in logs))
        self.assertTrue(any("debug" in line["message"] for line in logs))

    def test_log_lines_reach_the_parent_while_the_solver_runs(self):
        # Only a flushed line can be read before the run ends: the run lasts 5 s, the read must not.
        huge = {"random_seed": 1, "max_tries": 1_000_000, "max_flips": 1_000_000_000}
        request = request_for("walksat", UNSAT_CLAUSES, options=huge, timeout=5)
        child = subprocess.Popen(
            [sys.executable, "-m", "sat_core.solver_process"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=ROOT,
        )
        try:
            child.stdin.write(json.dumps(request) + "\n")
            child.stdin.flush()
            started = time.perf_counter()
            first = json.loads(child.stdout.readline())
            waited = time.perf_counter() - started
            still_running = child.poll() is None
        finally:
            child.kill()
            child.wait()
            child.stdin.close()
            child.stdout.close()

        self.assertEqual(first["type"], "log")
        self.assertLess(waited, 4)
        self.assertTrue(still_running)

    def test_stdout_holds_only_log_and_result_lines(self):
        _, lines, _ = start_child(request_for("walksat", UNSAT_CLAUSES, log_level="periodic", progress_interval=100))

        self.assertEqual({line["type"] for line in lines}, {"log", "result"})

    def test_a_print_inside_a_solver_does_not_reach_the_protocol_stream(self):
        # In-process so the patched solver is used. The protocol goes to the stream
        # given to main(); whatever else writes to sys.stdout must not mix into it.
        from sat_core import solver_process

        def chatty(clauses, options, log_options, event_callback, token, hand_over=False):
            print("not part of the protocol")
            return {1: True}, {"status": "SAT"}

        patched = dataclasses.replace(get_solver("cdcl"), runner=chatty)
        stdin = io.StringIO(json.dumps(request_for("cdcl", SAT_CLAUSES)))
        stdout = io.StringIO()
        with mock.patch.dict(solver_registry._SOLVERS, {"cdcl": patched}):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as stderr:
                code = solver_process.main(stdin, stdout)

        self.assertEqual(code, 0)
        self.assertIn("not part of the protocol", stderr.getvalue())
        self.assertNotIn("not part of the protocol", stdout.getvalue())
        for line in stdout.getvalue().splitlines():
            self.assertIn(json.loads(line)["type"], ("log", "result"))

    def test_log_events_carry_the_same_messages_run_solver_emits(self):
        def without_times(messages):
            return [re.sub(r"\d+\.\d+(e-?\d+)?s", "<time>", message) for message in messages]

        for solver in ("cdcl", "walksat"):
            with self.subTest(solver=solver):
                request = request_for(solver, UNSAT_CLAUSES, log_level="debug")
                events = []
                run_solver(
                    UNSAT_CLAUSES,
                    solver,
                    request["options"],
                    log_level="debug",
                    progress_interval=request["progress_interval"],
                    event_callback=events.append,
                )
                expected = [event.message for event in events if event.type == EVENT_LOG]

                _, lines, _ = start_child(request)

                received = [line["message"] for line in lines if line["type"] == "log"]
                self.assertGreater(len(expected), 3)
                self.assertEqual(without_times(received), without_times(expected))


class ParentSideTests(unittest.TestCase):
    def test_stderr_that_is_not_utf8_neither_stops_nor_hangs_the_parent(self):
        # On Windows a child's stderr is in the locale code page. One such byte,
        # then more than a pipe buffer: a reader thread that died on the byte
        # would leave the child blocked and the parent waiting for ever.
        script = "import sys; sys.stderr.buffer.write(b'caf\\xe9 ' + b'x' * 300000 + b' end'); sys.exit(3)"
        replace_child_program(self, script=script)
        outcome = []

        def run():
            try:
                run_in_child(sys.executable, request_for("cdcl", SAT_CLAUSES))
            except SolverProcessError as exc:
                outcome.append(exc)

        worker = threading.Thread(target=run, daemon=True)  # a hang fails the test instead of the test run
        with self.assertLogs("sat_core.solver_process", "ERROR") as console:
            worker.start()
            worker.join(timeout=30)

        self.assertFalse(worker.is_alive(), "run_in_child did not return")
        # No result: the console gets the end of stderr, past the byte that is not UTF-8.
        self.assertIsInstance(outcome[0], SolverProcessError)
        self.assertTrue(console.output[0].endswith("end"))


# A WalkSAT budget that would run for minutes on UNSAT_CLAUSES: only a stop ends the run.
ENDLESS = {"random_seed": 1, "max_tries": 1_000_000, "max_flips": 1_000_000_000}

# A child whose solver sleeps instead of searching, so it never notices its timeout.
SLEEPING_CHILD = (
    "import dataclasses, sys, time\n"
    "from sat_core import solver_process, solver_registry\n"
    "spec = solver_registry.get_solver('walksat')\n"
    "solver_registry._SOLVERS['walksat'] = dataclasses.replace(spec, runner=lambda *args, **kwargs: time.sleep(60))\n"
    "sys.stdin.reconfigure(encoding='utf-8')\n"
    "sys.exit(solver_process.main(lifeline=True))\n"
)


class StopReachesTheChildTests(unittest.TestCase):
    """Cancel, skip and timeout end a run in the child process (RUNNER-3)."""

    def run_in_background(self, token=None, timeout=None, command=None, on_first_log=None):
        """
        Start run_solver in the child on an endless run, on a thread.

        Returns (thread, outcome, children, first_log): outcome gets "result"
        and "returned" (perf_counter time) when run_solver returns.

        on_first_log runs once, when the child's first log line arrives, so a
        stop is sent while the solver is really running. command replaces the
        child's command line. Every child is killed at the end of the test.
        """

        children = replace_child_program(self, command=command)
        first_log = threading.Event()

        def on_event(event):
            if event.type == EVENT_LOG and not first_log.is_set():
                first_log.set()
                if on_first_log is not None:
                    on_first_log()

        outcome = {}

        def run():
            outcome["result"] = run_solver(
                UNSAT_CLAUSES, "walksat", ENDLESS, timeout=timeout, cancel_token=token, event_callback=on_event
            )
            outcome["returned"] = time.perf_counter()

        # Patched on the test thread, so a run that hangs cannot leave it on for later tests.
        patcher = mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": sys.executable})
        patcher.start()
        self.addCleanup(patcher.stop)
        worker = threading.Thread(target=run, daemon=True)  # a hang fails the test instead of the test run
        worker.start()
        return worker, outcome, children, first_log

    def stop_and_wait(self, stop):
        # Sent from the test thread while the child is quiet (log level normal),
        # as a real Stop comes: the parent must notice it without a new line.
        token = RunToken()
        worker, outcome, children, first_log = self.run_in_background(token=token)
        self.assertTrue(first_log.wait(30), "the child sent no log line")
        time.sleep(0.3)
        self.assertTrue(worker.is_alive(), "the run ended before the stop")
        stopped = {"at": time.perf_counter()}
        stop(token)
        worker.join(timeout=10)
        self.assertFalse(worker.is_alive(), "run_solver did not return after the stop")
        return outcome["result"], outcome["returned"] - stopped["at"], children

    def test_cancel_returns_cancelled_within_a_second_and_the_child_is_gone(self):
        result, waited, children = self.stop_and_wait(RunToken.cancel)

        self.assertEqual(result.status, "CANCELLED")
        self.assertLess(waited, 1.0)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll(), "the child process is still running")
        self.assertIsNone(result.solution)

    def test_a_skip_request_returns_skipped(self):
        result, waited, children = self.stop_and_wait(RunToken.skip)

        self.assertEqual(result.status, "SKIPPED")
        self.assertLess(waited, 1.0)
        self.assertIsNotNone(children[0].poll(), "the child process is still running")

    def test_a_timeout_of_a_fifth_of_a_second_returns_timeout(self):
        worker, outcome, children, _ = self.run_in_background(timeout=0.2)
        worker.join(timeout=30)

        self.assertFalse(worker.is_alive(), "run_solver did not return")
        result = outcome["result"]
        self.assertEqual(result.status, "TIMEOUT")
        # The child's own clock: from the start of its run_solver to the solver noticing the limit.
        self.assertGreaterEqual(result.elapsed, 0.19)
        self.assertLess(result.elapsed, 0.5)

    def test_a_child_that_ignores_its_timeout_is_killed_shortly_after_the_limit(self):
        started = {}
        worker, outcome, children, first_log = self.run_in_background(
            timeout=0.2,
            command=[sys.executable, "-c", SLEEPING_CHILD],
            on_first_log=lambda: started.setdefault("at", time.perf_counter()),
        )
        self.assertTrue(first_log.wait(30), "the child sent no log line")
        worker.join(timeout=10)

        self.assertFalse(worker.is_alive(), "run_solver did not return")
        result = outcome["result"]
        self.assertEqual(result.status, "TIMEOUT")
        # The sleeping solver would run for 60 s; the parent ends it within its margin of the limit.
        self.assertLess(outcome["returned"] - started["at"], 0.2 + solver_process.KILL_MARGIN_SECONDS + 1.0)
        self.assertIsNotNone(children[0].poll(), "the child process is still running")
        self.assertIsNone(result.error)

    def test_a_cancel_reaches_a_child_behind_a_wrapper(self):
        # The interpreter path can be a wrapper that starts the real child as
        # its own child instead of exec'ing it. Killing the wrapper leaves the
        # real child holding the pipes: only closing its stdin ends it.
        wrapper = "import subprocess, sys; sys.exit(subprocess.call([sys.executable, '-m', 'sat_core.solver_process']))"
        token = RunToken()
        worker, outcome, _, first_log = self.run_in_background(token=token, command=[sys.executable, "-c", wrapper])
        self.assertTrue(first_log.wait(30), "the child sent no log line")
        behind = process_table.hold(self, process_table.solver_children_of(os.getpid()))
        # On Windows this would end the real child too (ADR 0033), and hide a stdin that stays open.
        patcher = mock.patch.object(solver_process, "_end_children_of")
        patcher.start()
        self.addCleanup(patcher.stop)

        token.cancel()

        worker.join(timeout=10)
        self.assertFalse(worker.is_alive(), "run_solver did not return after the cancel")
        self.assertEqual(outcome["result"].status, "CANCELLED")
        self.assertEqual(process_table.wait_until_ended(behind), set())

    def test_the_time_of_a_killed_run_ends_at_the_kill(self):
        # The clean-up after the kill is not solver time.
        python = getattr(sys, "_base_executable", sys.executable)  # no launcher, whose interpreter could stay (#918)
        replace_child_program(self, command=[python, "-c", "import sys; sys.stdin.read()"])
        token = RunToken()
        token.cancel()
        with mock.patch.object(solver_process, "_end_children_of", side_effect=lambda child: time.sleep(1)):
            result = run_in_child(sys.executable, request_for("cdcl", SAT_CLAUSES), None, token)
        self.assertEqual(result["status"], "CANCELLED")
        self.assertLess(result["elapsed"], 0.9)

    def test_the_time_of_a_killed_run_starts_at_its_first_log_line(self):
        # The start of the interpreter is not solver time.
        script = (
            "import json, sys, time\n"
            "sys.stdin.readline()\n"
            "time.sleep(1)\n"
            "print(json.dumps({'type': 'log', 'message': 'started'}), flush=True)\n"
            "time.sleep(60)\n"
        )
        replace_child_program(self, script=script)
        token = RunToken()
        result = run_in_child(sys.executable, request_for("cdcl", SAT_CLAUSES), lambda event: token.cancel(), token)
        self.assertEqual(result["status"], "CANCELLED")
        self.assertLess(result["elapsed"], 0.9)

    def test_a_result_already_sent_wins_over_a_stop(self):
        # The parent lags behind the child's lines (a slow event callback). The
        # stop comes after the child sent its result: the run finished, and its
        # result must not be replaced by CANCELLED.
        script = (
            "import json, sys\n"
            "sys.stdin.readline()\n"
            "for n in range(3): print(json.dumps({'type': 'log', 'message': f'line {n}'}))\n"
            "print(json.dumps({'type': 'result', 'status': 'SAT', 'solution': {'1': True},"
            " 'stats': {}, 'error': None, 'elapsed': 0.01}))\n"
        )
        replace_child_program(self, script=script)
        token = RunToken()

        def slow_callback(event):
            if not token.is_cancelled():
                token.cancel()
                time.sleep(0.5)  # meanwhile the other lines and the end of stdout are queued

        result = run_in_child(sys.executable, request_for("cdcl", SAT_CLAUSES), slow_callback, token)

        self.assertEqual(result["status"], "SAT")
        self.assertNotIn("killed", result)


# As the python.exe of a venv on Windows in the moment before it lets the real
# interpreter run: that one is suspended, and holds the three pipes.
SUSPENDED = 0x00000004  # CREATE_SUSPENDED
LAUNCHER = (
    "import os, subprocess, sys, time\n"
    f"real = subprocess.Popen([sys.executable, '-c', 'pass'], creationflags={SUSPENDED},\n"
    "                        stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)\n"
    "with open(sys.argv[1] + '.part', 'w') as file: file.write(str(real.pid))\n"
    "os.rename(sys.argv[1] + '.part', sys.argv[1])\n"
    "time.sleep(float(sys.argv[2]))\n"
    "os._exit(0)\n"
)


@unittest.skipUnless(sys.platform == "win32", "only Windows has launchers that start the interpreter suspended")
class KilledLauncherTests(unittest.TestCase):
    """A launcher killed before its interpreter runs leaves no process, and no waiting parent (#918)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def launcher(self, name, seconds):
        # Not sys.executable: in a venv that is itself a launcher, one level more.
        return [sys._base_executable, "-c", LAUNCHER, str(self.folder / name), str(seconds)]

    def interpreter_of(self, name):
        """Hold the suspended interpreter once the launcher has started it."""

        deadline = time.monotonic() + 30
        while not (self.folder / name).exists():
            self.assertLess(time.monotonic(), deadline, "the launcher started nothing")
            time.sleep(0.01)
        return process_table.hold(self, [int((self.folder / name).read_text())])[0]

    def check_a_stop(self, name, clauses, before=(), ended=True):
        """Stop a run behind a launcher (`before` starts it); the call returns, and the interpreter has ended."""

        replace_child_program(self, command=[*before, *self.launcher(name, 60)])
        token = RunToken()
        results = []
        worker = threading.Thread(
            target=lambda: results.append(run_in_child(sys.executable, request_for("cdcl", clauses), None, token)),
            daemon=True,  # a hang fails the test instead of the test run
        )
        worker.start()
        interpreter = self.interpreter_of(name)
        self.assertTrue(interpreter.is_running())

        token.cancel()

        worker.join(timeout=4)
        self.assertFalse(worker.is_alive(), "run_in_child did not return after the stop")
        self.assertEqual(results[0]["status"], "CANCELLED")
        self.assertEqual(interpreter.is_running(), not ended, "whether the interpreter outlived the call")

    def test_a_stop_ends_the_interpreter_that_never_ran(self):
        self.check_a_stop("small", UNSAT_CLAUSES)

    def test_a_stop_ends_it_while_a_large_request_is_being_written(self):
        # The request does not fit in the pipe: its writer waits for a reader that never comes.
        self.check_a_stop("large", UNSAT_CLAUSES * 50_000)

    def test_a_stop_ends_it_behind_a_wrapper_around_the_launcher(self):
        # Ending the launcher here is one more kill in its first moments.
        wrapper = "import subprocess, sys; sys.exit(subprocess.call(sys.argv[1:]))"
        self.check_a_stop("wrapped", UNSAT_CLAUSES, before=[sys._base_executable, "-c", wrapper])

    def test_a_stop_returns_when_the_interpreter_cannot_be_found(self):
        # Nothing ends the interpreter, so the pipes stay open: the parent gives up on them.
        for name, clauses in (("not found", UNSAT_CLAUSES), ("not found, large", UNSAT_CLAUSES * 50_000)):
            with (
                self.subTest(request=name),
                mock.patch.object(solver_process, "PIPE_SECONDS", 0.2),
                mock.patch.object(solver_process, "_windows_children", side_effect=OSError("no snapshot")),
                self.assertLogs(solver_process.log, "WARNING"),
            ):
                self.check_a_stop(name, clauses, ended=False)

    def test_a_process_that_cannot_be_ended_is_logged(self):
        launcher = subprocess.Popen(self.launcher("pid", 0))
        self.interpreter_of("pid")
        launcher.wait()
        # Pid 4 is Windows itself: no one may open it to end it.
        with (
            mock.patch.object(solver_process, "_windows_children", return_value=[4]),
            self.assertLogs(solver_process.log, "WARNING") as logs,
        ):
            solver_process._end_children_of(launcher)
        self.assertIn("process 4", logs.output[0])

    def test_a_process_that_has_ended_already_is_no_warning(self):
        launcher = subprocess.Popen(self.launcher("pid", 0))
        self.interpreter_of("pid")
        launcher.wait()
        no_process = 0xFFFFFFFC  # far above every pid
        with (
            mock.patch.object(solver_process, "_windows_children", return_value=[no_process]),
            self.assertNoLogs(solver_process.log, "WARNING"),
        ):
            solver_process._end_children_of(launcher)

    def test_only_processes_from_the_launchers_lifetime_are_ended(self):
        # Windows reuses pids, and a process keeps the pid of a dead parent. So
        # an older process can name the launcher's pid as its parent, and the
        # pid of a child that ended can go to a newer process.
        def stranger():
            process = subprocess.Popen([sys._base_executable, "-c", "import time; time.sleep(60)"])
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            return process

        older = stranger()
        time.sleep(0.1)  # the clock of the creation times has steps of up to 16 ms
        launcher = subprocess.Popen(self.launcher("pid", 0))
        interpreter = self.interpreter_of("pid")
        launcher.wait()
        time.sleep(0.1)
        newer = stranger()

        pids = [older.pid, interpreter.pid, newer.pid]
        with mock.patch.object(solver_process, "_windows_children", side_effect=lambda pid: pids if pid == launcher.pid else []):
            solver_process._end_children_of(launcher)

        self.assertFalse(interpreter.is_running())
        self.assertIsNone(older.poll(), "a process older than the launcher was ended")
        self.assertIsNone(newer.poll(), "a process newer than the launcher was ended")


# The real child, but the first pass over its clauses takes COUNT_SECONDS.
SLOW_COUNTING_CHILD = (
    "import sys\n"
    "from sat_core import solver_process\n"
    "from tests.slow_count import SlowToCount\n"
    "real = solver_process.run_solver\n"
    "solver_process.run_solver = lambda clauses, *args, **kwargs: real(SlowToCount(clauses), *args, **kwargs)\n"
)
SERVE = "sys.stdin.reconfigure(encoding='utf-8')\nsys.exit(solver_process.main(lifeline=True))\n"


class TimeLimitStartsWithTheSolverTests(unittest.TestCase):
    """
    A timed-out run reports an elapsed no shorter than its limit (#140).

    The first pass over the clauses is slow. It is the solver's own since #139; a pass in
    run_solver after the limit has started, such as the old count of the variables, fails here.
    """

    def timed_out_run(self, clauses, timeout, python=""):
        with mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": python}):
            result = run_solver(clauses, "walksat", ENDLESS, timeout=timeout)
        self.assertEqual(result.status, "TIMEOUT")
        # The solver's own clock starts a moment after the limit's: allow for that, not for a slow pass.
        self.assertGreater(result.elapsed, timeout - COUNT_SECONDS / 4)
        return result

    def test_in_process(self):
        self.timed_out_run(SlowToCount(UNSAT_CLAUSES), COUNT_SECONDS + 0.2)

    def test_the_parent_does_not_use_up_the_childs_limit(self):
        children = replace_child_program(self)
        self.timed_out_run(SlowToCount(UNSAT_CLAUSES), COUNT_SECONDS / 2, python=sys.executable)
        self.assertEqual(len(children), 1)

    def test_in_a_child_that_stops_itself(self):
        replace_child_program(self, script=SLOW_COUNTING_CHILD + SERVE)
        result = self.timed_out_run(UNSAT_CLAUSES, COUNT_SECONDS + 0.2, python=sys.executable)
        self.assertGreater(result.stats["flips"], 0)  # the child's own result: a killed run has no statistics

    def test_in_a_child_the_parent_kills(self):
        replace_child_program(self, script=SLOW_COUNTING_CHILD + SLEEPING_CHILD)
        result = self.timed_out_run(UNSAT_CLAUSES, COUNT_SECONDS / 2, python=sys.executable)
        self.assertEqual(result.stats, {})


# A parent that runs one endless request through run_in_child and prints the
# pid of the child it starts. The request comes as the first argument.
PARENT_OF_AN_ENDLESS_CHILD = (
    "import json, subprocess, sys\n"
    "real_popen = subprocess.Popen\n"
    "def popen(*args, **kwargs):\n"
    "    child = real_popen(*args, **kwargs)\n"
    "    print(child.pid, flush=True)\n"
    "    return child\n"
    "subprocess.Popen = popen\n"
    "from sat_core.solver_process import run_in_child\n"
    "run_in_child(sys.executable, json.loads(sys.argv[1]))\n"
)


class ChildEndsWithItsParentTests(unittest.TestCase):
    """A child whose parent dies without killing it ends too (RUNNER-5)."""

    def test_a_child_ends_when_its_parent_is_killed(self):
        # As the manager's force stop terminates a job process, or a pool
        # worker leaves with os._exit: run_in_child's clean-up never runs.
        request = request_for("walksat", UNSAT_CLAUSES, options=ENDLESS)
        parent = subprocess.Popen(
            [sys.executable, "-c", PARENT_OF_AN_ENDLESS_CHILD, json.dumps(request)],
            stdout=subprocess.PIPE,
            text=True,
            cwd=ROOT,
        )
        try:
            child = process_table.hold(self, [int(parent.stdout.readline())])
            time.sleep(1.0)  # the child is solving now
            self.assertTrue(child[0].is_running(), "the child ended before its parent")
        finally:
            parent.kill()
            parent.wait()
            parent.stdout.close()

        self.assertEqual(process_table.wait_until_ended(child, timeout=10), set(), "the child outlived its parent")

    def test_a_running_child_ends_when_its_stdin_closes(self):
        # stdin is the lifeline: the parent holds its write end for the whole
        # run, and the OS closes it however the parent ends.
        request = request_for("walksat", UNSAT_CLAUSES, options=ENDLESS, log_level="debug", progress_interval=1000)
        child = subprocess.Popen(
            [sys.executable, "-m", "sat_core.solver_process"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=ROOT,
        )
        try:
            child.stdin.write(json.dumps(request) + "\n")
            child.stdin.flush()
            first = []
            reader = threading.Thread(target=lambda: first.append(child.stdout.readline()), daemon=True)
            reader.start()
            reader.join(timeout=30)
            self.assertTrue(first and json.loads(first[0])["type"] == "log", "the child did not start on one request line")

            child.stdin.close()

            child.wait(timeout=10)
            rest = child.stdout.read()
        except subprocess.TimeoutExpired:
            self.fail("the child ran on after its stdin closed")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            child.stdout.close()
        self.assertNotIn('"result"', rest)

    def test_a_child_whose_parent_dies_while_sending_the_request_ends(self):
        # Half a request, then the pipe closes, as when the parent dies mid-write.
        for sent in ("", '{"clauses": [[1, 2]], "sol'):
            with self.subTest(sent=sent):
                done = subprocess.run(
                    [sys.executable, "-m", "sat_core.solver_process"],
                    input=sent,
                    capture_output=True,
                    text=True,
                    cwd=ROOT,
                    timeout=60,
                )

                self.assertNotEqual(done.returncode, 0)
                self.assertNotIn('"result"', done.stdout)


def result_line(**fields):
    """A result line as the child writes it, with some fields replaced."""

    line = {"type": "result", "status": "SAT", "solution": {"1": True}, "stats": {}, "error": None, "elapsed": 0.01}
    line.update(fields)
    return json.dumps(line)


class ChildFailuresBecomeErrorTests(unittest.TestCase):
    """A child that cannot run, or breaks the protocol, gives an ERROR run; run_solver never raises (RUNNER-4)."""

    def run_solver_with(self, python=sys.executable, script=None):
        """
        run_solver in the child, on a thread so a hang fails the test; return (result, log messages, children).

        script replaces the child's program (run as `python -c script`).
        """

        children = replace_child_program(self, script=script)
        patcher = mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": python})
        patcher.start()
        self.addCleanup(patcher.stop)
        events = []
        outcome = {}

        def run():
            try:
                outcome["result"] = run_solver(SAT_CLAUSES, "cdcl", event_callback=events.append)
            except BaseException as exc:  # noqa: BLE001 - the test reports it
                outcome["raised"] = exc

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(timeout=30)
        self.assertFalse(worker.is_alive(), "run_solver did not return")
        self.assertNotIn("raised", outcome, f"run_solver raised {outcome.get('raised')!r}")
        return outcome["result"], [event.message for event in events if event.type == EVENT_LOG], children

    def assert_error(self, result, messages, *parts):
        self.assertEqual(result.status, "ERROR")
        self.assertIsNone(result.solution)
        for part in parts:
            self.assertIn(part, result.error)
        # The run's log says what went wrong too.
        self.assertTrue(any(result.error in message for message in messages), messages)

    def test_an_interpreter_that_does_not_exist(self):
        missing = str(Path(ROOT, "no-such-folder", "python"))

        with self.assertLogs("sat_core.solver_process", "ERROR") as console:
            result, messages, _ = self.run_solver_with(python=missing)

        self.assert_error(result, messages, "python", "not found", "WIZSAT_SOLVER_PYTHON")
        # #515: the page names the interpreter without its folder; the server's console has the path.
        self.assertNotIn(str(ROOT), result.error)
        self.assertIn(missing, "\n".join(console.output))

    def test_an_interpreter_that_cannot_be_started_is_named_without_its_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            not_a_program = Path(folder, "pypy3")
            not_a_program.write_text("not a program")  # no execute bit, and not a program on Windows

            with self.assertLogs("sat_core.solver_process", "ERROR") as console:
                result, messages, _ = self.run_solver_with(python=str(not_a_program))

        self.assert_error(result, messages, "pypy3", "could not be started", "WIZSAT_SOLVER_PYTHON")
        self.assertNotIn(folder, result.error)
        self.assertIn(Path(folder).name, "\n".join(console.output))

    def test_a_child_that_exits_without_a_result_sends_its_stderr_to_the_console_only(self):
        # #515: a traceback names the source files by their full path, and the data folder is under the repository.
        stderr = "early lines\n" * 50 + 'File "/home/someone/SATsolver/x.py"\nthe last words\n'
        script = f"import sys; sys.stderr.write({stderr!r}); sys.exit(1)"

        with self.assertLogs("sat_core.solver_process", "ERROR") as console:
            result, messages, _ = self.run_solver_with(script=script)

        self.assert_error(result, messages, "ended without a result", "server's console")
        self.assertNotIn("/home/someone", result.error)
        self.assertNotIn("the last words", result.error)
        self.assertIn("/home/someone/SATsolver/x.py", "\n".join(console.output))
        self.assertIn("the last words", "\n".join(console.output))

    def test_a_child_that_prints_a_broken_line(self):
        # Which lines are broken is tested against the parser alone
        # (tests/test_solver_protocol.py); here three of them go through a
        # real child, to show the parent kills it and reports an ERROR. Each
        # child then hangs: the parent must not wait for it to end. A line is
        # given as the expression the child prints; the long one is built in
        # the child (too long for a command line), and the message must quote
        # only its start.
        broken_lines = {
            "not JSON": ("not json at all", repr("not json at all")),
            "a result with a model for an UNSAT status": (
                result_line(status="UNSAT", solution={"1": True}),
                repr(result_line(status="UNSAT", solution={"1": True})),
            ),
            "a line nested too deeply": ("[[[[[[[[", "'[' * 100000 + ']' * 100000"),
        }
        for name, (line, expression) in broken_lines.items():
            with self.subTest(name):
                script = (
                    "import sys, time\n"
                    "sys.stdin.readline()\n"
                    "sys.stderr.write('stderr of the broken child\\n'); sys.stderr.flush()\n"
                    f"print({expression}, flush=True)\n"
                    "time.sleep(60)\n"
                )
                started = time.perf_counter()
                with self.assertLogs("sat_core.solver_process", "ERROR") as console:
                    result, messages, children = self.run_solver_with(script=script)

                self.assert_error(result, messages, "not part of the protocol", line[:20], "server's console")
                self.assertNotIn("stderr of the broken child", result.error)
                self.assertIn("stderr of the broken child", "\n".join(console.output))
                self.assertLess(len(result.error), 3000)
                if name == "a line nested too deeply":
                    self.assertIn("...'", result.error)
                self.assertLess(time.perf_counter() - started, 10)
                self.assertIsNotNone(children[-1].poll(), "the child process is still running")

    def test_a_good_result_line_is_accepted(self):
        # Guards the broken lines above: the same line with nothing replaced is a result.
        script = f"import sys; sys.stdin.readline(); print({result_line()!r})"

        result, _, _ = self.run_solver_with(script=script)

        self.assertEqual((result.status, result.solution), ("SAT", {1: True}))

    def test_a_huge_stderr_does_not_flood_the_message(self):
        script = "import sys; sys.stderr.write('x' * 5_000_000 + ' the last words'); sys.exit(1)"

        with self.assertLogs("sat_core.solver_process", "ERROR") as console:
            result, _, _ = self.run_solver_with(script=script)

        self.assertEqual(result.status, "ERROR")
        self.assertLess(len(result.error), 3000)
        self.assertLess(len(console.output[0]), 3000)
        self.assertTrue(console.output[0].endswith("the last words"))

    def test_a_stop_wins_over_a_broken_line_read_after_it(self):
        # The stop comes while the broken line waits in the queue: the child is
        # killed for the stop, and the run is CANCELLED, not ERROR.
        script = (
            "import json, sys, time\n"
            "sys.stdin.readline()\n"
            "print(json.dumps({'type': 'log', 'message': 'started'}), flush=True)\n"
            "print('not json', flush=True)\n"
            "time.sleep(60)\n"
        )
        replace_child_program(self, script=script)
        token = RunToken()

        def slow_callback(event):
            if not token.is_cancelled():
                token.cancel()
                time.sleep(0.5)  # meanwhile the broken line is queued

        result = run_in_child(sys.executable, request_for("cdcl", SAT_CLAUSES), slow_callback, token)

        self.assertEqual(result["status"], "CANCELLED")


if __name__ == "__main__":
    unittest.main()
