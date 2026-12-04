"""The cloud session hook (.claude/hooks/session-start.sh) with fake tools.

python3, npm and npx are stubs on PATH, so nothing is installed or downloaded.
The stub npx fails the Playwright install on demand, like a blocked
cdn.playwright.dev does.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "session-start.sh"
BASH = shutil.which("bash")

STUBS = {
    "python3": "exit 0\n",
    "npm": "mkdir -p node_modules\nexit 0\n",
    "npx": (
        'if [ "${FAKE_PLAYWRIGHT_FAIL:-}" = 1 ]; then\n'
        '  echo "403 request blocked" >&2\n'
        "  exit 1\n"
        "fi\n"
        "exit 0\n"
    ),
}


@unittest.skipUnless(BASH and shutil.which("sha256sum"), "needs bash and sha256sum")
class SessionStartHookTest(unittest.TestCase):
    def run_hook(self, playwright_fails):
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
        env = dict(
            os.environ,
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


if __name__ == "__main__":
    unittest.main()
