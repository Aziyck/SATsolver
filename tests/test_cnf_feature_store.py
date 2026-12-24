"""
CNF features are stored once per formula (ADR 0011, plan cnf-features, CNF-3).

The job process cannot reach the database, so the features arrive in events:
a `cnf_features` event (one per benchmark case) or the `cnf_features` of an
`instance` event. These tests drive the manager with synthetic events, as the
reader thread would, without starting a worker process (max_parallel_jobs=0).
"""

import sqlite3
from contextlib import closing
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from sat_core.cnf_features import CNF_FEATURE_SPECS, CNF_FEATURES_VERSION, cnf_features
from sat_core.models import ProblemInstance
from sat_core.runtime import EVENT_CNF_FEATURES, EVENT_INSTANCE, RunEvent, RunToken
from sat_web.config import Settings
from sat_web.manager import JobManager
from sat_web.store import Store


def features_of(clauses):
    return cnf_features(ProblemInstance(name="t", problem_type="test", clauses=clauses))


def failed_features(sha256):
    """An entry whose computation failed after the hash was known (MUST 13 replaces it later)."""

    entry = {key: None for key in features_of([[1]])}
    entry.update({"version": CNF_FEATURES_VERSION, "cnf_sha256": sha256, "error": "MemoryError: "})
    return entry


class StoreCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        config = Settings(data_dir=self.folder, max_parallel_jobs=0, frontend_dist=self.folder / "no-dist")
        self.db_path = config.db_path
        self.store = Store(config.db_path)
        self.addCleanup(self.store.close)
        self.manager = JobManager(config, self.store)
        self.published = []
        self.manager.publish = self.published.append

    def entries(self):
        with closing(sqlite3.connect(self.db_path)) as db:
            return db.execute("SELECT sha256, version, data FROM cnf_features ORDER BY sha256, version").fetchall()

    def job(self):
        job = self.manager.submit("benchmark", {"problem": "n_queens"}, "t")
        job.status = "running"
        return job

    def send(self, job, features):
        self.manager._apply(job, RunEvent(EVENT_CNF_FEATURES, payload=features))


class OneEntryPerFormulaTests(StoreCase):
    def test_a_cnf_features_event_stores_one_entry_with_every_catalogue_key(self):
        features = features_of([[1, 2], [-1]])

        self.send(self.job(), features)

        self.assertEqual(len(self.entries()), 1)
        stored = self.store.load_cnf_features(features["cnf_sha256"])
        self.assertEqual(stored, features)
        self.assertTrue({spec.key for spec in CNF_FEATURE_SPECS} <= set(stored))

    def test_the_same_formula_again_adds_no_entry_and_keeps_the_first(self):
        first = features_of([[1, 2], [-1]])
        again = {**first, "cnf_seconds": 99.0}  # a second case, repeat or job: same hash, new timing
        job, other_job = self.job(), self.job()

        self.send(job, first)
        self.send(job, again)
        self.send(other_job, again)

        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.store.load_cnf_features(first["cnf_sha256"])["cnf_seconds"], first["cnf_seconds"])

    def test_different_formulas_get_one_entry_each(self):
        job = self.job()

        self.send(job, features_of([[1]]))
        self.send(job, features_of([[-1]]))

        self.assertEqual(len(self.entries()), 2)

    def test_an_error_entry_is_replaced_by_a_later_success_and_never_the_reverse(self):
        good = features_of([[1, 2], [-1]])
        sha = good["cnf_sha256"]
        job = self.job()

        self.send(job, failed_features(sha))
        self.assertIsNotNone(self.store.load_cnf_features(sha)["error"])
        self.send(job, good)
        self.assertEqual(self.store.load_cnf_features(sha), good)
        self.send(job, failed_features(sha))

        self.assertEqual(self.store.load_cnf_features(sha), good)
        self.assertEqual(len(self.entries()), 1)

    def test_an_error_entry_stays_when_another_error_arrives(self):
        sha = "ab" * 32
        first = failed_features(sha)
        job = self.job()

        self.send(job, first)
        self.send(job, {**first, "error": "RuntimeError: other"})

        self.assertEqual(self.store.load_cnf_features(sha)["error"], first["error"])

    def test_features_without_a_hash_are_not_stored(self):
        # A computation that failed or was stopped before the hash: nothing to key the entry on.
        token = RunToken()
        token.cancel()
        stopped = cnf_features(ProblemInstance(name="t", problem_type="test", clauses=[[1]]), token=token)
        self.assertIsNone(stopped["cnf_sha256"])

        self.send(self.job(), stopped)

        self.assertEqual(self.entries(), [])

    def test_the_highest_version_is_read(self):
        features = features_of([[1]])
        self.store.add_cnf_features(features, "2026-12-04T00:00:00")
        self.store.add_cnf_features({**features, "version": features["version"] + 1, "cnf_seconds": 7.0}, "2026-12-04T00:00:01")

        self.assertEqual(self.store.load_cnf_features(features["cnf_sha256"])["cnf_seconds"], 7.0)
        self.assertIsNone(self.store.load_cnf_features("00" * 32))


