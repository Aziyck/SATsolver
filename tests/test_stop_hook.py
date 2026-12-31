"""The Stop hook (.claude/hooks/stop-checks.py) on a throwaway project (#716).

The real ruff and the real tests/test_layers.py run on empty modules: with the
live ones, a module that scripts/mutation_sample.py rewrote would fail ruff
here, and every mutant would look killed.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_layers import BASE, ENGINE, PACKAGES

ROOT = Path(__file__).resolve().parent.parent
HOOK = ".claude/hooks/stop-checks.py"
LINT_ERROR = "import os\n"  # F401
# Clean for ruff, so only the layer test can fail on it.
LAYER_ERROR = 'from sat_core.jobs import run_job\n\n__all__ = ["run_job"]\n'

needs_ruff = unittest.skipUnless(importlib.util.find_spec("ruff"), "ruff is not installed")


def setUpModule():
    """A git hook sets GIT_DIR, and git would then write into the real repository."""

    clean = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    clean["GIT_CONFIG_GLOBAL"] = os.devnull
    patch = mock.patch.dict(os.environ, clean, clear=True)
    patch.start()
    unittest.addModuleCleanup(patch.stop)


class StopHookTest(unittest.TestCase):
    def setUp(self):
        self.project = Path(tempfile.mkdtemp())
        # Git marks its object files read-only, which stops rmtree on Windows.
        self.addCleanup(shutil.rmtree, self.project, ignore_errors=True)
        for package in PACKAGES:
            self.write(f"{package}/__init__.py", "")
        for module in BASE | ENGINE:
            self.write(f"sat_core/{module}.py", "")
        for name in ("pyproject.toml", "tests/test_layers.py", HOOK):
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.project / name)

    def write(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def git(self, *args):
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        subprocess.run(["git", *identity, *args], cwd=self.project, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def baseline(self):
        self.git("init", "-q")
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def run_hook(self, stop_hook_active=False, flags=(), **env):
        return subprocess.run(
            [sys.executable, *flags, str(self.project / HOOK)],
            input=json.dumps(
                {"stop_hook_active": stop_hook_active, "last_assistant_message": "\u201cdone\u201d"}, ensure_ascii=False
            ),
            capture_output=True,
            encoding="utf-8",
            env={**os.environ, **env},
            timeout=120,
        )

    @needs_ruff
    def test_a_lint_error_in_a_new_file_exits_2(self):
        self.baseline()
        self.write("problems/bad.py", LINT_ERROR)
        done = self.run_hook()
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("F401", done.stderr)

    def test_a_committed_layer_error_exits_2(self):
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        self.commit()
        done = self.run_hook()
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("may not import", done.stderr)

    def test_the_second_stop_lets_the_turn_end(self):
        self.baseline()
        self.write("problems/bad.py", LINT_ERROR)
        self.assertEqual(self.run_hook(stop_hook_active=True).returncode, 0)

    @needs_ruff
    def test_clean_python_changes_exit_0(self):
        self.baseline()
        self.write("problems/good.py", "X = 1\n")
        done = self.run_hook()
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_no_python_change_runs_no_check(self):
        # The baseline holds an error, so a check that runs would exit 2.
        self.write("problems/bad.py", LINT_ERROR)
        self.baseline()
        self.assertEqual(self.run_hook().returncode, 0, "clean tree")
        self.write("notes.md", "x\n")
        self.write("legacy/old.py", LINT_ERROR)
        self.assertEqual(self.run_hook().returncode, 0, "no Python file outside legacy/")

    @needs_ruff
    def test_without_origin_main_the_checks_run(self):
        self.write("problems/bad.py", LINT_ERROR)
        self.git("init", "-q")
        self.commit()
        self.assertEqual(self.run_hook().returncode, 2)

    def test_a_missing_ruff_warns_and_exits_0(self):
        self.baseline()
        self.write("problems/bad.py", LINT_ERROR)
        done = self.run_hook(flags=("-S",))  # -S: no site-packages, so no ruff
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ruff is not installed", json.loads(done.stdout)["systemMessage"])

    def test_a_missing_ruff_still_checks_the_layers(self):
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        done = self.run_hook(flags=("-S",))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("ruff is not installed", done.stderr)

    def test_input_that_is_not_ascii_is_read_as_utf_8(self):
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        # Windows: cp1252 has no character for a byte of the closing curly quote.
        done = self.run_hook(PYTHONUTF8="0", PYTHONIOENCODING="cp1252")
        self.assertEqual(done.returncode, 2, done.stderr)

    def test_without_git_the_checks_run(self):
        self.write("problems/bad.py", LAYER_ERROR)
        done = self.run_hook(PATH=str(self.project))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("may not import", done.stderr)

    @unittest.skipIf(os.name == "nt", "Windows: Claude Code runs the command in Git Bash, a shell this test cannot pick")
    def test_the_command_in_the_settings_runs_the_hook(self):
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        command = settings["hooks"]["Stop"][0]["hooks"][0]["command"]
        env = {
            **os.environ,
            "CLAUDE_PROJECT_DIR": str(self.project),
            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        }
        self.write("problems/bad.py", LAYER_ERROR)

        def stop():
            return subprocess.run(command, shell=True, env=env, input=b"{}", capture_output=True)

        done = stop()
        self.assertEqual(done.returncode, 2)
        self.assertIn(b"may not import", done.stderr)
        # On a commit without the script, `python <missing file>` would exit 2 at every stop.
        (self.project / HOOK).unlink()
        self.assertEqual(stop().returncode, 0)

    def run_antigravity_hook(self, continuation_active=False, termination_reason="NO_TOOL_CALL", flags=(), **env):
        payload = {
            "hookEventName": "Stop",
            "continuationActive": continuation_active,
            "terminationReason": termination_reason,
            "lastUserInput": "\u201cdone\u201d",
        }
        return subprocess.run(
            [sys.executable, *flags, str(self.project / HOOK)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            encoding="utf-8",
            env={**os.environ, **env},
            timeout=120,
        )

    def test_antigravity_layer_error_requests_continue(self):
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        done = self.run_antigravity_hook()
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(out["decision"], "continue")
        self.assertIn("may not import", out["reason"])

    def test_antigravity_second_stop_or_cancel_allows_stop(self):
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        continued = self.run_antigravity_hook(continuation_active=True)
        self.assertEqual((continued.returncode, json.loads(continued.stdout)), (0, {}))
        canceled = self.run_antigravity_hook(termination_reason="USER_CANCELED")
        self.assertEqual((canceled.returncode, json.loads(canceled.stdout)), (0, {}))

    @needs_ruff
    def test_antigravity_clean_changes_emit_empty_json(self):
        self.baseline()
        self.write("problems/good.py", "X = 1\n")
        done = self.run_antigravity_hook()
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {}), done.stderr)

    def test_the_command_in_antigravity_hooks_json_runs_the_hook(self):
        hooks = json.loads((ROOT / ".agents" / "hooks.json").read_text(encoding="utf-8"))
        command = hooks["stop-checks"]["Stop"][0]["command"]
        agents_dir = self.project / ".agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        env = {
            **os.environ,
            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        }
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        payload = json.dumps({"hookEventName": "Stop", "continuationActive": False, "terminationReason": "NO_TOOL_CALL"})
        done = subprocess.run(command, shell=True, cwd=agents_dir, env=env, input=payload, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(out["decision"], "continue")
        self.assertIn("may not import", out["reason"])


    def run_vibe_hook(self, flags=(), **env):
        payload = {
            "hook_event_name": "post_agent",
            "agent_name": "main",
            "turn_id": "t1",
            "response_text": "\u201cdone\u201d",
        }
        return subprocess.run(
            [sys.executable, *flags, str(self.project / HOOK)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            encoding="utf-8",
            env={**os.environ, **env},
            timeout=120,
        )

    def test_vibe_layer_error_requests_deny(self):
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        done = self.run_vibe_hook()
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("may not import", out["reason"])

    @needs_ruff
    def test_vibe_lint_error_requests_deny(self):
        self.baseline()
        self.write("problems/bad.py", LINT_ERROR)
        done = self.run_vibe_hook()
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("F401", out["reason"])

    @needs_ruff
    def test_vibe_clean_changes_exit_0_with_empty_stdout(self):
        self.baseline()
        self.write("problems/good.py", "X = 1\n")
        done = self.run_vibe_hook()
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_vibe_no_python_change_runs_no_check(self):
        # The baseline holds an error, so a check that runs would deny.
        self.write("problems/bad.py", LINT_ERROR)
        self.baseline()
        done = self.run_vibe_hook()
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_vibe_missing_ruff_still_denies_on_layer_error(self):
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        done = self.run_vibe_hook(flags=("-S",))  # -S: no site-packages, so no ruff
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("ruff is not installed", out["reason"])

    def test_vibe_missing_ruff_warns_on_a_clean_run(self):
        self.baseline()
        self.write("problems/good.py", "X = 1\n")
        done = self.run_vibe_hook(flags=("-S",))
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(list(out), ["system_message"])  # no decision: the turn ends
        self.assertIn("ruff is not installed", out["system_message"])

    def test_the_command_in_vibe_hooks_toml_runs_the_hook(self):
        # Python 3.10 has no tomllib; the file is flat, so read the fields as text.
        text = (ROOT / ".vibe" / "hooks.toml").read_text(encoding="utf-8")
        self.assertIn('type = "post_agent"', text)
        self.assertIn('match = "main"', text)
        command = next(line for line in text.splitlines() if line.startswith("command")).split('"')[1]
        env = {
            **os.environ,
            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        }
        self.baseline()
        self.write("problems/bad.py", LAYER_ERROR)
        payload = json.dumps({"hook_event_name": "post_agent", "agent_name": "main"})
        done = subprocess.run(command, shell=True, cwd=self.project, env=env, input=payload, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("may not import", out["reason"])


if __name__ == "__main__":
    unittest.main()
