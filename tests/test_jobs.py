import dataclasses
import hashlib
import json
import os
import platform
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fake_python import write_fake_python
from sat_core.benchmark import parse_request
from sat_core.dimacs import canonical_dimacs, parse_dimacs
from sat_core.environment import run_environment
from sat_core import jobs as jobs_module
from sat_core.jobs import execute_job, parse_encode_request, parse_problem_request, parse_solve_request, recorded_interpreter, solve_job, with_recorded_options
from sat_core.params import ParamError
from sat_core.solver_registry import get_solver, run_solver
from sat_core.runtime import (
    EVENT_CANCELLED,
    EVENT_CNF_FEATURES,
    EVENT_DONE,
    EVENT_ENVIRONMENT,
    EVENT_ERROR,
    EVENT_INSTANCE,
    EVENT_LOG,
    EVENT_PROGRESS,
    EVENT_RESULT,
    EVENT_ROW,
    RunToken,
)
from solvers.preprocess import simplify


def run(kind, request, workdir=None, token=None):
    events = []
    execute_job(kind, request, workdir, events.append, token or RunToken())
    return events


def of_type(events, event_type):
    return [event for event in events if event.type == event_type]


class JobTests(unittest.TestCase):
    def test_solve_job_reports_instance_result_and_files(self):
        with tempfile.TemporaryDirectory() as workdir:
            events = run("solve", {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"}, workdir)

            instance = of_type(events, EVENT_INSTANCE)[0].payload
            result = of_type(events, EVENT_RESULT)[0].payload
            self.assertEqual(events[-1].type, EVENT_DONE)
            self.assertEqual(instance["problem"], "n_queens")
            self.assertEqual(instance["expected"], "SAT")
            self.assertEqual(instance["visual"], {"size": 6})
            self.assertEqual(result["status"], "SAT")
            self.assertTrue(result["verified"])
            self.assertEqual(len(result["decoded"]["queens"]), 6)

            cnf = parse_dimacs((Path(workdir) / instance["cnf_file"]).read_text())
            self.assertEqual(cnf.app_header, {"problem": "n_queens", "params": {"size": 6, "amo_encoding": "pairwise", "implied_clauses": "off", "symmetry_breaking": "off"}})
            self.assertEqual(len(cnf.clauses), instance["clauses"])
            self.assertTrue((Path(workdir) / result["model_file"]).read_text().startswith("s SATISFIABLE"))

    SOLVE_REQUEST = {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"}

    def test_a_solve_job_reports_its_peak_memory_and_the_baseline_after_encoding(self):
        stats = of_type(run("solve", self.SOLVE_REQUEST), EVENT_RESULT)[0].payload["stats"]

        self.assertGreater(stats["baseline_memory_mb"], 0)
        self.assertGreaterEqual(stats["peak_memory_mb"], stats["baseline_memory_mb"])

    def test_the_baseline_is_read_before_the_solver_and_the_peak_after_it(self):
        # Two readings in this order; reading both at one moment, or swapped, would not give 10 and 25.
        with mock.patch("sat_core.jobs.peak_memory_mb", side_effect=[10.04, 25.0]):
            stats = of_type(run("solve", self.SOLVE_REQUEST), EVENT_RESULT)[0].payload["stats"]

        self.assertEqual((stats["baseline_memory_mb"], stats["peak_memory_mb"]), (10.0, 25.0))

    def test_a_platform_that_cannot_say_leaves_the_memory_stats_out_never_zero(self):
        with mock.patch("sat_core.jobs.peak_memory_mb", return_value=None):
            stats = of_type(run("solve", self.SOLVE_REQUEST), EVENT_RESULT)[0].payload["stats"]

        self.assertNotIn("peak_memory_mb", stats)
        self.assertNotIn("baseline_memory_mb", stats)

    def test_with_the_solver_child_the_numbers_are_the_childs_not_the_job_processs(self):
        # The solver runs in another process then, so this process's peak says nothing about it;
        # the child measures its own (MEM-3). 999 is what this process would report.
        with (
            mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": sys.executable}),
            mock.patch("sat_core.jobs.peak_memory_mb", return_value=999.0),
        ):
            stats = of_type(run("solve", {**self.SOLVE_REQUEST, "interpreter": "pypy"}), EVENT_RESULT)[0].payload["stats"]

        self.assertIn("decisions", stats)  # the run itself worked, in the child
        self.assertGreater(stats["baseline_memory_mb"], 0)
        self.assertGreaterEqual(stats["peak_memory_mb"], stats["baseline_memory_mb"])
        self.assertNotEqual(stats["peak_memory_mb"], 999.0)

    BENCHMARK_REQUEST = {"problems": ["n_queens"], "segments": [{"size": "4, 5"}], "solvers": ["cdcl", "dpll"]}

    def benchmark_rows(self, **overrides):
        events = run("benchmark", {**self.BENCHMARK_REQUEST, **overrides})
        self.assertEqual(events[-1].type, EVENT_DONE)
        return [event.payload["row"] for event in of_type(events, EVENT_ROW)]

    def test_a_benchmark_that_measures_memory_gives_every_row_a_peak_at_least_its_baseline(self):
        # On CPython, with no WIZSAT_SOLVER_PYTHON: the option alone sends every run through the child.
        with mock.patch.dict(os.environ):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            rows = self.benchmark_rows(measure_memory=True)

        self.assertEqual(len(rows), 4)
        for row in rows:
            with self.subTest(index=row["index"]):
                self.assertGreater(row["stats"]["baseline_memory_mb"], 0)
                self.assertGreaterEqual(row["stats"]["peak_memory_mb"], row["stats"]["baseline_memory_mb"])

    def test_a_benchmark_that_measures_memory_with_pool_workers_does_too(self):
        # The pool workers are spawned after the job set the variable, so they inherit it.
        with mock.patch.dict(os.environ):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            rows = self.benchmark_rows(measure_memory=True, workers=2)

        self.assertEqual(len(rows), 4)
        for row in rows:
            with self.subTest(index=row["index"]):
                self.assertGreaterEqual(row["stats"]["peak_memory_mb"], row["stats"]["baseline_memory_mb"])

    def test_a_benchmark_that_does_not_measure_memory_runs_in_process_and_its_rows_have_none(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            for extra in ({}, {"measure_memory": False}):
                with self.subTest(extra):
                    rows = self.benchmark_rows(**extra)
                    self.assertEqual(len(rows), 4)
                    for row in rows:
                        self.assertNotIn("peak_memory_mb", row["stats"])
                        self.assertNotIn("baseline_memory_mb", row["stats"])
                    self.assertNotIn("WIZSAT_SOLVER_PYTHON", os.environ)  # in this process, no child

    def test_measuring_memory_does_not_change_the_recorded_interpreter(self):
        # The child is the same interpreter, so the machine record stays the job's own.
        with mock.patch.dict(os.environ):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            events = run("benchmark", {**self.BENCHMARK_REQUEST, "measure_memory": True})

        self.assertEqual(of_type(events, EVENT_ENVIRONMENT)[0].payload, run_environment())

    def test_a_solve_job_ignores_the_option_it_has_no_use_for(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            events = run("solve", {**self.SOLVE_REQUEST, "measure_memory": True})
            in_process = "WIZSAT_SOLVER_PYTHON" not in os.environ

        self.assertEqual(of_type(events, EVENT_RESULT)[0].payload["status"], "SAT")
        self.assertTrue(in_process)

    def test_every_job_first_reports_the_environment_it_runs_in(self):
        # Sent before the request is checked, so a job that fails still says where it ran (META-2).
        for kind, request in (
            ("solve", {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl"}),
            ("benchmark", {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]}),
            ("solve", {"problem": "chess"}),
        ):
            with self.subTest(kind=kind, request=request), mock.patch.dict(os.environ):
                # The job's own interpreter is the one compared with.
                os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
                events = run(kind, request)
                self.assertEqual(events[0].type, EVENT_ENVIRONMENT)
                self.assertEqual(events[0].payload, run_environment())
                self.assertEqual(len(of_type(events, EVENT_ENVIRONMENT)), 1)

    def test_jobs_that_run_solvers_record_the_solver_interpreter(self):
        # RUNNER-6: with the setting on, the solvers run under that
        # interpreter. A generate job runs none, so it keeps its own.
        with tempfile.TemporaryDirectory() as folder:
            fake = write_fake_python(folder, "PyPy", "3.10.14")
            for kind, request, expected in (
                ("solve", {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl", "interpreter": "pypy"}, ("PyPy", "3.10.14")),
                (
                    "benchmark",
                    {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"], "interpreter": "pypy"},
                    ("PyPy", "3.10.14"),
                ),
                ("generate", {"problem": "n_queens", "params": {"size": 4}}, (platform.python_implementation(), platform.python_version())),
            ):
                with self.subTest(kind=kind), mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": fake}):
                    environment = of_type(run(kind, request), EVENT_ENVIRONMENT)[0].payload
                    self.assertEqual((environment["python_implementation"], environment["python_version"]), expected)

    def test_a_job_that_names_python_runs_in_process_even_when_the_setting_is_set(self):
        # INTERP-2: the setting makes PyPy available; the request chooses. No field means python.
        with tempfile.TemporaryDirectory() as folder:
            fake = write_fake_python(folder, "PyPy", "3.10.14")
            for interpreter in ({"interpreter": "python"}, {}):
                with self.subTest(interpreter), mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": fake}):
                    events = run("solve", {**self.SOLVE_REQUEST, **interpreter})

                    environment = of_type(events, EVENT_ENVIRONMENT)[0].payload
                    self.assertEqual(environment["python_implementation"], platform.python_implementation())
                    self.assertEqual(of_type(events, EVENT_RESULT)[0].payload["status"], "SAT")  # solved here, not by the fake

    def test_a_job_that_names_pypy_finds_it_itself_on_path(self):
        # The setting is unset: the job process looks pypy3 up on PATH, as the server did (find_pypy).
        with tempfile.TemporaryDirectory() as folder:
            write_fake_python(folder, "PyPy", "3.10.14", name="pypy3")
            with mock.patch.dict(os.environ, {"PATH": folder}):
                os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
                events = run("solve", {**self.SOLVE_REQUEST, "interpreter": "pypy"})

        environment = of_type(events, EVENT_ENVIRONMENT)[0].payload
        self.assertEqual((environment["python_implementation"], environment["python_version"]), ("PyPy", "3.10.14"))

    def test_a_job_that_names_pypy_when_there_is_none_ends_in_an_error_that_says_so(self):
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, {"PATH": empty}):
            os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
            events = run("solve", {**self.SOLVE_REQUEST, "interpreter": "pypy"})

        self.assertEqual(events[0].type, EVENT_ENVIRONMENT)  # a failed job still says where it ran
        self.assertEqual(events[-1].type, EVENT_ERROR)
        self.assertIn("interpreter", events[-1].payload["errors"])
        self.assertEqual(of_type(events, EVENT_RESULT), [])

    def test_the_interpreter_is_python_or_pypy_and_nothing_else(self):
        self.assertEqual(parse_solve_request(self.SOLVE_REQUEST)["interpreter"], "python")
        self.assertEqual(parse_solve_request({**self.SOLVE_REQUEST, "interpreter": "pypy"})["interpreter"], "pypy")
        bench = {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]}
        self.assertEqual(parse_request(bench).normalized["interpreter"], "python")
        self.assertEqual(parse_request({**bench, "interpreter": "pypy"}).normalized["interpreter"], "pypy")
        for bad in ("jython", "PyPy", "", None, 3, ["pypy"]):
            with self.subTest(bad=bad):
                with self.assertRaises(ParamError) as caught:
                    parse_solve_request({**self.SOLVE_REQUEST, "interpreter": bad})
                self.assertIn("interpreter", caught.exception.errors)
                with self.assertRaises(ParamError) as caught:
                    parse_request({**bench, "interpreter": bad})
                self.assertIn("interpreter", caught.exception.errors)

    def test_the_interpreter_a_job_ran_on_comes_from_its_request_or_else_its_environment(self):
        # One rule for the job summary (INTERP-4) and for Rerun (INTERP-2).
        pypy, cpython = {"python_implementation": "PyPy"}, {"python_implementation": "CPython"}
        for kind, request, environment, expected in (
            ("solve", {"interpreter": "pypy"}, cpython, "pypy"),  # the request wins
            ("solve", {"interpreter": "python"}, pypy, "python"),
            ("benchmark", {}, pypy, "pypy"),  # saved before the field: from the record
            ("benchmark", {}, cpython, "python"),
            # F10: before INTERP-2 only the setting's interpreter could fail to answer the probe; the
            # server's own always answers. So "unknown" means the solvers ran on the setting's, PyPy.
            ("benchmark", {}, {"python_implementation": "unknown"}, "pypy"),
            ("solve", {"interpreter": "python"}, {"python_implementation": "unknown"}, "python"),  # the request still wins
            ("solve", {}, None, "python"),  # not started yet, or no record
            ("generate", {}, pypy, None),  # runs no solver
        ):
            with self.subTest(kind=kind, request=request, environment=environment):
                self.assertEqual(recorded_interpreter(kind, request, environment), expected)

    def test_generate_job_only_encodes(self):
        events = run("generate", {"problem": "graph_coloring", "params": {"seed": None}})

        self.assertEqual(len(of_type(events, EVENT_INSTANCE)), 1)
        self.assertEqual(of_type(events, EVENT_RESULT), [])
        self.assertIsInstance(of_type(events, EVENT_INSTANCE)[0].payload["params"]["seed"], int)

    def test_benchmark_job_streams_rows(self):
        events = run("benchmark", {"problems": ["n_queens"], "segments": [{"size": "4,5"}], "solvers": ["cdcl"]})

        self.assertEqual(len(of_type(events, EVENT_ROW)), 2)
        self.assertEqual(events[-1].type, EVENT_DONE)

    def test_invalid_parameters_end_in_an_error_event_with_field_errors(self):
        events = run("solve", {"problem": "n_queens", "params": {"size": 0}, "solver": "cdcl"})

        self.assertEqual(events[-1].type, EVENT_ERROR)
        self.assertIn("size", events[-1].payload["errors"])

        events = run("solve", {"problem": "n_queens", "params": {}, "solver": "cdcl", "options": {"branching": "?"}})
        self.assertIn("options.branching", events[-1].payload["errors"])

    def test_a_file_error_names_the_file_and_the_reason_but_not_the_folder(self):
        # #501: the message reaches network clients, and the folder's path names the user.
        failure = PermissionError(13, "Permission denied", "/home/someone/wizsat/output/jobs/job-1/instance.cnf")
        with mock.patch("sat_core.jobs.save_dimacs", side_effect=failure):
            events = run("solve", self.SOLVE_REQUEST, "/home/someone/wizsat/output/jobs/job-1")

        error = events[-1]
        self.assertEqual(error.type, EVENT_ERROR)
        self.assertEqual(error.message, "PermissionError: [Errno 13] Permission denied: 'instance.cnf'")
        # The traceback stays in full: only the server's own log shows it.
        self.assertIn("/home/someone/wizsat/output/jobs/job-1/instance.cnf", error.payload["traceback"])

    def test_a_rename_error_names_both_files_without_their_folders(self):
        failure = FileExistsError(17, "File exists", "/data/jobs/a.part", None, "/data/jobs/a.zip")
        with mock.patch("sat_core.jobs.save_dimacs", side_effect=failure):
            message = run("solve", self.SOLVE_REQUEST, "/data/jobs/job-1")[-1].message

        self.assertEqual(message, "FileExistsError: [Errno 17] File exists: 'a.part' -> 'a.zip'")

    def test_an_error_without_a_file_keeps_its_own_text(self):
        with mock.patch("sat_core.jobs.save_dimacs", side_effect=OSError("disk full")):
            message = run("solve", self.SOLVE_REQUEST, "/data/jobs/job-1")[-1].message

        self.assertEqual(message, "OSError: disk full")

    def test_unknown_kind_or_problem(self):
        self.assertEqual(run("dance", {})[-1].type, EVENT_ERROR)
        self.assertEqual(run("solve", {"problem": "chess"})[-1].type, EVENT_ERROR)

    def test_solve_job_refuses_a_negative_timeout(self):
        # The API refuses it too, but solve_job is also reached without the API (audit item A10).
        for timeout in (-1, "abc"):
            with self.subTest(timeout=timeout), self.assertRaises(ParamError) as caught:
                solve_job({"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl", "timeout": timeout}, None, lambda event: None, RunToken())
            self.assertIn("timeout", caught.exception.errors)

    def test_timeout_is_reported_as_a_result(self):
        events = run("solve", {"problem": "n_queens", "params": {"size": 8}, "solver": "cdcl", "timeout": 0})

        self.assertEqual(of_type(events, EVENT_RESULT)[0].payload["status"], "TIMEOUT")
        self.assertEqual(events[-1].type, EVENT_DONE)


class SolveRequestTests(unittest.TestCase):
    """One parser for a solve request: the API and a direct solve_job call refuse the same things (ARCH-4)."""

    def test_parse_solve_request_returns_the_normalized_request(self):
        from sat_core.jobs import parse_solve_request

        normalized = parse_solve_request(
            {"problem": "random_3sat", "params": {"variables": 20, "ratio": 4, "mode": "random"}, "solver": "walksat", "options": {"max_flips": 500}, "timeout": "7"}
        )

        self.assertEqual(
            set(normalized), {"problem", "params", "solver", "options", "timeout", "log_level", "interpreter"}
        )
        self.assertEqual(normalized["problem"], "random_3sat")
        self.assertEqual(normalized["solver"], "walksat")
        self.assertEqual(normalized["options"]["max_flips"], 500)
        self.assertEqual(normalized["timeout"], 7.0)
        self.assertEqual(normalized["log_level"], "normal")
        self.assertIsInstance(normalized["params"]["seed"], int)  # a blank seed is made concrete
        self.assertNotIn("sat_percent", normalized["params"])  # a hidden parameter is not stored

    def test_parse_solve_request_fills_defaults_and_is_idempotent(self):
        from sat_core.jobs import DEFAULT_SOLVE_TIMEOUT, parse_solve_request

        normalized = parse_solve_request({"problem": "n_queens", "params": {"size": 6}})

        self.assertEqual(normalized["solver"], "cdcl")
        self.assertEqual(normalized["timeout"], DEFAULT_SOLVE_TIMEOUT)
        self.assertEqual(parse_solve_request(normalized), normalized)

    def test_a_normalized_request_parses_to_itself_for_every_problem_and_solver(self):
        from problems import all_problems
        from sat_core.jobs import parse_solve_request
        from sat_core.solver_registry import all_solvers

        for spec in all_problems():
            with self.subTest(problem=spec.key):
                normalized = parse_solve_request({"problem": spec.key})
                self.assertEqual(parse_solve_request(normalized), normalized)
        for solver in all_solvers():
            with self.subTest(solver=solver.key):
                normalized = parse_solve_request({"problem": "n_queens", "params": {"size": 6}, "solver": solver.key})
                self.assertEqual(parse_solve_request(normalized), normalized)

    def test_generate_job_called_directly_refuses_an_unknown_problem(self):
        events = run("generate", {"problem": "chess"})

        self.assertEqual(events[-1].type, EVENT_ERROR)
        self.assertIn("problem", events[-1].payload["errors"])

    def test_parse_solve_request_names_each_bad_field(self):
        from sat_core.jobs import parse_solve_request

        base = {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"}
        cases = {
            "problem": {**base, "problem": "chess"},
            "solver": {**base, "solver": "minisat"},
            "options.branching": {**base, "options": {"branching": "?"}},
            "timeout": {**base, "timeout": -1},
            "log_level": {**base, "log_level": "loud"},
            "size": {**base, "params": {"size": 0}},
        }
        for field, request in cases.items():
            with self.subTest(field=field), self.assertRaises(ParamError) as caught:
                parse_solve_request(request)
            self.assertIn(field, caught.exception.errors)

    def test_solve_job_called_directly_refuses_what_the_api_refuses(self):
        base = {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"}
        cases = {
            "problem": {**base, "problem": "chess"},
            "solver": {**base, "solver": "minisat"},
            "options.branching": {**base, "options": {"branching": "?"}},
            "timeout": {**base, "timeout": -1},
            "log_level": {**base, "log_level": "loud"},
        }
        for field, request in cases.items():
            with self.subTest(field=field), self.assertRaises(ParamError) as caught:
                solve_job(request, None, lambda event: None, RunToken())
            self.assertIn(field, caught.exception.errors)

    def test_solve_job_called_directly_refuses_an_instance_over_the_clause_limit(self):
        with self.assertRaises(ParamError) as caught:
            solve_job({"problem": "hamiltonian_path", "params": {"nodes": 400, "probability": 0.1}, "solver": "cdcl"}, None, lambda event: None, RunToken())
        self.assertIn("_", caught.exception.errors)


class PayloadShapeTests(unittest.TestCase):
    """The JSON of a solve job's instance and result events, byte for byte (ARCH-7)."""

    golden = Path(__file__).parent / "fixtures" / "solve_payloads.golden.json"

    def test_solve_events_keep_their_json(self):
        events = run("solve", {"problem": "sudoku", "params": {"size": 9}, "solver": "cdcl"})
        payloads = {event.type: event.payload for event in events if event.type in (EVENT_INSTANCE, EVENT_RESULT)}

        # Timings and memory are the only values that differ between runs; they must still be there.
        stats = payloads["result"]["stats"]
        measured = (
            (payloads["instance"], "encode_seconds"),
            (payloads["instance"]["cnf_features"], "cnf_seconds"),
            # The zlib size can differ between the zlib builds of CI's platforms.
            (payloads["instance"]["cnf_features"], "cnf_compression_ratio"),
            (payloads["result"], "elapsed"),
            (stats, "elapsed"),
        )
        for container, key in measured + ((stats, "baseline_memory_mb"), (stats, "peak_memory_mb")):
            self.assertIsInstance(container[key], float)
            container[key] = 0.0
        # sum() of floats rounds differently before Python 3.12 (compensated since), so the last digits of a
        # feature's mean or deviation depend on the interpreter; 12 significant digits are the same on all.
        features = payloads["instance"]["cnf_features"]
        for key, value in features.items():
            if isinstance(value, float):
                features[key] = float(f"{value:.12g}")

        recorded = json.dumps(payloads, indent=1) + "\n"
        if os.environ.get("WIZSAT_RECORD_GOLDEN") == "1":
            # A deliberate change of a payload (a new statistic, a new field): record it and review the diff.
            self.golden.write_text(recorded, encoding="utf-8", newline="\n")
        expected = self.golden.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertEqual(recorded, expected)


class PayloadTypeTests(unittest.TestCase):
    def test_instance_summary_is_frozen_and_serialises_in_its_field_order(self):
        from dataclasses import FrozenInstanceError

        from sat_core.models import InstanceSummary

        summary = InstanceSummary(
            name="N", problem="p", params={"a": 1}, variables=2, clauses=3, size_variables=2, max_variable=2,
            facts=[], visual={}, expected=None, encode_seconds=0.5, cnf_file=None,
        )

        self.assertEqual(
            list(summary.to_dict()),
            [
                "name", "problem", "params", "variables", "clauses", "size_variables", "max_variable", "facts", "visual",
                "expected", "encode_seconds", "cnf_file", "cnf_sha256", "cnf_features", "simplified",
            ],
        )
        self.assertEqual(summary.to_dict()["params"], {"a": 1})
        with self.assertRaises(FrozenInstanceError):
            summary.name = "other"

    def test_solve_outcome_is_frozen_and_serialises_in_its_field_order(self):
        from dataclasses import FrozenInstanceError

        from sat_core.models import SolveOutcome

        outcome = SolveOutcome(
            solver="cdcl", solver_label="CDCL", options={}, options_summary="defaults", status="SAT", elapsed=0.1, stats={},
            decoded=None, verified=True, check_errors=[], expected=None, timeout=60.0, error=None, model_file=None,
        )

        self.assertEqual(
            list(outcome.to_dict()),
            ["solver", "solver_label", "options", "options_summary", "status", "elapsed", "stats", "decoded", "verified", "check_errors", "expected", "timeout", "error", "model_file"],
        )
        with self.assertRaises(FrozenInstanceError):
            outcome.status = "UNSAT"

    def test_the_job_module_builds_no_payload_dict_literal(self):
        source = (Path(__file__).parent.parent / "sat_core" / "jobs.py").read_text(encoding="utf-8")

        for key in ("encode_seconds", "options_summary", "model_file", "size_variables"):
            self.assertFalse(f'"{key}":' in source, f"sat_core/jobs.py still builds a payload dict with the key {key!r}")


class CnfFeatureJobTests(unittest.TestCase):
    """Solve and encode jobs carry the CNF hash and send the features (CNF-4, plan cnf-features MUST 2, 5-8)."""

    request = {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"}

    def encoded_clauses(self):
        from problems import get_problem

        spec = get_problem("n_queens")
        return spec.build(spec.resolve_seed(spec.parse({"size": 6}))).clauses

    def test_the_instance_of_a_solve_job_carries_the_hash_and_the_features_before_the_solve(self):
        events = run("solve", self.request)

        instance_at = next(i for i, event in enumerate(events) if event.type == EVENT_INSTANCE)
        solving_at = next(i for i, event in enumerate(events) if event.type == EVENT_PROGRESS and event.message.startswith("Solving"))
        self.assertLess(instance_at, solving_at)
        instance = events[instance_at].payload
        expected = hashlib.sha256(canonical_dimacs(self.encoded_clauses()).encode("ascii")).hexdigest()
        self.assertEqual(instance["cnf_sha256"], expected)
        features = instance["cnf_features"]
        self.assertEqual((features["cnf_sha256"], features["error"]), (expected, None))
        self.assertEqual(features["cnf_clauses"], instance["clauses"])
        self.assertIsInstance(features["cnf_seconds"], float)

    def test_the_instance_of_an_encode_job_carries_the_hash_and_the_features(self):
        events = run("generate", {"problem": "n_queens", "params": {"size": 6}})

        instance = of_type(events, EVENT_INSTANCE)[0].payload
        self.assertEqual(len(instance["cnf_sha256"]), 64)
        self.assertEqual(instance["cnf_features"]["cnf_sha256"], instance["cnf_sha256"])
        self.assertEqual(events[-1].type, EVENT_DONE)

    def test_the_solver_gets_the_clauses_in_the_order_the_encoder_built_them(self):
        seen = []

        def spy(clauses, *args, **kwargs):
            seen.append([list(clause) for clause in clauses])
            return run_solver(clauses, *args, **kwargs)

        with mock.patch("sat_core.jobs.run_solver", side_effect=spy):
            run("solve", self.request)

        self.assertEqual(seen, [self.encoded_clauses()])

    def test_a_cancel_while_the_features_are_computed_ends_the_solve_cancelled_and_stops_them(self):
        # The Stop lands once encoding is done, so inside the features, before the solve.
        events = stop_on("solve", self.request, lambda event: event.type == EVENT_LOG and event.message.startswith("Encoded"))

        features = of_type(events, EVENT_INSTANCE)[0].payload["cnf_features"]
        self.assertEqual(features["error"], "Stopped before the features were computed")
        self.assertIsNone(features["cnf_sha256"])
        self.assertEqual(of_type(events, EVENT_RESULT), [])
        self.assertEqual(events[-1].type, EVENT_CANCELLED)

    def test_a_cancel_while_the_features_are_computed_ends_an_encode_job_cancelled(self):
        events = stop_on("generate", {"problem": "n_queens", "params": {"size": 6}},
                         lambda event: event.type == EVENT_LOG and event.message.startswith("Encoded"))

        self.assertEqual(of_type(events, EVENT_INSTANCE)[0].payload["cnf_features"]["error"], "Stopped before the features were computed")
        self.assertEqual(events[-1].type, EVENT_CANCELLED)

    def test_features_that_fail_leave_the_run_as_it_is_without_them(self):
        with mock.patch("sat_core.cnf_features._compute", side_effect=MemoryError("no room")):
            events = run("solve", self.request)

        instance = of_type(events, EVENT_INSTANCE)[0].payload
        self.assertEqual(instance["cnf_features"]["error"], "MemoryError: no room")
        self.assertIsNone(instance["cnf_sha256"])
        result = of_type(events, EVENT_RESULT)[0].payload
        baseline = of_type(run("solve", self.request), EVENT_RESULT)[0].payload
        self.assertEqual((result["status"], result["verified"]), ("SAT", True))
        self.assertEqual(set(result["stats"]), set(baseline["stats"]))
        self.assertEqual(result["stats"]["conflicts"], baseline["stats"]["conflicts"])
        self.assertEqual(events[-1].type, EVENT_DONE)

    def test_the_memory_baseline_is_read_before_the_features(self):
        # The features' temporary copy raises the high-water mark; a baseline read after them would hide
        # part of the solver's own memory (MUST 8).
        features_done = []
        real = jobs_module.cnf_features

        def features(*args, **kwargs):
            features_done.append(True)
            return real(*args, **kwargs)

        with mock.patch("sat_core.jobs.cnf_features", side_effect=features), \
                mock.patch("sat_core.jobs.peak_memory_mb", side_effect=lambda: 30.0 if features_done else 10.0):
            stats = of_type(run("solve", self.request), EVENT_RESULT)[0].payload["stats"]

        self.assertEqual((stats["baseline_memory_mb"], stats["peak_memory_mb"]), (10.0, 30.0))

    def test_time_on_features_is_neither_in_elapsed_nor_against_the_timeout(self):
        from sat_core import cnf_features as module

        real_compute = module._compute

        def slow(instance, token):
            time.sleep(1.2)
            return real_compute(instance, token)

        # The features alone take longer than the timeout; a 6-queens solve takes milliseconds.
        with mock.patch("sat_core.cnf_features._compute", side_effect=slow):
            events = run("solve", {**self.request, "timeout": 1.0})

        result = of_type(events, EVENT_RESULT)[0].payload
        self.assertEqual(result["status"], "SAT")
        self.assertLess(result["elapsed"], 1.0)
        self.assertGreater(of_type(events, EVENT_INSTANCE)[0].payload["cnf_features"]["cnf_seconds"], 1.0)


def stop_on(kind, request, should_stop, workdir=None):
    """Run a job and press Stop as soon as the job emits an event for which should_stop is true."""

    token = RunToken()
    events = []

    def emit(event):
        events.append(event)
        if should_stop(event):
            token.cancel()

    execute_job(kind, request, workdir, emit, token)
    return events


class SimplifiedFormulaTests(unittest.TestCase):
    """With Simplify first on, an encode or solve job also shows the simplified formula (PRE-5, plan preprocessor MUST 16 to 18)."""

    # Basic, Probing and Elimination each remove something, and 131 clauses are left.
    PUZZLE = {"problem": "sudoku", "params": {"size": 9, "source": "generated", "seed": 1}}
    DECIDED = {
        "SAT": {"problem": "sudoku", "params": {"size": 9}},
        "UNSAT": {"problem": "dimacs", "params": {"cnf": {"name": "u.cnf", "text": "p cnf 2 3\n1 0\n-1 2 0\n-2 0\n"}}},
    }
    ON = {"simplify": True, "simplify_probing": True, "simplify_elimination": True}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workdir = Path(folder.name)
        self.file = self.workdir / "instance.simplified.cnf"
        environment = mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": ""})
        environment.start()
        self.addCleanup(environment.stop)

    def encode(self, switches, request=PUZZLE):
        return run("generate", {**request, "simplify": switches}, str(self.workdir))

    def solve(self, options=ON, request=PUZZLE, **extra):
        return run("solve", {**request, "solver": "cdcl", "options": options, **extra}, str(self.workdir))

    def expected(self, probing=True, elimination=True, request=PUZZLE):
        spec, params, _ = parse_problem_request(request)
        clauses = spec.build(params).clauses
        return clauses, simplify(clauses, probing=probing, elimination=elimination)

    def test_encode_only_writes_the_formula_of_the_chosen_switches(self):
        for probing, elimination in ((True, True), (False, False)):
            with self.subTest(probing=probing, elimination=elimination):
                events = self.encode({"simplify": True, "simplify_probing": probing, "simplify_elimination": elimination})
                original, expected = self.expected(probing, elimination)

                before, after = (event.payload for event in of_type(events, EVENT_INSTANCE))
                self.assertIsNone(before["simplified"])
                shown = after["simplified"]
                self.assertEqual({**after, "simplified": None}, before)
                left = len({abs(lit) for clause in expected.clauses for lit in clause})
                self.assertEqual((shown["variables"], shown["clauses"], shown["status"]), (left, len(expected.clauses), None))
                self.assertEqual(
                    shown["steps"],
                    [{"label": name.capitalize(), "variables": step["variables"], "clauses": step["clauses"]} for name, step in expected.steps.items()],
                )
                self.assertGreater(shown["seconds"], 0)
                self.assertEqual(shown["cnf_file"], self.file.name)
                self.assertEqual(parse_dimacs(self.file.read_text()).clauses, expected.clauses)
                self.assertEqual(parse_dimacs((self.workdir / "instance.cnf").read_text()).clauses, original)
                self.assertEqual(events[-1].type, EVENT_DONE)

    def test_its_features_go_to_the_store_before_the_page_hears_of_the_formula(self):
        # The page reads them by hash: the server must have them when the hash arrives.
        events = self.encode(self.ON)
        kinds = [event.type for event in events if event.type in (EVENT_INSTANCE, EVENT_CNF_FEATURES)]
        self.assertEqual(kinds, [EVENT_INSTANCE, EVENT_CNF_FEATURES, EVENT_INSTANCE])
        features = of_type(events, EVENT_CNF_FEATURES)[0].payload
        shown = of_type(events, EVENT_INSTANCE)[1].payload["simplified"]
        expected = hashlib.sha256(canonical_dimacs(self.expected()[1].clauses).encode("ascii")).hexdigest()
        self.assertEqual((shown["cnf_sha256"], features["cnf_sha256"], features["cnf_clauses"]), (expected, expected, shown["clauses"]))

    def test_the_file_is_not_presented_as_the_formula_of_a_problem(self):
        self.encode(self.ON)
        self.assertIsNotNone(parse_dimacs((self.workdir / "instance.cnf").read_text()).app_header)
        self.assertIsNone(parse_dimacs(self.file.read_text()).app_header)
        self.assertIn("simplified", self.file.read_text().splitlines()[0])

    def test_with_the_switch_off_nothing_changes(self):
        for name, events in (
            ("encode, off", self.encode({"simplify": False})),
            ("encode, no switches", run("generate", self.PUZZLE, str(self.workdir))),
            ("solve, off", self.solve({"simplify": False})),
        ):
            with self.subTest(name):
                [instance] = of_type(events, EVENT_INSTANCE)
                self.assertIsNone(instance.payload["simplified"])
                self.assertEqual(of_type(events, EVENT_CNF_FEATURES), [])
                self.assertFalse(self.file.exists())
                self.assertNotIn("simplif", " ".join(event.message for event in events).lower())

    def test_a_solve_shows_the_formula_the_solver_got_after_its_result(self):
        with mock.patch("sat_core.solver_registry.simplify", wraps=simplify) as spy:
            events = self.solve()

        self.assertEqual(spy.call_count, 1)  # the job has the formula already
        self.assertIn("Preparing the simplified formula for the CNF tab", [event.message for event in of_type(events, EVENT_PROGRESS)])
        kinds = [event.type for event in events if event.type in (EVENT_INSTANCE, EVENT_RESULT)]
        self.assertEqual(kinds, [EVENT_INSTANCE, EVENT_RESULT, EVENT_INSTANCE])
        shown = of_type(events, EVENT_INSTANCE)[1].payload["simplified"]
        stats = of_type(events, EVENT_RESULT)[0].payload["stats"]
        self.assertEqual(
            (shown["variables"], shown["clauses"], shown["seconds"]),
            (stats["simplified_variables"], stats["simplified_clauses"], stats["simplify_seconds"]),
        )
        # The solver must not have changed it (CDCL empties a formula that is handed over).
        self.assertEqual(parse_dimacs(self.file.read_text()).clauses, self.expected()[1].clauses)

    def test_after_a_solver_child_the_job_simplifies_once_more_after_the_result(self):
        simplified_at = []

        def spy(*args, **kwargs):
            simplified_at.append([event.type for event in events])
            return simplify(*args, **kwargs)

        events = []
        options = {**self.ON, "simplify_probing": False}
        request = {**self.PUZZLE, "solver": "cdcl", "options": options, "interpreter": "pypy"}
        with mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": sys.executable}), mock.patch("sat_core.solver_registry.simplify", side_effect=spy):
            execute_job("solve", request, str(self.workdir), events.append, RunToken())

        self.assertEqual(len(simplified_at), 1)
        self.assertIn(EVENT_RESULT, simplified_at[0])
        shown = of_type(events, EVENT_INSTANCE)[1].payload["simplified"]
        stats = of_type(events, EVENT_RESULT)[0].payload["stats"]
        # The time is that of the run, not of the second time.
        self.assertEqual((shown["clauses"], shown["seconds"]), (stats["simplified_clauses"], stats["simplify_seconds"]))
        self.assertEqual(parse_dimacs(self.file.read_text()).clauses, self.expected(probing=False)[1].clauses)

    def test_a_formula_that_simplifying_decides_has_nothing_left(self):
        for status, request in self.DECIDED.items():
            for kind, events in (("encode", self.encode(self.ON, request)), ("solve", self.solve(self.ON, request))):
                with self.subTest(status=status, kind=kind):
                    shown = of_type(events, EVENT_INSTANCE)[1].payload["simplified"]
                    self.assertEqual((shown["status"], shown["variables"], shown["clauses"]), (status, 0, 0 if status == "SAT" else 1))
                    # Not "0 variables and 1 clauses are left", also in the file.
                    self.assertEqual(self.file.read_text().splitlines()[1], f"c nothing is left to solve: {status}")
                    self.assertEqual(events[-1].type, EVENT_DONE)

    def test_a_run_that_ended_before_simplifying_did_shows_the_original_only(self):
        events = self.solve(timeout=0)
        self.assertEqual(of_type(events, EVENT_RESULT)[0].payload["status"], "TIMEOUT")
        self.assertEqual(len(of_type(events, EVENT_INSTANCE)), 1)
        self.assertFalse(self.file.exists())
        self.assertNotIn("simplified formula", " ".join(event.message for event in events))

    def test_a_stop_during_the_search_ends_the_job_without_more_work(self):
        def stopped_solver(clauses, options, log_options, event_callback, token, hand_over=False):
            token.cancel()
            return None, {"status": "CANCELLED", "elapsed": 0.0}

        spec = dataclasses.replace(get_solver("cdcl"), runner=stopped_solver)
        with mock.patch.dict("sat_core.solver_registry._SOLVERS", {"cdcl": spec}):
            events = self.solve(timeout=None)
        self.assertEqual(len(of_type(events, EVENT_INSTANCE)), 1)
        self.assertEqual(events[-1].type, EVENT_CANCELLED)

    def test_a_stop_while_encode_only_simplifies_ends_cancelled(self):
        events = stop_on("generate", {**self.PUZZLE, "simplify": self.ON}, lambda event: event.type == EVENT_PROGRESS and event.message == "Simplifying")
        self.assertEqual(len(of_type(events, EVENT_INSTANCE)), 1)
        self.assertEqual(events[-1].type, EVENT_CANCELLED)

    def test_a_stop_while_encode_only_reads_the_features_of_what_is_left_ends_cancelled(self):
        events = stop_on("generate", {**self.PUZZLE, "simplify": self.ON}, lambda event: event.message.startswith("Simplified the formula in"))
        self.assertEqual(len(of_type(events, EVENT_INSTANCE)), 1)
        self.assertEqual(events[-1].type, EVENT_CANCELLED)

    def test_a_stop_after_the_answer_keeps_the_answer_and_ends_cancelled_without_the_formula(self):
        # The Stop cut the work of the job short (A18), though not the run (owner, 2026-12-29).
        for interpreter in ("python", "pypy"):
            with self.subTest(interpreter), mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": sys.executable}):
                request = {**self.PUZZLE, "solver": "cdcl", "options": self.ON, "interpreter": interpreter}
                events = stop_on("solve", request, lambda event: event.type == EVENT_RESULT, str(self.workdir))
                self.assertEqual(len(of_type(events, EVENT_INSTANCE)), 1)
                self.assertFalse(self.file.exists())
                self.assertIn("Stopped before the simplified formula was ready.", [event.message for event in of_type(events, EVENT_LOG)])
                self.assertEqual(of_type(events, EVENT_RESULT)[0].payload["status"], "SAT")
                self.assertEqual(events[-1].type, EVENT_CANCELLED)

    def test_a_failure_after_the_answer_does_not_fail_the_job(self):
        real = jobs_module.save_dimacs

        def full_disk(path, *args, **kwargs):
            real(path, *args, **kwargs)
            if "simplified" in Path(path).name:
                raise OSError(28, "No space left on device", str(path))

        with mock.patch("sat_core.jobs.save_dimacs", side_effect=full_disk):
            events = self.solve()
        self.assertEqual(events[-1].type, EVENT_DONE)
        self.assertEqual(len(of_type(events, EVENT_INSTANCE)), 1)
        [line] = [event.message for event in of_type(events, EVENT_LOG) if "cannot be shown" in event.message]
        self.assertIn("No space left on device", line)
        self.assertNotIn(str(self.workdir), line)  # the folder names the user (#501)
        # Nothing of the cut-off formula stays, neither to be served nor to fill the disk.
        self.assertEqual(sorted(path.name for path in self.workdir.iterdir()), ["instance.cnf", "model.txt"])

    def test_the_switches_of_an_encode_request_are_checked_and_stored(self):
        for given, stored in (
            ({"simplify": True}, self.ON),
            ({**self.ON, "simplify_probing": False}, {**self.ON, "simplify_probing": False}),
            ({}, {**self.ON, "simplify": False}),
        ):
            with self.subTest(given=given):
                normalized = parse_encode_request({**self.PUZZLE, "simplify": given})[2]
                self.assertEqual(normalized["simplify"], stored)
                self.assertEqual(parse_encode_request(normalized)[2], normalized)
        self.assertNotIn("simplify", parse_encode_request(self.PUZZLE)[2])
        for bad, name in (({"simplify": "maybe"}, "simplify.simplify"), ({"noise": 1}, "simplify.noise"), ("on", "simplify"), (True, "simplify")):
            with self.subTest(bad=bad), self.assertRaises(ParamError) as caught:
                parse_encode_request({**self.PUZZLE, "simplify": bad})
            self.assertEqual(list(caught.exception.errors), [name])


class StopTimingTests(unittest.TestCase):
    """A Stop ends a job as cancelled only when it cut the work short (finding A18)."""

    request = {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"}

    def test_stop_after_the_result_ends_done(self):
        events = stop_on("solve", self.request, lambda event: event.type == EVENT_RESULT)

        self.assertEqual(of_type(events, EVENT_RESULT)[0].payload["status"], "SAT")
        self.assertEqual(events[-1].type, EVENT_DONE)

    def test_stop_during_the_search_ends_cancelled(self):
        # The Stop lands after the solver has asked the token a few times: inside the search,
        # not at run_solver's check before it starts. 20 queens takes about 30 checks.
        class StopMidSearch(RunToken):
            checks = None

            def is_cancelled(self):
                if self.checks is not None:
                    self.checks += 1
                    if self.checks == 5:
                        self.cancel()
                return super().is_cancelled()

        token = StopMidSearch()
        events = []

        def emit(event):
            events.append(event)
            if event.type == EVENT_PROGRESS and event.message.startswith("Solving"):
                token.checks = 0

        execute_job("solve", {**self.request, "params": {"size": 20}}, None, emit, token)

        self.assertEqual(of_type(events, EVENT_RESULT)[0].payload["status"], "CANCELLED")
        self.assertGreater(token.checks, 5)
        self.assertEqual(events[-1].type, EVENT_CANCELLED)

    def test_stop_before_the_search_ends_cancelled(self):
        events = stop_on("solve", self.request, lambda event: event.type == EVENT_INSTANCE)

        self.assertEqual(of_type(events, EVENT_RESULT), [])
        self.assertEqual(events[-1].type, EVENT_CANCELLED)

    benchmark = {"problems": ["n_queens"], "segments": [{"size": "4,5,6"}], "solvers": ["cdcl"]}

    def test_stopped_benchmark_still_ends_cancelled(self):
        # run_benchmark returns normally after a Stop, with the rows it finished.
        events = stop_on("benchmark", self.benchmark, lambda event: event.type == EVENT_ROW)

        self.assertLess(len(of_type(events, EVENT_ROW)), 3)
        self.assertEqual(events[-1].type, EVENT_CANCELLED)
        # execute_job sends the final event of every job kind; a second one is a second line in the job log (A27).
        self.assertEqual(len(of_type(events, EVENT_CANCELLED)), 1)

    def test_stop_after_the_last_benchmark_row_ends_done(self):
        events = stop_on("benchmark", self.benchmark, lambda event: event.type == EVENT_ROW and event.current == event.total)

        self.assertEqual(len(of_type(events, EVENT_ROW)), 3)
        self.assertEqual(events[-1].type, EVENT_DONE)

    def test_stop_after_the_last_row_of_a_parallel_benchmark_logs_no_cancel(self):
        # The pool loop sees this Stop after it has every row: the job ends done, so its log must not say cancelled.
        events = stop_on("benchmark", {**self.benchmark, "workers": 2}, lambda event: event.type == EVENT_ROW and event.current == event.total)

        self.assertEqual(len(of_type(events, EVENT_ROW)), 3)
        self.assertEqual(of_type(events, EVENT_CANCELLED), [])
        self.assertEqual(events[-1].type, EVENT_DONE)


class RecordedOptionsTests(unittest.TestCase):
    """A saved request from before a solver option existed (SOLT-6)."""

    def test_an_option_that_the_solver_got_later_is_filled_in_as_the_solver_ran_then(self):
        old, dpll = {"solver": "cdcl", "options": {"branching": "moms"}}, {"solver": "dpll", "options": {}}
        filled = {"solver": "cdcl", "options": {"target_phases": False, "minimise_learned": False, "branching": "moms"}}
        new = {"solver": "cdcl", "options": {"target_phases": True, "minimise_learned": True}}
        self.assertEqual(with_recorded_options("solve", {**old, "timeout": 5}), {**filled, "timeout": 5})
        self.assertEqual(with_recorded_options("solve", new), new)
        self.assertEqual(with_recorded_options("benchmark", {"seed": 1, "solvers": [dpll, old, new]}), {"seed": 1, "solvers": [dpll, filled, new]})
        self.assertEqual(old["options"], {"branching": "moms"})
        self.assertEqual(
            with_recorded_options("solve", {"solver": "probsat", "options": {"cb": 3.0}}),
            {"solver": "probsat", "options": {"adaptive_cb": False, "cb": 3.0}},
        )

    def test_a_request_that_no_version_saves_stays_as_it_is(self):
        # The server reads every saved request at its start, so an odd one must not stop it. Rerun refuses it.
        for kind, request in (
            ("solve", {}),
            ("solve", {"solver": "cdcl", "options": None}),
            ("solve", {"solver": ["cdcl"], "options": {}}),
            ("encode", {"solver": "cdcl", "options": {}}),
            ("benchmark", {}),
            ("benchmark", {"solvers": None}),
            ("benchmark", {"solvers": ["cdcl", None, {"solver": "gone", "options": {}}]}),
        ):
            with self.subTest(kind=kind, request=request):
                self.assertEqual(with_recorded_options(kind, request), request)


if __name__ == "__main__":
    unittest.main()
