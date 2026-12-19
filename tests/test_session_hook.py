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

# The newest stable PyPy 3.10 is picked; a newer 3.11 and an unstable 3.10 are not.
VERSIONS = [
    {"pypy_version": "7.3.20", "python_version": "3.11.13", "stable": True, "files": [
        {"platform": "linux", "arch": "x64", "download_url": "https://example/pypy3.11.tar.gz"}]},
    {"pypy_version": "7.3.20rc1", "python_version": "3.10.17", "stable": False, "files": [
        {"platform": "linux", "arch": "x64", "download_url": "https://example/rc.tar.gz"}]},
    {"pypy_version": "7.3.19", "python_version": "3.10.16", "stable": True, "files": [
        {"platform": "linux", "arch": "aarch64", "download_url": "https://example/arm.tar.gz"},
        {"platform": "linux", "arch": "x64", "download_url": "https://example/pypy3.10.tar.gz"}]},
]


def fake_tarball(path):
    """A PyPy archive with one top folder, as downloads.python.org has it."""
    script = b"#!/bin/sh\necho PyPy 3.10\n"
    with tarfile.open(path, "w:gz") as archive:
        # The real bin folder also holds `python` and `python3` (#575).
        for name in ("pypy3", "python", "python3"):
            info = tarfile.TarInfo(f"pypy3.10-v7.3.19-linux64/bin/{name}")
            info.size, info.mode = len(script), 0o755
            archive.addfile(info, io.BytesIO(script))


# Git Bash on Windows puts its own curl before the stubs on PATH, so the hook
# downloaded the real PyPy there (#564). The hook runs only in Linux cloud sessions.
@unittest.skipIf(os.name == "nt", "Windows: Git Bash finds its own curl, not the stub")
@unittest.skipUnless(BASH and shutil.which("sha256sum"), "needs bash and sha256sum")
class SessionStartHookTest(unittest.TestCase):
    def run_hook(self, playwright_fails, pypy_fails=False):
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
        home = tmp / "home"
        home.mkdir()
        env = dict(
            os.environ,
            HOME=str(home),
            FAKE_PYPY_FAIL="1" if pypy_fails else "0",
            FAKE_PYPY_VERSIONS=str(tmp / "versions.json"),
            FAKE_PYPY_TARBALL=str(tmp / "pypy.tar.gz"),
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


if __name__ == "__main__":
    unittest.main()