class InstanceEventTests(StoreCase):
    def test_the_instance_features_are_stored_and_the_job_keeps_only_the_hash(self):
        features = features_of([[1, 2], [-1]])
        summary = {"name": "t", "variables": 2, "clauses": 2, "cnf_sha256": features["cnf_sha256"]}
        job = self.job()

        self.manager._apply(job, RunEvent(EVENT_INSTANCE, payload={**summary, "cnf_features": features}))

        self.assertEqual(self.store.load_cnf_features(features["cnf_sha256"]), features)
        self.assertEqual(job.instance, summary)
        self.assertEqual(self.store.load_jobs()[-1]["instance"], summary)
        self.assertEqual(self.manager.detail(job)["instance"], summary)
        # The live event still carries the features, for a Solve page that is open (MUST 2).
        live = [message for message in self.published if message["type"] == "instance"]
        self.assertEqual(live[-1]["instance"], {**summary, "cnf_features": features})

    def test_an_instance_without_features_is_unchanged(self):
        summary = {"name": "t", "variables": 2, "clauses": 2}
        job = self.job()

        self.manager._apply(job, RunEvent(EVENT_INSTANCE, payload=dict(summary)))

        self.assertEqual(job.instance, summary)
        self.assertEqual(self.entries(), [])


class StoreFailureTests(StoreCase):
    def test_a_failed_write_is_logged_and_the_job_goes_on(self):
        features = features_of([[1]])
        job = self.job()
        broken = mock.patch.object(self.store, "add_cnf_features", side_effect=sqlite3.OperationalError("database is locked"))

        with broken:
            self.send(job, features)
            self.manager._apply(job, RunEvent(EVENT_INSTANCE, payload={"name": "t", "cnf_features": features}))

        self.assertEqual(job.status, "running")
        # The hash came only inside the features; the job keeps it to find them again.
        self.assertEqual(job.instance, {"name": "t", "cnf_sha256": features["cnf_sha256"]})
        failures = [line[1] for line in job.logs if "database is locked" in line[1]]
        self.assertEqual(len(failures), 2, list(job.logs))
        # A later case or job with the same formula stores it then.
        self.send(job, features)
        self.assertEqual(self.store.load_cnf_features(features["cnf_sha256"]), features)


class ConcurrencyTests(StoreCase):
    def test_two_jobs_sending_the_same_hash_at_once_leave_one_entry(self):
        good = features_of([[1, 2], [-1]])
        sha = good["cnf_sha256"]
        # A second connection to the same file, as a second server would have.
        other_store = Store(self.db_path)
        self.addCleanup(other_store.close)
        start = threading.Barrier(8)
        failures = []

        def write(store, features):
            try:
                start.wait()
                for _ in range(20):
                    store.add_cnf_features(features, "2026-12-04T00:00:00")
            except Exception as exc:  # noqa: BLE001 - reported below
                failures.append(exc)

        threads = [
            threading.Thread(target=write, args=(store, features))
            for store in (self.store, other_store)
            for features in (good, failed_features(sha), good, failed_features(sha))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(failures, [])
        self.assertEqual(len(self.entries()), 1)
        self.assertEqual(self.store.load_cnf_features(sha), good)


class JobDeletionTests(StoreCase):
    def test_deleting_a_job_leaves_its_entries(self):
        features = features_of([[1]])
        job = self.job()
        self.send(job, features)
        job.status = "done"

        self.manager.delete(job.id)

        self.assertEqual(self.store.load_cnf_features(features["cnf_sha256"]), features)


class SchemaTests(StoreCase):
    def columns(self, table):
        with closing(sqlite3.connect(self.db_path)) as db:
            return [(row[1], row[2], row[3], row[5]) for row in db.execute(f"PRAGMA table_info({table})")]

    def test_the_features_table_has_the_planned_columns(self):
        self.assertEqual(
            self.columns("cnf_features"),
            [("sha256", "TEXT", 1, 1), ("version", "INTEGER", 1, 2), ("data", "TEXT", 1, 0), ("created_at", "TEXT", 0, 0)],
        )

    def test_the_jobs_and_rows_tables_keep_their_columns(self):
        self.assertEqual(
            [name for name, *_ in self.columns("jobs")],
            ["id", "kind", "title", "status", "created_at", "started_at", "finished_at", "request", "progress",
             "instance", "result", "error", "errors", "logs", "workdir", "environment", "tag"],
        )
        self.assertEqual([name for name, *_ in self.columns("rows")], ["job_id", "idx", "data"])


if __name__ == "__main__":
    unittest.main()
