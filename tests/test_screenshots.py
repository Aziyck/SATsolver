"""scripts/screenshots.py: the `## Screenshots` section and the temporary checkout.

The browser run itself is not tested here (it needs a build and Chromium);
the parts that went wrong by hand are: the section's shape, and a worktree
that must not leave anything behind or touch the real node_modules.
"""

import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import process_table

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "screenshots.py"


def setUpModule():
    # A git hook exports GIT_DIR: with it, the git commands of these tests and of the
    # script would act on the real repository instead of the temporary one.
    clean = mock.patch.dict(os.environ)
    clean.start()
    unittest.addModuleCleanup(clean.stop)
    for name in list(os.environ):
        if name.startswith("GIT_"):
            del os.environ[name]
    # A developer may sign every commit, or run their own hooks in every repository.
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull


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
        # The script commits with plain `git`, which has no global identity here.
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "user.email", "t@example.com")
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


# #562: the session fills in what the owner should look at under each pair.
CHANGED = "Changed: <what the owner should look at>"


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
            f"Address: `/jobs`\n\n{table(before_sha, after_sha, 'jobs')}\n\n{CHANGED}\n\n"
            f"Address: `/`\n\n{table(before_sha, after_sha, 'solve')}\n\n{CHANGED}\n",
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


class GitEnvironmentTests(TempRepo):
    def test_the_tests_leave_the_repository_of_a_git_hook_alone(self):
        # #679: a git hook exports GIT_DIR, and a developer may sign every commit.
        # #693: or run their own hooks in every repository.
        home = Path(self.tmp.name) / "home"
        home.mkdir()
        hook = home / "hooks" / "pre-commit"
        hook.parent.mkdir()
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        (home / ".gitconfig").write_text(
            "[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = no-such-program\n"
            f"[core]\n\thooksPath = {hook.parent.as_posix()}\n"
        )

        def state():
            folder = self.repo / ".git"
            return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}

        before = state()
        # Every class with a temporary repository but this one, which would start itself again.
        classes = [case.__name__ for case in TempRepo.__subclasses__() if case is not GitEnvironmentTests]
        run = subprocess.run(
            [sys.executable, "-m", "unittest", *(f"test_screenshots.{name}" for name in classes)],
            cwd=Path(__file__).resolve().parent, capture_output=True, text=True,
            env={**os.environ, "GIT_DIR": str(self.repo / ".git"), "HOME": str(home)},
        )

        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(state(), before)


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


