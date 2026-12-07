"""scripts/screenshots.py: the `## Screenshots` section and the temporary checkout.

The browser run itself is not tested here (it needs a build and Chromium);
the parts that went wrong by hand are: the section's shape, and a worktree
that must not leave anything behind or touch the real node_modules.
"""

import importlib.util
import os
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "screenshots.py"


def load():
    spec = importlib.util.spec_from_file_location("screenshots", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo, check=True, capture_output=True, text=True,
    )
    return out.stdout.strip()


class TempRepo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "remote", "add", "origin", "https://github.com/OWNER/REPO.git")
        (self.repo / "README").write_text("x")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "first")

    def add(self, *names: str) -> str:
        images = self.repo / "docs" / "images"
        images.mkdir(parents=True, exist_ok=True)
        for name in names:
            (images / name).write_bytes(b"png")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "add " + ", ".join(names))
        return git(self.repo, "rev-parse", "HEAD")


class SectionTests(TempRepo):
    def test_one_table_per_pair_with_the_full_sha_of_each_file(self):
        # #319 added a "before" in an earlier commit than its "after".
        before_sha = self.add("7-solve-before.png", "7-jobs-before.png")
        after_sha = self.add("7-solve-after.png", "7-jobs-after.png")
        self.add("8-other-before.png", "8-other-after.png")  # another issue: left out

        text = load().screenshots_section(self.repo, 7, {"solve": "/", "jobs": "/jobs"})

        base = "https://github.com/OWNER/REPO/blob/{}/docs/images/{}?raw=true"

        def table(sha_b, sha_a, what):
            return (
                "| Before | After |\n|---|---|\n"
                f"| ![before]({base.format(sha_b, f'7-{what}-before.png')}) "
                f"| ![after]({base.format(sha_a, f'7-{what}-after.png')}) |"
            )

        self.assertEqual(
            text,
            "## Screenshots\n\n"
            f"Address: `/jobs`\n\n{table(before_sha, after_sha, 'jobs')}\n\n"
            f"Address: `/`\n\n{table(before_sha, after_sha, 'solve')}\n",
        )

    def test_an_address_that_was_not_given_shows_the_label(self):
        self.add("7-solve-before.png", "7-solve-after.png")
        text = load().screenshots_section(self.repo, 7, {})
        self.assertIn("\nScreenshot: `solve`\n", text)

    def test_an_image_taken_again_links_its_latest_commit(self):
        self.add("7-solve-before.png", "7-solve-after.png")
        (self.repo / "docs" / "images" / "7-solve-after.png").write_bytes(b"png, taken again")
        git(self.repo, "commit", "-q", "-am", "again")
        latest = git(self.repo, "rev-parse", "HEAD")
        text = load().screenshots_section(self.repo, 7, {})
        self.assertIn(f"/blob/{latest}/docs/images/7-solve-after.png", text)

    def test_an_image_changed_since_its_commit_is_an_error(self):
        self.add("7-solve-before.png", "7-solve-after.png")
        (self.repo / "docs" / "images" / "7-solve-after.png").write_bytes(b"png, not committed")
        with self.assertRaisesRegex(ValueError, "7-solve-after.png .*not committed"):
            load().screenshots_section(self.repo, 7, {})

    def test_an_address_for_no_pair_is_an_error(self):
        self.add("7-solve-before.png", "7-solve-after.png")
        with self.assertRaisesRegex(ValueError, "sovle"):
            load().screenshots_section(self.repo, 7, {"sovle": "/"})

    def test_an_address_without_equals_sign_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "/jobs"):
            load().parse_addresses(["/jobs"])

    def test_a_pair_missing_its_after_is_an_error(self):
        self.add("7-solve-before.png")
        with self.assertRaisesRegex(ValueError, "7-solve-after.png"):
            load().screenshots_section(self.repo, 7, {})

    def test_a_file_that_is_not_committed_is_an_error(self):
        self.add("7-solve-before.png")
        (self.repo / "docs" / "images" / "7-solve-after.png").write_bytes(b"png")
        with self.assertRaisesRegex(ValueError, "not committed"):
            load().screenshots_section(self.repo, 7, {})

    def test_no_files_for_the_issue_is_an_error(self):
        self.add("8-x-before.png", "8-x-after.png")
        with self.assertRaisesRegex(ValueError, "no docs/images/7-"):
            load().screenshots_section(self.repo, 7, {})


