"""scripts/compact_db.py: the database file shrinks after jobs are deleted (#259)."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sat_web.store import Store


SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "compact_db.py"
# A job saved before #255 kept its pasted formula in the request column.
BIG_REQUEST = {"problem": "dimacs", "params": {"cnf": "c " + "x" * 2**20 + "\np cnf 1 1\n1 0\n"}, "solver": "cdcl"}


# Opens the database as the server does, prints the job titles, and holds it open until stdin closes.
SERVER = """
import sys
from pathlib import Path
from sat_web.store import Store
store = Store(Path(sys.argv[1]))
print(*(job["title"] for job in store.load_jobs()), flush=True)
sys.stdin.read()
store.close()
"""


def run_script(folder: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        env={**os.environ, "WIZSAT_DATA_DIR": folder},
        capture_output=True,
        text=True,
        timeout=60,
    )


def files_of(db_path: Path) -> dict[str, bytes]:
    """The database file and its WAL companions, as bytes."""
    return {path.name: path.read_bytes() for path in db_path.parent.glob(db_path.name + "*")}


class CompactScriptTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db_path = Path(self.folder.name) / "wizsat.db"
        store = Store(self.db_path)
        big = store.insert_job({"kind": "solve", "title": "old big", "status": "done", "request": BIG_REQUEST})
        self.kept = store.insert_job({"kind": "solve", "title": "kept", "status": "done", "request": {"problem": "n_queens"}})
        store.delete_job(big)
        store.close()

    def test_it_shrinks_the_file_and_keeps_every_remaining_job(self):
        before_on_disk = self.db_path.stat().st_size
        self.assertGreater(before_on_disk, 2**20)

        result = run_script(self.folder.name)

        self.assertEqual(result.returncode, 0, result.stderr)
        before, after = (int(re.search(rf"{word}: ([\d,]+) bytes", result.stdout).group(1).replace(",", "")) for word in ("before", "after"))
        self.assertEqual(before, before_on_disk)
        self.assertLess(after, 2**20)
        self.assertEqual(after, sum(len(data) for data in files_of(self.db_path).values()))
        store = Store(self.db_path)
        self.addCleanup(store.close)
        self.assertEqual([(job["id"], job["title"]) for job in store.load_jobs()], [(self.kept, "kept")])

    def test_it_refuses_while_the_server_has_the_database_open(self):
        # The server is its own process, as in real use: on POSIX, reading the file here
        # (files_of) would drop every SQLite lock this process holds on it.
        server = subprocess.Popen(
            [sys.executable, "-c", SERVER, str(self.db_path)],
            cwd=Path(__file__).resolve().parent.parent,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(server.wait, 10)
        self.addCleanup(server.stdin.close)
        self.assertEqual(server.stdout.readline().strip(), "kept")
        files = files_of(self.db_path)

        result = run_script(self.folder.name)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Stop the server", result.stderr)
        self.assertEqual(files_of(self.db_path), files)

    def test_it_refuses_a_missing_database_without_creating_one(self):
        with tempfile.TemporaryDirectory() as empty:
            result = run_script(empty)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("No database", result.stderr)
            self.assertEqual(list(Path(empty).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
