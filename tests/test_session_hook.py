"""The cloud session hook (.claude/hooks/session-start.sh) with fake tools.

python3, npm, npx and curl are stubs on PATH, so nothing is installed or
downloaded. The stub npx fails the Playwright install on demand, like a
blocked cdn.playwright.dev does; the stub curl fails the PyPy download the
same way for downloads.python.org.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "session-start.sh"
BASH = shutil.which("bash")

STUBS = {
    # The hook's own `python3 -c` (it picks the PyPy download) runs for real; pip does not.
    "python3": f'if [ "$1" = "-c" ]; then exec "{Path(sys.executable).as_posix()}" "$@"; fi\nexit 0\n',
    "npm": "mkdir -p node_modules\nexit 0\n",
    "npx": (
        'if [ "${FAKE_PLAYWRIGHT_FAIL:-}" = 1 ]; then\n'
        '  echo "403 request blocked" >&2\n'
        "  exit 1\n"
        "fi\n"
        "exit 0\n"
    ),
    "curl": (
        'echo "$*" >> "$FAKE_CURL_LOG"\n'
        'if [ "${FAKE_PYPY_FAIL:-}" = 1 ]; then\n'
        '  echo "403 request blocked" >&2\n'
        "  exit 22\n"
        "fi\n"
        'case "$*" in\n'
        '  *versions.json*) cat "$FAKE_PYPY_VERSIONS" ;;\n'
        '  *example/pypy3.10.tar.gz*) cat "$FAKE_PYPY_TARBALL" ;;\n'
        "  *) exit 22 ;;\n"
        "esac\n"
    ),
}

# The newest stable PyPy 3.10 is picked (versions.json lists the newest first);
# a newer 3.11, an unstable 3.10 and an older 3.10 are not.
VERSIONS = [
    {"pypy_version": "7.3.20", "python_version": "3.11.13", "stable": True, "files": [
        {"platform": "linux", "arch": "x64", "download_url": "https://example/pypy3.11.tar.gz"}]},
    {"pypy_version": "7.3.20rc1", "python_version": "3.10.17", "stable": False, "files": [
        {"platform": "linux", "arch": "x64", "download_url": "https://example/rc.tar.gz"}]},
    {"pypy_version": "7.3.19", "python_version": "3.10.16", "stable": True, "files": [
        {"platform": "linux", "arch": "aarch64", "download_url": "https://example/arm.tar.gz"},
        {"platform": "linux", "arch": "x64", "download_url": "https://example/pypy3.10.tar.gz"}]},
    {"pypy_version": "7.3.18", "python_version": "3.10.16", "stable": True, "files": [
        {"platform": "linux", "arch": "x64", "download_url": "https://example/old.tar.gz"}]},
]


def fake_tarball(path):
    """A PyPy archive with one top folder, as downloads.python.org has it."""
    script = b"#!/bin/sh\necho PyPy 3.10\n"
    with tarfile.open(path, "w:gz") as archive:
        # The real bin folder also holds `python` and `python3` (#574).
        for name in ("pypy3", "python", "python3"):
            info = tarfile.TarInfo(f"pypy3.10-v7.3.19-linux64/bin/{name}")
            info.size, info.mode = len(script), 0o755
            archive.addfile(info, io.BytesIO(script))


# Git Bash on Windows puts its own curl before the stubs on PATH, so the hook
# downloaded the real PyPy there (#564). The hook runs only in Linux cloud sessions.
@unittest.skipIf(os.name == "nt", "Windows: Git Bash finds its own curl, not the stub")
@unittest.skipUnless(BASH and shutil.which("sha256sum"), "needs bash and sha256sum")
class SessionStartHookTest(unittest.TestCase):
    def run_hook(self, playwright_fails, pypy_fails=False, cut_download=False, home=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        project = tmp / "project"
        (project / ".claude" / "hooks").mkdir(parents=True)
        (project / "frontend").mkdir()
        shutil.copy(HOOK, project / ".claude" / "hooks" / "session-start.sh")
        for name in ("requirements-dev.txt", "frontend/package.json", "frontend/package-lock.json"):
            (project / name).write_text("{}\n")
        stubs = tmp / "stubs"
        stubs.mkdir()
        for name, body in STUBS.items():
            (stubs / name).write_text("#!/bin/sh\n" + body, newline="\n")
            # PATH lookup skips a file without the execute bit and finds the real tool.
            (stubs / name).chmod(0o755)
        (tmp / "versions.json").write_text(json.dumps(VERSIONS))
        fake_tarball(tmp / "pypy.tar.gz")
        if cut_download:
            # The connection drops halfway: tar sees the first part of the archive only.
            whole = (tmp / "pypy.tar.gz").read_bytes()
            (tmp / "pypy.tar.gz").write_bytes(whole[: len(whole) // 2])
        home = home or tmp / "home"
        home.mkdir(exist_ok=True)
        env = dict(
            os.environ,
            HOME=str(home),
            FAKE_PYPY_FAIL="1" if pypy_fails else "0",
            FAKE_PYPY_VERSIONS=str(tmp / "versions.json"),
            FAKE_PYPY_TARBALL=str(tmp / "pypy.tar.gz"),
            FAKE_CURL_LOG=str(tmp / "curl.log"),
            CLAUDE_CODE_REMOTE="true",
            CLAUDE_PROJECT_DIR=str(project),
            CLAUDE_ENV_FILE=str(tmp / "env"),
            PATH=str(stubs) + os.pathsep + os.environ["PATH"],
            FAKE_PLAYWRIGHT_FAIL="1" if playwright_fails else "0",
        )
        done = subprocess.run(
            [BASH, str(project / ".claude" / "hooks" / "session-start.sh")],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        marker = project / "frontend" / "node_modules" / ".session-start.sha256"
        self.home = home
        self.curl_log = tmp / "curl.log"
        return done, marker, tmp / "env"

    def test_blocked_download_warns_and_leaves_no_marker(self):
        done, marker, env_file = self.run_hook(playwright_fails=True)
        output = done.stdout + done.stderr
        self.assertIn("cdn.playwright.dev", output)
        self.assertFalse(marker.exists(), "a failed install must not write the marker")
        # The rest of the hook still ran: the API tests stay strict.
        self.assertIn("WIZSAT_REQUIRE_API_TESTS", env_file.read_text())

    def test_successful_install_writes_marker_and_no_warning(self):
        done, marker, _ = self.run_hook(playwright_fails=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(marker.exists())
        self.assertNotIn("cdn.playwright.dev", done.stdout + done.stderr)

    # #564: a cloud session gets PyPy, as the "Solvers under PyPy" job in CI has it.
    def test_pypy_is_installed_and_put_on_the_session_path(self):
        done, _, env_file = self.run_hook(playwright_fails=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.access(self.home / ".cache" / "wizsat-pypy" / "bin" / "pypy3", os.X_OK), done.stderr)
        # #574: only `pypy3` joins PATH, after CPython; `python` stays CPython.
        link = self.home / ".cache" / "wizsat-pypy-bin"
        self.assertIn(f'export PATH="$PATH:{link}"', env_file.read_text())
        self.assertEqual(sorted(p.name for p in link.iterdir()), ["pypy3"])
        self.assertNotIn("downloads.python.org", done.stdout + done.stderr)

    def test_a_blocked_pypy_download_warns_and_the_hook_goes_on(self):
        done, _, env_file = self.run_hook(playwright_fails=False, pypy_fails=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("downloads.python.org", done.stderr)
        self.assertFalse((self.home / ".cache" / "wizsat-pypy").exists())
        text = env_file.read_text()
        self.assertNotIn("wizsat-pypy", text)
        self.assertIn("WIZSAT_REQUIRE_API_TESTS", text)

    # Review of #564 (#574 pull request): a cut download, a stalled network.
    def test_a_cut_download_leaves_no_install(self):
        done, _, env_file = self.run_hook(playwright_fails=False, cut_download=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("downloads.python.org", done.stderr)
        # A half-unpacked PyPy would pass the next session's check and stay broken.
        self.assertEqual(list((self.home / ".cache").iterdir()), [])
        self.assertNotIn("wizsat-pypy", env_file.read_text())

    def test_a_half_unpacked_pypy_from_a_stopped_session_is_installed_again(self):
        # The session stopped during tar: bin/pypy3 is there, the rest is not.
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        partial = home / ".cache" / "wizsat-pypy" / "bin" / "pypy3"
        partial.parent.mkdir(parents=True)
        partial.write_text("#!/bin/sh\nexit 1\n")
        partial.chmod(0o755)
        done, _, env_file = self.run_hook(playwright_fails=False, home=home)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.curl_log.read_text().splitlines()), 2, "the hook must download again")
        self.assertIn("echo PyPy 3.10", partial.read_text())
        self.assertIn("wizsat-pypy-bin", env_file.read_text())

    def test_every_download_has_a_time_limit(self):
        self.run_hook(playwright_fails=False)
        calls = self.curl_log.read_text().splitlines()
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertIn("--connect-timeout", call)
            self.assertIn("--max-time", call)

    def test_the_api_tests_are_strict_before_the_pypy_step_starts(self):
        # A hook that is stopped during the download must still have written this line.
        _, _, env_file = self.run_hook(playwright_fails=False)
        self.assertEqual(env_file.read_text().splitlines()[0], "export WIZSAT_REQUIRE_API_TESTS=1")


if __name__ == "__main__":
    unittest.main()
