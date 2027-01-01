"""
Web API tests. They start real worker processes, so each job takes a moment.

Skipped when the web dependencies (fastapi, httpx) are not installed:
python -m pip install -r requirements-dev.txt

A skipped module looks like a pass ("OK (skipped=1)"), so CI and agent
sessions set WIZSAT_REQUIRE_API_TESTS=1, which turns the skip into a failure.
"""

import asyncio
import csv
import io
import json
import os
import platform
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from concurrent.futures import Future, wait as wait_for
from dataclasses import replace
from pathlib import Path
from unittest import mock

try:
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    import starlette.testclient
    from starlette.websockets import WebSocketDisconnect
    from websockets import connect
except ImportError as exc:  # pragma: no cover
    install_hint = "web dependencies not installed; run: python -m pip install -r requirements-dev.txt"
    if os.environ.get("WIZSAT_REQUIRE_API_TESTS", "").lower() not in ("", "0", "false"):
        raise ImportError(f"WIZSAT_REQUIRE_API_TESTS is set, but {install_hint}") from exc
    raise unittest.SkipTest(install_hint) from None

import process_table
from fake_python import write_fake_python
from test_data_lock import hold_in_another_process
from sat_core.cnf_features import CNF_FEATURE_SPECS, CNF_FEATURES_VERSION, cnf_features
from sat_core.environment import VERSION
from sat_core import export
from sat_core.export import EXPORT_FILES, EXPORT_FORMAT_VERSION
from sat_core.models import BenchmarkRow, ProblemInstance
from sat_core.params import MAX_SWEEP_VALUES, ParamError
from sat_core.runtime import EVENT_ERROR, CancellationError, RunEvent, RunToken, SkipTime, cancel_requested
from sat_core.solver_registry import simplify_formula
from sat_web.api import CnfLineIndex, create_app, read_manifest
from sat_web.config import Settings
from sat_web.formula_files import write_inputs
from sat_web.job import Job


MACHINE_COLUMNS = ["python", "cpu", "cores", "ram_gb", "os", "wizsat_commit"]


def make_settings(folder: str, dist: Path | None = None) -> Settings:
    return Settings(data_dir=Path(folder), max_parallel_jobs=2, frontend_dist=dist or Path(folder) / "no-dist")


# The server only answers for its own names; TestClient's default host is "testserver".
LOCAL = "localhost:8000"


def local_client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings), base_url=f"http://{LOCAL}")


