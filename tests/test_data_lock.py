"""The lock on a data folder (sat_web/data_lock.py): one server per data folder (#498)."""

from __future__ import annotations

import errno
import io
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from sat_web import data_lock

ROOT = Path(__file__).resolve().parents[1]

HOLD = """
import sys
from pathlib import Path
from sat_web.data_lock import holding

with holding(Path(sys.argv[1]), sys.argv[2]):
    print("locked", flush=True)
    sys.stdin.read()
"""


def hold_in_another_process(test: unittest.TestCase, data_dir: Path, address: str) -> subprocess.Popen:
    """A process that holds the lock of data_dir until its stdin closes or it is killed."""

    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(data_dir), address],
        cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )

    def stop():
        if holder.poll() is None:
            holder.kill()
        holder.communicate()

    test.addCleanup(stop)
    # A holder that hangs is killed, so readline returns instead of hanging the test run.
    watchdog = threading.Timer(30, holder.kill)
    watchdog.start()
    line = holder.stdout.readline()
    watchdog.cancel()
    if line.strip() != "locked":
        # The holder failed and exited, so the rest of its output ends.
        test.fail(line + holder.stdout.read())
    return holder


class FullDiskFile(io.FileIO):
    def write(self, _data):
        raise OSError(errno.ENOSPC, "No space left on device")


def open_on_a_full_disk(path, mode, buffering=-1):
    """open() on a full disk. A buffered file keeps the bytes of a failed write, and close() writes them again."""

    raw = FullDiskFile(path, mode)
    return raw if buffering == 0 else io.BufferedRandom(raw)


class DataLockTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data_dir = Path(folder.name)

    def test_a_free_folder_has_no_running_server(self):
        self.assertIsNone(data_lock.running_server(self.data_dir))
        # The probe itself leaves the folder free.
        self.assertIsNone(data_lock.running_server(self.data_dir))

    def test_a_held_folder_names_the_holder_and_refuses_a_second_holder(self):
        hold_in_another_process(self, self.data_dir, "http://localhost:8123")
        self.assertEqual(data_lock.running_server(self.data_dir), "http://localhost:8123")
        with mock.patch.object(data_lock, "_LOCK_PATIENCE_S", 0), \
                self.assertRaisesRegex(data_lock.DataFolderBusy, "already runs at http://localhost:8123"):
            with data_lock.holding(self.data_dir, "http://localhost:8124"):
                self.fail("A second holder got the lock")

    def test_a_holder_without_an_address_still_counts_as_running(self):
        hold_in_another_process(self, self.data_dir, "")
        self.assertEqual(data_lock.running_server(self.data_dir), "")

    def test_a_killed_holder_leaves_the_folder_free(self):
        # kill() is SIGKILL on POSIX and TerminateProcess on Windows: no cleanup code runs.
        holder = hold_in_another_process(self, self.data_dir, "http://localhost:8123")
        holder.kill()
        holder.communicate()
        # Windows frees the lock of a killed process a moment after it ends.
        deadline = time.monotonic() + (5 if os.name == "nt" else 0)
        while data_lock.running_server(self.data_dir) is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIsNone(data_lock.running_server(self.data_dir))
        with data_lock.holding(self.data_dir, "http://localhost:8124"):
            self.assertEqual(data_lock.running_server(self.data_dir), "http://localhost:8124")

    def test_a_released_lock_leaves_the_folder_free(self):
        with data_lock.holding(self.data_dir, "http://localhost:8123"):
            pass
        self.assertIsNone(data_lock.running_server(self.data_dir))

    def test_a_full_disk_costs_the_address_and_not_the_lock(self):
        # #741: the lock is held by then, so the server can start.
        (self.data_dir / data_lock.LOCK_NAME).write_text("http://localhost:8000")
        with mock.patch.object(data_lock, "open", open_on_a_full_disk, create=True):
            with self.assertLogs(data_lock.__name__, "WARNING") as logs:
                with data_lock.holding(self.data_dir, "http://localhost:8123"):
                    # Held, and without the address of the previous holder.
                    self.assertEqual(data_lock.running_server(self.data_dir), "")
        self.assertIn("No space left on device", logs.output[0])
        self.assertIsNone(data_lock.running_server(self.data_dir))

    def test_a_cut_address_is_not_published(self):
        class NearlyFullDiskFile(io.FileIO):
            def write(self, data):
                return super().write(bytes(data)[:19])

        def nearly_full(path, mode, buffering=-1):
            return NearlyFullDiskFile(path, mode)

        with mock.patch.object(data_lock, "open", nearly_full, create=True), self.assertLogs(data_lock.__name__, "WARNING"):
            with data_lock.holding(self.data_dir, "http://localhost:8123"):
                self.assertEqual(data_lock.running_server(self.data_dir), "")

    def test_two_folders_are_held_at_the_same_time(self):
        other = self.data_dir / "other"
        other.mkdir()
        hold_in_another_process(self, self.data_dir, "http://localhost:8123")
        with data_lock.holding(other, "http://localhost:8124"):
            self.assertEqual(data_lock.running_server(other), "http://localhost:8124")
            self.assertEqual(data_lock.running_server(self.data_dir), "http://localhost:8123")


if __name__ == "__main__":
    unittest.main()
