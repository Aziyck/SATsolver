"""The database belongs to the server while it runs (#762, ADR 0027)."""

import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from sat_web.store import Store

# Another program, a process of its own: it reads the database, then takes its write lock.
OTHER_PROGRAM = """
import sqlite3, sys
db = sqlite3.connect(sys.argv[1], timeout=0, isolation_level=None)
for statement in ("SELECT COUNT(*) FROM jobs", "BEGIN IMMEDIATE"):
    try:
        db.execute(statement)
        print("allowed")
    except sqlite3.OperationalError as exc:
        print(exc)
"""


class OneProgramTests(unittest.TestCase):
    def test_no_other_program_can_lock_the_database_of_a_running_server(self):
        # A lock of another program made each write of the server wait 5 s, and every request with it (#762, #763).
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wizsat.db"
            store = Store(path)
            try:
                other = subprocess.run([sys.executable, "-c", OTHER_PROGRAM, str(path)], capture_output=True, text=True, timeout=60)
            finally:
                store.close()
        self.assertEqual(other.stdout.splitlines(), ["database is locked"] * 2, other.stderr)

    def test_an_open_that_another_program_stops_fails_soon_and_lets_go(self):
        # Soon: the launcher opens the browser 1.5 s after the start, on a page that would not be there (#750).
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wizsat.db"
            Store(path).close()
            viewer = sqlite3.connect(path)
            viewer.execute("SELECT COUNT(*) FROM jobs").fetchone()
            started = time.monotonic()
            with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked") as failed:
                Store(path)
            self.assertLess(time.monotonic() - started, 1)
            viewer.close()
            Store(path).close()
            del failed

    def test_an_open_waits_for_a_program_that_is_just_closing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wizsat.db"
            Store(path).close()
            viewer = sqlite3.connect(path, check_same_thread=False)
            viewer.execute("SELECT COUNT(*) FROM jobs").fetchone()
            closing = threading.Timer(0.15, viewer.close)
            closing.start()
            Store(path).close()
            closing.join()


class NumberingTests(unittest.TestCase):
    def test_numbering_does_not_restart_while_a_job_is_stored(self):
        # The store's own guard, for a job that the manager's list does not have (#776).
        job = {"kind": "solve", "title": "a job", "status": "done"}
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "wizsat.db")
            try:
                first = store.insert_job(job)
                store.add_row(first, 0, {"status": "SAT"})
                self.assertFalse(store.reset_numbering())
                self.assertEqual([stored["id"] for stored in store.load_jobs()], [first])
                self.assertEqual(store.load_row(first, 0), {"status": "SAT"})
                self.assertEqual(store.insert_job(job), first + 1)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