class CheckoutTests(TempRepo):
    def test_checkout_links_node_modules_and_leaves_nothing_behind(self):
        modules = self.repo / "frontend" / "node_modules"
        modules.mkdir(parents=True)
        (modules / "marker.txt").write_text("keep me")
        (self.repo / "frontend" / "package-lock.json").write_text("same")
        git(self.repo, "add", "frontend/package-lock.json")
        git(self.repo, "commit", "-q", "-m", "lock")
        git(self.repo, "branch", "other")
        script = load()

        with script.checkout(self.repo, "other") as tree:
            self.assertNotEqual(tree.resolve(), self.repo.resolve())
            self.assertEqual((tree / "frontend" / "node_modules" / "marker.txt").read_text(), "keep me")
            self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 2)

        self.assertFalse(tree.exists())
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)
        # The worktree removal must stop at the link and not delete what it points to.
        self.assertEqual((modules / "marker.txt").read_text(), "keep me")

    def test_a_ref_with_another_lockfile_gets_no_link(self):
        # Its own `npm ci` runs instead: the other packages would build another page.
        frontend = self.repo / "frontend"
        (frontend / "node_modules").mkdir(parents=True)
        (frontend / "package-lock.json").write_text("old")
        git(self.repo, "add", "frontend/package-lock.json")
        git(self.repo, "commit", "-q", "-m", "lock")
        git(self.repo, "branch", "other")
        (frontend / "package-lock.json").write_text("new")
        with load().checkout(self.repo, "other") as tree:
            self.assertFalse(os.path.lexists(tree / "frontend" / "node_modules"))

    def test_main_means_where_the_branch_left_origin_main(self):
        # A local `main` that was never pulled would show changes of other pull requests.
        base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "update-ref", "refs/remotes/origin/main", base)
        (self.repo / "README").write_text("y")
        git(self.repo, "commit", "-q", "-am", "this branch")
        self.assertEqual(load().resolve_ref(self.repo, "main"), base)
        self.assertEqual(load().resolve_ref(self.repo, "HEAD"), "HEAD")

    def test_checkout_of_a_failing_body_still_cleans_up(self):
        git(self.repo, "branch", "other")
        script = load()
        with self.assertRaises(RuntimeError):
            with script.checkout(self.repo, "other"):
                raise RuntimeError("boom")
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_head_is_the_working_tree_itself(self):
        with load().checkout(self.repo, "HEAD") as tree:
            self.assertEqual(tree, self.repo)
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)


class ServerTests(unittest.TestCase):
    def setUp(self):
        # Like tests/test_api.py: a skip without the web dependencies, a failure when they are required.
        try:
            import uvicorn  # noqa: F401
        except ImportError:
            if os.environ.get("WIZSAT_REQUIRE_API_TESTS", "").lower() not in ("", "0", "false"):
                raise
            self.skipTest("web dependencies not installed; run: python -m pip install -r requirements-dev.txt")

    def test_the_server_answers_and_is_gone_afterwards(self):
        script = load()
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as data:
            with script.server(root, Path(data)) as (url, pid):
                with urllib.request.urlopen(f"{url}/api/health", timeout=5) as reply:
                    self.assertEqual(reply.status, 200)
                # The shots must stay out of the owner's output/wizsat.db.
                self.assertTrue((Path(data) / "wizsat.db").is_file())
            if os.name != "nt":
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)


if __name__ == "__main__":
    unittest.main()
