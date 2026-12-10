"""The launcher (sat_web/__main__.py): the stale-build check and the port choice."""

from __future__ import annotations

import fnmatch
import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import sat_web.__main__ as launcher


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


def serve(health_body: bytes | None):
    """Start a tiny HTTP server on a free port. It answers /api/health with health_body, or 404 for None."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/health" and health_body is not None:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(health_body)
            else:
                self.send_error(404)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class PickPortTests(unittest.TestCase):
    """A second start finds the running WizSAT instead of a second server on the same data (audit item A8)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data_dir = Path(folder.name)

    def health(self, data_dir: Path) -> bytes:
        return json.dumps({"ok": True, "version": "2.0.0", "data_dir": str(data_dir.resolve())}).encode()

    def busy(self, health_body):
        server = serve(health_body)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def test_a_port_where_wizsat_answers_is_reported_as_already_running(self):
        port = self.busy(self.health(self.data_dir))
        self.assertEqual(launcher.pick_port("127.0.0.1", port, self.data_dir, attempts=20), (port, True))

    def test_every_interface_asks_this_machine(self):
        # Asked directly: Windows lets a bind on 0.0.0.0 share a port that 127.0.0.1 holds,
        # so pick_port would see this test's port as free there.
        port = self.busy(self.health(self.data_dir))
        self.assertTrue(launcher.wizsat_answers("0.0.0.0", port, self.data_dir))

    def test_a_busy_port_that_is_not_wizsat_on_this_data_moves_to_the_next_one(self):
        other_wizsat = self.health(self.data_dir / "other")
        older_wizsat = json.dumps({"ok": True, "version": "2.0.0"}).encode()
        for body in (None, b"not json", json.dumps([1]).encode(), other_wizsat, older_wizsat):
            with self.subTest(body=body):
                port = self.busy(body)
                chosen, running = launcher.pick_port("127.0.0.1", port, self.data_dir, attempts=20)
                self.assertFalse(running)
                self.assertGreater(chosen, port)

    def test_a_busy_port_that_does_not_speak_http_moves_to_the_next_one(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            chosen, running = launcher.pick_port("127.0.0.1", port, self.data_dir, attempts=20)
        self.assertFalse(running)
        self.assertGreater(chosen, port)

    def test_a_free_port_is_taken(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.assertEqual(launcher.pick_port("127.0.0.1", port, self.data_dir, attempts=1), (port, False))

    def test_the_search_stops_at_the_last_port(self):
        with mock.patch.object(socket.socket, "bind", side_effect=OSError), \
                mock.patch.object(launcher, "wizsat_answers", return_value=False):
            with self.assertRaisesRegex(SystemExit, "No free port"):
                launcher.pick_port("127.0.0.1", 65530, self.data_dir, attempts=20)


class SecondStartTests(unittest.TestCase):
    """What main() does when pick_port finds WizSAT already running."""

    def start(self, *argv):
        with mock.patch.object(launcher, "pick_port", return_value=(8000, True)), \
                mock.patch.object(launcher.webbrowser, "open") as browser, \
                mock.patch("uvicorn.run") as server:
            launcher.main(["--skip-build", *argv])
        self.assertFalse(server.called)
        return browser

    def test_a_normal_start_opens_the_running_server_and_returns(self):
        self.start().assert_called_once_with("http://localhost:8000")
        self.assertFalse(self.start("--no-browser").called)

    def test_a_strict_start_fails_and_opens_nothing(self):
        for flag in ("--strict-port", "--dev"):
            with self.subTest(flag):
                with self.assertRaisesRegex(SystemExit, "already runs"):
                    self.start(flag, "--no-browser")


if __name__ == "__main__":
    unittest.main()