def png(width: int, height: int, fill: int = 0) -> bytes:
    """A real, valid PNG (grey, 8 bit): enough to read its size and to differ by one byte."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\x00" + bytes([fill]) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


class StubApi:
    """A server that answers like /api/jobs: it records each request and finishes a job on its third GET."""

    def __init__(self, final_status="done", reject_post=False):
        self.requests: list[tuple[str, str, object]] = []
        self.final_status, self.reject_post = final_status, reject_post
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, code, payload=None):
                data = json.dumps(payload).encode() if payload is not None else b""
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def body(self):
                size = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(size)) if size else None

            def do_POST(self):
                stub.requests.append(("POST", self.path, self.body()))
                if stub.reject_post:
                    self.reply(422, {"detail": "no such solver"})
                else:
                    self.reply(201, {"id": 1})

            def do_GET(self):
                stub.requests.append(("GET", self.path, None))
                polls = sum(1 for method, path, _ in stub.requests if method == "GET" and path == self.path)
                self.reply(200, {"id": 1, "status": "running" if polls < 3 else stub.final_status})

            def do_DELETE(self):
                stub.requests.append(("DELETE", self.path, None))
                self.reply(204)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


class SetupTests(unittest.TestCase):
    def test_the_steps_run_in_order_and_a_wait_polls_until_the_job_is_done(self):
        steps = [
            {"post": "/api/jobs", "body": {"kind": "benchmark"}},
            {"wait": 1},
            {"delete": "/api/jobs/2"},
        ]
        with StubApi() as api:
            load().run_setup(api.url, steps, poll=0.01)
        self.assertEqual(
            api.requests,
            [
                ("POST", "/api/jobs", {"kind": "benchmark"}),
                ("GET", "/api/jobs/1", None),
                ("GET", "/api/jobs/1", None),
                ("GET", "/api/jobs/1", None),
                ("DELETE", "/api/jobs/2", None),
            ],
        )

    def test_a_job_that_did_not_finish_well_is_an_error(self):
        # A "failed" benchmark would give a screenshot of an error page.
        with StubApi(final_status="failed") as api:
            with self.assertRaisesRegex(ValueError, "job 1.*failed"):
                load().run_setup(api.url, [{"wait": 1}], poll=0.01)

    def test_a_wait_that_never_ends_is_an_error(self):
        with StubApi(final_status="running") as api:
            with self.assertRaisesRegex(ValueError, "job 1.*not finished"):
                load().run_setup(api.url, [{"wait": 1}], poll=0.01, timeout=0.1)

    def test_a_server_that_does_not_answer_is_an_error(self):
        with StubApi() as api:
            url = api.url
        with self.assertRaisesRegex(ValueError, "GET /api/jobs/1: no answer"):
            load().run_setup(url, [{"wait": 1}], poll=0.01)

    def test_a_refused_request_is_an_error_with_the_reply(self):
        with StubApi(reject_post=True) as api:
            with self.assertRaisesRegex(ValueError, "POST /api/jobs.*422.*no such solver"):
                load().run_setup(api.url, [{"post": "/api/jobs", "body": {}}], poll=0.01)

    def test_a_setup_file_must_be_a_list_of_known_steps(self):
        script = load()
        with tempfile.TemporaryDirectory() as folder:
            def read(text):
                path = Path(folder) / "setup.json"
                path.write_text(text)
                return script.load_setup(path)

            self.assertEqual(read('[{"wait": 1}]'), [{"wait": 1}])
            for bad in ('{"wait": 1}', '[{"sleep": 1}]', '[{"post": "/api/jobs"}, 5]', '[{"wait": "last"}]', '[{"wait": true}]', "not json"):
                with self.assertRaises(ValueError, msg=bad):
                    read(bad)

    def test_the_setup_file_that_ships_makes_a_finished_benchmark(self):
        steps = load().load_setup(SCRIPT.parent / "screenshot_setups" / "finished_benchmark.json")
        self.assertEqual(steps[0]["post"], "/api/jobs")
        self.assertEqual(steps[0]["body"]["kind"], "benchmark")
        self.assertEqual(steps[1], {"wait": 1})
        # The server would refuse a request with a renamed problem or parameter.
        from sat_core.benchmark import parse_request

        self.assertTrue(parse_request(steps[0]["body"]["request"]).cases)

    def test_the_benchmarks_of_every_setup_file_that_ships_are_valid(self):
        from sat_core.benchmark import parse_request

        for path in sorted((SCRIPT.parent / "screenshot_setups").glob("*.json")):
            with self.subTest(path=path.name):
                bodies = [step["body"] for step in load().load_setup(path) if step.get("post") == "/api/jobs"]
                self.assertTrue(bodies)
                for body in bodies:
                    if body["kind"] == "benchmark":
                        self.assertTrue(parse_request(body["request"]).cases)


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write(self, name: str, data: bytes) -> Path:
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_the_size_comes_from_the_png_header(self):
        path = self.write("a.png", png(30, 20))
        self.assertEqual(load().png_size(path), (30, 20))
        with self.assertRaises(ValueError):
            load().png_size(self.write("b.png", b"not a png at all, but long enough"))

    def test_an_identical_pair_is_flagged_and_left_out(self):
        before, after, images = self.dir / "before", self.dir / "after", self.dir / "images"
        before.mkdir(), after.mkdir()
        (before / "01-a.png").write_bytes(png(10, 10, 1))
        (after / "01-a.png").write_bytes(png(10, 10, 2))
        (before / "02-b.png").write_bytes(png(10, 10, 1))
        (after / "02-b.png").write_bytes(png(10, 10, 1))

        report = load().save_pairs(7, ["a", "b"], before, after, images)

        self.assertEqual(report.saved, ["a"])
        self.assertEqual(report.identical, ["b"])
        self.assertEqual(sorted(p.name for p in images.iterdir()), ["7-a-after.png", "7-a-before.png"])
        self.assertEqual(report.removed, [])
        text = "\n".join(report.lines)
        self.assertIn("7-a-before.png: 10x10 px", text)
        self.assertRegex(text, r"b.*identical")

    def test_an_identical_pair_removes_the_images_of_an_earlier_run(self):
        # Else the printed section would still show the old pair.
        before, after, images = self.dir / "before", self.dir / "after", self.dir / "images"
        before.mkdir(), after.mkdir(), images.mkdir()
        (before / "01-b.png").write_bytes(png(10, 10, 1))
        (after / "01-b.png").write_bytes(png(10, 10, 1))
        (images / "7-b-before.png").write_bytes(b"old")
        (images / "7-b-after.png").write_bytes(b"old")
        report = load().save_pairs(7, ["b"], before, after, images)
        self.assertEqual(report.removed, ["7-b-before.png", "7-b-after.png"])
        self.assertEqual(list(images.iterdir()), [])

    def test_fewer_images_than_addresses_is_an_error(self):
        before, after = self.dir / "before", self.dir / "after"
        before.mkdir(), after.mkdir()
        (before / "01-a.png").write_bytes(png(1, 1))
        (after / "01-a.png").write_bytes(png(1, 1))
        with self.assertRaisesRegex(ValueError, "2 addresses.*1 image"):
            load().save_pairs(7, ["a", "b"], before, after, self.dir / "images")


class BuildCacheTests(unittest.TestCase):
    def test_a_commit_is_built_once(self):
        script = load()
        with tempfile.TemporaryDirectory() as folder:
            cache, built = Path(folder) / "cache", []

            def build(target: Path) -> None:
                built.append(target)
                (target / "index.html").write_text("page")

            first = script.cached_dist(cache, "abc123", build)
            second = script.cached_dist(cache, "abc123", build)
            third = script.cached_dist(cache, "def456", build)

            self.assertEqual(len(built), 2)
            self.assertEqual(first, second)
            self.assertNotEqual(first, third)
            self.assertEqual((second / "index.html").read_text(), "page")

    def test_a_build_that_fails_leaves_no_entry(self):
        script = load()
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache"

            def broken(target: Path) -> None:
                (target / "half.js").write_text("x")
                raise RuntimeError("boom")

            with self.assertRaises(RuntimeError):
                script.cached_dist(cache, "abc123", broken)
            # The next run must build again, not serve half a build.
            self.assertEqual(script.cached_dist(cache, "abc123", lambda t: (t / "index.html").write_text("ok")) / "index.html", cache / "abc123" / "index.html")
            self.assertEqual((cache / "abc123" / "index.html").read_text(), "ok")
            self.assertFalse((cache / "abc123" / "half.js").exists())

    def test_two_runs_that_build_the_same_commit_keep_one_build(self):
        script = load()
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache"

            def build(target: Path) -> None:
                # Each run builds into a folder of its own process.
                self.assertEqual(target.name, f"abc123.partial-{os.getpid()}")
                (target / "index.html").write_text("mine")
                # The other run finishes first.
                (cache / "abc123").mkdir()
                (cache / "abc123" / "index.html").write_text("other")

            result = script.cached_dist(cache, "abc123", build)

            self.assertEqual((result / "index.html").read_text(), "other")
            self.assertEqual([p.name for p in cache.iterdir()], ["abc123"])

    def test_a_build_used_in_the_last_hour_is_never_removed(self):
        # Another run may serve it right now.
        script = load()
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache"
            two_hours_ago = time.time() - 7200
            for key in ("old", "busy"):
                script.cached_dist(cache, key, lambda t: (t / "index.html").write_text("x"))
                os.utime(cache / key, (two_hours_ago, two_hours_ago))
            os.utime(cache / "busy")  # used just now by another run
            (cache / "crashed.partial-1").mkdir()
            os.utime(cache / "crashed.partial-1", (two_hours_ago, two_hours_ago))

            script.cached_dist(cache, "new", lambda t: (t / "index.html").write_text("x"), keep=1)

            self.assertEqual(sorted(p.name for p in cache.iterdir()), ["busy", "new"])

    def test_the_cache_is_in_the_shared_git_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            git(repo, "init", "-q")
            self.assertEqual(load().build_cache(repo), (repo / ".git").resolve() / "wizsat-screenshot-builds")

    def test_old_entries_are_removed(self):
        script = load()
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache"
            for key in ("a", "b", "c", "d"):
                script.cached_dist(cache, key, lambda t: (t / "index.html").write_text("x"), keep=2)
                os.utime(cache / key, (len(key) + ord(key), len(key) + ord(key)))
            self.assertEqual(sorted(p.name for p in cache.iterdir()), ["c", "d"])


class CommitImagesTests(TempRepo):
    def test_only_the_images_are_committed_and_a_second_run_commits_nothing(self):
        script = load()
        images = self.repo / "docs" / "images"
        images.mkdir(parents=True)
        (images / "7-a-before.png").write_bytes(b"1")
        (images / "7-a-after.png").write_bytes(b"2")
        (self.repo / "README").write_text("changed, not staged")
        (self.repo / "other.txt").write_text("staged for another reason")
        git(self.repo, "add", "other.txt")

        script.commit_images(self.repo, 7, ["7-a-before.png", "7-a-after.png"])

        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "#7: screenshots")
        self.assertEqual(
            sorted(git(self.repo, "show", "--name-only", "--format=", "HEAD").splitlines()),
            ["docs/images/7-a-after.png", "docs/images/7-a-before.png"],
        )
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "other.txt")
        head = git(self.repo, "rev-parse", "HEAD")
        script.commit_images(self.repo, 7, ["7-a-before.png", "7-a-after.png"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_images_that_a_sparse_checkout_hides_are_committed(self):
        script = load()
        git(self.repo, "sparse-checkout", "set", "--no-cone", "/*", "!/docs/images/*-before.png", "!/docs/images/*-after.png")
        images = self.repo / "docs" / "images"
        images.mkdir(parents=True, exist_ok=True)
        (images / "7-a-before.png").write_bytes(b"1")
        (images / "7-a-after.png").write_bytes(b"2")

        script.commit_images(self.repo, 7, ["7-a-before.png", "7-a-after.png"])

        self.assertEqual(
            sorted(git(self.repo, "show", "--name-only", "--format=", "HEAD").splitlines()),
            ["docs/images/7-a-after.png", "docs/images/7-a-before.png"],
        )

    def test_removed_images_are_committed_as_deleted(self):
        script = load()
        self.add("7-a-before.png", "7-a-after.png")
        for name in ("7-a-before.png", "7-a-after.png"):
            (self.repo / "docs" / "images" / name).unlink()
        # 7-x-*.png were never committed: nothing to record for them.
        script.commit_images(self.repo, 7, ["7-a-before.png", "7-a-after.png", "7-x-before.png"])
        self.assertEqual(git(self.repo, "ls-files", "docs/images"), "")
        self.assertEqual(git(self.repo, "status", "--porcelain", "--", "docs"), "")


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
                # The pid is the server's own, not a launcher's: server() waits for that process only.
                started = [args for _, parent, args in process_table.process_table() if parent == pid and "sat_web" in args]
                self.assertEqual(started, [])
                # The shots must stay out of the owner's output/wizsat.db.
                self.assertTrue((Path(data) / "wizsat.db").is_file())
            if os.name != "nt":
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)


if __name__ == "__main__":
    unittest.main()
