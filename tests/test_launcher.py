"""The launcher (sat_web/__main__.py): the stale-build check, the port choice and a second start."""

from __future__ import annotations

import contextlib
import fnmatch
import io
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sat_web.__main__ as launcher
from sat_web.store import Store
from test_data_lock import hold_in_another_process


class FrontendIsStaleTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        self.frontend = root / "frontend"
        self.dist_index = self.frontend / "dist" / "index.html"
        for name, value in (("ROOT", root), ("FRONTEND", self.frontend), ("DIST_INDEX", self.dist_index)):
            patcher = mock.patch.object(launcher, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sources = {
            "src": self.frontend / "src" / "main.tsx",
            "processes": self.frontend / "processes" / "index.html",
            # The config files `vite build` reads (#197 found postcss.config.cjs missing).
            "postcss.config.cjs": self.frontend / "postcss.config.cjs",
        }
        for path in self.sources.values():
            self.write(path, 1_000)
        self.write(self.dist_index, 2_000)

    def write(self, path: Path, mtime: float) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        os.utime(path, (mtime, mtime))

    def test_a_build_newer_than_every_source_is_fresh(self):
        self.assertFalse(launcher.frontend_is_stale())

    def test_no_build_is_stale(self):
        self.dist_index.unlink()
        self.assertTrue(launcher.frontend_is_stale())

    def test_an_edited_entry_page_makes_the_build_stale(self):
        # Each Vite entry (vite.config.ts rollupOptions.input) is a source; #194 found processes/ missing.
        for name, path in self.sources.items():
            with self.subTest(name):
                os.utime(path, (3_000, 3_000))
                try:
                    self.assertTrue(launcher.frontend_is_stale())
                finally:
                    # A failed subtest must not leave a newer file for the next one.
                    os.utime(path, (1_000, 1_000))


# Top-level entries of frontend/ that `vite build` does not read: dependencies, its own output,
# the e2e suite, and files the .gitignore names (test reports, tsc's build info).
NOT_BUILD_INPUTS = (
    "node_modules", "dist", "e2e", "playwright.config.ts", "eslint.config.js", "AGENTS.md", "CLAUDE.md",
    "test-results", "playwright-report", "*.tsbuildinfo",
)


def unlisted_entries(names) -> list[str]:
    return sorted(
        name for name in names
        if name not in launcher.SOURCE_PATHS and not any(fnmatch.fnmatch(name, p) for p in NOT_BUILD_INPUTS)
    )


class SourcePathsCoverFrontendTests(unittest.TestCase):
    """SOURCE_PATHS is hand-kept; #194 (processes/) and #197 (postcss.config.cjs) each missed it."""

    def test_every_top_level_entry_of_frontend_is_a_source_or_named_as_not_one(self):
        names = [entry.name for entry in (Path(launcher.__file__).resolve().parents[1] / "frontend").iterdir()]
        missing = unlisted_entries(names)
        self.assertEqual(
            missing, [],
            f"frontend/ entries {missing} are in neither SOURCE_PATHS (sat_web/__main__.py: inputs of "
            f"`vite build`, so a change rebuilds) nor NOT_BUILD_INPUTS (tests/test_launcher.py: not read "
            f"by the build). Add each to the list it belongs to.",
        )

    def test_a_new_unlisted_entry_is_reported_and_known_ones_are_not(self):
        self.assertEqual(unlisted_entries(["src", "node_modules", "app.tsbuildinfo", "tailwind.config.js"]), ["tailwind.config.js"])


class FreePortTests(unittest.TestCase):
    def test_a_free_port_is_taken(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.assertEqual(launcher.free_port("127.0.0.1", port, attempts=1), port)

    def test_a_busy_port_moves_to_the_next_one(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            self.assertGreater(launcher.free_port("127.0.0.1", port, attempts=20), port)
            with self.assertRaisesRegex(SystemExit, "already in use"):
                launcher.free_port("127.0.0.1", port, attempts=1)

    def test_the_search_stops_at_the_last_port(self):
        with mock.patch.object(socket.socket, "bind", side_effect=OSError):
            with self.assertRaisesRegex(SystemExit, "No free port"):
                launcher.free_port("127.0.0.1", 65530, attempts=20)

    def test_an_ipv6_host_is_probed_with_an_ipv6_socket(self):
        # #444: an IPv4 probe can never bind "::1", so every port looked busy.
        with mock.patch.object(launcher.socket, "socket") as make_socket:
            self.assertEqual(launcher.free_port("::1", 8000, attempts=1), 8000)
        make_socket.assert_called_once_with(socket.AF_INET6, socket.SOCK_STREAM)

    def test_a_machine_without_the_socket_family_gets_a_message(self):
        with mock.patch.object(launcher.socket, "socket", side_effect=OSError(97, "Address family not supported")):
            with self.assertRaisesRegex(SystemExit, r"Cannot listen on ::1: .*Address family not supported"):
                launcher.free_port("::1", 8000, attempts=20)

    @unittest.skipUnless(socket.has_ipv6, "Python was built without IPv6")
    def test_a_free_ipv6_port_is_taken(self):
        try:
            with socket.socket(socket.AF_INET6) as probe:
                probe.bind(("::1", 0))
                port = probe.getsockname()[1]
        except OSError as exc:
            self.skipTest(f"this machine has no IPv6 loopback ({exc})")
        self.assertEqual(launcher.free_port("::1", port, attempts=1), port)


class SecondStartTests(unittest.TestCase):
    """A second start on a data folder that a server holds opens that server (A8, #498)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data_dir = Path(folder.name)
        # main() writes WIZSAT_ALLOWED_HOSTS and WIZSAT_ADDRESS; each test gets the environment back.
        environment = mock.patch.dict(os.environ, {"WIZSAT_DATA_DIR": str(self.data_dir)})
        environment.start()
        self.addCleanup(environment.stop)

    def start(self, *argv):
        with mock.patch.object(launcher, "frontend_is_stale", return_value=True), \
                mock.patch.object(launcher, "build_frontend") as build, \
                mock.patch.object(launcher.webbrowser, "open") as browser, \
                mock.patch.object(launcher.threading, "Timer") as timer, \
                mock.patch("uvicorn.run") as server:
            launcher.main(list(argv))
        return build, browser, timer, server

    def test_a_normal_start_opens_the_running_server_and_builds_nothing(self):
        hold_in_another_process(self, self.data_dir, "http://localhost:8123")
        build, browser, _timer, server = self.start()
        browser.assert_called_once_with("http://localhost:8123")
        # #443: a build would empty frontend/dist under the running server.
        self.assertFalse(build.called)
        self.assertFalse(server.called)
        self.assertFalse(self.start("--no-browser")[1].called)

    def test_a_holder_without_an_address_names_the_data_folder(self):
        hold_in_another_process(self, self.data_dir, "")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _build, browser, _timer, server = self.start()
        self.assertIn(str(self.data_dir), output.getvalue())
        self.assertFalse(browser.called)
        self.assertFalse(server.called)

    def test_text_that_is_not_a_web_address_is_never_opened(self):
        # On Windows webbrowser.open runs a file path through os.startfile.
        hold_in_another_process(self, self.data_dir, r"C:\Users\me\Downloads\x.exe")
        with contextlib.redirect_stdout(io.StringIO()):
            _build, browser, _timer, server = self.start()
        self.assertFalse(browser.called)
        self.assertFalse(server.called)

    def test_a_strict_start_fails_and_opens_nothing(self):
        hold_in_another_process(self, self.data_dir, "http://localhost:8123")
        for flag in ("--strict-port", "--dev"):
            with self.subTest(flag):
                with self.assertRaisesRegex(SystemExit, "already runs at http://localhost:8123"):
                    self.start(flag)

    def test_a_first_start_tells_the_server_its_address(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        build, _browser, timer, server = self.start("--no-browser", "--port", str(port))
        self.assertTrue(build.called)
        self.assertTrue(server.called)
        self.assertFalse(timer.return_value.start.called)
        self.assertEqual(os.environ["WIZSAT_ADDRESS"], f"http://localhost:{port}")

    def test_only_a_server_that_runs_opens_the_browser(self):
        # #750: the timer outlives a server that could not start, and opened a dead address.
        def running(*_args, **_options):
            timer.return_value.start.assert_called_once_with()
            timer.return_value.cancel.assert_not_called()

        def failing(*_args, **_options):
            running()
            raise SystemExit(3)

        for server in (running, failing):
            with self.subTest(server.__name__), \
                    mock.patch.object(launcher.threading, "Timer") as timer, \
                    mock.patch("uvicorn.run", side_effect=server), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) if server is failing else contextlib.nullcontext():
                    launcher.main(["--skip-build"])
                timer.return_value.cancel.assert_called_once_with()

    def test_an_ipv6_host_gets_its_address_in_brackets(self):
        # #444: "http://::1:8000" is no web address.
        with mock.patch.object(launcher, "free_port", return_value=8123):
            self.start("--no-browser", "--host", "::1")
        self.assertEqual(os.environ["WIZSAT_ADDRESS"], "http://[::1]:8123")

    def test_every_ipv6_interface_is_shown_as_the_ipv6_loopback(self):
        # Python listens on "::" for IPv6 only, so "localhost" could resolve to an unused 127.0.0.1.
        with mock.patch.object(launcher, "free_port", return_value=8123), contextlib.redirect_stdout(io.StringIO()):
            self.start("--no-browser", "--host", "::")
        self.assertEqual(os.environ["WIZSAT_ADDRESS"], "http://[::1]:8123")

    def test_a_port_out_of_range_is_refused_with_the_valid_range(self):
        for port in ("0", "70000"):
            with self.subTest(port):
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
                    self.start("--port", port)
                self.assertIn("1 to 65535", errors.getvalue())


# The launcher with one step of the start that fails: a call, and what it raises. "database" is the first statement.
# A process of its own: Uvicorn sets up logging and signals.
START_WITH_A_FAILURE = """
import errno, sqlite3, sys
from unittest import mock
import sat_web.__main__ as launcher

target, failure = sys.argv[1], eval(sys.argv[2])
if target == "database":
    database = mock.Mock()
    database.execute.side_effect = failure
    patch = mock.patch("sqlite3.connect", return_value=database)
else:
    patch = mock.patch(target, side_effect=failure, create=True)
with patch:
    launcher.main(["--skip-build", "--no-browser"])
"""


class FailedStartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data_dir = Path(folder.name)

    def run_python(self, *arguments: str) -> str:
        """What a server that cannot start prints."""

        done = subprocess.run(
            [sys.executable, *arguments], cwd=Path(launcher.__file__).resolve().parents[1],
            env={**os.environ, "WIZSAT_DATA_DIR": str(self.data_dir), "WEB_CONCURRENCY": "1"},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60,
        )
        self.assertNotEqual(done.returncode, 0, done.stdout)
        return done.stdout

    def start_with(self, target: str, failure: str) -> str:
        # A lock file from the case before would be opened by the launcher first, and not by the server.
        (self.data_dir / "wizsat.lock").unlink(missing_ok=True)
        return self.run_python("-c", START_WITH_A_FAILURE, target, failure)

    def test_a_full_disk_is_named_without_a_traceback(self):
        (self.data_dir / "wizsat.db").touch()
        no_space = "OSError(28, 'No space left on device')"
        for target, failure in (
            # #741: what SQLite says when its -wal and -shm files get no space, and when the disk takes no new file.
            ("database", "sqlite3.OperationalError('disk I/O error')"),
            ("database", "sqlite3.OperationalError('unable to open database file')"),
            ("database", "sqlite3.OperationalError('database or disk is full')"),
            # #754: the first start on a full disk makes the folders and the lock file.
            ("sat_web.config.Settings.ensure_dirs", no_space),
            ("sat_web.data_lock.open", no_space),
            ("sat_web.data_lock.open", "OSError(errno.EDQUOT, 'Disk quota exceeded')"),
        ):
            with self.subTest(target=target, failure=failure):
                output = self.start_with(target, failure)
                self.assertIn(f"the data folder {self.data_dir}", output)
                self.assertIn("disk is probably full", output)
                # The -wal file can hold the newest results: the user must not delete it for space.
                self.assertIn("Keep every file whose name starts with wizsat.db", output)
                self.assertNotIn("Traceback", output)

    def test_a_first_start_on_a_full_disk_names_no_files_to_delete(self):
        output = self.start_with("sat_web.config.Settings.ensure_dirs", "OSError(28, 'No space left on device')")
        self.assertIn("disk is probably full", output)
        self.assertIn("set WIZSAT_DATA_DIR to a folder on another disk", output)
        self.assertNotIn("delete those", output)

    def test_a_disk_fault_is_named_as_a_second_cause(self):
        # SQLite says "disk I/O error" for a failed read too, in any step that uses the database.
        output = self.start_with("sat_web.store.Store.load_jobs", "sqlite3.OperationalError('disk I/O error')")
        self.assertIn("or it has a fault", output)

    def test_a_database_open_in_another_program_is_named_without_a_traceback(self):
        # #762: the server is the only program on the file, so one that has read it already stops the start.
        path = self.data_dir / "wizsat.db"
        Store(path).close()
        with contextlib.closing(sqlite3.connect(path)) as viewer:
            viewer.execute("SELECT COUNT(*) FROM jobs").fetchone()
            output = self.run_python("-m", "sat_web", "--skip-build", "--no-browser")
        self.assertIn(f"Another program has the database {path} open", output)
        self.assertNotIn("Traceback", output)

    def test_another_error_keeps_its_traceback(self):
        for target, failure in (
            ("database", "sqlite3.OperationalError('file is not a database')"),
            ("sat_web.data_lock.open", "PermissionError(13, 'Permission denied')"),
        ):
            with self.subTest(target=target, failure=failure):
                output = self.start_with(target, failure)
                self.assertIn("Traceback", output)
                self.assertNotIn("disk is probably full", output)

    def test_a_held_data_folder_is_named_without_a_traceback(self):
        # #754: without the launcher, nothing looks at the lock before the server starts.
        hold_in_another_process(self, self.data_dir, "http://localhost:8123")
        output = self.run_python("-m", "uvicorn", "--factory", "sat_web.api:create_app", "--port", "0")
        self.assertIn("[wizsat] WizSAT already runs at http://localhost:8123.", output)
        self.assertNotIn("Traceback", output)


class EnvironmentTests(unittest.TestCase):
    def test_a_start_in_a_test_leaves_the_environment_as_it_was(self):
        # #446: main() appends the host to WIZSAT_ALLOWED_HOSTS; a leak would change later tests.
        before = dict(os.environ)
        result = unittest.TestResult()
        SecondStartTests("test_a_first_start_tells_the_server_its_address").run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        self.assertEqual(dict(os.environ), before)


if __name__ == "__main__":
    unittest.main()