@unittest.skipIf(os.name == "nt", "Sending Ctrl+C to a subprocess requires a shared Windows console")
class ServerShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_sigint_stops_server_with_idle_websocket(self):
        # Observe the real lifespan cleanup in the child and avoid probing the local PyPy.
        script = """
from sat_web import api
from sat_web.__main__ import main
from sat_web.manager import JobManager

shutdown = JobManager.shutdown
def report_shutdown(manager):
    shutdown(manager)
    print('JobManager.shutdown completed')

JobManager.shutdown = report_shutdown
api.find_pypy = lambda: None
main()
"""
        with tempfile.TemporaryDirectory() as folder:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            with subprocess.Popen(
                [sys.executable, "-c", script, "--no-browser", "--skip-build", "--strict-port", "--port", str(port)],
                cwd=Path(__file__).resolve().parents[1],
                env={**os.environ, "WIZSAT_DATA_DIR": folder, "WEB_CONCURRENCY": "1"},
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            ) as server:
                try:
                    client = await asyncio.wait_for(self.connect_to_server(server, port), timeout=10)
                    self.addAsyncCleanup(client.close)
                    self.assertEqual(json.loads(await asyncio.wait_for(client.recv(), timeout=3))["type"], "hello")
                    server.send_signal(signal.SIGINT)
                    try:
                        output, _ = await asyncio.to_thread(server.communicate, timeout=5)
                    except subprocess.TimeoutExpired:
                        self.fail("Server stayed up after one SIGINT with an idle WebSocket")
                    self.assertEqual(server.returncode, 0, output)
                    self.assertIn("JobManager.shutdown completed", output)
                    self.assertIn("[wizsat] Stopped.", output)
                    self.assertNotIn("Traceback", output)
                    self.assertNotIn("timeout graceful shutdown exceeded", output)
                finally:
                    if server.poll() is None:
                        server.kill()
                        server.communicate()

    async def connect_to_server(self, server, port):
        # Newer WebSocket clients honor system proxies, even in tests.
        with mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"}):
            while server.poll() is None:
                try:
                    return await connect(f"ws://127.0.0.1:{port}/api/ws")
                except ConnectionRefusedError:
                    await asyncio.sleep(0.05)
        output, _ = server.communicate()
        self.fail(f"Server exited before the WebSocket could connect:\n{output}")


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        # The catalog probes for PyPy at start-up; a fixed answer keeps the tests off the machine's own PyPy.
        no_pypy = mock.patch("sat_web.api.find_pypy", return_value=None)
        no_pypy.start()
        self.addCleanup(no_pypy.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.client = local_client(make_settings(self.folder.name, self.make_dist(Path(self.folder.name))))
        self.client.__enter__()

    def make_dist(self, folder: Path) -> Path | None:
        """A built frontend to serve, for tests that need the page; none by default."""
        return None

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def pretend_pypy_is_available(self):
        """The server's catalog (built once at start-up, with no PyPy: see setUp) now says PyPy is available."""
        self.client.app.state.catalog["interpreters"]["pypy"] = {"available": True, "version": "3.10.14"}

    def submit(self, kind, request, status=201):
        response = self.client.post("/api/jobs", json={"kind": kind, "request": request})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def wait(self, job_id, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("done", "failed", "cancelled"):
                return job
            time.sleep(0.1)
        self.fail(f"job {job_id} did not finish")


class BlockedConsoleTests(ApiTestCase):
    """#516: a console that stops taking output (selected text in a Windows console) stopped every page."""

    def setUp(self):
        self.written, self.writing, self.unblock = [], threading.Event(), threading.Event()
        case = self

        class BlockedConsole(io.StringIO):
            def write(self, text):
                case.writing.set()
                case.unblock.wait(30)
                case.written.append(text)
                return len(text)

        console = mock.patch("sys.stderr", BlockedConsole())
        console.start()
        self.addCleanup(console.stop)
        super().setUp()
        self.addCleanup(self.unblock.set)

    def tearDown(self):
        self.unblock.set()  # first: the server writes its last lines before it ends
        super().tearDown()

    def in_time(self, action):
        """The result of `action`, which must not wait for the console."""
        result = Future()

        def run():
            try:
                result.set_result(action())
            except Exception as exc:  # noqa: BLE001 - raised again in the test; its traceback would wait for the console
                result.set_exception(exc)

        threading.Thread(target=run, daemon=True).start()
        self.assertTrue(wait_for([result], timeout=5).done, "it waits for the console")
        return result.result()

    def queued_job(self):
        manager = self.client.app.state.manager
        manager.settings = replace(manager.settings, max_parallel_jobs=0)
        return manager, manager.get(self.submit("solve", {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl", "options": {}})["id"])

    def test_a_failed_jobs_traceback_holds_up_neither_the_job_nor_the_page(self):
        manager, job = self.queued_job()
        manager._transition(job, "slot_free")
        event = RunEvent(EVENT_ERROR, "boom", payload={"traceback": "Traceback: boom\n"})

        self.in_time(lambda: manager._apply(job, event))
        self.assertTrue(self.writing.wait(5), "nothing was written to the console")
        self.assertEqual(self.in_time(manager.summaries)[0]["status"], "failed")
        self.assertEqual(self.in_time(lambda: self.client.get(f"/api/jobs/{job.id}")).json()["error"], "boom")

        self.assertEqual(self.written, [])  # the console was blocked all the time
        self.unblock.set()
        self.client.__exit__(None, None, None)  # the end of the server writes the lines that wait
        self.client.__enter__()
        self.assertIn(f"{job.label} failed:\nTraceback: boom\n", "".join(self.written))

    def test_a_stop_that_cannot_be_saved_does_not_hold_up_the_event_loop(self):
        manager, job = self.queued_job()
        with mock.patch.object(manager.store, "update_job", side_effect=sqlite3.OperationalError("database or disk is full")):
            reply = self.in_time(lambda: self.client.post(f"/api/jobs/{job.id}/cancel"))
        self.assertEqual(reply.json()["status"], "cancelled")
        self.assertTrue(self.writing.wait(5), "nothing was written to the console")


class CatalogTests(ApiTestCase):
    def test_catalog_lists_problems_solvers_and_presets(self):
        data = self.client.get("/api/catalog").json()

        self.assertEqual(len(data["problems"]), 8)
        self.assertEqual([solver["key"] for solver in data["solvers"]], ["cdcl", "dpll", "walksat", "probsat"])
        presets = {preset["key"]: preset for preset in data["presets"]}
        self.assertEqual(presets["3sat_forced_unsat"]["cases"], 100)
        self.assertEqual(data["defaults"]["benchmark_rules"][0]["seconds"], 10.0)
        graph_fields = next(p for p in data["problems"] if p["key"] == "clique")["fields"]
        self.assertEqual(graph_fields[2]["show_if"], {"graph_mode": ["manual"]})

    def test_catalog_has_the_values_of_simplify_each_with_an_explanation(self):
        field = self.client.get("/api/catalog").json()["benchmark_simplify"]
        self.assertEqual((field["name"], field["kind"], field["default"], field["sweepable"]), ("simplify", "choice", "off", True))
        self.assertEqual([choice["value"] for choice in field["choices"]], ["off", "basic", "probing", "elimination", "all"])
        self.assertTrue(all(choice["help"] for choice in field["choices"]))
        # The page finds with them which value the entries of an older benchmark ran with.
        self.assertEqual(list(field["switches"]), [choice["value"] for choice in field["choices"]])
        self.assertEqual(field["switches"]["probing"], {"simplify": True, "simplify_probing": True, "simplify_elimination": False})

    def test_catalog_says_what_a_blank_solver_seed_means(self):
        # A Solve run draws a random seed; a benchmark run derives its seed from the benchmark seed (ADR 0019, #668).
        solvers = self.client.get("/api/catalog").json()["solvers"]
        blank = {
            solver["key"]: (field["placeholder"], field["benchmark_placeholder"])
            for solver in solvers
            for field in solver["fields"]
            if field["kind"] == "seed"
        }
        self.assertLessEqual({"cdcl", "walksat", "probsat"}, set(blank))
        # Every solver with a seed option, a new one too: run_options derives the seed for all of them.
        self.assertEqual(set(blank.values()), {("random", "from the benchmark seed")})

    def catalog_with_solver_python(self, implementation, version):
        """The catalog of a server started with a stand-in interpreter as WIZSAT_SOLVER_PYTHON, and the stand-in's folder."""

        mock.patch.stopall()  # the real find_pypy, not setUp's fixed answer
        folder = tempfile.mkdtemp(dir=self.folder.name)
        fake = write_fake_python(folder, implementation, version)
        with mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": fake}):
            with local_client(make_settings(tempfile.mkdtemp(dir=self.folder.name))) as client:
                return client.get("/api/catalog"), folder

    def test_catalog_says_whether_pypy_is_available_and_never_where_it_is(self):
        response, folder = self.catalog_with_solver_python("PyPy", "3.12.15")

        self.assertEqual(response.json()["interpreters"], {"pypy": {"available": True, "version": "3.12.15"}})
        self.assertNotIn(Path(folder).name, response.text)  # the path names a folder of the owner's disk
        self.assertNotIn("fake-python", response.text)

    def test_catalog_says_so_when_pypy_is_not_available(self):
        response, _folder = self.catalog_with_solver_python("CPython", "3.12.0")

        self.assertEqual(response.json()["interpreters"], {"pypy": {"available": False, "version": None}})

    def test_the_server_looks_for_pypy_once_when_it_starts(self):
        # Not at the first catalog request: that would hold up the first page load, once per concurrent request.
        with mock.patch("sat_web.api.find_pypy", return_value=None) as probe:
            with local_client(make_settings(tempfile.mkdtemp(dir=self.folder.name))) as client:
                self.assertEqual(probe.call_count, 1)
                client.get("/api/catalog")
                client.get("/api/catalog")

        self.assertEqual(probe.call_count, 1)

    def test_catalog_declares_the_statistics(self):
        stats = {entry["key"]: entry for entry in self.client.get("/api/catalog").json()["stats"]}

        self.assertEqual(
            stats["learned_clauses"],
            {
                "key": "learned_clauses",
                "label": "Learned clauses",
                "short": "learned",
                "help": "Clauses CDCL derived from conflicts so it never repeats the same mistake.",
                "unit": "",
                "csv": True,
                "chart": True,
            },
        )
        self.assertFalse(stats["flip_break_total"]["csv"])

    def test_catalog_declares_the_cnf_features(self):
        features = self.client.get("/api/catalog").json()["cnf_features"]

        self.assertEqual([entry["key"] for entry in features], [spec.key for spec in CNF_FEATURE_SPECS])
        self.assertEqual(set(features[0]), {"key", "label", "unit", "type", "group", "meaning"})
        self.assertEqual([entry["type"] for entry in features], [spec.type for spec in CNF_FEATURE_SPECS])

    def test_cnf_features_are_read_by_hash(self):
        features = cnf_features(ProblemInstance(name="t", problem_type="test", clauses=[[1, 2], [-1]]))
        sha = features["cnf_sha256"]
        self.assertEqual(self.client.get(f"/api/cnf-features/{sha}").status_code, 404)

        store = self.client.app.state.manager.store
        store.add_cnf_features(features, "2026-12-04T00:00:00")
        store.add_cnf_features({**features, "version": features["version"] + 1, "cnf_seconds": 7.0}, "2026-12-04T00:00:01")
        response = self.client.get(f"/api/cnf-features/{sha}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {**features, "version": features["version"] + 1, "cnf_seconds": 7.0})

    def test_preview_and_field_errors(self):
        response = self.client.post("/api/problems/graph_coloring/preview", json={"params": {"nodes": 5, "probability": 1}})
        data = response.json()
        self.assertEqual(len(data["preview"]["edges"]), 10)
        self.assertEqual(data["estimate"]["variables"], 15)

        response = self.client.post("/api/problems/clique/preview", json={"params": {"nodes": 3, "target": 7}})
        self.assertEqual(response.status_code, 422)
        self.assertIn("target", response.json()["errors"])

        response = self.client.post("/api/problems/chess/preview", json={"params": {}})
        self.assertEqual(response.status_code, 422)
        self.assertIn("problem", response.json()["errors"])

    def test_a_time_limit_that_is_not_finite_is_refused(self):
        solve = {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl"}
        benchmark = {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]}
        for kind, request in (("solve", solve), ("benchmark", benchmark)):
            for value in ("inf", "nan"):
                with self.subTest(kind=kind, value=value):
                    errors = self.submit(kind, {**request, "timeout": value}, status=422)["errors"]
                    self.assertIn("timeout", errors)

    def test_an_infinite_count_is_refused(self):
        benchmark = {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]}
        rule = {"solver": "dpll", "action": "skip", "min_variables": float("inf")}
        checks = [
            ({"repeats": float("inf")}, "repeats"),
            ({"workers": float("inf")}, "workers"),
            ({"seed": float("inf")}, "seed"),
            ({"rules": [rule]}, "rules.0.min_variables"),
        ]
        for extra, field in checks:
            with self.subTest(field=field):
                # json.dumps writes the bare word Infinity, which the client's json= argument refuses.
                body = json.dumps({"kind": "benchmark", "request": {**benchmark, **extra}})
                response = self.client.post("/api/jobs", content=body, headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn(field, response.json()["errors"])

    def test_benchmark_plan(self):
        response = self.client.post(
            "/api/benchmarks/plan",
            json={"request": {"problems": ["n_queens"], "segments": [{"size": "4..8"}], "solvers": ["cdcl", "dpll"]}},
        )
        data = response.json()
        self.assertEqual((data["cases"], data["runs"]), (5, 10))
        self.assertEqual(data["largest"]["variables"], 64)

        response = self.client.post("/api/benchmarks/plan", json={"request": {"problems": ["n_queens"], "solvers": []}})
        self.assertEqual(response.status_code, 422)

    def test_frontend_not_built_page_and_api_404(self):
        self.assertEqual(self.client.get("/").status_code, 503)
        self.assertEqual(self.client.get("/api/nothing").status_code, 404)
        self.assertEqual(self.client.get("/media/logo.png").status_code, 200)


class JobTests(ApiTestCase):
    def test_a_large_dimacs_job_detail_leaves_the_text_out_and_the_request_endpoint_returns_it(self):
        # A4: the comment lines make the text 1 MB; instance.cnf would drop them, the stored request keeps them.
        text = big_dimacs_text()
        job = self.submit("solve", {"problem": "dimacs", "params": {"cnf": {"name": "big.cnf", "text": text}}, "solver": "cdcl"})
        self.assertEqual(self.wait(job["id"])["status"], "done")

        response = self.client.get(f"/api/jobs/{job['id']}")
        self.assertLess(len(response.content), 20_000)
        self.assertEqual(response.json()["request"]["params"]["cnf"], {"name": "big.cnf", "text_length": len(text)})

        full = self.client.get(f"/api/jobs/{job['id']}/request")
        self.assertEqual(full.status_code, 200, full.text)
        self.assertEqual(full.json()["params"]["cnf"], {"name": "big.cnf", "text": text})
        self.assertEqual(full.json()["solver"], "cdcl")
        self.assertEqual(self.client.get("/api/jobs/999999/request").status_code, 404)

    def test_the_full_log_gives_the_number_of_its_first_line(self):
        # #401: the client appends the live lines numbered after the full log's last line.
        job = self.submit("solve", {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl"})
        detail = self.wait(job["id"])
        # The status "done" comes before "Job done.", which waits for the worker process to end (#781).
        deadline = time.monotonic() + 60
        while detail["logs"][-1][1] != "Job done.":
            self.assertLess(time.monotonic(), deadline, detail["logs"])
            time.sleep(0.1)
            detail = self.client.get(f"/api/jobs/{job['id']}").json()

        full = self.client.get(f"/api/jobs/{job['id']}/logs").json()

        self.assertEqual(full["first"], 1)
        self.assertEqual(full["logs"], detail["logs"])
        self.assertEqual(detail["log_first"], 1)

    def test_solve_job_lifecycle(self):
        job = self.submit("solve", {"problem": "n_queens", "params": {"size": 8}, "solver": "cdcl"})
        self.assertEqual(job["label"], f"J{job['id']}")
        self.assertIn("N-Queens", job["title"])

        detail = self.wait(job["id"])
        self.assertEqual(detail["status"], "done")
        self.assertEqual(detail["result"]["status"], "SAT")
        self.assertTrue(detail["result"]["verified"])
        self.assertEqual(detail["instance"]["visual"], {"size": 8})

        cnf = self.client.get(f"/api/jobs/{job['id']}/cnf", params={"limit": 3}).json()
        self.assertEqual(cnf["lines"][0], "c N-Queens (n=8)")
        self.assertGreater(cnf["total"], 700)
        model = self.client.get(f"/api/jobs/{job['id']}/files/model.txt")
        self.assertTrue(model.text.startswith("s SATISFIABLE"))
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/files/secret.db").status_code, 404)

        self.assertEqual(self.client.delete(f"/api/jobs/{job['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}").status_code, 404)

    def test_solve_and_encode_jobs_keep_the_hash_and_store_the_features_once(self):
        # CNF-4: the instance event carries the features, the job keeps the hash, the store keeps the entry.
        solve = self.wait(self.submit("solve", {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"})["id"])
        encode = self.wait(self.submit("generate", {"problem": "n_queens", "params": {"size": 6}})["id"])

        sha = solve["instance"]["cnf_sha256"]
        self.assertEqual(len(sha), 64)
        self.assertEqual(encode["instance"]["cnf_sha256"], sha)
        self.assertNotIn("cnf_features", solve["instance"])
        entry = self.client.get(f"/api/cnf-features/{sha}")
        self.assertEqual(entry.status_code, 200)
        self.assertEqual((entry.json()["cnf_sha256"], entry.json()["error"]), (sha, None))
        self.assertEqual(entry.json()["cnf_clauses"], solve["instance"]["clauses"])

    def test_a_parallel_benchmark_stores_the_features_of_each_case_and_its_rows_carry_the_hash(self):
        # CNF-5: the pool workers' features events reach the store; the job's result names the version.
        job = self.submit("benchmark", {"problems": ["n_queens"], "segments": [{"size": "4, 5"}], "solvers": ["cdcl", "dpll"], "workers": 2})
        detail = self.wait(job["id"])

        self.assertEqual(detail["result"], {"cnf_features_version": CNF_FEATURES_VERSION})
        rows = sorted(self.client.get(f"/api/jobs/{job['id']}/rows").json()["rows"], key=lambda row: row["index"])
        hashes = [row["cnf_sha256"] for row in rows]
        self.assertEqual((hashes[0], hashes[2]), (hashes[1], hashes[3]))
        self.assertNotEqual(hashes[0], hashes[2])
        for row in rows[::2]:
            entry = self.client.get(f"/api/cnf-features/{row['cnf_sha256']}")
            self.assertEqual(entry.status_code, 200)
            self.assertEqual(entry.json()["cnf_clauses"], row["clauses"])

    def test_a_finished_solve_job_reports_its_peak_memory_and_the_catalog_explains_it(self):
        # Measured in the worker process, which runs this one solve (MEM-2).
        job = self.submit("solve", {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"})
        stats = self.wait(job["id"])["result"]["stats"]

        self.assertGreater(stats["baseline_memory_mb"], 0)
        self.assertGreaterEqual(stats["peak_memory_mb"], stats["baseline_memory_mb"])
        # The Statistics tab takes label, unit and explanation from the catalog.
        specs = {spec["key"]: spec for spec in self.client.get("/api/catalog").json()["stats"]}
        for key in ("peak_memory_mb", "baseline_memory_mb"):
            self.assertEqual(specs[key]["unit"], "MiB")
            self.assertTrue(specs[key]["label"] and specs[key]["help"])

    def test_a_finished_job_reports_the_environment_it_ran_in(self):
        job = self.submit("solve", {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"})
        detail = self.wait(job["id"])

        # Reported by the worker process, which is this interpreter (META-2).
        self.assertEqual(detail["environment"]["python_implementation"], platform.python_implementation())
        self.assertEqual(detail["environment"]["wizsat_version"], self.client.get("/api/health").json()["version"])
        # Only the detail carries it, not the job list or the live summaries.
        listed = next(item for item in self.client.get("/api/jobs").json()["jobs"] if item["id"] == job["id"])
        self.assertNotIn("environment", listed)

    def test_the_server_reads_the_machine_once_and_hands_it_to_each_job(self):
        # A worker is a fresh process: it can only know this CPU name from the server (A39).
        server_machine = {"os": "Server OS", "cpu_model": "Read by the server", "cpu_logical_cores": 2, "cpu_physical_cores": 1, "ram_total_gb": 4.0}
        with mock.patch("sat_web.manager.machine_facts", return_value=server_machine) as read:
            with local_client(make_settings(str(Path(self.folder.name) / "machine"))) as client:
                ids = [client.post("/api/jobs", json={"kind": "solve", "request": {"problem": "n_queens", "params": {"size": 4}}}).json()["id"] for _ in range(2)]
                deadline = time.monotonic() + 60
                while any(client.get(f"/api/jobs/{job_id}").json()["status"] not in ("done", "failed") for job_id in ids) and time.monotonic() < deadline:
                    time.sleep(0.1)
                details = [client.get(f"/api/jobs/{job_id}").json() for job_id in ids]
        self.assertEqual(read.call_count, 1)
        for detail in details:
            self.assertEqual(detail["status"], "done", detail["error"])
            self.assertEqual({key: detail["environment"][key] for key in server_machine}, server_machine)
            self.assertEqual(detail["environment"]["python_implementation"], platform.python_implementation())

    def test_blank_seed_is_resolved_before_queueing(self):
        job = self.submit("generate", {"problem": "random_3sat", "params": {"seed": ""}})
        detail = self.client.get(f"/api/jobs/{job['id']}").json()

        self.assertIsInstance(detail["request"]["params"]["seed"], int)
        self.assertNotIn("sat_percent", detail["request"]["params"])
        self.wait(job["id"])

    def test_invalid_jobs_are_rejected_with_field_errors(self):
        response = self.client.post("/api/jobs", json={"kind": "solve", "request": {"problem": "n_queens", "params": {"size": 0}}})
        self.assertEqual(response.status_code, 422)
        self.assertIn("size", response.json()["errors"])

        response = self.client.post("/api/jobs", json={"kind": "solve", "request": {"problem": "n_queens", "solver": "cdcl", "options": {"noise": 1}}})
        self.assertIn("options.noise", response.json()["errors"])

        response = self.client.post("/api/jobs", json={"kind": "benchmark", "request": {"problems": ["hamiltonian_path"], "segments": [{"nodes": 400, "probability": 0.1}], "solvers": ["cdcl"]}})
        self.assertEqual(response.status_code, 201)

    def test_benchmark_rows_export_and_case_rebuild(self):
        job = self.submit(
            "benchmark",
            {"problems": ["random_3sat"], "segments": [{"variables": 20, "ratio": "3, 5", "seed": 1}], "solvers": ["cdcl", "walksat"], "repeats": 1},
        )
        detail = self.wait(job["id"])
        self.assertEqual(detail["row_count"], 4)

        rows = self.client.get(f"/api/jobs/{job['id']}/rows").json()["rows"]
        self.assertEqual([row["solver"] for row in rows], ["cdcl", "walksat", "cdcl", "walksat"])

        table = list(csv.DictReader(io.StringIO(self.client.get(f"/api/jobs/{job['id']}/export.csv").text)))
        self.assertEqual(len(table), 4)
        self.assertEqual(table[0]["benchmark"], job["label"])
        self.assertNotIn("run", table[0])  # the column was called run before #290
        # Every row names the machine and software of the job (META-4).
        environment = detail["environment"]
        self.assertIsNotNone(environment)
        for row in table:
            self.assertEqual(row["python"], f"{environment['python_implementation']} {environment['python_version']}")
            self.assertEqual(row["os"], environment["os"])
            self.assertEqual(row["cores"], str(environment["cpu_logical_cores"]))
            self.assertTrue(row["wizsat_commit"].startswith(environment["git_commit"] or ""))

        case = self.client.get(f"/api/jobs/{job['id']}/rows/2/case").json()
        self.assertEqual(case["params"]["ratio"], 5.0)
        self.assertEqual(case["instance"]["clauses"], 100)
        cnf = self.client.get(f"/api/jobs/{job['id']}/rows/2/cnf").text
        self.assertIn("p cnf 20 100", cnf)

        rerun = self.client.post(f"/api/jobs/{job['id']}/rerun").json()
        self.assertEqual(self.wait(rerun["id"])["row_count"], 4)
        combined = self.client.get("/api/export.csv", params={"jobs": f"{job['id']},{rerun['id']}"}).text
        self.assertEqual(len(combined.strip().splitlines()), 9)
        combined_table = list(csv.DictReader(io.StringIO(combined)))
        self.assertEqual({row["python"] for row in combined_table}, {table[0]["python"]})
        self.assertNotIn("", {row["python"] for row in combined_table})
        # The combined export tells its benchmarks apart by the benchmark column.
        self.assertEqual([row["benchmark"] for row in combined_table], [job["label"]] * 4 + [rerun["label"]] * 4)
        self.assertEqual(self.client.get("/api/export.csv", params={"jobs": "1,x"}).status_code, 400)

    def test_a_row_made_under_the_old_repeat_rule_is_refused_not_rebuilt(self):
        from problems.random_3sat import Random3SAT

        # RPT-5 (#602): under the old rule repeat 2 ran on another instance, so a rebuild would show a wrong formula.
        job = self.submit(
            "benchmark",
            {"problems": ["random_3sat"], "segments": [{"variables": 6, "ratio": 3, "seed": 1}], "solvers": ["cdcl", "dpll"], "repeats": 2},
        )
        self.wait(job["id"])
        url = f"/api/jobs/{job['id']}/rows"
        rows = self.client.get(url).json()["rows"]
        self.assertEqual([(row["repeat"], row["solver_seed"] is None) for row in rows], [(1, False), (1, True), (2, False), (2, True)])
        store = self.client.app.state.manager.store
        # Row 0 is a repeat 1 without the key; row 2 is a repeat 2 without it; row 3 (DPLL) keeps its null.
        for index in (0, 2):
            store.add_row(job["id"], index, {key: value for key, value in rows[index].items() if key != "solver_seed"})

        with mock.patch.object(Random3SAT, "build", autospec=True, side_effect=Random3SAT.build) as build:
            for answer in ("case", "cnf"):
                refused = self.client.get(f"{url}/2/{answer}")
                self.assertEqual(refused.status_code, 409, answer)
                self.assertIn("made under the old repeat rule", refused.json()["detail"])
                self.assertIn("formula cannot be rebuilt", refused.json()["detail"])
                self.assertNotIn("content-disposition", refused.headers)
            self.assertEqual(build.call_count, 0)  # refused before anything is built
        for index in (0, 1, 3):
            for answer in ("case", "cnf"):
                self.assertEqual(self.client.get(f"{url}/{index}/{answer}").status_code, 200, (index, answer))

        export = self.submit("export", {"jobs": [job["id"]], "files": ["cnf"]})
        # Case 1 has the old row; its other row (null seed) does not save it.
        self.assertEqual(self.wait(export["id"])["result"]["mismatched_cases"], 1)

    def test_a_row_of_a_stored_suite_is_rebuilt_as_its_own_problem_after_the_cases_moved(self):
        # Before ISC-9 (#837) Independent Set had no symmetry_breaking, so this request made 6 cases and not 8.
        job = self.submit(
            "benchmark",
            {
                "problems": ["graph_coloring", "independent_set"],
                "segments": [{"graph_mode": "gnm", "nodes": "6, 7", "edge_count": 5, "seed": 1, "symmetry_breaking": "off, on"}],
                "solvers": ["cdcl"],
            },
        )
        self.wait(job["id"])
        url = f"/api/jobs/{job['id']}/rows"
        rows = self.client.get(url).json()["rows"]
        self.assertEqual([row["problem"] for row in rows], (["graph_coloring"] * 2 + ["independent_set"] * 2) * 2)
        old = {**rows[4], "case_index": 3}  # Graph Coloring, 7 nodes: case 4 of 6 then, case 5 of 8 now
        store = self.client.app.state.manager.store
        store.add_row(job["id"], 3, old)
        case = self.client.get(f"{url}/3/case").json()
        self.assertEqual((case["problem"], case["params"]["nodes"], case["params"]["symmetry_breaking"]), ("graph_coloring", 7, "off"))
        self.assertIn('"problem": "graph_coloring"', self.client.get(f"{url}/3/cnf").text.replace('":"', '": "'))

        # An old set row names no symmetry_breaking: it is rebuilt without the clauses, although the request says "on".
        params = {name: value for name, value in rows[3]["params"].items() if name != "symmetry_breaking"}
        store.add_row(job["id"], 3, {**rows[3], "params": params})
        case = self.client.get(f"{url}/3/case").json()
        self.assertEqual((case["problem"], case["params"]["symmetry_breaking"]), ("independent_set", "off"))
        self.assertEqual(case["instance"]["clauses"], rows[2]["clauses"])

    def header(self, text):
        """(variables, clauses) of a DIMACS text's clause lines: the header keeps the original variable numbers."""
        clauses = [line.split()[:-1] for line in text.splitlines() if line and line[0] not in "cp"]
        [header] = [line.split() for line in text.splitlines() if line.startswith("p cnf")]
        self.assertEqual(int(header[3]), len(clauses))
        return len({literal.lstrip("-") for clause in clauses for literal in clause}), len(clauses)

    def test_the_details_of_a_simplified_row_offer_both_formulas_and_flag_another_size(self):
        puzzle = {"problems": ["sudoku"], "segments": [{"size": 9, "source": "generated", "seed": 1}], "seed": 1}
        # The second job names the switches in its entries, without the field `simplify`.
        entries = [{"solver": "cdcl", "options": {"simplify": on, "simplify_elimination": False}} for on in (False, True)]
        for request in ({**puzzle, "simplify": ["off", "probing"], "solvers": ["cdcl"]}, {**puzzle, "solvers": entries}):
            with self.subTest(entries=request["solvers"]):
                job = self.wait(self.submit("benchmark", request)["id"])
                url = f"/api/jobs/{job['id']}/rows"
                off, on = self.client.get(url).json()["rows"]
                sizes = (on["stats"]["simplified_variables"], on["stats"]["simplified_clauses"])
                self.assertEqual("solver_options" in on, "simplify" in request)
                self.assertGreater(sizes[1], 0)

                shown = self.client.get(f"{url}/1/simplified")
                self.assertEqual(shown.json(), {"variables": sizes[0], "clauses": sizes[1], "matches": True})
                small = self.client.get(f"{url}/1/cnf", params={"version": "simplified"})
                self.assertEqual(self.header(small.text), sizes)
                self.assertIn("simplified", small.text.splitlines()[0])
                self.assertIn(f"{job['label']}_case2.simplified.cnf", small.headers["content-disposition"])
                for version in ({}, {"version": "original"}):
                    original = self.client.get(f"{url}/1/cnf", params=version)
                    self.assertEqual(self.header(original.text)[1], on["clauses"])
                    self.assertIn(f"{job['label']}_case2.cnf", original.headers["content-disposition"])

                # The run that did not simplify, a row that does not exist and an unknown version.
                for path, status in (("0/simplified", 404), ("0/cnf?version=simplified", 404), ("7/simplified", 404), ("1/cnf?version=small", 422)):
                    self.assertEqual(self.client.get(f"{url}/{path}").status_code, status, path)

                # A run from before Probing and Elimination existed names the first switch only: it ran without them.
                store = self.client.app.state.manager.store
                store.add_row(job["id"], 1, {**on, "solver_options": {"simplify": True}})
                early = self.client.get(f"{url}/1/simplified")
                self.assertEqual((early.status_code, early.json().get("matches")), (200, False))

                # Made by an older version of the steps: the formula built again has another size.
                for name in ("simplified_variables", "simplified_clauses"):
                    store.add_row(job["id"], 1, {**on, "stats": {**on["stats"], name: on["stats"][name] + 1}})
                    self.assertIs(self.client.get(f"{url}/1/simplified").json()["matches"], False, name)
                    refused = self.client.get(f"{url}/1/cnf", params={"version": "simplified"})
                    self.assertEqual(refused.status_code, 409)
                    self.assertIn("another size", refused.json()["detail"])
                    self.assertEqual(self.client.get(f"{url}/1/cnf").status_code, 200)

    def test_a_benchmark_with_simplify_values_reruns_with_them(self):
        request = {"problems": ["n_queens"], "segments": [{"size": 4}], "simplify": ["off", "basic", "all"], "solvers": ["cdcl", "dpll"]}
        plan = self.client.post("/api/benchmarks/plan", json={"request": request}).json()
        self.assertEqual((plan["runs"], len(set(plan["solvers"]))), (6, 6))
        first = self.wait(self.submit("benchmark", request)["id"])
        again = self.wait(self.client.post(f"/api/jobs/{first['id']}/rerun").json()["id"])
        self.assertEqual(again["request"], first["request"])
        self.assertEqual(first["title"], "N-Queens: 1 cases x 2 solvers")
        labels = [[row["solver_label"] for row in self.client.get(f"/api/jobs/{job['id']}/rows").json()["rows"]] for job in (first, again)]
        self.assertEqual(labels, [plan["solvers"]] * 2)
        self.assertEqual(self.submit("benchmark", {**request, "title": "Mine"})["title"], "Mine")
        reply = self.submit("benchmark", {**request, "simplify": ["fast"]}, status=422)
        self.assertEqual(list(reply["errors"]), ["simplify"])

    def test_a_running_benchmark_serves_its_rows_from_the_store_and_keeps_no_list(self):
        # A42 (#578): the job kept every row in the server's memory until it ended.
        job = self.submit(
            "benchmark",
            # The first case ends at once; the second runs until it is cancelled.
            {"problems": ["random_3sat"], "segments": [{"variables": "20, 250", "ratio": 4.26, "mode": "random", "seed": 3}], "solvers": ["dpll"], "timeout": None},
        )
        manager = self.client.app.state.manager
        deadline = time.monotonic() + 60
        while self.client.get(f"/api/jobs/{job['id']}").json()["row_count"] < 1 and time.monotonic() < deadline:
            time.sleep(0.05)

        rows = self.client.get(f"/api/jobs/{job['id']}/rows").json()["rows"]
        case = self.client.get(f"/api/jobs/{job['id']}/rows/0/case")
        missing = self.client.get(f"/api/jobs/{job['id']}/rows/1/case")
        lists = [name for name, value in vars(manager.get(job["id"])).items() if isinstance(value, list)]
        detail = self.client.get(f"/api/jobs/{job['id']}").json()

        self.assertEqual((detail["status"], detail["row_count"]), ("running", 1))  # still running after the reads
        self.assertEqual([(row["index"], row["variables"]) for row in rows], [(0, 20)])
        self.assertEqual(case.status_code, 200, case.text)
        self.assertEqual((case.json()["row"], case.json()["params"]["variables"]), (rows[0], 20))
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(lists, [])
        self.client.post(f"/api/jobs/{job['id']}/cancel")
        self.wait(job["id"], timeout=15)

    def test_the_rows_reply_is_the_stored_text_sent_in_batches(self):
        # #620: parsing the rows of a big benchmark and encoding them again held up every other request.
        manager = self.client.app.state.manager
        with mock.patch.object(manager, "_schedule"):  # stays queued: the test stores the rows itself
            job = self.submit("benchmark", {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]})
        url = f"/api/jobs/{job['id']}/rows"
        self.assertEqual(self.client.get(url).json(), {"job_id": job["id"], "label": job["label"], "rows": []})
        for count in (1, 2, 5):  # with batches of 2: a part of one, exactly one, and three
            with self.subTest(rows=count):
                stored = [{"index": index, "case_label": 'n = 4, "\u015f"'} for index in range(count)]
                for row in stored:
                    manager.store.add_row(job["id"], row["index"], row)
                with mock.patch("sat_web.store.ROW_BATCH", 2), mock.patch.object(manager, "rows", side_effect=AssertionError("parsed the rows")):
                    reply = self.client.get(url)
                self.assertEqual(reply.headers["content-type"], "application/json")
                self.assertEqual(reply.json(), {"job_id": job["id"], "label": job["label"], "rows": stored})

    def test_a_number_json_has_no_word_for_is_null_in_the_rows_reply(self):
        # json.dumps stores Infinity and NaN as bare words, which a browser's JSON parser refuses.
        manager = self.client.app.state.manager
        with mock.patch.object(manager, "_schedule"):
            job = self.submit("benchmark", {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]})
        for index, value in enumerate((float("inf"), float("-inf"), float("nan"), "Infinity", 1.5)):
            manager.store.add_row(job["id"], index, {"index": index, "timeout": value})

        def refuse(word):
            raise AssertionError(f"not JSON: {word}")

        rows = json.loads(self.client.get(f"/api/jobs/{job['id']}/rows").text, parse_constant=refuse)["rows"]
        self.assertEqual([row["timeout"] for row in rows], [None, None, None, "Infinity", 1.5])

    def test_a_large_seed_is_exact_and_may_come_as_text(self):
        # #649: the frontend holds a seed above 2**53 - 1 as text, because a JavaScript number would round it,
        # and sends that text back. The server reads it as the number, and replies with the exact number.
        big = 2**53 + 1
        job = self.submit("benchmark", {
            "problems": ["random_3sat"], "segments": [{"variables": 20, "ratio": 3, "seed": ""}], "seed": str(big),
            "solvers": [{"solver": "walksat", "options": {"random_seed": str(big)}}],
        })
        self.assertEqual(self.wait(job["id"])["request"]["seed"], big)
        row = self.client.get(f"/api/jobs/{job['id']}/rows").json()["rows"][0]
        self.assertEqual((row["params"]["seed"], row["solver_seed"]), (big, big))
        params = {**row["params"], "seed": str(row["params"]["seed"])}
        solve = self.submit("solve", {"problem": "random_3sat", "params": params, "solver": "walksat", "options": {"random_seed": str(big)}})
        request = self.wait(solve["id"])["request"]
        self.assertEqual((request["params"]["seed"], request["options"]["random_seed"]), (big, big))

    def benchmark_with_rows(self, all_params):
        """A queued benchmark whose rows the test stores itself, one for each entry of `all_params`."""
        manager = self.client.app.state.manager
        with mock.patch.object(manager, "_schedule"):
            job = self.submit("benchmark", {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]})
        rows = [
            BenchmarkRow(index, index, "n_queens", f'n = 4, "{index}"', params, 1, "cdcl", "CDCL", "SAT", 0.5, 16, 80).to_dict()
            for index, params in enumerate(all_params)
        ]
        for row in rows:
            manager.store.add_row(job["id"], row["index"], row)
        return job, rows

    def test_a_csv_is_built_in_batches_off_the_event_loop_and_its_text_does_not_change(self):
        # #624: a CSV of a very large benchmark held up every other request, Stop included.
        first, first_rows = self.benchmark_with_rows([{"size": 4}] * 4 + [{"size": 4, "late": 1}])
        second, second_rows = self.benchmark_with_rows([{"other": 2, "size": 4}] * 2)
        empty, _ = self.benchmark_with_rows([])
        for job, rows in ((first, first_rows), (second, second_rows)):
            for row in rows:
                row["benchmark_label"] = job["label"]
        on_the_loop = []
        run_values = export._run_values

        def recorded(*args):
            try:
                asyncio.get_running_loop()
                on_the_loop.append(True)
            except RuntimeError:  # a pool thread has no loop
                on_the_loop.append(False)
            return run_values(*args)

        cases = (
            (f"/api/jobs/{first['id']}/export.csv", first_rows, f"{first['label']}_benchmark.csv"),
            (f"/api/export.csv?jobs={first['id']},{second['id']}", first_rows + second_rows, f"benchmark_{first['label']}_{second['label']}.csv"),
            (f"/api/jobs/{empty['id']}/export.csv", [], f"{empty['label']}_benchmark.csv"),
            ("/api/export.csv?jobs=", [], "benchmark_empty.csv"),
        )
        for url, rows, filename in cases:
            with self.subTest(url=url):
                expected = export.rows_to_csv(rows)
                on_the_loop.clear()
                with mock.patch("sat_web.store.ROW_BATCH", 2), mock.patch("sat_core.export._run_values", side_effect=recorded):
                    reply = self.client.get(url)
                self.assertEqual(on_the_loop, [False] * len(rows))
                self.assertEqual(reply.text, expected)
                self.assertEqual(reply.headers["content-type"], "text/csv; charset=utf-8")
                self.assertEqual(reply.headers["content-disposition"], f'attachment; filename="{filename}"')

    def test_a_csv_of_a_benchmark_deleted_before_the_download_starts_is_a_404_not_an_empty_file(self):
        job, _ = self.benchmark_with_rows([{"size": 4}])
        manager = self.client.app.state.manager
        row_texts = manager.store.row_texts
        for path in (f"/api/jobs/{job['id']}/export.csv", f"/api/export.csv?jobs={job['id']}"):
            with self.subTest(path=path):
                kept = dict(manager.jobs)

                def read_then_delete(job_id):
                    yield from row_texts(job_id)
                    manager.jobs.pop(job_id)

                with mock.patch.object(manager.store, "row_texts", side_effect=read_then_delete):
                    self.assertEqual(self.client.get(path).status_code, 404)
                manager.jobs.update(kept)

    def test_cancel_a_running_job(self):
        job = self.submit(
            "solve",
            {"problem": "random_3sat", "params": {"variables": 250, "ratio": 4.26, "mode": "random", "seed": 3}, "solver": "dpll", "timeout": None},
        )
        deadline = time.monotonic() + 30
        while self.client.get(f"/api/jobs/{job['id']}").json()["status"] != "running" and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.client.delete(f"/api/jobs/{job['id']}").status_code, 409)

        self.client.post(f"/api/jobs/{job['id']}/cancel")
        self.assertEqual(self.wait(job["id"], timeout=15)["status"], "cancelled")

    def test_a_worker_that_dies_without_reporting_fails_its_job(self):
        # For example killed for memory: no final event ever arrives (audit item A7).
        job = self.submit(
            "benchmark",
            {
                "problems": ["random_3sat"],
                "segments": [{"variables": 250, "ratio": 4.26, "mode": "random", "seed": 3}],
                "solvers": ["dpll"],
                "timeout": None,
            },
        )
        manager = self.client.app.state.manager
        deadline = time.monotonic() + 30
        while (manager.get(job["id"]).process is None or not manager.get(job["id"]).process.is_alive()) and time.monotonic() < deadline:
            time.sleep(0.05)
        manager.get(job["id"]).process.kill()

        finished = self.wait(job["id"], timeout=15)
        self.assertEqual(finished["status"], "failed")
        self.assertIn("stopped unexpectedly", finished["error"])
        # The slot is free again: the next job runs.
        self.assertEqual(self.wait(self.submit("solve", {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"})["id"])["status"], "done")

    def test_skip_case_skips_the_running_case_and_no_other(self):
        # Through the real server and job processes, which share the time of the press (#850).
        for workers in (1, 2):
            with self.subTest(workers=workers):
                # WalkSAT never ends on 3 queens (UNSAT), so case 1 of 4 runs until the Skip.
                job = self.submit("benchmark", {
                    "problems": ["n_queens"],
                    "segments": [{"size": 3}, {"size": "4..6"}],
                    "solvers": [{"solver": "walksat", "options": {"max_tries": 1_000_000}}, "cdcl"],
                    "workers": workers,
                })
                # With one worker case 1 blocks the others; with two they end first, so the Skip meets case 1 alone.
                ready = (lambda job: job["row_count"] == 6) if workers == 2 else (lambda job: any("encoded in" in line for _, line in job["logs"]))
                deadline = time.monotonic() + 60
                while not ready(self.client.get(f"/api/jobs/{job['id']}").json()):
                    self.assertLess(time.monotonic(), deadline, "case 1 never ran alone")
                    time.sleep(0.05)

                self.assertEqual(self.client.post(f"/api/jobs/{job['id']}/skip").status_code, 200)

                self.assertEqual(self.wait(job["id"])["status"], "done")
                rows = sorted(self.client.get(f"/api/jobs/{job['id']}/rows").json()["rows"], key=lambda row: row["index"])
                self.assertEqual([row["status"] for row in rows], ["SKIPPED"] * 2 + ["SAT"] * 6)
                self.assertEqual({row["rule"] for row in rows[:2]}, {"skipped by user"})

    def test_a_skip_counts_from_before_the_wait_for_the_lock(self):
        # #850: a case that starts while the request waits for the manager's lock is not the one the user meant.
        manager = self.client.app.state.manager
        job = Job(id=1, kind="benchmark", title="t", request={}, created_at="", workdir=Path(self.folder.name), status="running", skip_time=SkipTime())
        manager.jobs[1] = job
        self.addCleanup(manager.jobs.pop, 1)
        lock, taken = manager.lock, []

        class NotedLock:
            def __enter__(self):
                # The event loop takes the lock every 0.2 s too, for flush_summaries: not a wait of the request.
                if sys._getframe(1).f_code.co_name != "flush_summaries":
                    taken.append(time.perf_counter())
                lock.acquire()

            def __exit__(self, *_):
                lock.release()

        with mock.patch.object(manager, "lock", NotedLock()):
            self.assertEqual(self.client.post("/api/jobs/1/skip").status_code, 200)

        self.assertGreater(job.skip_time.value, 0.0)
        self.assertLessEqual(job.skip_time.value, taken[0])
        self.assertEqual(self.client.post("/api/jobs/999999/skip").status_code, 404)

    def test_parallel_benchmark_job_runs_and_cancels(self):
        job = self.submit(
            "benchmark",
            {"problems": ["n_queens"], "segments": [{"size": "4..9"}], "solvers": ["cdcl", "dpll"], "workers": 2},
        )
        detail = self.wait(job["id"])
        self.assertEqual(detail["status"], "done")
        rows = self.client.get(f"/api/jobs/{job['id']}/rows").json()["rows"]
        self.assertEqual(sorted(row["index"] for row in rows), list(range(12)))

        slow = self.submit(
            "benchmark",
            {
                "problems": ["random_3sat"],
                "segments": [{"variables": 250, "ratio": 4.26, "mode": "random", "seed": "1..20"}],
                "solvers": ["dpll"],
                "timeout": None,
                "rules": [],
                "workers": 2,
            },
        )
        deadline = time.monotonic() + 30
        while self.client.get(f"/api/jobs/{slow['id']}").json()["status"] != "running" and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(1.5)  # let the workers start solving
        self.client.post(f"/api/jobs/{slow['id']}/cancel")
        self.assertEqual(self.wait(slow["id"], timeout=15)["status"], "cancelled")

    def test_queue_respects_parallel_limit_and_clear(self):
        jobs = [self.submit("solve", {"problem": "n_queens", "params": {"size": 6}, "solver": "cdcl"}) for _ in range(3)]
        statuses = [job["status"] for job in self.client.get("/api/jobs").json()["jobs"]]
        self.assertLessEqual(statuses.count("running"), 2)

        for job in jobs:
            self.wait(job["id"])
        deleted = self.client.post("/api/jobs/clear", json={}).json()["deleted"]
        self.assertEqual(sorted(deleted), sorted(job["id"] for job in jobs))

    def test_a_delete_that_loses_a_race_with_another_delete_answers_404(self):
        # #362: the second of two concurrent deletes found the job, then the first removed it.
        job = self.submit("solve", {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"})
        self.wait(job["id"])
        manager = self.client.app.state.manager
        stale = manager.get(job["id"])
        self.assertEqual(self.client.delete(f"/api/jobs/{job['id']}").status_code, 204)

        with mock.patch.object(manager, "get", return_value=stale):
            response = self.client.delete(f"/api/jobs/{job['id']}")

        self.assertEqual(response.status_code, 404, response.text)

    def test_clear_with_ids_deletes_those_finished_jobs_and_skips_the_rest(self):
        # #367: one request for the finished jobs that the Jobs list shows.
        request = {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"}
        shown, hidden, gone = (self.submit("solve", request) for _ in range(3))
        for job in (shown, hidden, gone):
            self.wait(job["id"])
        self.client.delete(f"/api/jobs/{gone['id']}")
        active = self.submit(
            "benchmark",
            {"problems": ["random_3sat"], "segments": [{"variables": 250, "ratio": 4.26, "mode": "random", "seed": "1..20"}], "solvers": ["dpll"], "timeout": None, "rules": []},
        )

        response = self.client.post("/api/jobs/clear", json={"ids": [shown["id"], gone["id"], active["id"], 9999]})

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["deleted"], [shown["id"]])
        listed = {job["id"] for job in self.client.get("/api/jobs").json()["jobs"]}
        self.assertEqual(listed, {hidden["id"], active["id"]})
        self.client.post(f"/api/jobs/{active['id']}/cancel")
        self.wait(active["id"])

    def test_numbering_restarts_only_when_no_jobs_are_left(self):
        request = {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"}
        first = self.submit("solve", request)
        second = self.submit("solve", request)
        self.assertEqual(second["id"], first["id"] + 1)
        self.wait(first["id"])
        self.wait(second["id"])

        # Deleting the newest job does not hand its number out again.
        self.client.delete(f"/api/jobs/{second['id']}")
        self.assertEqual(self.submit("solve", request)["id"], second["id"] + 1)

        # Refused while any job exists.
        response = self.client.post("/api/jobs/reset-numbering")
        self.assertEqual(response.status_code, 409)
        self.assertIn("Delete every job first", response.json()["detail"])

        for job in self.client.get("/api/jobs").json()["jobs"]:
            self.wait(job["id"])
        self.client.post("/api/jobs/clear", json={})
        leftover = Path(self.folder.name) / "jobs" / "1"
        leftover.mkdir(parents=True, exist_ok=True)
        (leftover / "instance.cnf").write_text("stale")

        self.assertEqual(self.client.post("/api/jobs/reset-numbering").status_code, 204)
        restarted = self.submit("solve", request)
        self.assertEqual(restarted["id"], 1)
        self.assertEqual(restarted["label"], "J1")
        detail = self.wait(1)
        self.assertEqual(detail["result"]["status"], "SAT")
        self.assertNotEqual((leftover / "instance.cnf").read_text(), "stale")

    # Simplifying leaves 131 clauses of it.
    PUZZLE = {"problem": "sudoku", "params": {"size": 9, "source": "generated", "seed": 1}}

    def test_encode_only_with_simplify_first_serves_both_formulas_and_their_features(self):
        switches = {"simplify": True, "simplify_probing": True, "simplify_elimination": True}
        job = self.wait(self.submit("generate", {**self.PUZZLE, "simplify": switches})["id"])
        url = f"/api/jobs/{job['id']}"
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["request"]["simplify"], switches)

        shown = job["instance"]["simplified"]
        self.assertLess(shown["clauses"], job["instance"]["clauses"])
        # The download keeps its name in the address, as every call that reads a CNF does.
        for version, clauses, sha256, name in (
            ({}, job["instance"]["clauses"], job["instance"]["cnf_sha256"], "instance.cnf"),
            ({"version": "original"}, job["instance"]["clauses"], job["instance"]["cnf_sha256"], "instance.cnf"),
            ({"version": "simplified"}, shown["clauses"], shown["cnf_sha256"], "instance.simplified.cnf"),
        ):
            with self.subTest(version=version):
                page = self.client.get(f"{url}/cnf", params={"limit": 5, **version}).json()
                [header] = [line for line in page["lines"] if line.startswith("p cnf")]
                self.assertEqual(header.split()[3], str(clauses))
                file = self.client.get(f"{url}/files/instance.cnf", params=version)
                self.assertEqual(file.text.splitlines()[:5], page["lines"])
                self.assertIn(f'{job["label"]}_{name}', file.headers["content-disposition"])
                self.assertEqual(self.client.get(f"/api/cnf-features/{sha256}").json()["cnf_clauses"], clauses)
        self.assertEqual(self.client.get(f"{url}/cnf", params={"version": "smaller"}).status_code, 422)

    def test_a_job_that_did_not_simplify_has_no_simplified_formula(self):
        job = self.wait(self.submit("generate", {**self.PUZZLE, "simplify": {"simplify": False}})["id"])
        url = f"/api/jobs/{job['id']}"
        self.assertIsNone(job["instance"]["simplified"])
        self.assertEqual(self.client.get(f"{url}/cnf", params={"version": "simplified"}).status_code, 404)
        self.assertEqual(self.client.get(f"{url}/files/instance.cnf", params={"version": "simplified"}).status_code, 404)

    def test_a_solve_with_simplify_first_serves_the_formula_the_solver_got_and_rerun_keeps_it(self):
        first = self.wait(self.submit("solve", {**self.PUZZLE, "solver": "cdcl", "options": {"simplify": True}})["id"])
        again = self.wait(self.client.post(f"/api/jobs/{first['id']}/rerun").json()["id"])
        for job in (first, again):
            with self.subTest(job["label"]):
                self.assertTrue(job["result"]["verified"])
                self.assertEqual(job["instance"]["simplified"]["clauses"], job["result"]["stats"]["simplified_clauses"])
                page = self.client.get(f"/api/jobs/{job['id']}/cnf", params={"version": "simplified"}).json()
                [header] = [line for line in page["lines"] if line.startswith("p cnf")]
                self.assertEqual(header.split()[3], str(job["result"]["stats"]["simplified_clauses"]))

    def test_a_bad_switch_of_an_encode_request_is_refused_by_name(self):
        reply = self.submit("generate", {**self.PUZZLE, "simplify": {"simplify": "maybe"}}, status=422)
        self.assertEqual(list(reply["errors"]), ["simplify.simplify"])

    def test_websocket_streams_job_events(self):
        with self.client.websocket_connect(f"ws://{LOCAL}/api/ws") as socket:
            hello = socket.receive_json()
            self.assertEqual(hello["type"], "hello")
            socket.send_text("ignored by the read-only socket")
            job = self.submit("solve", {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"})
            seen = set()
            revs = []
            environments = []
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                message = socket.receive_json()
                for event in message["events"]:
                    seen.add(event["type"])
                    if event["type"] == "environment":
                        environments.append(event)
                    if event["type"] == "job" and event["job"]["id"] == job["id"]:
                        revs.append(event["job"]["rev"])
                        if event["job"]["status"] == "done":
                            deadline = 0
            self.assertTrue({"job", "log", "instance", "result", "environment"} <= seen)
            # A page opened while the job was queued gets the environment here (A38); it is not in the summaries.
            self.assertEqual([event["job_id"] for event in environments], [job["id"]])
            self.assertEqual(environments[0]["environment"]["python_implementation"], platform.python_implementation())
            # Every published summary is newer than the last, so clients can drop stale copies.
            self.assertEqual(revs, sorted(set(revs)))
            self.assertIn(job["rev"], revs)
            # The exit of the worker publishes the job once more, and it can come just after the done summary (#734).
            self.assertIn(self.client.get(f"/api/jobs/{job['id']}").json()["rev"], (revs[-1], revs[-1] + 1))


class TagTests(ApiTestCase):
    """The tag of a benchmark over HTTP (plan tagged-benchmarks, requirements 1, 3, 4 and 5; ADR 0020)."""

    BENCHMARK = {"problems": ["n_queens"], "segments": [{"size": "4, 5"}], "solvers": ["cdcl", "walksat"], "seed": 3}

    def start(self, tag, request=None, kind="benchmark", status=201):
        response = self.client.post("/api/jobs", json={"kind": kind, "request": request or self.BENCHMARK, "tag": tag})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def set_tag(self, job_id, body, status=200):
        response = self.client.patch(f"/api/jobs/{job_id}", json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_a_tag_is_set_at_the_start_and_changed_and_removed_after_the_run(self):
        job = self.start("  encodings ")
        self.assertEqual(job["tag"], "encodings")
        self.assertEqual(self.wait(job["id"])["tag"], "encodings")

        self.assertEqual(self.set_tag(job["id"], {"tag": "speed"})["tag"], "speed")
        [listed] = self.client.get("/api/jobs").json()["jobs"]
        self.assertEqual(listed["tag"], "speed")
        self.assertGreater(listed["rev"], job["rev"])  # published, so open pages show it
        self.assertIsNone(self.set_tag(job["id"], {"tag": None})["tag"])
        self.assertIsNone(self.start(None)["tag"])

    def test_a_tag_is_one_line_of_1_to_60_characters(self):
        job = self.start("x" * 60)
        self.wait(job["id"])
        for tag in ("", "  ", "x" * 61, "two\nlines", "two\u2028lines", "a\tb", "a\x00b", "\u200b"):
            with self.subTest(tag=tag):
                self.assertEqual(list(self.start(tag, status=422)["errors"]), ["tag"])
                self.assertEqual(list(self.set_tag(job["id"], {"tag": tag}, status=422)["errors"]), ["tag"])
        for body in ({}, {"tag": 5}):  # a body without the key must not remove the tag
            self.set_tag(job["id"], body, status=422)
        for path in ("/api/jobs", f"/api/jobs/{job['id']}"):
            body = json.dumps({"kind": "benchmark", "request": self.BENCHMARK, "tag": "\ud800"})
            response = self.client.request("POST" if path == "/api/jobs" else "PATCH", path, content=body, headers={"content-type": "application/json"})
            self.assertEqual(response.status_code, 422, response.text)
        [listed] = self.client.get("/api/jobs").json()["jobs"]
        self.assertEqual(listed["tag"], "x" * 60)

    def test_only_a_benchmark_can_have_a_tag(self):
        solve = {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl"}
        source = self.start(None)
        self.wait(source["id"])
        for kind, request in (("solve", solve), ("generate", {"problem": "n_queens", "params": {"size": 4}}), ("export", {"jobs": [source["id"]]})):
            with self.subTest(kind=kind):
                self.assertEqual(list(self.start("a", request, kind, status=422)["errors"]), ["tag"])
        self.assertEqual(len(self.client.get("/api/jobs").json()["jobs"]), 1)

        job = self.start(None, solve, "solve")
        self.wait(job["id"])
        for tag in ("a", None):
            self.assertEqual(list(self.set_tag(job["id"], {"tag": tag}, status=422)["errors"]), ["tag"])
        self.assertIsNone(self.client.get(f"/api/jobs/{job['id']}").json()["tag"])

    def test_tagged_benchmarks_run_one_after_another(self):
        # Two slots (make_settings), so without the rule the second one starts beside the first.
        jobs = [self.start(tag) for tag in ("a", "b", "a")]
        first, second, third = (self.wait(job["id"]) for job in jobs)

        self.assertEqual([job["status"] for job in (first, second, third)], ["done"] * 3)
        ended = [self.client.app.state.manager.get(job["id"]).finished_at for job in (first, second)]
        self.assertGreaterEqual(second["started_at"], ended[0])
        self.assertGreaterEqual(third["started_at"], ended[1])

    def test_the_tag_of_a_running_benchmark_is_a_409_and_of_an_unknown_one_a_404(self):
        slow = self.start("a", {"problems": ["n_queens"], "segments": [{"size": 60}], "solvers": ["dpll"]})
        self.set_tag(slow["id"], {"tag": "b"}, status=409)
        self.set_tag(slow["id"], {"tag": None}, status=409)
        self.client.post(f"/api/jobs/{slow['id']}/cancel")
        self.assertEqual(self.wait(slow["id"])["tag"], "a")
        self.set_tag(99, {"tag": "b"}, status=404)

    def test_a_tag_that_the_database_cannot_save_says_why(self):
        job = self.start("a")
        self.wait(job["id"])
        for reason, status in (("database or disk is full", 507), ("database is locked", 500)):
            with mock.patch.object(self.client.app.state.manager.store, "update_job", side_effect=sqlite3.OperationalError(reason)):
                self.assertIn(reason, self.set_tag(job["id"], {"tag": "b"}, status=status)["detail"])
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}").json()["tag"], "a")

    def test_a_start_that_would_mix_interpreters_names_the_tag_and_its_interpreter(self):
        self.pretend_pypy_is_available()
        self.wait(self.start("encodings")["id"])

        message = self.start("encodings", {**self.BENCHMARK, "interpreter": "pypy"}, status=422)["errors"]["tag"]

        self.assertIn('"encodings"', message)
        self.assertIn("Python", message)
        self.assertEqual(len(self.client.get("/api/jobs").json()["jobs"]), 1)

    def test_a_tag_changes_no_request_no_row_and_no_export(self):
        plain, tagged = self.start(None), self.start("a")
        details = [self.wait(job["id"]) for job in (plain, tagged)]
        self.assertEqual(details[0]["request"], details[1]["request"])

        def runs(job):
            text = self.client.get(f"/api/jobs/{job['id']}/export.csv").text
            measured = ("benchmark", "started_at")
            return [
                {name: value for name, value in row.items() if name not in measured and not re.search("seconds|elapsed|time|_mb|per_", name)}
                for row in csv.DictReader(io.StringIO(text))
            ]

        self.assertEqual(len(runs(plain)), 4)
        self.assertEqual(runs(plain), runs(tagged))

        export = self.submit("export", {"jobs": [tagged["id"]], "files": []})
        self.wait(export["id"])
        archive = self.client.get(f"/api/jobs/{export['id']}/files/export.zip").content
        with zipfile.ZipFile(io.BytesIO(archive)) as unpacked:
            self.assertNotIn("tag", json.loads(unpacked.read("manifest.json"))["benchmarks"][0])
        self.set_tag(tagged["id"], {"tag": "b"})
        # The same export is found again: its fingerprint holds no tag.
        self.assertEqual(self.submit("export", {"jobs": [tagged["id"]], "files": []})["id"], export["id"])
        self.assertIs(self.client.get(f"/api/jobs/{export['id']}").json()["outdated"], False)


def by_file(estimate):
    return {file["name"]: file["bytes"] for file in estimate["files"]}



class GroupTests(ApiTestCase):
    """Many tagged benchmarks from one call (plan tagged-benchmarks, requirements 11 and 15)."""

    BENCHMARK = {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"], "seed": 3}

    def start(self, *requests, status=201, **fields):
        benchmarks = [{"title": f"B{place}", "request": request} for place, request in enumerate(requests)]
        body = {"tag": "a", "interpreter": "python", "workers": 1, "benchmarks": benchmarks, **fields}
        response = self.client.post("/api/benchmarks/group", json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def jobs(self):
        return self.client.get("/api/jobs").json()["jobs"]

    def test_a_group_starts_and_runs_one_after_another(self):
        started = self.start(self.BENCHMARK, self.BENCHMARK, self.BENCHMARK, tag=" encodings ")["jobs"]

        self.assertEqual([(job["id"], job["title"], job["tag"]) for job in started], [(1, "B0", "encodings"), (2, "B1", "encodings"), (3, "B2", "encodings")])
        ended = [self.wait(job["id"]) for job in started]
        self.assertEqual([job["status"] for job in ended], ["done"] * 3)
        manager = self.client.app.state.manager
        for before, after in zip(ended, ended[1:]):
            self.assertGreaterEqual(after["started_at"], manager.get(before["id"]).finished_at)

    def test_the_interpreter_and_the_workers_of_the_group_replace_those_of_each_request(self):
        self.pretend_pypy_is_available()
        self.client.app.state.manager.settings.max_parallel_jobs = 0
        requests = [{**self.BENCHMARK, "interpreter": "python", "workers": 2}, self.BENCHMARK]

        def stored(**fields):
            started = self.start(*requests, interpreter="pypy", **fields)["jobs"]
            details = [self.client.get(f"/api/jobs/{job['id']}").json()["request"] for job in started]
            return [(request["interpreter"], request["workers"]) for request in details]

        with mock.patch("sat_core.benchmark.max_workers", return_value=4):
            self.assertEqual(stored(workers=3), [("pypy", 3), ("pypy", 3)])
            self.assertEqual(stored(workers=None), [("pypy", 2), ("pypy", 1)])  # as in each request

    def test_one_refused_benchmark_is_named_by_its_place_and_no_job_exists(self):
        alone = self.client.post("/api/jobs", json={"kind": "benchmark", "request": {**self.BENCHMARK, "solvers": []}}).json()["errors"]
        refused = self.start(self.BENCHMARK, self.BENCHMARK, {**self.BENCHMARK, "solvers": []}, status=422)

        self.assertEqual(refused["errors"], {"benchmarks.2.solvers": alone["solvers"]})
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.start(self.BENCHMARK)["jobs"][0]["id"], 1)  # the refused start used up no job number

        # This server has no PyPy (setUp).
        self.assertEqual(list(self.start(self.BENCHMARK, interpreter="pypy", tag="b", status=422)["errors"]), ["benchmarks.0.interpreter"])

    def test_a_group_needs_a_tag_and_a_benchmark(self):
        for tag in ("", "  ", "two\nlines", "x" * 61):
            self.assertEqual(list(self.start(self.BENCHMARK, tag=tag, status=422)["errors"]), ["tag"])
        self.start(self.BENCHMARK, tag=None, status=422)
        self.assertEqual(list(self.start(status=422)["errors"]), ["benchmarks"])
        self.assertEqual(self.jobs(), [])

    def test_a_tag_in_use_on_another_interpreter_is_refused_by_name(self):
        self.pretend_pypy_is_available()
        self.start(self.BENCHMARK)

        refused = self.start(self.BENCHMARK, self.BENCHMARK, interpreter="pypy", status=422)["errors"]

        self.assertEqual(list(refused), ["tag"])
        self.assertIn('"a"', refused["tag"])
        self.assertIn("Python", refused["tag"])
        self.assertEqual(len(self.jobs()), 1)

    def test_a_group_that_the_database_cannot_store_says_why(self):
        for reason, status in (("database or disk is full", 507), ("database is locked", 500)):
            refused = mock.patch.object(self.client.app.state.manager.store, "insert_job", side_effect=sqlite3.OperationalError(reason))
            with refused, self.assertLogs("sat_web.api", "ERROR"):
                self.assertIn(reason, self.start(self.BENCHMARK, status=status)["detail"])
        self.assertEqual(self.jobs(), [])

    def call(self, action, tag="a", status=200):
        response = self.client.post(f"/api/benchmarks/group/{action}", json={"tag": tag})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_stop_all_stops_the_running_benchmark_and_cancels_the_waiting_ones(self):
        endless = {"problems": ["n_queens"], "segments": [{"size": 60}], "solvers": ["dpll"]}
        started = self.start(endless, endless, endless)["jobs"]
        other = self.client.post("/api/jobs", json={"kind": "benchmark", "request": self.BENCHMARK, "tag": "b"}).json()

        stopped = self.call("stop", " a ")["jobs"]

        self.assertEqual([(job["id"], job["status"]) for job in stopped], [(1, "cancelling"), (2, "cancelled"), (3, "cancelled")])
        ended = [self.wait(job["id"]) for job in started]
        self.assertEqual([(job["status"], job["tag"]) for job in ended], [("cancelled", "a")] * 3)
        self.assertIsNotNone(ended[0]["started_at"])
        self.assertEqual([job["started_at"] for job in ended[1:]], [None, None])
        self.assertEqual(self.wait(other["id"])["status"], "done")  # the other tag goes on
        self.assertEqual(self.call("stop")["jobs"], [])  # nothing is left to stop

    def finish(self, *statuses, tag="a", request=None):
        """Benchmarks of `tag` that never ran, put into these statuses. New ones stay queued."""

        self.client.app.state.manager.settings.max_parallel_jobs = 0
        jobs = self.start(*[request or self.BENCHMARK] * len(statuses), tag=tag)["jobs"]
        for job, status in zip(jobs, statuses):
            self.client.app.state.manager.get(job["id"]).status = status
        return jobs

    def tags(self):
        return {job["id"]: job["tag"] for job in self.jobs()}

    def test_a_rerun_moves_the_tag(self):
        self.finish("done", "done")

        response = self.client.post("/api/jobs/1/rerun")

        self.assertEqual((response.status_code, response.json()["tag"]), (201, "a"))
        self.assertEqual(self.tags(), {1: None, 2: "a", 3: "a"})

    def test_a_rerun_of_an_active_benchmark_gets_no_tag_even_when_it_ends_meanwhile(self):
        self.finish("queued")
        manager = self.client.app.state.manager
        full_request = manager.full_request

        def end_first(job):
            job.status = "done"
            return full_request(job)

        for status in ("queued", "running", "cancelling"):
            manager.get(1).status = status
            with mock.patch.object(manager, "full_request", side_effect=end_first):
                self.assertIsNone(self.client.post("/api/jobs/1/rerun").json()["tag"])
        self.assertEqual(self.tags(), {1: "a", 2: None, 3: None, 4: None})

    def test_a_refused_rerun_leaves_the_tag(self):
        self.finish("done")
        # A saved benchmark whose solver is gone: the validation refuses it.
        self.client.app.state.manager.store.update_job(1, request={**self.BENCHMARK, "solvers": ["gone"]})

        response = self.client.post("/api/jobs/1/rerun")

        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.tags(), {1: "a"})

    def test_rerun_unfinished_runs_the_failed_cancelled_and_interrupted_ones_again(self):
        self.finish("failed", "done", "cancelled", "interrupted")
        self.finish("failed", tag="b")

        new = self.call("rerun", status=201)["jobs"]

        self.assertEqual([(job["id"], job["title"], job["tag"], job["status"]) for job in new], [(6, "B0", "a", "queued"), (7, "B2", "a", "queued"), (8, "B3", "a", "queued")])
        self.assertEqual(self.tags(), {1: None, 2: "a", 3: None, 4: None, 5: "b", 6: "a", 7: "a", 8: "a"})
        old, again = (self.client.get(f"/api/jobs/{job_id}/request").json() for job_id in (3, 7))
        self.assertEqual(old, again)
        # Pressed again, there is nothing to rerun: the new ones wait.
        self.assertEqual(list(self.call("rerun", status=422)["errors"]), ["tag"])
        self.assertEqual(len(self.jobs()), 8)

    def test_rerun_unfinished_names_the_refused_benchmark_and_changes_nothing(self):
        self.finish("failed", "failed", request={"problems": ["dimacs"], "segments": [{"cnf": {"name": "x.cnf", "text": "p cnf 1 1\n1 0\n"}}], "solvers": ["cdcl"]})
        manager = self.client.app.state.manager
        stored = manager.store.load_request(2)
        manager.store.update_job(2, request={**stored, "solvers": ["gone"]})
        self.assertEqual(list(self.call("rerun", status=422)["errors"]), ["J2.solvers.0.solver"])

        manager.store.update_job(2, request=stored)
        [formula] = (manager.get(2).workdir / "inputs").iterdir()
        formula.unlink()
        refused = self.call("rerun", status=422)["errors"]
        self.assertEqual(list(refused), ["J2"])
        self.assertIn("x.cnf", refused["J2"])
        with mock.patch.object(manager, "full_request", return_value=None):  # deleted meanwhile
            self.assertEqual(list(self.call("rerun", status=422)["errors"]), ["J1"])

        self.assertEqual(self.tags(), {1: "a", 2: "a"})

    def test_rerun_unfinished_that_the_database_cannot_store_says_why(self):
        self.finish("failed", "interrupted")
        for reason, status in (("database or disk is full", 507), ("database is locked", 500)):
            for call in ("tag_jobs", "load_request"):
                refused = mock.patch.object(self.client.app.state.manager.store, call, side_effect=sqlite3.OperationalError(reason))
                with refused, self.assertLogs("sat_web.api", "ERROR"):
                    self.assertIn(reason, self.call("rerun", status=status)["detail"])
        self.assertEqual(self.tags(), {1: "a", 2: "a"})

    def test_a_group_action_needs_a_valid_tag(self):
        for action in ("stop", "rerun"):
            for tag in ("", "two\nlines"):
                self.assertEqual(list(self.call(action, tag, status=422)["errors"]), ["tag"])
            self.call(action, None, status=422)
        self.assertEqual(list(self.call("rerun", "unused", status=422)["errors"]), ["tag"])
        self.assertEqual(self.call("stop", "unused")["jobs"], [])


class ExportJobTests(ApiTestCase):
    BENCHMARK = {"problems": ["n_queens"], "segments": [{"size": "4..6"}], "solvers": ["cdcl", "dpll"]}

    def benchmark(self, request=None):
        job = self.submit("benchmark", request or self.BENCHMARK)
        self.assertEqual(self.wait(job["id"])["status"], "done")
        return job

    def test_an_export_job_writes_a_zip_that_can_be_downloaded_and_leaves_the_sources_as_they_were(self):
        source = self.benchmark()
        rows_before = self.client.get(f"/api/jobs/{source['id']}/rows").json()["rows"]
        hashes = sorted({row["cnf_sha256"] for row in rows_before})
        features_before = [self.client.get(f"/api/cnf-features/{sha}").json() for sha in hashes]

        job = self.submit("export", {"jobs": [source["id"]], "files": ["instances", "cnf"]})
        self.assertEqual(job["kind"], "export")
        self.assertEqual(job["title"], f"Export {source['label']}")
        detail = self.wait(job["id"])
        self.assertEqual(detail["status"], "done", detail["logs"])
        self.assertEqual(detail["request"], {"jobs": [source["id"]], "files": ["instances", "cnf"]})
        self.assertEqual(detail["progress"]["current"], 3)
        self.assertEqual(detail["progress"]["total"], 3)
        self.assertEqual(detail["result"]["mismatched_cases"], 0)
        self.assertEqual(detail["result"]["runs"], 6)

        response = self.client.get(f"/api/jobs/{job['id']}/files/export.zip")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/zip")
        self.assertIn(f"{job['label']}_export.zip", response.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = set(archive.namelist())
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(names, {"runs.csv", "manifest.json", "instances.csv"} | {f"cnf/{sha}.cnf" for sha in hashes})
        self.assertEqual([b["id"] for b in manifest["benchmarks"]], [source["id"]])
        self.assertEqual(manifest["fingerprint"], detail["result"]["fingerprint"])
        # Only the zip is left in the job's folder: the snapshot is gone.
        workdir = self.client.app.state.manager.get(job["id"]).workdir
        self.assertEqual(sorted(path.name for path in workdir.iterdir()), ["export.zip"])

        self.assertEqual(self.client.get(f"/api/jobs/{source['id']}/rows").json()["rows"], rows_before)
        self.assertEqual([self.client.get(f"/api/cnf-features/{sha}").json() for sha in hashes], features_before)

    def test_the_manifest_carries_the_title_the_user_gave_and_an_import_opens_with_it(self):
        # #480: the builder sends the name beside the request, so the stored request has none of its own.
        response = self.client.post("/api/jobs", json={"kind": "benchmark", "request": self.BENCHMARK, "title": "Queens sweep"})
        self.assertEqual(response.status_code, 201, response.text)
        source = response.json()
        self.assertEqual(self.wait(source["id"])["status"], "done")
        titled = self.submit("benchmark", {**self.BENCHMARK, "title": "Own title"})
        self.assertEqual(self.wait(titled["id"])["status"], "done")
        # No name given: the server's "N-Queens: 3 cases x 2 solvers" would name an edited copy wrongly.
        untitled = self.benchmark()
        self.assertRegex(untitled["title"], r"cases x \d+ solvers$")

        job = self.submit("export", {"jobs": [source["id"], titled["id"], untitled["id"]]})
        self.assertEqual(self.wait(job["id"])["status"], "done")
        with zipfile.ZipFile(io.BytesIO(self.client.get(f"/api/jobs/{job['id']}/files/export.zip").content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual([item["label"] for item in manifest["benchmarks"]], [source["label"], titled["label"], untitled["label"]])
        self.assertEqual([item["request"]["title"] for item in manifest["benchmarks"]], ["Queens sweep", "Own title", ""])
        opened = self.client.post("/api/benchmarks/manifest", json=manifest).json()["benchmarks"]
        self.assertEqual([item["request"]["title"] for item in opened], ["Queens sweep", "Own title", ""])

    def test_only_an_export_job_s_finished_zip_can_be_downloaded(self):
        source = self.benchmark()
        self.assertEqual(self.client.get(f"/api/jobs/{source['id']}/files/export.zip").status_code, 404)
        job = self.submit("export", {"jobs": [source["id"]]})
        self.wait(job["id"])
        workdir = self.client.app.state.manager.get(job["id"]).workdir
        (workdir / "export.zip.part").write_bytes(b"half")
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/files/export.zip.part").status_code, 404)
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/files/snapshot.jsonl").status_code, 404)

    def test_an_export_of_a_source_deleted_while_it_is_queued_or_running_still_finishes(self):
        source = self.benchmark()
        job = self.submit("export", {"jobs": [source["id"]], "files": ["cnf"]})
        self.assertEqual(self.client.delete(f"/api/jobs/{source['id']}").status_code, 204)
        detail = self.wait(job["id"])
        self.assertEqual(detail["status"], "done", detail["logs"])
        self.assertEqual(detail["result"]["runs"], 6)
        # The delete came before or after the result event; either way the export is outdated.
        self.assertTrue(detail["result"]["outdated"])

    def test_a_snapshot_that_cannot_be_written_is_refused_without_the_data_folder(self):
        # #501: the reply reaches network clients; the folder's path names the user.
        source = self.benchmark()
        name = str(self.client.app.state.manager.settings.jobs_dir / "wizsat-snapshot-abcd")
        data_dir = str(self.client.app.state.manager.settings.data_dir)
        for failure, status in ((PermissionError(13, "Permission denied", name), 500), (OSError(28, "No space left on device", name), 507)):
            with self.subTest(status=status), mock.patch("sat_web.export_snapshot._write_snapshot", side_effect=failure), self.assertLogs("sat_web.api", "ERROR") as server_log:
                response = self.client.post("/api/jobs", json={"kind": "export", "request": {"jobs": [source["id"]]}})
            self.assertEqual(response.status_code, status, response.text)
            self.assertIn(f"{failure.strerror}: 'wizsat-snapshot-abcd'", response.json()["detail"])
            self.assertNotIn(data_dir, response.text)
            # OSError shows its file with repr(): Windows backslashes are doubled.
            self.assertIn(repr(name), "\n".join(server_log.output))

    def test_a_submit_the_database_refuses_says_why(self):
        # #742: the page said only "Internal Server Error".
        solve = {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl"}
        job = self.submit("solve", solve)
        self.wait(job["id"])
        source = self.benchmark()
        store = self.client.app.state.manager.store
        cases = (("insert_job", "database or disk is full", 507), ("insert_job", "disk I/O error", 507), ("insert_job", "database is locked", 500))
        for call, failure, status in cases:
            refused = mock.patch.object(store, call, side_effect=sqlite3.OperationalError(failure))
            with self.subTest(call=call, failure=failure), refused, self.assertLogs("sat_web.api", "ERROR"):
                replies = [
                    self.client.post("/api/jobs", json={"kind": "solve", "request": solve}),
                    self.client.post("/api/jobs", json={"kind": "export", "request": {"jobs": [source["id"]]}}),
                    self.client.post(f"/api/jobs/{job['id']}/rerun"),
                ]
                reason = f"The job could not be created: OperationalError: {failure}"
                self.assertEqual([(r.status_code, r.json()["detail"]) for r in replies], [(status, reason)] * 3)

    def test_a_submit_that_waits_for_the_database_does_not_hold_up_other_requests(self):
        # #751: a write that took seconds held up the event loop.
        store = self.client.app.state.manager.store
        insert, waiting, release, released = store.insert_job, threading.Event(), threading.Event(), []

        def locked_for_a_while(values):
            waiting.set()
            released.append(release.wait(3))  # False: the request below got no reply meanwhile
            return insert(values)

        solve = {"kind": "solve", "request": {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl"}}
        replies = []
        with mock.patch.object(store, "insert_job", side_effect=locked_for_a_while):
            submit = threading.Thread(target=lambda: replies.append(self.client.post("/api/jobs", json=solve)))
            submit.start()
            self.assertTrue(waiting.wait(10))
            listed = self.client.get("/api/jobs").json()
            release.set()
            submit.join(10)
        self.assertEqual((released, listed, replies[0].status_code), ([True], {"jobs": []}, 201))
        self.wait(replies[0].json()["id"])

    def test_a_numbering_restart_the_database_refuses_says_why(self):
        # #752: the page said only "Internal Server Error".
        store = self.client.app.state.manager.store
        for failure, status in (("database or disk is full", 507), ("database is locked", 500)):
            refused = mock.patch.object(store, "reset_numbering", side_effect=sqlite3.OperationalError(failure))
            with self.subTest(failure=failure), refused, self.assertLogs("sat_web.api", "ERROR"):
                reply = self.client.post("/api/jobs/reset-numbering")
                self.assertEqual((reply.status_code, reply.json()["detail"]), (status, f"The numbering could not be restarted: OperationalError: {failure}"))
        self.assertEqual(self.client.post("/api/jobs/reset-numbering").status_code, 204)

    def export_count(self):
        return [job["kind"] for job in self.client.get("/api/jobs").json()["jobs"]].count("export")

    def test_the_same_export_again_returns_the_done_job(self):
        source = self.benchmark()
        request = {"jobs": [source["id"]], "files": ["instances"]}
        first = self.submit("export", request)
        self.assertEqual(self.wait(first["id"])["status"], "done")

        again = self.submit("export", request)
        self.assertEqual((again["id"], again["status"]), (first["id"], "done"))
        self.assertEqual(self.export_count(), 1)
        # No snapshot is left behind by the export that was not made.
        jobs_dir = self.client.app.state.manager.settings.jobs_dir
        self.assertTrue(all(path.is_dir() for path in jobs_dir.iterdir()))

        # Other file choices are another export.
        other = self.submit("export", {"jobs": [source["id"]], "files": []})
        self.assertNotEqual(other["id"], first["id"])
        self.wait(other["id"])
        # A done export whose zip is gone cannot be downloaded again: a new one is made.
        (self.client.app.state.manager.get(first["id"]).workdir / "export.zip").unlink()
        remade = self.submit("export", request)
        self.assertNotIn(remade["id"], (first["id"], other["id"]))
        self.wait(remade["id"])
        self.assertEqual(self.export_count(), 3)

    def test_an_export_whose_feature_entry_was_repaired_is_outdated_and_a_new_one_is_made(self):
        source = self.benchmark()
        manager = self.client.app.state.manager
        sha = self.client.get(f"/api/jobs/{source['id']}/rows").json()["rows"][0]["cnf_sha256"]
        good = self.client.get(f"/api/cnf-features/{sha}").json()
        # The entry held an error when the export was made; a later computation replaces it (MUST 14).
        manager.store._execute("DELETE FROM cnf_features WHERE sha256 = ?", (sha,))
        manager.store.add_cnf_features({"cnf_sha256": sha, "version": good["version"], "error": "timed out"}, "2026-12-08T00:00:00")
        request = {"jobs": [source["id"]], "files": []}
        first = self.submit("export", request)
        self.assertEqual(self.wait(first["id"])["status"], "done")
        self.assertNotIn("outdated", self.client.get(f"/api/jobs/{first['id']}").json()["result"])
        self.assertTrue(manager.store.add_cnf_features(good, "2026-12-08T00:00:01"))

        second = self.submit("export", request)
        self.assertNotEqual(second["id"], first["id"])
        self.assertEqual(self.wait(second["id"])["status"], "done")
        self.assertTrue(self.client.get(f"/api/jobs/{first['id']}").json()["result"]["outdated"])
        self.assertNotIn("outdated", self.client.get(f"/api/jobs/{second['id']}").json()["result"])
        # The mark is stored with the job, so it is still there after a restart.
        stored = {record["id"]: record for record in manager.store.load_jobs()}
        self.assertTrue(stored[first["id"]]["result"]["outdated"])
        self.assertEqual(self.submit("export", request)["id"], second["id"])

    def test_a_done_export_of_another_format_version_is_outdated_and_a_new_one_is_made(self):
        # #647: the fingerprint covers the source data only, so a zip of an older format matched it.
        source = self.benchmark()
        manager = self.client.app.state.manager
        request = {"jobs": [source["id"]], "files": []}
        for case, version in (("older", EXPORT_FORMAT_VERSION - 1), ("not stored", None)):
            with self.subTest(case):
                made = self.submit("export", request)
                self.assertEqual(self.wait(made["id"])["status"], "done")
                old = manager.get(made["id"])
                old.result = {key: value for key, value in old.result.items() if key != "format_version"}
                if version is not None:
                    old.result["format_version"] = version

                new = self.submit("export", request)
                self.assertNotEqual(new["id"], made["id"])
                self.assertEqual(self.wait(new["id"])["status"], "done")
                page = self.client.get(f"/api/jobs/{made['id']}").json()
                self.assertIs(page["outdated"], True)
                # No mark is stored for the format: nothing would remove it (#688).
                self.assertNotIn("outdated", page["result"])
                self.assertIs(self.client.get(f"/api/jobs/{new['id']}").json()["outdated"], False)
                # The new zip has the current format, so the same request gives it back.
                self.assertEqual(self.submit("export", request)["id"], new["id"])

    def test_rerun_makes_the_same_export_again(self):
        source = self.benchmark()
        first = self.submit("export", {"jobs": [source["id"]]})
        self.wait(first["id"])
        rerun = self.client.post(f"/api/jobs/{first['id']}/rerun")
        self.assertEqual(rerun.status_code, 201, rerun.text)
        self.assertNotEqual(rerun.json()["id"], first["id"])
        self.assertEqual(self.wait(rerun.json()["id"])["status"], "done")
        self.assertNotIn("outdated", self.client.get(f"/api/jobs/{first['id']}").json()["result"])

    def test_deleting_an_export_removes_its_zip(self):
        source = self.benchmark()
        job = self.submit("export", {"jobs": [source["id"]]})
        self.assertEqual(self.wait(job["id"])["status"], "done")
        zip_path = self.client.app.state.manager.get(job["id"]).workdir / "export.zip"
        self.assertTrue(zip_path.is_file())
        self.assertEqual(self.client.delete(f"/api/jobs/{job['id']}").status_code, 204)
        self.assertFalse(zip_path.exists())
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/files/export.zip").status_code, 404)

    def test_deleting_a_source_marks_its_done_export_outdated(self):
        first, second = self.benchmark(), self.benchmark()
        both = self.submit("export", {"jobs": [first["id"], second["id"]]})
        only_second = self.submit("export", {"jobs": [second["id"]]})
        self.wait(both["id"])
        self.wait(only_second["id"])
        self.assertEqual(self.client.delete(f"/api/jobs/{first['id']}").status_code, 204)
        self.assertTrue(self.client.get(f"/api/jobs/{both['id']}").json()["result"]["outdated"])
        self.assertNotIn("outdated", self.client.get(f"/api/jobs/{only_second['id']}").json()["result"])

    def test_the_job_list_says_what_an_export_holds_and_when_it_is_outdated(self):
        # The Results page's dialog finds earlier exports of the same choice in the job list (EXP-7).
        source = self.benchmark()
        export = self.submit("export", {"jobs": [source["id"]], "files": ["instances"]})
        self.wait(export["id"])

        def summaries():
            return {job["id"]: job for job in self.client.get("/api/jobs").json()["jobs"]}

        listed = summaries()
        self.assertEqual(listed[export["id"]]["export"], {"jobs": [source["id"]], "files": ["instances"]})
        self.assertIs(listed[export["id"]]["outdated"], False)
        self.assertIsNone(listed[source["id"]]["export"])
        self.assertIs(listed[source["id"]]["outdated"], False)

        manager = self.client.app.state.manager
        # The export is published once more when its worker has exited, shortly after its done event (#734).
        reader = manager.get(export["id"]).reader
        reader.join(10)
        self.assertFalse(reader.is_alive())
        published = []
        manager.publish = published.append
        self.assertEqual(self.client.delete(f"/api/jobs/{source['id']}").status_code, 204)
        self.assertIs(summaries()[export["id"]]["outdated"], True)
        # Published live too, as a newer summary, so an open job list updates without a reload.
        live = [message["job"] for message in published if message["type"] == "job" and message["job"]["id"] == export["id"]]
        self.assertEqual([job["outdated"] for job in live], [True])
        self.assertGreater(live[0]["rev"], listed[export["id"]]["rev"])

    def test_two_benchmarks_are_exported_in_the_order_given(self):
        first, second = self.benchmark(), self.benchmark()
        job = self.submit("export", {"jobs": [second["id"], first["id"]]})
        self.assertEqual(self.wait(job["id"])["status"], "done")
        with zipfile.ZipFile(io.BytesIO(self.client.get(f"/api/jobs/{job['id']}/files/export.zip").content)) as archive:
            runs = list(csv.DictReader(io.StringIO(archive.read("runs.csv").decode("utf-8"))))
        self.assertEqual([row["benchmark"] for row in runs], [second["label"]] * 6 + [first["label"]] * 6)

    def test_an_export_that_cannot_be_made_is_refused_with_the_field_that_says_why(self):
        solve = self.submit("solve", {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"})
        self.wait(solve["id"])
        source = self.benchmark()
        for request, field in (
            ({"jobs": [999]}, "jobs"),
            ({"jobs": [solve["id"]]}, "jobs"),
            ({"jobs": []}, "jobs"),
            ({"jobs": [source["id"]], "files": ["everything"]}, "files"),
        ):
            with self.subTest(request=request):
                self.assertIn(field, self.submit("export", request, status=422)["errors"])
        # A benchmark run before the CNF features (no cnf_features_version in its result).
        self.client.app.state.manager.get(source["id"]).result = None
        errors = self.submit("export", {"jobs": [source["id"]]}, status=422)["errors"]
        self.assertIn("CNF features", errors["jobs"])
        self.assertEqual([job["kind"] for job in self.client.get("/api/jobs").json()["jobs"]].count("export"), 0)

    def test_the_estimate_gives_each_file_a_size_close_to_the_real_one_and_its_description(self):
        source = self.benchmark()
        files = ["instances", "dictionary", "cnf"]
        before = len(self.client.get("/api/jobs").json()["jobs"])
        response = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]], "files": files})
        self.assertEqual(response.status_code, 200, response.text)
        estimate = response.json()
        self.assertEqual(len(self.client.get("/api/jobs").json()["jobs"]), before)  # an estimate starts no job

        job = self.submit("export", {"jobs": [source["id"]], "files": files})
        self.assertEqual(self.wait(job["id"])["status"], "done")
        with zipfile.ZipFile(io.BytesIO(self.client.get(f"/api/jobs/{job['id']}/files/export.zip").content)) as archive:
            real = {info.filename: info.file_size for info in archive.infolist()}
            archive_dictionary = archive.read("dictionary.json")
        real["cnf/<cnf_sha256>.cnf"] = sum(size for name, size in real.items() if name.startswith("cnf/"))

        self.assertEqual([file["name"] for file in estimate["files"]], [file.name for file in EXPORT_FILES])
        for file in estimate["files"]:
            with self.subTest(file=file["name"]):
                self.assertTrue(file["included"])
                self.assertAlmostEqual(file["bytes"] / real[file["name"]], 1, delta=0.5)  # the plan asks for a factor of two
        self.assertEqual(estimate["total_bytes"], sum(file["bytes"] for file in estimate["files"]))
        self.assertEqual(estimate["runs"], 6)
        # The descriptions are the ones the zip's own dictionary.json carries: written once.
        self.assertEqual([file["holds"] for file in estimate["files"]], [file["holds"] for file in json.loads(archive_dictionary)["files"]])

        fewer = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]]}).json()
        self.assertEqual([file["name"] for file in fewer["files"] if file["included"]], ["runs.csv", "manifest.json"])
        self.assertLess(fewer["total_bytes"], estimate["total_bytes"])

    def test_the_estimate_of_compared_benchmarks_counts_their_rows_and_shares_their_formulas(self):
        first, second = self.benchmark(), self.benchmark()
        one = self.client.post("/api/exports/estimate", json={"jobs": [first["id"]], "files": ["cnf"]}).json()
        both = self.client.post("/api/exports/estimate", json={"jobs": [first["id"], second["id"]], "files": ["cnf"]}).json()
        self.assertEqual(both["runs"], 2 * one["runs"])
        self.assertEqual(both["formulas"], one["formulas"])

    def test_the_estimate_counts_a_pasted_formula_in_the_snapshot_and_refuses_one_whose_file_is_gone(self):
        text = big_dimacs_text()
        source = self.benchmark({"problems": ["dimacs"], "segments": [{"cnf": [{"name": "a.cnf", "text": text}]}], "solvers": ["cdcl"]})
        estimate = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]]}).json()
        # The snapshot holds the full request, the formula's text included.
        self.assertGreater(estimate["snapshot_bytes"], len(text))
        for path in (self.client.app.state.manager.get(source["id"]).workdir / "inputs").iterdir():
            path.unlink()
        response = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]]})
        self.assertEqual(response.status_code, 422)
        self.assertIn("missing", response.json()["errors"]["jobs"])

    def test_an_estimate_that_cannot_be_made_is_refused_with_the_field_that_says_why(self):
        solve = self.submit("solve", {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"})
        self.wait(solve["id"])
        source = self.benchmark()
        for body, field in (
            ({"jobs": [999]}, "jobs"),
            ({"jobs": [solve["id"]]}, "jobs"),
            ({"jobs": []}, "jobs"),
            ({"jobs": [source["id"]], "files": ["everything"]}, "files"),
        ):
            with self.subTest(body=body):
                response = self.client.post("/api/exports/estimate", json=body)
                self.assertEqual(response.status_code, 422)
                self.assertIn(field, response.json()["errors"])
        self.client.app.state.manager.get(source["id"]).result = None  # run before the CNF features
        response = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]]})
        self.assertIn("CNF features", response.json()["errors"]["jobs"])

    def test_the_estimate_reads_each_formulas_entry_at_the_benchmarks_version(self):
        source = self.benchmark()
        manager = self.client.app.state.manager
        before = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]], "files": ["cnf"]}).json()
        version = manager.get(source["id"]).result["cnf_features_version"]
        # A later features version failed on every formula; the export still reads the entries of this version.
        for sha256 in {row["cnf_sha256"] for row in manager.rows(manager.get(source["id"]))}:
            manager.store.add_cnf_features({"cnf_sha256": sha256, "version": version + 1, "error": "failed"}, "2026-01-01T00:00:00+00:00")
        after = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]], "files": ["cnf"]}).json()
        self.assertEqual(after["unknown_formulas"], 0)
        self.assertEqual(by_file(after)["cnf/<cnf_sha256>.cnf"], by_file(before)["cnf/<cnf_sha256>.cnf"])
        self.assertGreater(by_file(after)["cnf/<cnf_sha256>.cnf"], 0)

    def test_the_estimate_and_the_export_refuse_through_the_same_check(self):
        source = self.benchmark()
        refusal = ParamError({"jobs": "refused by the one check"})
        with mock.patch("sat_web.export_snapshot.export_sources", side_effect=refusal):
            estimate = self.client.post("/api/exports/estimate", json={"jobs": [source["id"]]})
            self.assertEqual(estimate.status_code, 422)
            self.assertEqual(estimate.json()["errors"]["jobs"], "refused by the one check")
            self.assertEqual(self.submit("export", {"jobs": [source["id"]]}, status=422)["errors"]["jobs"], "refused by the one check")

    def test_a_running_source_is_refused(self):
        slow = self.submit(
            "benchmark",
            {"problems": ["random_3sat"], "segments": [{"variables": 250, "ratio": 4.26, "mode": "random", "seed": 3}], "solvers": ["dpll"], "timeout": None},
        )
        errors = self.submit("export", {"jobs": [slow["id"]]}, status=422)["errors"]
        self.assertIn(slow["label"], errors["jobs"])
        self.client.post(f"/api/jobs/{slow['id']}/cancel")
        self.wait(slow["id"], timeout=15)

    def test_a_source_deleted_while_the_snapshot_is_written_refuses_the_export_and_numbering_cannot_restart(self):
        source = self.benchmark()
        manager = self.client.app.state.manager
        rows = manager.rows
        refused = []

        def delete_then_load(job):
            manager.delete(job.id)
            try:
                manager.reset_numbering()  # the job list is empty now, but the export's folder exists
            except RuntimeError as exc:
                refused.append(str(exc))
            return rows(job)

        with mock.patch.object(manager, "rows", side_effect=delete_then_load):
            errors = self.submit("export", {"jobs": [source["id"]]}, status=422)["errors"]
        self.assertIn("deleted", errors["jobs"])
        self.assertEqual(len(refused), 1)
        self.assertEqual(self.client.get("/api/jobs").json()["jobs"], [])
        self.assertEqual(list(manager.settings.jobs_dir.iterdir()), [])

    def test_stopping_a_queued_export_deletes_its_snapshot(self):
        source = self.benchmark()
        manager = self.client.app.state.manager
        # The source shows "done" before its reader thread calls _schedule, which would start the export.
        manager.get(source["id"]).reader.join(timeout=15)
        with mock.patch.object(manager, "_schedule"):  # no slot frees up: the export stays queued
            job = self.submit("export", {"jobs": [source["id"]]})
        workdir = manager.get(job["id"]).workdir
        self.assertTrue((workdir / "snapshot.jsonl").is_file())
        self.client.post(f"/api/jobs/{job['id']}/cancel")
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}").json()["status"], "cancelled")
        self.assertFalse((workdir / "snapshot.jsonl").exists())


def work(stats):
    """A run's statistics without its times and memory: the same search gives the same work.

    Memory is the job process's (MEM-2); with the solver child there is none, by design."""
    return {key: value for key, value in stats.items() if key not in ("elapsed", "peak_memory_mb", "baseline_memory_mb")}


class SolverChildTests(ApiTestCase):
    """Jobs and benchmarks with WIZSAT_SOLVER_PYTHON set (RUNNER-5, docs/plans/done/pypy-solver-runner.md)."""

    SOLVE = {"problem": "random_3sat", "params": {"variables": 30, "ratio": 4.26, "mode": "random", "seed": 2}, "solver": "cdcl"}
    # What a job sends to run on the setting's interpreter.
    PYPY = {"interpreter": "pypy"}
    BENCHMARK = {
        "problems": ["random_3sat"],
        "segments": [{"variables": 20, "ratio": "3, 5", "seed": 1}],
        "solvers": ["cdcl", "dpll", "walksat"],
        "repeats": 1,
    }
    # Every way a run gets its solver seed (RPT-2): from the entry or from the benchmark, and for a later repeat.
    # CDCL reads its seed only with a random choice, so it runs with one and with its defaults; the budget ends local search on the UNSAT cases.
    SEEDED = {
        "problems": ["random_3sat"],
        "segments": [{"variables": 20, "ratio": "3, 6", "mode": "random", "seed": 1}],
        "solvers": [
            "cdcl",
            {"solver": "cdcl", "options": {"branching": "random"}},
            "dpll",
            {"solver": "walksat", "options": {"max_tries": 2, "max_flips": 200, "random_seed": 1}},
            {"solver": "probsat", "options": {"max_tries": 2, "max_flips": 200}},
        ],
        "repeats": 2,
        "seed": 7,
    }
    # Cases that run for minutes: only a stop ends them.
    ENDLESS = {
        "problems": ["random_3sat"],
        "segments": [{"variables": 250, "ratio": 4.26, "mode": "random", "seed": "1..4"}],
        "solvers": ["dpll"],
        "timeout": None,
        "rules": [],
    }

    def set_solver_python(self, python):
        """PyPy is `python` for this server (the setting); jobs that name "pypy" run the solvers in a child of it."""
        patcher = mock.patch.dict(os.environ, {"WIZSAT_SOLVER_PYTHON": python})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pretend_pypy_is_available()

    def outcomes(self, interpreter=None):
        """(status, work) of the solve job, then (index, solver, solver seed, status, work) of each benchmark row, sequential and with workers 2."""
        choice = {"interpreter": interpreter} if interpreter else {}
        detail = self.wait(self.submit("solve", {**self.SOLVE, **choice})["id"])
        self.assertEqual(detail["status"], "done", detail["error"])
        found = {"solve": [(detail["result"]["status"], work(detail["result"]["stats"]))]}
        for workers in (1, 2):
            detail = self.wait(self.submit("benchmark", {**self.SEEDED, **choice, "workers": workers})["id"])
            self.assertEqual(detail["status"], "done", detail["error"])
            rows = self.client.get(f"/api/jobs/{detail['id']}/rows").json()["rows"]
            found[f"workers {workers}"] = sorted(
                (row["index"], row["solver"], row["solver_seed"], row["status"], work(row["stats"])) for row in rows
            )
        return found

    def test_a_solve_job_and_benchmarks_give_the_same_results_through_the_child(self):
        # CI's PyPy job names its PyPy here (RUNNER-9); same statuses and work counts across interpreters.
        # The baseline runs in-process even when the shell has the setting (a PyPy user's would).
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("WIZSAT_SOLVER_PYTHON", None)
        expected = self.outcomes()
        self.set_solver_python(os.environ.get("WIZSAT_TEST_SOLVER_PYTHON") or sys.executable)

        found = self.outcomes("pypy")

        self.assertEqual(len(expected["workers 1"]), 20)
        self.assertEqual({run[1] for run in expected["workers 1"] if run[2] is None}, {"dpll"})
        self.assertNotIn("ERROR", {run[-2] for run in expected["workers 2"]})
        self.assertEqual(expected["workers 2"], expected["workers 1"])
        self.assertEqual(found, expected)

    def test_the_setting_reaches_solve_jobs_benchmarks_and_pool_workers(self):
        # Guards the comparison above: an interpreter that cannot start shows
        # wherever the setting is read, so it is read in every one of them.
        self.set_solver_python(str(Path(self.folder.name, "no-such-python")))

        found = self.outcomes("pypy")

        for name, runs in found.items():
            with self.subTest(name):
                self.assertEqual({run[-2] for run in runs}, {"ERROR"})

    def test_the_job_detail_and_the_csv_name_the_solver_interpreter(self):
        # The fake answers the job's question about its name and version but
        # runs no solver, so its runs end as ERROR; what is checked is where
        # the name lands (RUNNER-6).
        self.set_solver_python(write_fake_python(self.folder.name, "PyPy", "3.10.14"))

        solve = self.wait(self.submit("solve", {**self.SOLVE, **self.PYPY})["id"])
        benchmark = self.wait(self.submit("benchmark", {**self.BENCHMARK, **self.PYPY, "workers": 2})["id"])

        for detail in (solve, benchmark):
            with self.subTest(detail["kind"]):
                found = (detail["environment"]["python_implementation"], detail["environment"]["python_version"])
                self.assertEqual(found, ("PyPy", "3.10.14"))
        table = list(csv.DictReader(io.StringIO(self.client.get(f"/api/jobs/{benchmark['id']}/export.csv").text)))
        self.assertEqual(len(table), 6)
        self.assertEqual({row["python"] for row in table}, {"PyPy 3.10.14"})
        self.assertEqual({row["status"] for row in table}, {"ERROR"})

    def test_a_job_runs_on_the_interpreter_its_request_names(self):
        # INTERP-2: the setting says where PyPy is; each request chooses. The fake runs no solver, so
        # its runs end as ERROR, and a job that ran in process is told apart by solving for real.
        self.set_solver_python(write_fake_python(self.folder.name, "PyPy", "3.10.14"))
        own = (platform.python_implementation(), platform.python_version())

        for choice, expected_python, ran_in_the_fake in (
            (self.PYPY, ("PyPy", "3.10.14"), True),
            ({"interpreter": "python"}, own, False),
            ({}, own, False),
        ):
            for kind, request in (("solve", self.SOLVE), ("benchmark", {**self.BENCHMARK, "workers": 2})):
                with self.subTest(choice=choice, kind=kind):
                    detail = self.wait(self.submit(kind, {**request, **choice})["id"])

                    found = (detail["environment"]["python_implementation"], detail["environment"]["python_version"])
                    self.assertEqual(found, expected_python)
                    self.assertEqual(detail["request"]["interpreter"], choice.get("interpreter", "python"))
                    if kind == "solve":
                        statuses = {detail["result"]["status"]}
                    else:
                        rows = self.client.get(f"/api/jobs/{detail['id']}/rows").json()["rows"]
                        statuses = {row["status"] for row in rows}
                    # Only the fake fails to solve: a job that ran in process has no ERROR.
                    self.assertEqual("ERROR" in statuses, ran_in_the_fake, statuses)
                    if kind == "benchmark":
                        table = list(csv.DictReader(io.StringIO(self.client.get(f"/api/jobs/{detail['id']}/export.csv").text)))
                        self.assertEqual({row["python"] for row in table}, {" ".join(expected_python)})

    def test_rerun_keeps_the_interpreter(self):
        self.set_solver_python(write_fake_python(self.folder.name, "PyPy", "3.10.14"))
        first = self.wait(self.submit("solve", {**self.SOLVE, **self.PYPY})["id"])

        again = self.client.post(f"/api/jobs/{first['id']}/rerun")
        self.assertEqual(again.status_code, 201, again.text)
        detail = self.wait(again.json()["id"])

        self.assertEqual(detail["request"]["interpreter"], "pypy")
        self.assertEqual(detail["environment"]["python_implementation"], "PyPy")

    def test_rerun_of_a_job_saved_before_the_field_existed_keeps_the_interpreter_it_ran_on(self):
        # Before INTERP-2 the setting alone sent every job to PyPy, and the saved request does not say so.
        self.set_solver_python(write_fake_python(self.folder.name, "PyPy", "3.10.14"))
        manager = self.client.app.state.manager
        on_pypy = self.wait(self.submit("solve", {**self.SOLVE, **self.PYPY})["id"])
        on_python = self.wait(self.submit("solve", self.SOLVE)["id"])
        probe_timed_out = self.wait(self.submit("solve", {**self.SOLVE, **self.PYPY})["id"])
        for detail in (on_pypy, on_python, probe_timed_out):
            with manager.lock:
                manager.get(detail["id"]).request.pop("interpreter")
        # F10: an old job whose PyPy did not answer the probe in time recorded "unknown".
        with manager.lock:
            manager.get(probe_timed_out["id"]).environment = {
                **manager.get(probe_timed_out["id"]).environment,
                "python_implementation": "unknown",
                "python_version": "",
            }
        summaries = {job["id"]: job for job in self.client.get("/api/jobs").json()["jobs"]}
        self.assertEqual(summaries[probe_timed_out["id"]]["interpreter"], "pypy")

        for detail, expected in ((on_pypy, "pypy"), (on_python, "python"), (probe_timed_out, "pypy")):
            with self.subTest(expected):
                again = self.client.post(f"/api/jobs/{detail['id']}/rerun")
                self.assertEqual(again.status_code, 201, again.text)
                self.assertEqual(self.client.get(f"/api/jobs/{again.json()['id']}").json()["request"]["interpreter"], expected)

    def test_the_job_summary_says_which_interpreter_ran_the_solvers(self):
        # INTERP-4: the job list shows a PyPy badge from the summary, so the summary must say it,
        # also for a job saved before the request field existed (from its environment record).
        self.set_solver_python(write_fake_python(self.folder.name, "PyPy", "3.10.14"))
        manager = self.client.app.state.manager
        on_pypy = self.wait(self.submit("solve", {**self.SOLVE, **self.PYPY})["id"])
        on_python = self.wait(self.submit("solve", self.SOLVE)["id"])
        old_on_pypy = self.wait(self.submit("benchmark", {**self.BENCHMARK, **self.PYPY})["id"])
        old_on_python = self.wait(self.submit("benchmark", self.BENCHMARK)["id"])
        encoded = self.wait(self.submit("generate", {"problem": "n_queens", "params": {"size": 4}})["id"])
        for detail in (old_on_pypy, old_on_python):
            with manager.lock:
                manager.get(detail["id"]).request.pop("interpreter")

        listed = {job["id"]: job for job in self.client.get("/api/jobs").json()["jobs"]}
        for detail, expected in (
            (on_pypy, "pypy"),
            (on_python, "python"),
            (old_on_pypy, "pypy"),
            (old_on_python, "python"),
            (encoded, None),  # a generate job runs no solver
        ):
            with self.subTest(job=detail["kind"], expected=expected):
                self.assertEqual(listed[detail["id"]]["interpreter"], expected)
                self.assertEqual(self.client.get(f"/api/jobs/{detail['id']}").json()["interpreter"], expected)

    def test_a_job_that_asks_for_pypy_where_there_is_none_is_refused_when_it_is_submitted(self):
        # The server's catalog says no PyPy (setUp), so this never becomes a job that fails later.
        for kind, request in (("solve", self.SOLVE), ("benchmark", self.BENCHMARK)):
            with self.subTest(kind):
                response = self.client.post("/api/jobs", json={"kind": kind, "request": {**request, **self.PYPY}})

                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn("interpreter", response.json()["errors"])
        self.assertEqual(self.client.get("/api/jobs").json()["jobs"], [])

    def test_an_interpreter_that_is_neither_python_nor_pypy_is_refused(self):
        self.pretend_pypy_is_available()
        for kind, request in (("solve", self.SOLVE), ("benchmark", self.BENCHMARK)):
            with self.subTest(kind):
                response = self.client.post("/api/jobs", json={"kind": kind, "request": {**request, "interpreter": "jython"}})

                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn("interpreter", response.json()["errors"])

    def test_python_is_accepted_whether_or_not_pypy_is_available(self):
        for choice in ({}, {"interpreter": "python"}):
            with self.subTest(choice):
                self.submit("solve", {**self.SOLVE, **choice})

    def start_endless_benchmark(self, workers):
        """Start ENDLESS on `workers` processes; return (job id, job process, the solver children it runs)."""
        self.set_solver_python(sys.executable)
        job_id = self.submit("benchmark", {**self.ENDLESS, **self.PYPY, "workers": workers})["id"]
        manager = self.client.app.state.manager
        deadline = time.monotonic() + 30
        while (manager.get(job_id).process is None or not manager.get(job_id).process.is_alive()) and time.monotonic() < deadline:
            time.sleep(0.05)
        process = manager.get(job_id).process
        self.assertTrue(process.is_alive(), "the job did not start")
        children = process_table.wait_for_solver_children(self, process.pid, count=workers)
        self.assertGreaterEqual(len(children), workers, "the job started no solver child")
        # An interpreter path can be a launcher whose real interpreter starts a moment later.
        time.sleep(1.0)
        found = {child.pid for child in children}
        children += process_table.hold(self, process_table.solver_children_of(process.pid) - found)
        return job_id, process, children

    def test_stop_on_a_running_benchmark_leaves_no_child_behind(self):
        for workers in (1, 2):
            with self.subTest(workers=workers):
                job_id, _, children = self.start_endless_benchmark(workers)

                self.client.post(f"/api/jobs/{job_id}/cancel")

                self.assertEqual(self.wait(job_id, timeout=15)["status"], "cancelled")
                self.assertEqual(process_table.wait_until_ended(children, timeout=10), set())

    def test_a_job_process_that_is_killed_leaves_no_child_behind(self):
        # The manager's force stop and shutdown() terminate a job process that
        # did not stop in time; run_in_child's own clean-up then never runs.
        # Expected side effect (F8): the killed job cannot delete the
        # semaphores of its queues and its pool, so the run ends with
        # "resource_tracker: There appear to be N leaked semaphore objects";
        # the tracker deletes them then. Left visible on purpose: silencing it
        # would hide a real leak elsewhere.
        for workers in (1, 2):
            with self.subTest(workers=workers):
                job_id, process, children = self.start_endless_benchmark(workers)

                process.kill()

                self.assertEqual(self.wait(job_id, timeout=15)["status"], "failed")
                self.assertEqual(process_table.wait_until_ended(children, timeout=10), set())


class OriginAndHostTests(ApiTestCase):
    """Only this machine's own pages may use the API (audit item A1)."""

    request = {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"}

    def test_health_shows_nothing_of_the_data_folder(self):
        # With --host 0.0.0.0 any client on the network reads it: a path names the user (#445).
        # Exact equality: any added field (a path, a hash of one) fails.
        self.assertEqual(self.client.get("/api/health").json(), {"ok": True, "version": VERSION})

    def reset_numbering(self, **headers):
        return self.client.post("/api/jobs/reset-numbering", headers=headers)

    def use_up_job_number_one(self):
        job = self.submit("solve", self.request)
        self.wait(job["id"])
        self.assertEqual(self.client.delete(f"/api/jobs/{job['id']}").status_code, 204)

    def test_foreign_origin_is_refused_and_changes_nothing(self):
        self.use_up_job_number_one()
        for origin in ("http://evil.example", "http://localhost.evil.example:8000", "null", "file://"):
            response = self.reset_numbering(Origin=origin)
            self.assertEqual(response.status_code, 403, origin)
            self.assertIn("Origin", response.json()["detail"])
        # The numbering was not restarted.
        self.assertEqual(self.submit("solve", self.request)["id"], 2)

    def test_foreign_origin_cannot_read_either(self):
        self.assertEqual(self.client.get("/api/jobs", headers={"Origin": "http://evil.example"}).status_code, 403)

    def test_local_origins_and_no_origin_still_work(self):
        # Any port: the Vite dev server sends Origin http://localhost:5173.
        for origin in ("http://localhost:8000", "http://localhost:5173", "http://127.0.0.1:8000", "http://[::1]:8000"):
            self.use_up_job_number_one()
            self.assertEqual(self.reset_numbering(Origin=origin).status_code, 204, origin)
        self.use_up_job_number_one()
        self.assertEqual(self.reset_numbering().status_code, 204)
        self.assertEqual(self.submit("solve", self.request)["id"], 1)

    def test_foreign_host_is_refused(self):
        # DNS rebinding: a hostile name that resolves to 127.0.0.1.
        self.assertEqual(self.client.get("/api/health", headers={"Host": "evil.example"}).status_code, 400)
        self.assertEqual(self.client.get("/", headers={"Host": "evil.example:8000"}).status_code, 400)
        # The refusal names the setting, for someone who reaches the server under a new name.
        self.assertIn("WIZSAT_ALLOWED_HOSTS", self.client.get("/", headers={"Host": "my-pc:8000"}).text)
        for host in ("localhost", "127.0.0.1:8000", "[::1]:8000", "LOCALHOST:8000"):
            self.assertEqual(self.client.get("/api/health", headers={"Host": host}).status_code, 200, host)

    def assert_websocket_refused(self, **headers):
        # Starlette reports a handshake refused with an HTTP response (the Host check) as its own type.
        refused = (WebSocketDisconnect, getattr(starlette.testclient, "WebSocketDenialResponse", WebSocketDisconnect))
        with self.assertRaises(refused):
            with self.client.websocket_connect(f"ws://{LOCAL}/api/ws", headers=headers) as socket:
                self.fail(f"connected and received {socket.receive_json()['type']}")

    def test_websocket_refuses_foreign_origin_and_host_before_hello(self):
        self.assert_websocket_refused(Origin="http://evil.example")
        self.assert_websocket_refused(Host="evil.example")
        with self.client.websocket_connect(f"ws://{LOCAL}/api/ws", headers={"Origin": "http://localhost:5173"}) as socket:
            self.assertEqual(socket.receive_json()["type"], "hello")

    def test_extra_hosts_come_from_the_environment(self):
        # Its own data folder: the server of setUp holds self.folder (#498).
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with mock.patch.dict(os.environ, {"WIZSAT_ALLOWED_HOSTS": "Wizsat.lan, FE80:0:0:0:0:0:0:1,"}):
            settings = make_settings(folder.name)
        self.assertEqual(settings.allowed_hosts, ["localhost", "127.0.0.1", "[::1]", "wizsat.lan", "[fe80::1]"])
        with local_client(settings) as client:
            response = client.post("/api/jobs/reset-numbering", headers={"Host": "wizsat.lan:8000", "Origin": "http://wizsat.lan:8000"})
            self.assertEqual(response.status_code, 204)
            self.assertEqual(client.get("/api/health", headers={"Host": "evil.example"}).status_code, 400)

    def test_host_names_that_could_never_match_are_refused_at_start(self):
        # A port, a URL or a wildcard would be an entry that silently matches nothing (or everything).
        for value in ("192.168.1.20:8000", "http://my-pc", "*.lan", "*", "my pc"):
            with mock.patch.dict(os.environ, {"WIZSAT_ALLOWED_HOSTS": value}):
                with self.assertRaisesRegex(ValueError, "WIZSAT_ALLOWED_HOSTS"):
                    Settings()

    def test_launcher_passes_its_host_to_the_app(self):
        from sat_web.__main__ import allow_host

        with mock.patch.dict(os.environ, {"WIZSAT_ALLOWED_HOSTS": "wizsat.lan"}):
            allow_host("192.168.1.20")
            # "Every interface" is not a name anyone addresses the server by.
            allow_host("0.0.0.0")
            allow_host("::")
            self.assertEqual(Settings().allowed_hosts[3:], ["wizsat.lan", "192.168.1.20"])


class FramingAndFetchSiteTests(ApiTestCase):
    """Another site may neither frame the app nor make the browser call the API (audit item A13)."""

    def make_dist(self, folder):
        dist = folder / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<html>app</html>")
        return dist

    def assert_not_frameable(self, response):
        self.assertEqual(response.headers.get("content-security-policy"), "frame-ancestors 'self'", response.url)
        self.assertEqual(response.headers.get("x-frame-options"), "SAMEORIGIN", response.url)

    def test_page_and_api_replies_refuse_foreign_frames(self):
        # The Learn page frames /visualisations/ itself, which 'self' allows.
        for path in ("/", "/benchmarks/results", "/api/jobs", "/api/missing", "/visualisations/cdcl/"):
            self.assert_not_frameable(self.client.get(path))
        # Refusals too: a frame showing an error page is still a frame.
        self.assert_not_frameable(self.client.get("/api/jobs", headers={"Origin": "http://evil.example"}))

    def test_cross_site_api_request_is_refused(self):
        # An <img src="http://127.0.0.1:8000/api/..."> on another site sends no Origin, only this.
        response = self.client.get("/api/jobs", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status_code, 403)
        self.assert_not_frameable(response)
        for site in (None, "same-origin", "same-site", "none"):
            headers = {"Sec-Fetch-Site": site} if site else {}
            self.assertEqual(self.client.get("/api/jobs", headers=headers).status_code, 200, site)

    def test_cross_site_websocket_is_refused(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect(f"ws://{LOCAL}/api/ws", headers={"Sec-Fetch-Site": "cross-site"}) as socket:
                self.fail(f"connected and received {socket.receive_json()['type']}")

    def test_link_from_another_site_still_opens_the_app(self):
        headers = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
        response = self.client.get("/", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("app", response.text)


class CleanBenchmarkRequestTests(unittest.TestCase):
    """The rule that drops the settings this app does not know (plan benchmark-import-manifest, MUST 6-8)."""

    VALID = {
        "problems": ["n_queens"],
        "segments": [{"size": "4,5"}],
        "solvers": [{"solver": "cdcl"}, {"solver": "probsat", "options": {"max_flips": 2000}}],
        "repeats": 1,
        "seed": 7,
    }

    def clean(self, request):
        from sat_web.api import clean_benchmark_request

        return clean_benchmark_request(request, pypy_available=False)

    def test_a_valid_request_comes_back_normalized_with_its_seed_and_labels_as_given(self):
        from sat_web.api import validate_job

        cleaned = self.clean(json.loads(json.dumps(self.VALID)))
        normalized = validate_job("benchmark", self.VALID, None)[0]
        without_labels = [{key: value for key, value in entry.items() if key != "label"} for entry in normalized["solvers"]]
        self.assertEqual(cleaned.request, {**normalized, "solvers": without_labels})
        self.assertEqual(cleaned.request["segments"], self.VALID["segments"])
        self.assertEqual(cleaned.request["seed"], 7)
        self.assertEqual(cleaned.dropped, [])
        self.assertIsNone(cleaned.blocked)

    def test_unknown_keys_are_removed_and_named(self):
        request = json.loads(json.dumps(self.VALID))
        request["colour"] = "blue"
        request["segments"][0]["board_style"] = "wood"
        request["solvers"][1]["options"]["noise"] = 0.5
        request["solvers"][0]["colour"] = "red"
        request["rules"] = [{"solver": "*", "action": "cap", "seconds": 3, "secnds": 4}]
        cleaned = self.clean(request)
        self.assertEqual(cleaned.request["rules"], [{"solver": "*", "action": "cap", "min_variables": 0, "seconds": 3.0}])
        self.assertEqual(cleaned.request["segments"], self.VALID["segments"])
        self.assertEqual(cleaned.request["solvers"][1]["options"]["max_flips"], 2000)
        self.assertNotIn("colour", cleaned.request)
        self.assertEqual(
            sorted(cleaned.dropped),
            ["colour", "rules.0.secnds", "segments.0.board_style", "solvers.0.colour", "solvers.1.options.noise"],
        )
        self.assertIsNone(cleaned.blocked)
        # The caller's request is not changed in place.
        self.assertEqual(request["solvers"][1]["options"]["noise"], 0.5)

    def test_an_unknown_solver_or_problem_blocks_and_is_named(self):
        for key, value, name in (
            ("solvers", [{"solver": "cdcl"}, {"solver": "minisat"}], "minisat"),
            ("solvers", ["cdcl", "glucose"], "glucose"),
            ("problems", ["n_queens", "tetris"], "tetris"),
        ):
            with self.subTest(name=name):
                request = {**self.VALID, key: value}
                cleaned = self.clean(request)
                self.assertIsNotNone(cleaned.blocked)
                self.assertIn(name, cleaned.blocked)
                self.assertEqual(cleaned.request, request)

    def test_the_one_grid_shorthand_is_cleaned_as_the_parser_reads_it(self):
        request = {**self.VALID, "segments": None, "params": {"size": "4", "board_style": "wood"}}
        cleaned = self.clean(request)
        self.assertIsNone(cleaned.blocked)
        self.assertEqual(cleaned.dropped, ["params.board_style"])
        self.assertEqual(cleaned.request["segments"], [{"size": "4"}])
        self.assertNotIn("params", cleaned.request)

    def test_a_request_without_problems_drops_no_segment_field(self):
        cleaned = self.clean({**self.VALID, "problems": []})
        self.assertEqual(cleaned.dropped, [])
        self.assertEqual(cleaned.blocked, "problems: select a problem")

    def test_a_value_out_of_range_blocks_with_the_validation_message(self):
        request = {**self.VALID, "repeats": 0}
        cleaned = self.clean(request)
        with tempfile.TemporaryDirectory() as folder, local_client(make_settings(folder)) as client:
            refused = client.post("/api/jobs", json={"kind": "benchmark", "request": request})
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(cleaned.blocked, refused.json()["message"])

    def test_a_removed_choice_value_is_reset_to_its_default_and_named_with_its_old_value(self):
        # #483: a value one choice field no longer offers must not make the whole benchmark unusable.
        request = json.loads(json.dumps(self.VALID))
        request["solvers"][0]["options"] = {"branching": "old_name", "phase": "negative"}
        cleaned = self.clean(request)
        self.assertIsNone(cleaned.blocked)
        self.assertEqual(cleaned.request["solvers"][0]["options"]["branching"], "vsids")
        self.assertEqual(cleaned.request["solvers"][0]["options"]["phase"], "negative")
        self.assertEqual(cleaned.dropped, ["solvers.0.options.branching=old_name"])
        self.assertEqual(request["solvers"][0]["options"]["branching"], "old_name")

    def test_a_removed_choice_value_of_a_problem_field_is_reset_and_the_rest_of_a_sweep_kept(self):
        for value, expected, dropped in (
            ("ladder", "pairwise", "segments.0.amo_encoding=ladder"),
            ("binary,ladder", "binary", "segments.0.amo_encoding=ladder"),
            (["ladder", "product", "split"], ["product"], "segments.0.amo_encoding=ladder,split"),
        ):
            with self.subTest(value=value):
                cleaned = self.clean({**self.VALID, "segments": [{"size": "4", "amo_encoding": value}]})
                self.assertIsNone(cleaned.blocked)
                self.assertEqual(cleaned.dropped, [dropped])
                self.assertEqual(cleaned.request["segments"][0]["amo_encoding"], expected)

    def test_the_values_of_simplify_are_kept_and_a_removed_one_is_dropped_and_named(self):
        for value, kept, dropped in (
            (["off", "all"], ["off", "all"], []),
            (["off", "best"], ["off"], ["simplify=best"]),
            (["best"], ["off"], ["simplify=best"]),
        ):
            with self.subTest(value=value):
                cleaned = self.clean({**self.VALID, "simplify": value})
                self.assertIsNone(cleaned.blocked)
                self.assertEqual((cleaned.request["simplify"], cleaned.dropped), (kept, dropped))
                self.assertEqual(len(cleaned.request["solvers"]), 2)
        self.assertNotIn("simplify", self.clean(self.VALID).request)
        # The field sets the switches of every entry, so an entry's own ones are dropped, and named.
        entry = {"solver": "cdcl", "options": {"simplify": "maybe", "simplify_probing": True, "phase": "negative"}}
        cleaned = self.clean({**self.VALID, "simplify": ["basic"], "solvers": [entry]})
        self.assertIsNone(cleaned.blocked)
        self.assertEqual(cleaned.dropped, ["solvers.0.options.simplify", "solvers.0.options.simplify_probing"])
        self.assertEqual(cleaned.request["solvers"][0]["options"]["phase"], "negative")
        self.assertIsNotNone(self.clean({**self.VALID, "simplify": []}).blocked)

    def test_a_blank_or_non_text_choice_value_still_blocks(self):
        # Only a word can be a choice that was removed; anything else is a mistake to report.
        for value in ("", 3, {"name": "vsids"}):
            with self.subTest(value=value):
                request = json.loads(json.dumps(self.VALID))
                request["solvers"][0]["options"] = {"branching": value}
                cleaned = self.clean(request)
                self.assertIsNotNone(cleaned.blocked)
                self.assertIn("solvers.0.options.branching", cleaned.blocked)
                self.assertEqual(cleaned.dropped, [])

    def test_rerun_keeps_a_removed_choice_value_so_it_is_refused_not_changed_unseen(self):
        from sat_web.api import without_removed_options

        request = json.loads(json.dumps(self.VALID))
        request["solvers"][0]["options"] = {"branching": "old_name"}
        self.assertEqual(without_removed_options("benchmark", request)["solvers"][0]["options"], {"branching": "old_name"})

    def test_a_wrong_value_of_another_kind_still_blocks(self):
        request = json.loads(json.dumps(self.VALID))
        request["solvers"][1]["options"]["max_flips"] = -5
        cleaned = self.clean(request)
        self.assertIsNotNone(cleaned.blocked)
        self.assertIn("solvers.1.options.max_flips", cleaned.blocked)
        self.assertEqual(cleaned.dropped, [])

    def test_pypy_on_a_server_without_pypy_opens_with_python_and_says_so(self):
        # #477: a colleague without PyPy still gets the benchmark; only the speed differs.
        from sat_web.api import clean_benchmark_request

        request = {**self.VALID, "interpreter": "pypy"}
        cleaned = self.clean(request)
        self.assertIsNone(cleaned.blocked)
        self.assertEqual(cleaned.request["interpreter"], "python")
        self.assertEqual(cleaned.dropped, ["interpreter=pypy"])
        with_pypy = clean_benchmark_request(request, pypy_available=True)
        self.assertIsNone(with_pypy.blocked)
        self.assertEqual(with_pypy.request["interpreter"], "pypy")
        self.assertEqual(with_pypy.dropped, [])

    def test_a_new_job_request_is_not_cleaned(self):
        # Only the import and Rerun drop unknown settings (plan MUST NOT 2).
        with_option = json.loads(json.dumps(self.VALID))
        with_option["solvers"][1]["options"]["noise"] = 0.5
        with_field = json.loads(json.dumps(self.VALID))
        with_field["segments"][0]["board_style"] = "wood"
        with tempfile.TemporaryDirectory() as folder, local_client(make_settings(folder)) as client:
            for request, name in ((with_option, "solvers.1.options.noise"), (with_field, "segments.0.board_style")):
                with self.subTest(name=name):
                    refused = client.post("/api/jobs", json={"kind": "benchmark", "request": request})
                    self.assertEqual(refused.status_code, 422)
                    self.assertIn(name, refused.json()["errors"])

    def test_every_key_of_a_saved_request_is_known(self):
        # A saved (normalized) request must survive the cleaning whole, or Rerun would drop real settings.
        from sat_core.benchmark import BENCHMARK_REQUEST_KEYS, parse_request

        self.assertLessEqual(set(parse_request({**self.VALID, "simplify": ["basic"]}).normalized), BENCHMARK_REQUEST_KEYS)


class ManifestImportTests(ApiTestCase):
    """POST /api/benchmarks/manifest (plan benchmark-import-manifest, MUST 2-5 and 10)."""

    REQUEST = {"problems": ["n_queens"], "segments": [{"size": "4"}], "solvers": ["cdcl"], "seed": 3}

    def read(self, manifest):
        return self.client.post("/api/benchmarks/manifest", json=manifest)

    def test_solver_options_that_are_not_an_object_get_a_message_at_the_options(self):
        solve = {"problem": "n_queens", "solver": "cdcl"}
        bench = {"problems": ["n_queens"], "segments": [{"size": 4}]}
        for options in (["vsids"], 3, "vsids"):
            with self.subTest(options=options):
                wrong = {**bench, "solvers": [{"solver": "cdcl", "options": options}]}
                for response, key in (
                    (self.client.post("/api/jobs", json={"kind": "solve", "request": {**solve, "options": options}}), "options"),
                    (self.client.post("/api/jobs", json={"kind": "benchmark", "request": wrong}), "solvers.0.options"),
                    (self.client.post("/api/benchmarks/plan", json={"request": wrong}), "solvers.0.options"),
                ):
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertEqual(response.json()["errors"], {key: "must be an object"})

                good = {**bench, "solvers": [{"solver": "cdcl"}]}
                entries = [{"label": "good", "request": good}, {"label": "wrong", "request": wrong}]
                answer = self.client.post("/api/benchmarks/manifest", json={"format_version": 1, "benchmarks": entries})
                self.assertEqual(answer.status_code, 200, answer.text)
                blocked = [entry["blocked"] for entry in answer.json()["benchmarks"]]
                self.assertEqual(blocked, [None, "solvers.0.options: must be an object"])

    def assert_refused(self, response, key, message):
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["errors"], {key: message})

    def test_numbers_too_extreme_to_compute_with_get_a_message_at_their_field(self):
        huge = int("9" * 400)
        many = f"too many values (limit {MAX_SWEEP_VALUES})"
        good = {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"]}
        noise = {**good, "solvers": [{"solver": "walksat", "options": {"noise": huge}}]}
        ratio = {**good, "problems": ["random_3sat"], "segments": [{"ratio": "0.1..0.2:1e-320"}]}
        solve = {"problem": "n_queens", "solver": "walksat", "options": {"noise": huge}}
        sweep = {"problem": "random_3sat", "params": {"ratio": "0.1..0.2:1e-320"}}
        for response, key, message in (
            (self.client.post("/api/jobs", json={"kind": "solve", "request": solve}), "options.noise", "is too large"),
            (self.client.post("/api/jobs", json={"kind": "benchmark", "request": noise}), "solvers.0.options.noise", "is too large"),
            (self.client.post("/api/benchmarks/plan", json={"request": noise}), "solvers.0.options.noise", "is too large"),
            (self.client.post("/api/jobs", json={"kind": "benchmark", "request": ratio}), "segments.0.ratio", many),
            (self.client.post("/api/benchmarks/plan", json={"request": ratio}), "segments.0.ratio", many),
        ):
            self.assert_refused(response, key, message)
        # A solve takes one value, so its sweep text is refused as a number.
        response = self.client.post("/api/jobs", json={"kind": "solve", "request": sweep})
        self.assert_refused(response, "ratio", "'0.1..0.2:1e-320' is not a number")

        entries = [{"label": label, "request": request} for label, request in (("good", good), ("noise", noise), ("ratio", ratio))]
        answer = self.client.post("/api/benchmarks/manifest", json={"format_version": 1, "benchmarks": entries})
        self.assertEqual(answer.status_code, 200, answer.text)
        blocked = [entry["blocked"] for entry in answer.json()["benchmarks"]]
        self.assertEqual(blocked, [None, "solvers.0.options.noise: is too large", f"segments.0.ratio: {many}"])

        # Past the parsing: the edge count of G(n,d) multiplies the average degree.
        degree = {"problem": "clique", "params": {"graph_mode": "gnd", "average_degree": 1e308}}
        response = self.client.post("/api/problems/clique/preview", json={"params": degree["params"]})
        self.assertEqual(response.status_code, 200, response.text)

    def test_a_problem_key_that_is_not_a_text_gets_a_message_at_the_problem(self):
        solve = {"problem": ["n_queens"], "solver": "cdcl"}
        bench = {"problems": [["n_queens"]], "segments": [{"size": 4}], "solvers": ["cdcl"]}
        for response, key in (
            (self.client.post("/api/jobs", json={"kind": "solve", "request": solve}), "problem"),
            (self.client.post("/api/benchmarks/plan", json={"request": bench}), "problems"),
        ):
            self.assert_refused(response, key, "Unknown problem: ['n_queens']")

    def test_problem_params_that_are_not_an_object_get_a_message_at_the_params(self):
        request = {"problem": "n_queens", "solver": "cdcl", "params": ["size"]}
        response = self.client.post("/api/jobs", json={"kind": "solve", "request": request})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["errors"], {"params": "must be an object"})

    def test_the_minimal_manifest_is_accepted(self):
        answer = self.read({"format_version": 1, "benchmarks": [{"label": "Queens", "request": self.REQUEST}]})
        self.assertEqual(answer.status_code, 200, answer.text)
        body = answer.json()
        self.assertEqual(body["format_version"], 1)
        [entry] = body["benchmarks"]
        self.assertEqual((entry["label"], entry["dropped"], entry["blocked"]), ("Queens", [], None))
        # "cdcl" is written as the object the builder reads, with its options filled in.
        [solver] = entry["request"]["solvers"]
        self.assertEqual(solver["solver"], "cdcl")
        self.assertIn("restarts", solver["options"])
        self.assertEqual(
            entry["request"]["imported_from"],
            {"label": "Queens", "id": None, "exported_at": None, "fingerprint": None, "dropped": []},
        )
        self.assertEqual(self.client.get("/api/jobs").json()["jobs"], [], "the import starts no job")

    def test_the_example_manifest_opens_with_nothing_dropped(self):
        # The file the guide ("Writing a manifest by hand") explains key by key.
        path = Path(__file__).resolve().parents[1] / "input" / "examples" / "manifest_minimal.json"
        answer = self.client.post("/api/benchmarks/manifest", content=path.read_bytes(), headers={"Content-Type": "application/json"})
        self.assertEqual(answer.status_code, 200, answer.text)
        entries = answer.json()["benchmarks"]
        self.assertEqual(len(entries), 2)
        for entry in entries:
            self.assertEqual((entry["dropped"], entry["blocked"]), ([], None), entry["label"])

    def test_an_export_manifest_fills_the_origin_and_ignores_other_keys(self):
        request = {**self.REQUEST, "solvers": [{"solver": "probsat", "options": {"noise": 0.5}}]}
        manifest = {
            "format_version": 1, "exported_at": "2026-12-01T10:00:00+00:00", "wizsat_commit": "abc",
            "fingerprint": "f" * 64, "files": ["runs.csv"], "runs": [], "mismatched_cases": [],
            "benchmarks": [{"label": "J5", "id": 5, "cnf_features_version": 1, "request": request}],
        }
        [entry] = self.read(manifest).json()["benchmarks"]
        self.assertEqual(entry["dropped"], ["solvers.0.options.noise"])
        self.assertEqual(
            entry["request"]["imported_from"],
            {"label": "J5", "id": 5, "exported_at": "2026-12-01T10:00:00+00:00", "fingerprint": "f" * 64,
             "dropped": ["solvers.0.options.noise"]},
        )

    def test_the_import_gives_one_interpreter_for_the_file(self):
        def entries(*interpreters):
            return [{"request": {**self.REQUEST, **({"interpreter": name} if name else {})}} for name in interpreters]

        for case, extra, benchmarks, expected in (
            ("the key wins", {"interpreter": "pypy"}, entries("python"), "pypy"),
            ("shared, no key", {}, entries("pypy", "pypy"), "pypy"),
            ("mixed", {}, entries("pypy", "python"), "python"),
            ("an old manifest", {}, entries(None, None), "python"),
            ("an entry with no request", {}, [*entries("pypy"), {}], "pypy"),
            ("a blocked entry", {}, [*entries("pypy"), {"request": {**self.REQUEST, "solvers": ["minisat"]}}], "pypy"),
        ):
            with self.subTest(case):
                manifest = {"format_version": 2, **extra, "benchmarks": benchmarks}
                found = read_manifest(manifest, pypy_available=True)
                self.assertEqual((found["interpreter"], found["dropped"]), (expected, []))
                # A server without PyPy gives Python and says so.
                missing = read_manifest(manifest, pypy_available=False)
                self.assertEqual(
                    (missing["interpreter"], missing["dropped"]),
                    ("python", ["interpreter=pypy"] if expected == "pypy" else []),
                )
        self.assertEqual(self.read({"format_version": 2, "benchmarks": entries(None)}).json()["interpreter"], "python")

    def test_a_file_interpreter_that_is_not_one_is_listed_as_dropped(self):
        # Text that is no choice, a wrong type, and a broken character that the reply must still carry.
        for value, shown in (("PyPy", "PyPy"), (["pypy"], "['pypy']"), ("\ud800", "\ud800")):
            with self.subTest(value=ascii(value)):
                manifest = {"format_version": 2, "interpreter": value, "benchmarks": [{"request": self.REQUEST}]}
                response = self.client.post(
                    "/api/benchmarks/manifest", content=json.dumps(manifest), headers={"content-type": "application/json"}
                )
                self.assertEqual(response.status_code, 200, response.text)
                body = response.json()
                self.assertEqual((body["interpreter"], body["dropped"]), ("python", [f"interpreter={shown}"]))
        # The shared interpreter still counts, and both notes are kept.
        shared = {"format_version": 2, "interpreter": "ruby", "benchmarks": [{"request": {**self.REQUEST, "interpreter": "pypy"}}]}
        found = read_manifest(shared, pypy_available=False)
        self.assertEqual((found["interpreter"], found["dropped"]), ("python", ["interpreter=ruby", "interpreter=pypy"]))

    def test_a_request_without_an_interpreter_takes_the_one_of_the_file(self):
        # #809: "Open in builder" reads the entry's request, not the file's key.
        own = {**self.REQUEST, "interpreter": "python"}
        blocked = {**self.REQUEST, "solvers": ["minisat"]}
        manifest = {
            "format_version": 2, "interpreter": "pypy",
            "benchmarks": [{"request": self.REQUEST}, {"request": own}, {"request": blocked}],
        }
        taken, kept, refused = read_manifest(manifest, pypy_available=True)["benchmarks"]
        self.assertEqual((taken["request"]["interpreter"], taken["dropped"]), ("pypy", []))
        self.assertEqual((kept["request"]["interpreter"], kept["dropped"]), ("python", []))
        self.assertEqual(refused["request"], blocked, "a blocked request stays as the file gives it")
        # Without PyPy the entry itself says so, and the page shows its note.
        taken, kept, _ = read_manifest(manifest, pypy_available=False)["benchmarks"]
        self.assertEqual((taken["request"]["interpreter"], taken["dropped"]), ("python", ["interpreter=pypy"]))
        self.assertEqual(kept["dropped"], [])

    def test_more_workers_than_this_machine_has_cores_are_lowered_and_named(self):
        # #843: the file comes from a machine with more cores.
        manifest = {"format_version": 2, "benchmarks": [
            {"request": {**self.REQUEST, "workers": workers}} for workers in (64, "5", 4, 0, "many")
        ]}
        with mock.patch("os.cpu_count", return_value=4):
            many, text, fits, none, word = read_manifest(manifest, pypy_available=False)["benchmarks"]
        for entry, dropped in ((many, ["workers=64"]), (text, ["workers=5"]), (fits, [])):
            self.assertEqual((entry["blocked"], entry["request"]["workers"], entry["dropped"]), (None, 4, dropped))
        self.assertEqual(many["request"]["imported_from"]["dropped"], ["workers=64"])
        for entry in (none, word):
            self.assertIn("workers", entry["blocked"])

    def test_a_benchmark_entry_interpreter_counts_when_its_request_names_none(self):
        # #814: a mixed export has no top-level key, so each entry names what its benchmark ran on.
        def entry(recorded, **request):
            return {"interpreter": recorded, "request": {**self.REQUEST, **request}}

        # A value that is no interpreter changes nothing for a request with its own, so nothing was dropped.
        manifest = {"format_version": 2, "benchmarks": [entry("pypy"), entry("pypy", interpreter="python"), entry("PyPy", interpreter="python")]}
        taken, kept, odd = read_manifest(manifest, pypy_available=True)["benchmarks"]
        self.assertEqual((odd["request"]["interpreter"], odd["dropped"]), ("python", []))
        self.assertEqual((taken["request"]["interpreter"], taken["dropped"]), ("pypy", []))
        self.assertEqual((kept["request"]["interpreter"], kept["dropped"]), ("python", []))
        missing = read_manifest(manifest, pypy_available=False)
        taken = missing["benchmarks"][0]
        self.assertEqual((taken["request"]["interpreter"], taken["dropped"]), ("python", ["interpreter=pypy"]))
        self.assertEqual(taken["request"]["imported_from"]["dropped"], ["interpreter=pypy"])
        # The entry wins over the top-level key, and counts for the one interpreter of the file.
        found = read_manifest({**manifest, "interpreter": "python"}, pypy_available=True)
        self.assertEqual(found["benchmarks"][0]["request"]["interpreter"], "pypy")
        blocked = {"request": {**self.REQUEST, "solvers": ["minisat"]}}
        shared = read_manifest({"format_version": 2, "benchmarks": [entry("pypy"), blocked]}, pypy_available=True)
        self.assertEqual(shared["interpreter"], "pypy")
        # A value that is no interpreter is listed, and the top-level key counts instead.
        [bad] = read_manifest({"format_version": 2, "interpreter": "pypy", "benchmarks": [entry(["x"])]}, pypy_available=True)["benchmarks"]
        self.assertEqual((bad["request"]["interpreter"], bad["dropped"]), ("pypy", ["interpreter=['x']"]))

    def test_a_missing_or_newer_format_version_is_refused(self):
        benchmarks = [{"label": "Queens", "request": self.REQUEST}]
        missing = self.read({"benchmarks": benchmarks})
        self.assertEqual(missing.status_code, 422)
        self.assertIn("format_version", missing.json()["detail"])
        newer = self.read({"format_version": EXPORT_FORMAT_VERSION + 1, "benchmarks": benchmarks})
        self.assertEqual(newer.status_code, 422)
        self.assertEqual(newer.json()["detail"], f"This file was made by a newer WizSAT (format {EXPORT_FORMAT_VERSION + 1}). Update WizSAT to load it.")

    def test_a_file_that_is_not_a_manifest_gets_one_message(self):
        for body in ({"format_version": 1}, {"format_version": 1, "benchmarks": {}}, [1, 2], "text"):
            with self.subTest(body=body):
                answer = self.read(body)
                self.assertEqual(answer.status_code, 422)
                self.assertIsInstance(answer.json()["detail"], str)
        not_json = self.client.post("/api/benchmarks/manifest", content=b"{not json", headers={"Content-Type": "application/json"})
        self.assertEqual(not_json.status_code, 422)
        self.assertIsInstance(not_json.json()["detail"], str)

    def test_a_shorthand_manifest_returns_the_request_of_its_full_form(self):
        # The builder reads one shape: the server writes every shorthand out (#479).
        full = {
            "problems": ["n_queens"], "segments": [{"size": "4"}], "solvers": [{"solver": "cdcl"}],
            "timeout": 5, "seed": 3,
        }
        shorthands = {
            "problem and params": {"problem": "n_queens", "params": {"size": "4"}, "solvers": [{"solver": "cdcl"}], "timeout": 5, "seed": 3},
            "text timeout": {**full, "timeout": " 5 "},
            "solver as a name": {**full, "solvers": ["cdcl"]},
        }
        [expected] = self.read({"format_version": 1, "benchmarks": [{"label": "A", "request": full}]}).json()["benchmarks"]
        for name, request in shorthands.items():
            with self.subTest(name=name):
                [entry] = self.read({"format_version": 1, "benchmarks": [{"label": "A", "request": request}]}).json()["benchmarks"]
                self.assertIsNone(entry["blocked"])
                self.assertEqual(entry["request"], expected["request"])
        self.assertEqual(expected["request"]["timeout"], 5)

    def test_a_missing_or_blank_timeout_comes_back_as_the_default_or_no_limit(self):
        from sat_core.benchmark import DEFAULT_TIMEOUT

        def read_timeout(**extra):
            request = {key: value for key, value in {**self.REQUEST, **extra}.items() if value is not ...}
            [entry] = self.read({"format_version": 1, "benchmarks": [{"label": "A", "request": request}]}).json()["benchmarks"]
            return entry["request"]["timeout"]

        self.assertEqual(read_timeout(), DEFAULT_TIMEOUT)
        self.assertIsNone(read_timeout(timeout=None))
        self.assertIsNone(read_timeout(timeout="  "))

    def test_the_seed_is_returned_as_given_and_null_when_the_file_has_none(self):
        # A fresh random seed would pin a seed nobody chose.
        without = {key: value for key, value in self.REQUEST.items() if key != "seed"}
        [entry] = self.read({"format_version": 1, "benchmarks": [{"label": "A", "request": without}]}).json()["benchmarks"]
        self.assertIn("seed", entry["request"])
        self.assertIsNone(entry["request"]["seed"])
        [given] = self.read({"format_version": 1, "benchmarks": [{"label": "A", "request": self.REQUEST}]}).json()["benchmarks"]
        self.assertEqual(given["request"]["seed"], 3)

    def test_a_solver_label_is_returned_as_given_and_none_is_made_up(self):
        # A made-up label ("CDCL (branching=moms)") would stay in the builder after its options changed.
        request = {**self.REQUEST, "solvers": [
            {"solver": "cdcl", "options": {"branching": "moms"}},
            {"solver": "cdcl", "label": "mine"},
        ]}
        [entry] = self.read({"format_version": 1, "benchmarks": [{"label": "A", "request": request}]}).json()["benchmarks"]
        first, second = entry["request"]["solvers"]
        self.assertNotIn("label", first)
        self.assertEqual(first["options"]["branching"], "moms")
        self.assertEqual(second["label"], "mine")

    def test_a_solver_label_that_is_not_text_is_left_out(self):
        # #492: the builder calls label.trim(), so a number would break the form.
        request = {**self.REQUEST, "solvers": [{"solver": "cdcl", "label": 5}]}
        [entry] = self.read({"format_version": 1, "benchmarks": [{"label": "A", "request": request}]}).json()["benchmarks"]
        self.assertIsNone(entry["blocked"])
        [solver] = entry["request"]["solvers"]
        self.assertNotIn("label", solver)

    def test_a_blocked_benchmark_does_not_stop_the_others(self):
        manifest = {"format_version": 1, "benchmarks": [
            {"label": "Old", "request": {**self.REQUEST, "solvers": ["minisat"]}},
            {"label": "Good", "request": self.REQUEST},
        ]}
        old, good = self.read(manifest).json()["benchmarks"]
        self.assertIn("minisat", old["blocked"])
        self.assertNotIn("imported_from", old["request"])
        self.assertIsNone(good["blocked"])
        self.assertEqual(good["request"]["imported_from"]["label"], "Good")

    def test_an_earlier_origin_is_replaced_not_nested(self):
        earlier = {"label": "First", "id": 1, "exported_at": None, "fingerprint": None, "dropped": ["x"]}
        manifest = {"format_version": 1, "benchmarks": [{"label": "Second", "request": {**self.REQUEST, "imported_from": earlier}}]}
        [entry] = self.read(manifest).json()["benchmarks"]
        self.assertEqual(entry["dropped"], [])
        self.assertEqual(
            entry["request"]["imported_from"],
            {"label": "Second", "id": None, "exported_at": None, "fingerprint": None, "dropped": []},
        )

    def test_a_job_keeps_a_valid_origin_and_refuses_a_malformed_one(self):
        origin = {"label": "J5", "id": 5, "exported_at": None, "fingerprint": None, "dropped": ["solvers.0.options.noise"]}
        created = self.client.post("/api/jobs", json={"kind": "benchmark", "request": {**self.REQUEST, "imported_from": origin}})
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.client.get(f"/api/jobs/{created.json()['id']}").json()["request"]["imported_from"], origin)
        for bad in ("J5", {**origin, "id": "5"}, {**origin, "dropped": "x"}, {**origin, "extra": 1}, {"label": "J5"}):
            with self.subTest(bad=bad):
                refused = self.client.post("/api/jobs", json={"kind": "benchmark", "request": {**self.REQUEST, "imported_from": bad}})
                self.assertEqual(refused.status_code, 422, refused.text)
                self.assertIn("imported_from", refused.json()["errors"])


class WhileConnectedTests(unittest.IsolatedAsyncioTestCase):
    """Simplifying a formula for the page stops when the page no longer waits for it."""

    class Client:
        def __init__(self, gone):
            self.gone = gone

        async def is_disconnected(self):
            return self.gone

    async def test_work_stops_when_the_client_has_gone(self):
        from sat_web.api import while_connected

        def endless(token):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if cancel_requested(token):
                    raise CancellationError()
                time.sleep(0.01)
            self.fail("the work was not stopped")

        with self.assertRaises(HTTPException) as caught:
            await while_connected(self.Client(gone=True), endless)
        self.assertEqual(caught.exception.status_code, 499)

    async def test_a_client_that_waits_gets_the_answer_and_its_errors(self):
        from sat_web.api import while_connected

        def refuse(_token):
            raise HTTPException(404, "none")

        self.assertEqual(await while_connected(self.Client(gone=False), lambda token: 7), 7)
        with self.assertRaises(HTTPException) as caught:
            await while_connected(self.Client(gone=False), refuse)
        self.assertEqual(caught.exception.status_code, 404)

    async def test_the_steps_get_the_token(self):
        from sat_web import api

        seen = []
        with tempfile.TemporaryDirectory() as folder, mock.patch("sat_web.api.find_pypy", return_value=None):
            with local_client(make_settings(folder)) as client:
                body = {"kind": "benchmark", "request": {"problems": ["n_queens"], "segments": [{"size": 4}], "simplify": ["basic"], "solvers": ["cdcl"]}}
                job_id = client.post("/api/jobs", json=body).json()["id"]
                deadline = time.monotonic() + 60
                while client.get(f"/api/jobs/{job_id}").json()["status"] != "done" and time.monotonic() < deadline:
                    time.sleep(0.05)
                with mock.patch.object(api, "simplify_formula", side_effect=lambda *args: seen.append(args[2]) or simplify_formula(*args)):
                    self.assertEqual(client.get(f"/api/jobs/{job_id}/rows/0/simplified").status_code, 200)
        self.assertIsInstance(seen[0], RunToken)


class CnfLineIndexTests(unittest.TestCase):
    def test_paging_a_fifth_file_evicts_the_one_paged_longest_ago(self):
        # A6 (#104): the index kept the line offsets of every file ever paged.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        paths = []
        for number in range(5):
            path = Path(folder.name) / f"f{number}.cnf"
            path.write_text(f"p cnf 1 1\n{number + 1} 0\n", encoding="utf-8")
            paths.append(path)
        index = CnfLineIndex()

        for path in paths[:4]:
            index.lines(path, 0, 10)
        index.lines(paths[0], 0, 10)  # paged again: the second file is now the oldest
        index.lines(paths[4], 0, 10)

        self.assertEqual(index.cached_paths(), {str(paths[number]) for number in (0, 2, 3, 4)})
        # An evicted file is indexed again on its next page.
        self.assertEqual(index.lines(paths[1], 1, 10), (["2 0"], 2))


class PersistenceTests(unittest.TestCase):
    def test_jobs_survive_a_restart_and_running_jobs_become_interrupted(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = make_settings(folder)
            with local_client(settings) as client:
                job = client.post("/api/jobs", json={"kind": "benchmark", "request": {"problems": ["n_queens"], "segments": [{"size": "4,5"}], "solvers": ["cdcl"]}}).json()
                deadline = time.monotonic() + 60
                while client.get(f"/api/jobs/{job['id']}").json()["status"] != "done" and time.monotonic() < deadline:
                    time.sleep(0.1)

            from sat_web.store import Store

            store = Store(settings.db_path)
            store.insert_job({"kind": "solve", "title": "ghost", "status": "running", "request": {}})
            store.close()

            with local_client(make_settings(folder)) as client:
                jobs = {item["title"]: item for item in client.get("/api/jobs").json()["jobs"]}
                self.assertEqual(jobs["ghost"]["status"], "interrupted")
                restored = client.get(f"/api/jobs/{job['id']}/rows").json()["rows"]
                self.assertEqual(len(restored), 2)

    def test_after_a_start_the_done_exports_of_another_format_version_are_outdated(self):
        # #688: the badge must not wait until the same export is started again.
        from sat_web.store import Store

        def result(**version):
            return {"fingerprint": "0" * 64, **version, "files": ["runs.csv"], "cases": 1, "runs": 1, "mismatched_cases": 0}

        saved = {
            "older": ("export", "done", result(format_version=EXPORT_FORMAT_VERSION - 1), True),
            "not stored": ("export", "done", result(), True),
            "current": ("export", "done", result(format_version=EXPORT_FORMAT_VERSION), False),
            "source deleted": ("export", "done", {**result(format_version=EXPORT_FORMAT_VERSION), "outdated": True}, True),
            # The server stopped between the result and the end of the job: only a done export is outdated.
            "interrupted": ("export", "interrupted", result(), False),
            # Deleting a source marks the stored result of any export (#702).
            "interrupted, source deleted": ("export", "interrupted", {**result(format_version=EXPORT_FORMAT_VERSION), "outdated": True}, False),
            "failed": ("export", "failed", None, False),
            "solve": ("solve", "done", {"status": "SAT"}, False),
        }
        with tempfile.TemporaryDirectory() as folder:
            settings = make_settings(folder)
            settings.ensure_dirs()
            store = Store(settings.db_path)
            ids = {}
            for title, (kind, status, _, _) in saved.items():
                request = {"jobs": [1], "files": []} if kind == "export" else {}
                ids[title] = store.insert_job({"kind": kind, "title": title, "status": status, "request": request})
                store.update_job(ids[title], result=saved[title][2])
            store.close()

            with local_client(make_settings(folder)) as client:
                listed = {job["title"]: job["outdated"] for job in client.get("/api/jobs").json()["jobs"]}
                pages = {title: client.get(f"/api/jobs/{job_id}").json() for title, job_id in ids.items()}

        expected = {title: outdated for title, (_, _, _, outdated) in saved.items()}
        self.assertEqual(listed, expected)
        self.assertEqual({title: page["outdated"] for title, page in pages.items()}, expected)
        # Nothing is stored: an older WizSAT on the same data folder must not leave a mark behind.
        self.assertEqual({title: page["result"] for title, page in pages.items()}, {title: row[2] for title, row in saved.items()})

    def test_a_server_on_a_held_data_folder_stops_before_it_touches_the_database(self):
        # A second server would mark the first one's running jobs as interrupted (#498).
        from sat_web.data_lock import DataFolderBusy
        from sat_web.store import Store

        # Registered before the holder, so the holder stops first: Windows cannot delete an open file.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = make_settings(folder.name)
        settings.ensure_dirs()
        store = Store(settings.db_path)
        store.insert_job({"kind": "solve", "title": "busy", "status": "running", "request": {}})
        store.close()
        hold_in_another_process(self, settings.data_dir, "http://localhost:8123")

        with mock.patch("sat_web.api.find_pypy", return_value=None), \
                mock.patch("sat_web.data_lock._LOCK_PATIENCE_S", 0):
            with self.assertRaisesRegex(DataFolderBusy, "already runs at http://localhost:8123"):
                with local_client(make_settings(folder.name)):
                    pass

        store = Store(settings.db_path)
        self.assertEqual([job["status"] for job in store.load_jobs()], ["running"])
        store.close()

    def test_a_running_server_publishes_the_address_the_launcher_gave_it(self):
        from sat_web.data_lock import running_server

        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"WIZSAT_ADDRESS": "http://localhost:8123"}), \
                mock.patch("sat_web.api.find_pypy", return_value=None):
            with local_client(make_settings(folder)):
                self.assertEqual(running_server(Path(folder)), "http://localhost:8123")
            self.assertIsNone(running_server(Path(folder)))

    def test_two_servers_on_two_data_folders_run_at_the_same_time(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second, \
                mock.patch("sat_web.api.find_pypy", return_value=None):
            with local_client(make_settings(first)) as one, local_client(make_settings(second)) as two:
                self.assertTrue(one.get("/api/health").json()["ok"])
                self.assertTrue(two.get("/api/health").json()["ok"])

    def test_a_partial_zip_and_a_snapshot_left_by_an_export_are_deleted_at_the_next_start(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = make_settings(folder)
            settings.ensure_dirs()
            from sat_web.store import Store

            store = Store(settings.db_path)
            folders = {}
            for status in ("running", "failed", "done"):
                job_id = store.insert_job({"kind": "export", "title": status, "status": status, "request": {"jobs": [1], "files": []}})
                folders[status] = settings.jobs_dir / str(job_id)
                folders[status].mkdir(parents=True)
                store.update_job(job_id, workdir=str(folders[status]))
                for name in ("snapshot.jsonl", "export.zip.part"):
                    (folders[status] / name).write_text("left over")
            (folders["done"] / "export.zip").write_bytes(b"a finished zip")
            store.close()
            # A "Start export" stopped by a crash before its job was created; one more that cannot be deleted.
            (settings.jobs_dir / ".export-snapshot-crashed").write_text("left over")
            (settings.jobs_dir / ".export-snapshot-locked").write_text("left over")
            unlink = Path.unlink

            def locked(path, *args, **kwargs):
                if path.name.endswith("-locked"):
                    raise PermissionError("in use")
                return unlink(path, *args, **kwargs)

            with mock.patch.object(Path, "unlink", locked), local_client(make_settings(folder)):
                for status, workdir in folders.items():
                    with self.subTest(status=status):
                        expected = ["export.zip"] if status == "done" else []
                        self.assertEqual(sorted(path.name for path in workdir.iterdir()), expected)
                self.assertFalse((settings.jobs_dir / ".export-snapshot-crashed").exists())

    def test_restarting_numbering_gives_the_space_of_deleted_jobs_back_to_the_disk(self):
        # A job saved before #255 kept its pasted formula in the database (#259).
        big = {"problem": "dimacs", "params": {"cnf": "c " + "x" * 2**20 + "\np cnf 1 1\n1 0\n"}, "solver": "cdcl"}
        with tempfile.TemporaryDirectory() as folder:
            settings = make_settings(folder)
            from sat_web.store import Store

            store = Store(settings.db_path)
            store.insert_job({"kind": "solve", "title": "old big", "status": "done", "request": big})
            store.close()
            self.assertGreater(settings.db_path.stat().st_size, 2**20)

            with local_client(make_settings(folder)) as client:
                [job] = client.get("/api/jobs").json()["jobs"]
                self.assertEqual(client.delete(f"/api/jobs/{job['id']}").status_code, 204)
                self.assertEqual(client.post("/api/jobs/reset-numbering").status_code, 204)
                on_disk = sum(path.stat().st_size for path in Path(folder).glob("wizsat.db*"))
                self.assertLess(on_disk, 2**20)

    def test_the_csv_of_a_benchmark_stored_without_an_environment_has_empty_machine_cells(self):
        # A benchmark finished before META-2 has rows but no environment (META-4).
        request = {"problems": ["n_queens"], "segments": [{"size": "4,5"}], "solvers": ["cdcl"]}
        with tempfile.TemporaryDirectory() as folder:
            settings = make_settings(folder)
            with local_client(settings) as client:
                job = client.post("/api/jobs", json={"kind": "benchmark", "request": request}).json()
                deadline = time.monotonic() + 60
                while client.get(f"/api/jobs/{job['id']}").json()["status"] != "done" and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertIsNotNone(client.get(f"/api/jobs/{job['id']}").json()["environment"])

            db = sqlite3.connect(str(settings.db_path))
            db.execute("UPDATE jobs SET environment = NULL")
            db.commit()
            db.close()

            with local_client(make_settings(folder)) as client:
                for url, params in ((f"/api/jobs/{job['id']}/export.csv", {}), ("/api/export.csv", {"jobs": str(job["id"])})):
                    response = client.get(url, params=params)
                    self.assertEqual(response.status_code, 200)
                    table = list(csv.DictReader(io.StringIO(response.text)))
                    self.assertEqual(len(table), 2)
                    for row in table:
                        self.assertEqual([row[name] for name in MACHINE_COLUMNS], [""] * len(MACHINE_COLUMNS))
                        self.assertEqual(row["status"], "SAT")

    def test_a_database_from_before_the_environment_column_still_opens(self):
        # The jobs table as it was created before META-2: no environment column.
        old_schema = """
            CREATE TABLE jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT, started_at TEXT, finished_at TEXT,
                request TEXT, progress TEXT, instance TEXT, result TEXT, error TEXT,
                errors TEXT, logs TEXT, workdir TEXT
            )
        """
        request = {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"}
        with tempfile.TemporaryDirectory() as folder:
            settings = make_settings(folder)
            settings.db_path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(settings.db_path))
            db.execute(old_schema)
            db.execute(
                "INSERT INTO jobs (kind, title, status, request) VALUES (?, ?, ?, ?)",
                ("solve", "from an old version", "done", json.dumps(request)),
            )
            db.commit()
            db.close()

            with local_client(settings) as client:
                jobs = client.get("/api/jobs").json()["jobs"]
                self.assertEqual([job["title"] for job in jobs], ["from an old version"])
                self.assertIsNone(jobs[0]["tag"])
                self.assertIsNone(client.get(f"/api/jobs/{jobs[0]['id']}").json()["environment"])

                # The added column holds the environment of a new job across a restart.
                new_id = client.post("/api/jobs", json={"kind": "solve", "request": request}).json()["id"]
                deadline = time.monotonic() + 60
                while client.get(f"/api/jobs/{new_id}").json()["status"] not in ("done", "failed", "cancelled") and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertEqual(client.get(f"/api/jobs/{new_id}").json()["status"], "done")

            with local_client(make_settings(folder)) as client:
                self.assertIsNone(client.get(f"/api/jobs/{jobs[0]['id']}").json()["environment"])
                restored = client.get(f"/api/jobs/{new_id}").json()["environment"]
                self.assertEqual(restored["python_implementation"], platform.python_implementation())

    def test_jobs_saved_with_removed_solver_options_still_open_and_rerun(self):
        # Before the ProbSAT rewrite its options included noise and adaptive_noise
        # (audit item A3); saved jobs keep them.
        old_options = {"noise": 0.5, "adaptive_noise": False, "max_flips": 2000, "random_seed": 1}
        benchmark = {"problems": ["n_queens"], "segments": [{"size": "4,5"}], "solvers": [{"solver": "probsat"}, {"solver": "cdcl"}]}
        solve = {"problem": "n_queens", "params": {"size": 5}, "solver": "probsat"}
        with tempfile.TemporaryDirectory() as folder:
            with local_client(make_settings(folder)) as client:
                ids = {}
                for kind, request in (("benchmark", benchmark), ("solve", solve)):
                    ids[kind] = client.post("/api/jobs", json={"kind": kind, "request": request}).json()["id"]
                    deadline = time.monotonic() + 60
                    while client.get(f"/api/jobs/{ids[kind]}").json()["status"] != "done" and time.monotonic() < deadline:
                        time.sleep(0.1)
                stored = {kind: client.get(f"/api/jobs/{job_id}").json()["request"] for kind, job_id in ids.items()}

            from sat_web.store import Store

            stored["benchmark"]["solvers"][0]["options"] = dict(old_options)
            stored["solve"]["options"] = dict(old_options)
            store = Store(make_settings(folder).db_path)
            for kind, job_id in ids.items():
                store.update_job(job_id, request=stored[kind])
            store.close()

            with local_client(make_settings(folder)) as client:
                benchmark_id = ids["benchmark"]
                for index in (0, 1, 3):
                    with self.subTest(row=index):
                        self.assertEqual(client.get(f"/api/jobs/{benchmark_id}/rows/{index}/case").status_code, 200)
                        self.assertEqual(client.get(f"/api/jobs/{benchmark_id}/rows/{index}/cnf").status_code, 200)

                rerun = client.post(f"/api/jobs/{benchmark_id}/rerun")
                self.assertEqual(rerun.status_code, 201, rerun.text)
                options = client.get(f"/api/jobs/{rerun.json()['id']}").json()["request"]["solvers"][0]["options"]
                self.assertNotIn("noise", options)
                self.assertNotIn("adaptive_noise", options)
                # Options the solver still has are kept.
                self.assertEqual((options["max_flips"], options["random_seed"]), (2000, 1))

                rerun = client.post(f"/api/jobs/{ids['solve']}/rerun")
                self.assertEqual(rerun.status_code, 201, rerun.text)
                options = client.get(f"/api/jobs/{rerun.json()['id']}").json()["request"]["options"]
                self.assertNotIn("noise", options)
                self.assertEqual((options["max_flips"], options["random_seed"]), (2000, 1))

                # Only saved jobs are cleaned: a new request with that option is still refused.
                fresh = client.post("/api/jobs", json={"kind": "solve", "request": {**solve, "options": old_options}})
                self.assertEqual(fresh.status_code, 422)
                self.assertIn("options.noise", fresh.json()["errors"])

    def test_a_cdcl_job_from_before_an_option_says_that_it_ran_without_it(self):
        cdcl = {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl"}
        benchmark = {"problems": ["n_queens"], "segments": [{"size": "4"}], "solvers": [{"solver": "dpll"}, {"solver": "cdcl"}]}
        with tempfile.TemporaryDirectory() as folder:
            with local_client(make_settings(folder)) as client:
                ids = {}
                for kind, request in (("solve", cdcl), ("benchmark", benchmark)):
                    ids[kind] = client.post("/api/jobs", json={"kind": kind, "request": request}).json()["id"]
                    deadline = time.monotonic() + 60
                    while client.get(f"/api/jobs/{ids[kind]}").json()["status"] != "done" and time.monotonic() < deadline:
                        time.sleep(0.1)
                details = {kind: client.get(f"/api/jobs/{job_id}").json() for kind, job_id in ids.items()}
                stored = {kind: detail["request"] for kind, detail in details.items()}
                result = details["solve"]["result"]

            from sat_web.store import Store

            for option in ("target_phases", "minimise_learned", "bump_reasons"):
                self.assertIs(stored["solve"]["options"].pop(option), True)
                self.assertIs(result["options"].pop(option), True)
                self.assertIs(stored["benchmark"]["solvers"][1]["options"].pop(option), True)
            store = Store(make_settings(folder).db_path)
            for kind, job_id in ids.items():
                store.update_job(job_id, request=stored[kind])
            store.update_job(ids["solve"], result=result)
            store.close()

            with local_client(make_settings(folder)) as client:
                # The Settings tab of a job reads the options of the result.
                shown = client.get(f"/api/jobs/{ids['solve']}").json()["result"]["options"]
                self.assertEqual((shown["target_phases"], shown["minimise_learned"]), (False, False))
                rerun = {kind: client.post(f"/api/jobs/{job_id}/rerun").json()["id"] for kind, job_id in ids.items()}
                for name, path in (("details", "/api/jobs/{}"), ("Edit", "/api/jobs/{}/request")):
                    for jobs in (ids, rerun):
                        with self.subTest(name, rerun=jobs is rerun):
                            found = {kind: client.get(path.format(job_id)).json() for kind, job_id in jobs.items()}
                            if name == "details":
                                found = {kind: detail["request"] for kind, detail in found.items()}
                            dpll, cdcl_entry = found["benchmark"]["solvers"]
                            for option in ("target_phases", "minimise_learned", "bump_reasons"):
                                self.assertIs(found["solve"]["options"][option], False)
                                self.assertNotIn(option, dpll["options"])
                                self.assertIs(cdcl_entry["options"][option], False)

    def test_a_dimacs_job_loaded_at_startup_keeps_only_the_text_length_in_memory(self):
        text = big_dimacs_text()
        request = {"problem": "dimacs", "params": {"cnf": {"name": "big.cnf", "text": text}}, "solver": "cdcl"}
        with tempfile.TemporaryDirectory() as folder:
            with local_client(make_settings(folder)) as client:
                job = client.post("/api/jobs", json={"kind": "solve", "request": request}).json()
                deadline = time.monotonic() + 60
                while client.get(f"/api/jobs/{job['id']}").json()["status"] != "done" and time.monotonic() < deadline:
                    time.sleep(0.1)

            with local_client(make_settings(folder)) as client:
                loaded = client.app.state.manager.get(job["id"])
                self.assertEqual(loaded.request["params"]["cnf"], {"name": "big.cnf", "text_length": len(text)})
                self.assertEqual(client.get(f"/api/jobs/{job['id']}/request").json()["params"]["cnf"]["text"], text)

                # Rerun reads the stored text, not the trimmed copy.
                rerun = client.post(f"/api/jobs/{job['id']}/rerun")
                self.assertEqual(rerun.status_code, 201, rerun.text)
                self.assertEqual(client.get(f"/api/jobs/{rerun.json()['id']}/request").json()["params"]["cnf"]["text"], text)

                # Row gone (deleted from another tab mid-request): 404, never the trimmed copy as if it were whole.
                client.app.state.manager.store.delete_job(job["id"])
                self.assertEqual(client.get(f"/api/jobs/{job['id']}/request").status_code, 404)
                self.assertEqual(client.post(f"/api/jobs/{job['id']}/rerun").status_code, 404)


class StoredFormulaTests(ApiTestCase):
    """#255: a pasted or dropped formula lives in the job's folder; the database keeps a pointer."""

    def stored_request_size(self, job_id):
        db = self.client.app.state.manager.store._db
        return len(db.execute("SELECT request FROM jobs WHERE id = ?", (job_id,)).fetchone()[0])

    def full_request(self, job_id):
        response = self.client.get(f"/api/jobs/{job_id}/request")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_a_solve_job_stores_its_formula_in_its_folder_byte_for_byte(self):
        # CRLF line ends and comments must come back unchanged: Edit puts this text in the form.
        text = big_dimacs_text().replace("2 3 0\n", "2 3 0\r\nc last\r\n")
        job = self.submit("solve", {"problem": "dimacs", "params": {"cnf": {"name": "big.cnf", "text": text}}, "solver": "cdcl"})
        self.assertEqual(self.wait(job["id"])["result"]["status"], "SAT")
        self.assertLess(self.stored_request_size(job["id"]), 20_000)
        self.assertEqual(self.full_request(job["id"])["params"]["cnf"], {"name": "big.cnf", "text": text})

    def test_a_dimacs_benchmark_stores_each_file_in_its_folder(self):
        files = [{"name": "a.cnf", "text": big_dimacs_text()}, {"name": "b.cnf", "text": "p cnf 2 1\n1 2 0\n"}]
        job = self.submit("benchmark", {"problems": ["dimacs"], "segments": [{"cnf": files}], "solvers": ["cdcl"]})
        self.assertEqual(self.wait(job["id"])["row_count"], 2)
        self.assertLess(self.stored_request_size(job["id"]), 20_000)
        # #256: the detail leaves the texts out too.
        detail = self.client.get(f"/api/jobs/{job['id']}")
        self.assertLess(len(detail.content), 20_000)
        self.assertEqual(detail.json()["request"]["segments"][0]["cnf"][1], {"name": "b.cnf", "text_length": len(files[1]["text"])})

        self.assertEqual(self.full_request(job["id"])["segments"][0]["cnf"], files)
        # The row view and Open in Solve rebuild a case from the stored file.
        case = self.client.get(f"/api/jobs/{job['id']}/rows/0/case")
        self.assertEqual(case.status_code, 200, case.text)
        self.assertEqual(case.json()["params"]["cnf"], files[0])
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/rows/1/cnf").status_code, 200)

    def test_opening_a_benchmark_row_reads_and_parses_only_its_own_formula(self):
        # #260: the row view rebuilt every case, so it parsed (and since #255 read) every file of the benchmark.
        files = [{"name": f"f{n}.cnf", "text": f"c file {n}\np cnf 2 1\n{n % 2 + 1} 2 0\n"} for n in range(3)]
        job = self.submit("benchmark", {"problems": ["dimacs"], "segments": [{"cnf": files}], "solvers": ["cdcl"], "simplify": ["basic"]})
        self.assertEqual(self.wait(job["id"])["row_count"], 3)
        before = self.client.get(f"/api/jobs/{job['id']}/rows/1/cnf").text

        inputs = self.client.app.state.manager.get(job["id"]).workdir / "inputs"
        stored = sorted(inputs.iterdir())
        for path in stored[:1] + stored[2:]:  # keep only row 1's file
            path.unlink()
        # Simplifying decides this formula, so nothing is left of it.
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/rows/1/simplified").json(), {"variables": 0, "clauses": 0, "matches": True})
        import problems.dimacs_input as dimacs_input

        with mock.patch.object(dimacs_input, "_parse_formula", wraps=dimacs_input._parse_formula) as parse:
            case = self.client.get(f"/api/jobs/{job['id']}/rows/1/case")
            download = self.client.get(f"/api/jobs/{job['id']}/rows/1/cnf")
        self.assertEqual(case.status_code, 200, case.text)
        self.assertEqual(case.json()["params"]["cnf"], files[1])
        self.assertEqual(download.text, before)
        self.assertEqual({call.args[0] for call in parse.call_args_list}, {files[1]["text"]})
        # A row whose own file is gone still says so.
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/rows/0/case").status_code, 409)

    def test_a_benchmark_given_plain_dimacs_strings_stores_them_in_its_folder(self):
        # API callers may send a segment's formulas as bare strings; the stored request must not keep them.
        text = big_dimacs_text()
        job = self.submit("benchmark", {"problems": ["dimacs"], "segments": [{"cnf": [text]}], "solvers": ["cdcl"]})
        self.assertEqual(self.wait(job["id"])["row_count"], 1)
        self.assertLess(self.stored_request_size(job["id"]), 20_000)
        self.assertLess(len(self.client.get(f"/api/jobs/{job['id']}").content), 20_000)
        self.assertEqual(self.full_request(job["id"])["segments"][0]["cnf"], [{"name": "", "text": text}])

    def parse_cache_entries(self):
        import problems.dimacs_input as dimacs_input

        return dimacs_input._parse_formula.cache_info().currsize

    def test_the_server_keeps_no_parsed_formula_after_it_answers(self):
        # #505: the server's parse cache held a big formula (text and clauses) until two others pushed it out.
        import problems.dimacs_input as dimacs_input

        dimacs_input._parse_formula.cache_clear()
        self.addCleanup(dimacs_input._parse_formula.cache_clear)
        cnf = {"name": "x.cnf", "text": "c big\np cnf 3 2\n1 -2 0\n2 3 0\n"}
        solve = {"problem": "dimacs", "params": {"cnf": cnf}, "solver": "cdcl"}
        benchmark = {"problems": ["dimacs"], "segments": [{"cnf": [cnf]}], "solvers": ["cdcl"]}
        self.assertEqual(self.client.post("/api/problems/dimacs/preview", json={"params": {"cnf": cnf}}).status_code, 200)
        self.assertEqual(self.parse_cache_entries(), 0, "preview")
        self.assertEqual(self.client.post("/api/benchmarks/plan", json={"request": benchmark}).status_code, 200)
        self.assertEqual(self.parse_cache_entries(), 0, "plan")
        job = self.submit("solve", solve)
        self.assertEqual(self.parse_cache_entries(), 0, "validate a solve job")
        self.wait(job["id"])
        job = self.submit("benchmark", benchmark)
        self.assertEqual(self.parse_cache_entries(), 0, "validate a benchmark job")
        self.assertEqual(self.wait(job["id"])["row_count"], 1)
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/rows/0/case").status_code, 200)
        self.assertEqual(self.parse_cache_entries(), 0, "rebuild a row's case")

    def test_a_job_whose_formula_file_was_deleted_says_so(self):
        job = self.submit("solve", {"problem": "dimacs", "params": {"cnf": {"name": "x.cnf", "text": "p cnf 1 1\n1 0\n"}}, "solver": "cdcl"})
        self.wait(job["id"])
        for path in self.client.app.state.manager.get(job["id"]).workdir.rglob("*"):
            if path.is_file() and path.name not in ("instance.cnf", "model.txt"):
                path.unlink()
        for response in (self.client.get(f"/api/jobs/{job['id']}/request"), self.client.post(f"/api/jobs/{job['id']}/rerun")):
            self.assertEqual(response.status_code, 409, response.text)
            self.assertIn("formula file is missing", response.json()["detail"])
        # The job itself still opens, and a row endpoint refuses a solve job before it looks for files.
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/rows/0/case").status_code, 400)

    def test_a_delete_the_database_refuses_says_why(self):
        # #733: the page said only "Internal Server Error". #799: a full disk is a 507.
        job = self.submit("solve", {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl"})
        self.wait(job["id"])
        store = self.client.app.state.manager.store
        for failure, status in (("database is locked", 500), ("database or disk is full", 507), ("disk I/O error", 507)):
            refused = mock.patch.object(store, "delete_job", side_effect=sqlite3.OperationalError(failure))
            with self.subTest(failure=failure), refused, self.assertLogs("sat_web.api", "ERROR"):
                replies = [self.client.delete(f"/api/jobs/{job['id']}"), self.client.post("/api/jobs/clear", json={})]
                reason = f"J{job['id']} could not be deleted: OperationalError: {failure}"
                self.assertEqual([(r.status_code, r.json()["detail"]) for r in replies], [(status, reason), (status, f"0 jobs deleted; {reason}")])
        self.assertEqual(self.client.delete(f"/api/jobs/{job['id']}").status_code, 204)

    def test_when_the_folder_cannot_be_written_the_text_stays_in_the_database(self):
        text = "p cnf 1 1\n1 0\n"
        with mock.patch("sat_web.manager.write_inputs", side_effect=OSError("disk full")):
            job = self.submit("solve", {"problem": "dimacs", "params": {"cnf": {"name": "x.cnf", "text": text}}, "solver": "cdcl"})
        self.wait(job["id"])
        self.assertEqual(self.full_request(job["id"])["params"]["cnf"]["text"], text)

    def test_a_file_the_worker_cannot_write_is_named_without_the_data_folder(self):
        # #501: a folder named instance.cnf makes the worker's write_cnf fail with the file's absolute path.
        def write_and_block(workdir, files):
            write_inputs(workdir, files)
            (workdir / "instance.cnf").mkdir()

        with mock.patch("sat_web.manager.write_inputs", side_effect=write_and_block), self.assertLogs("sat_web.manager", "ERROR") as server_log:
            job = self.submit("solve", {"problem": "dimacs", "params": {"cnf": {"name": "x.cnf", "text": "p cnf 1 1\n1 0\n"}}, "solver": "cdcl"})
            detail = self.wait(job["id"])

        self.assertEqual(detail["status"], "failed")
        self.assertIn("instance.cnf", detail["error"])
        # Windows opens a folder for writing with "Permission denied".
        self.assertRegex(detail["error"], "Is a directory|Permission denied")
        data_dir = self.client.app.state.manager.settings.data_dir
        full_log = self.client.get(f"/api/jobs/{job['id']}/logs").json()["logs"]
        for text in (detail["error"], json.dumps(detail["logs"]), json.dumps(full_log)):
            self.assertNotIn(str(data_dir), text)
            self.assertNotIn(data_dir.name, text)
        self.assertIn("ERROR: " + detail["error"], [line[1] for line in full_log])
        # The server's own log keeps the full message, path included.
        self.assertIn(data_dir.name, "\n".join(server_log.output))

    def test_a_formula_utf8_cannot_encode_is_refused_at_its_field(self):
        # A51: a lone surrogate passes JSON and the DIMACS parser but cannot be written as UTF-8.
        good = {"name": "good.cnf", "text": "p cnf 1 1\n1 0\n"}
        broken = (
            ({**good, "name": "b.cnf", "text": "p cnf 1 1\rc \ud800\n1 0\n"}, "b.cnf, line 2: broken character"),
            ({"name": "", "text": "p cnf 1 1\nc \ud800\n1 0\n"}, "line 2: broken character"),
            ({**good, "name": "odd\ud800.cnf"}, r"file name 'odd\ud800.cnf': broken character"),
        )
        for cnf, message in broken:
            requests = (
                ("solve", "cnf", {"problem": "dimacs", "params": {"cnf": cnf}, "solver": "cdcl"}),
                ("benchmark", "segments.0.cnf", {"problems": ["dimacs"], "segments": [{"cnf": [good, cnf]}], "solvers": ["cdcl"]}),
            )
            for kind, field, request in requests:
                with self.subTest(kind=kind, message=message):
                    # json.dumps escapes the surrogate as \ud800; httpx's own encoder cannot send it.
                    body = json.dumps({"kind": kind, "request": request})
                    response = self.client.post("/api/jobs", content=body, headers={"content-type": "application/json"})
                    self.assertEqual(response.status_code, 422, response.text)
                    errors = response.json()["errors"]
                    self.assertEqual(list(errors), [field])
                    self.assertTrue(errors[field].startswith(message), errors[field])
        self.assertEqual(self.client.get("/api/jobs").json()["jobs"], [])

    def test_a_title_or_a_solver_label_utf8_cannot_encode_is_refused(self):
        # #725: SQLite cannot store such a title, and no reply can hold such a label.
        solve = {"problem": "dimacs", "solver": "cdcl"}
        benchmark = {"problems": ["dimacs"], "segments": [{}], "solvers": ["cdcl"]}
        bodies = (
            ("title", {"kind": "solve", "title": "odd \ud800", "request": solve}),
            ("title", {"kind": "benchmark", "title": "odd \ud800", "request": benchmark}),
            # A good title of the job does not hide the broken one in the request.
            ("title", {"kind": "benchmark", "title": "good", "request": {**benchmark, "title": "odd \ud800"}}),
            ("solvers.1.label", {"kind": "benchmark", "request": {**benchmark, "solvers": ["cdcl", {"solver": "dpll", "label": "odd \ud800"}]}}),
        )
        for field, body in bodies:
            with self.subTest(field=field, kind=body["kind"], title=ascii(body.get("title"))):
                response = self.client.post("/api/jobs", content=json.dumps(body), headers={"content-type": "application/json"})
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(list(response.json()["errors"]), [field])
                self.assertIn("broken character", response.json()["errors"][field])
        self.assertEqual(self.client.get("/api/jobs").json()["jobs"], [])

    def test_a_benchmark_stored_with_a_broken_character_still_opens(self):
        # Before A51 such a formula was accepted, and its text stayed in the request in the database.
        cnf = {"name": "old.cnf", "text": "p cnf 1 1\n1 0\n"}
        job = self.submit("benchmark", {"problems": ["dimacs"], "segments": [{"cnf": cnf}], "solvers": ["cdcl"]})
        self.wait(job["id"])
        manager = self.client.app.state.manager
        # The store gets the status when the worker process has ended; _load reads it from there.
        deadline = time.monotonic() + 30
        while manager.store.load_jobs()[0]["status"] != "done" and time.monotonic() < deadline:
            time.sleep(0.05)
        old = manager.store.load_request(job["id"])
        old["segments"][0]["cnf"] = {**cnf, "text": "c \ud800\n" + cnf["text"]}
        manager.store.update_job(job["id"], request=old)
        manager._load()
        for path in ("", "/rows", "/rows/0/cnf"):
            response = self.client.get(f"/api/jobs/{job['id']}{path}")
            self.assertEqual(response.status_code, 200, path + response.text)
        self.assertEqual(self.client.get(f"/api/jobs/{job['id']}").json()["status"], "done")
        # Rerun starts a new job, so it is refused like any new request.
        rerun = self.client.post(f"/api/jobs/{job['id']}/rerun")
        self.assertEqual((rerun.status_code, list(rerun.json()["errors"])), (422, ["segments.0.cnf"]))

    def test_every_reply_of_an_old_job_with_a_broken_character_works(self):
        # #729: UTF-8 cannot encode a lone surrogate, so a reply sends it as the JSON escape \ud800.
        cnf = {"name": "old.cnf", "text": "p cnf 1 1\n1 0\n"}
        for broken in ({"text": "c \ud800\n" + cnf["text"]}, {"name": "old\ud800.cnf"}):
            with self.subTest(broken=list(broken)):
                job = self.submit("benchmark", {"problems": ["dimacs"], "segments": [{"cnf": cnf}], "solvers": ["cdcl"]})
                self.wait(job["id"])
                manager = self.client.app.state.manager
                deadline = time.monotonic() + 30
                while manager.store.load_jobs()[-1]["status"] != "done" and time.monotonic() < deadline:
                    time.sleep(0.05)
                old = manager.store.load_request(job["id"])
                old["segments"][0]["cnf"] = {**cnf, **broken}
                manager.store.update_job(job["id"], request=old)
                row = manager.row(manager.get(job["id"]), 0)
                manager.store.add_row(job["id"], 0, {**row, "case_label": {**cnf, **broken}["name"]})
                manager._load()

                for path in ("", "/rows", "/rows/0/case", "/rows/0/cnf", "/export.csv"):
                    response = self.client.get(f"/api/jobs/{job['id']}{path}")
                    self.assertEqual(response.status_code, 200, path + response.text)
                self.assertEqual(self.full_request(job["id"])["segments"][0]["cnf"], {**cnf, **broken})

                body = {"jobs": [job["id"]], "files": list(export.EXPORT_CHOICES)}
                estimate = self.client.post("/api/exports/estimate", json=body)
                self.assertEqual(estimate.status_code, 200, estimate.text)
                export_job = self.wait(self.submit("export", body)["id"])
                self.assertEqual((export_job["status"], export_job["error"]), ("done", None))
                archive = self.client.get(f"/api/jobs/{export_job['id']}/files/export.zip").content
                with zipfile.ZipFile(io.BytesIO(archive)) as unpacked:
                    [source] = json.loads(unpacked.read("manifest.json"))["benchmarks"]
                self.assertEqual(source["request"]["segments"][0]["cnf"], {**cnf, **broken})

    def test_a_manifest_import_blocks_only_the_benchmark_with_a_broken_character(self):
        def entry(text):
            request = {"problems": ["dimacs"], "segments": [{"cnf": {"name": "a.cnf", "text": text}}], "solvers": ["cdcl"]}
            return {"label": "J1", "request": request}

        manifest = {"format_version": EXPORT_FORMAT_VERSION, "benchmarks": [entry("c \ud800\np cnf 1 1\n1 0\n"), entry("p cnf 1 1\n1 0\n")]}
        response = self.client.post("/api/benchmarks/manifest", content=json.dumps(manifest), headers={"content-type": "application/json"})
        self.assertEqual(response.status_code, 200, response.text)
        broken, good = response.json()["benchmarks"]
        self.assertIn("line 1: broken character", broken["blocked"])
        self.assertIsNone(good["blocked"])

    def test_a_validation_message_that_quotes_a_broken_character_is_a_422(self):
        for request, field in (({"problem": "dimacs", "solver": "\ud800"}, "solver"), ({"problem": "dimacs", "params": {"\ud800": 1}}, "\ud800")):
            with self.subTest(field=ascii(field)):
                body = json.dumps({"kind": "solve", "request": request})
                response = self.client.post("/api/jobs", content=body, headers={"content-type": "application/json"})
                self.assertEqual((response.status_code, list(response.json()["errors"])), (422, [field]))

    def test_an_error_reply_that_quotes_a_broken_character_keeps_its_status(self):
        response = self.client.post("/api/jobs", content=json.dumps({"kind": "\ud800"}), headers={"content-type": "application/json"})
        self.assertEqual((response.status_code, response.json()["detail"][0]["loc"]), (422, ["body", "kind"]))
        # An old job with such a file name, whose formula file is gone.
        cnf = {"name": "old\ud800.cnf", "text_length": 9, "file": "0.cnf"}
        manager = self.client.app.state.manager
        job_id = manager.store.insert_job(
            {"kind": "solve", "title": "old", "status": "done", "request": {"problem": "dimacs", "params": {"cnf": cnf}, "solver": "cdcl"}}
        )
        manager._load()
        response = self.client.get(f"/api/jobs/{job_id}/request")
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn("old\ud800.cnf", response.json()["detail"])
        self.assertEqual(self.client.get("/api/jobs/999").json(), {"detail": "Job 999 not found"})
        self.assertIn("GET", self.client.put("/api/jobs").headers["allow"])  # FastAPI 0.170 adds HEAD

    def test_a_number_json_cannot_hold_is_null_in_a_reply(self):
        job_id = self.client.app.state.manager.store.insert_job(
            {"kind": "solve", "title": "old", "status": "done", "request": {"problem": "dimacs", "x": float("inf"), "y": "\ud800"}}
        )
        self.client.app.state.manager._load()
        self.assertEqual(self.full_request(job_id), {"problem": "dimacs", "x": None, "y": "\ud800"})

    def test_a_job_saved_with_its_text_in_the_database_still_edits_and_reruns(self):
        # Jobs saved before #255 keep their text in the request; nothing moves them.
        text = "c old layout\np cnf 2 1\n1 2 0\n"
        request = {"problem": "dimacs", "params": {"cnf": {"name": "old.cnf", "text": text}}, "solver": "cdcl"}
        store = self.client.app.state.manager.store
        job_id = store.insert_job({"kind": "solve", "title": "old", "status": "done", "request": request})
        self.client.app.state.manager._load()
        self.assertEqual(self.full_request(job_id)["params"]["cnf"]["text"], text)
        rerun = self.client.post(f"/api/jobs/{job_id}/rerun")
        self.assertEqual(rerun.status_code, 201, rerun.text)
        self.assertEqual(self.full_request(rerun.json()["id"])["params"]["cnf"]["text"], text)


def big_dimacs_text() -> str:
    padding = "c " + "x" * 98 + "\n"
    return "p cnf 3 2\n" + padding * 10_000 + "1 -2 0\n2 3 0\n"


class FrontendServingTests(unittest.TestCase):
    def test_spa_fallback_serves_index_for_client_routes(self):
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder) / "dist"
            (dist / "assets").mkdir(parents=True)
            (dist / "index.html").write_text("<html>app</html>")
            (dist / "assets" / "app.js").write_text("console.log(1)")
            (dist / "favicon.png").write_bytes(b"png")
            with local_client(make_settings(folder, dist)) as client:
                self.assertIn("app", client.get("/benchmarks/results").text)
                self.assertEqual(client.get("/assets/app.js").text, "console.log(1)")
                self.assertEqual(client.get("/favicon.png").content, b"png")
                self.assertEqual(client.get("/api/missing").status_code, 404)

    def test_a_page_entry_folder_serves_its_index(self):
        # The process map is a second Vite entry, built to dist/processes/index.html (#194).
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder) / "dist"
            (dist / "processes").mkdir(parents=True)
            (dist / "index.html").write_text("<html>app</html>")
            (dist / "processes" / "index.html").write_text("<html>map</html>")
            (dist / "empty").mkdir()
            with local_client(make_settings(folder, dist)) as client:
                for path in ("/processes/", "/processes", "/processes/index.html"):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 200, path)
                    self.assertIn("map", response.text, path)
                # Without the slash, a relative URL in the page would resolve against "/".
                response = client.get("/processes", follow_redirects=False)
                self.assertEqual(response.status_code, 307)
                self.assertEqual(response.headers["location"], "/processes/")
                # A folder without an index.html is a client route like any other.
                self.assertIn("app", client.get("/empty/").text)
                # The page answers only for the server's own names, like the app.
                self.assertEqual(client.get("/processes/", headers={"Host": "evil.example"}).status_code, 400)

    def test_nothing_outside_dist_is_served(self):
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder) / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("<html>app</html>")
            outside = Path(folder) / "outside"
            outside.mkdir()
            (outside / "index.html").write_text("<html>secret</html>")
            (Path(folder) / "secret.txt").write_text("secret")
            with local_client(make_settings(folder, dist)) as client:
                # %2e%2e reaches the route as "..": the client does not normalise it away.
                for path in ("/%2e%2e/outside/", "/%2e%2e/outside", "/%2e%2e/outside/index.html", "/%2e%2e/secret.txt", "/%2e%2e/", "/%2e%2e"):
                    response = client.get(path)
                    self.assertNotIn("secret", response.text, path)

    def test_a_symlinked_page_index_outside_dist_is_not_served(self):
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder) / "dist"
            (dist / "page").mkdir(parents=True)
            (dist / "index.html").write_text("<html>app</html>")
            secret = Path(folder) / "secret.html"
            secret.write_text("<html>secret</html>")
            try:
                os.symlink(secret, dist / "page" / "index.html")
            except OSError:
                self.skipTest("this account cannot create symlinks (Windows without developer mode)")
            with local_client(make_settings(folder, dist)) as client:
                for path in ("/page/", "/page/index.html"):
                    self.assertNotIn("secret", client.get(path).text, path)


if __name__ == "__main__":
    unittest.main()
