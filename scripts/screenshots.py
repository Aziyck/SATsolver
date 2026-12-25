"""Screenshots for a pull request: take the shots, and print the `## Screenshots` section.

    python scripts/screenshots.py pair [options] <issue> <what>=<path>...
    python scripts/screenshots.py shoot [options] <main|HEAD|ref> <out-dir> <path>...
    python scripts/screenshots.py print <issue> [<what>=<path>]...
    options: [--dark] [--setup <file.json>] [--script <file.mjs>]

`pair` is the whole job of a pull request: it shoots `main` and `HEAD` with
the same paths and setup, saves docs/images/<issue>-<what>-before.png and
`-after.png`, commits those files, and prints the `## Screenshots` section.
It prints the size of each image, and leaves out and flags a pair with the
same bytes: such a page shows no change (or the address is wrong). It also
deletes that pair's images of an earlier run. With no pair left, it ends with an
error. A page whose
numbers change on each run (times) never gives the same bytes. When the
change is truly not visible, write `No visible change: <reason>` in the
section instead (scripts/check_pull_request.py).

`shoot` takes one ref. It starts the ref's server on a temporary data
folder, runs frontend/e2e/screenshot.mjs and stops everything again. A ref
other than HEAD gets a temporary `git worktree`; HEAD is the working tree.
`main` means where this branch left origin/main, fetched first. The build of
a ref other than HEAD is kept in <git common dir>/wizsat-screenshot-builds/<commit>
and reused by every worktree of the clone (the newest five stay, and none used
in the last hour is removed). The build of HEAD is skipped when frontend/dist is
fresh, by the check `python -m sat_web` uses. A ref with another
package-lock.json gets its own `npm ci`.

`--setup` names a JSON list of steps that run on each server before the shots
(a page that needs data), for example scripts/screenshot_setups/finished_benchmark.json:
    {"post": "/api/jobs", "body": {...}}    send a request; the job gets the next id, 1 on a fresh folder
    {"wait": 1}                              wait until job 1 is done (an error when it fails)
    {"delete": "/api/jobs/1"}                delete a job
`--script` runs a click script in place of frontend/e2e/screenshot.mjs. It gets
the same arguments (`[--dark] <url> <out-dir> <path>...`) and writes one PNG
per path, named `01-...png`, `02-...png`, in the order of the paths. Keep it
in frontend/e2e/ (copy screenshot.mjs there) so it imports the pinned Playwright.

In Git Bash, set MSYS_NO_PATHCONV=1 so a path such as `/jobs` stays as typed.

`print` reads docs/images/<issue>-<what>-before.png and `-after.png`, which
must be committed, and prints one address line and one `| Before | After |`
table per pair, each image linked by the last commit that changed it. The optional
`<what>=<path>` arguments give the address of a pair; without one the line
shows the file label.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import struct
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sat_web.__main__ import frontend_is_stale  # noqa: E402

# A build younger than this may be in use by another run: it is never pruned.
BUILD_MIN_AGE = 3600
IMAGE_LINK = "https://github.com/{repo}/blob/{sha}/docs/images/{name}?raw=true"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    if done.returncode != 0:
        raise ValueError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


def resolve_ref(repo: Path, ref: str) -> str:
    """`main` is where this branch left origin/main, so the shots differ only by this branch."""

    if ref != "main" or not _git(repo, "branch", "-r", "--list", "origin/main"):
        return ref
    return _git(repo, "merge-base", "HEAD", "origin/main")


def parse_addresses(items: list[str]) -> dict[str, str]:
    for item in items:
        if "=" not in item:
            raise ValueError(f"{item!r} is not <what>=<path>, for example solve=/")
    return dict(item.split("=", 1) for item in items)


def _github_repo(repo: Path) -> str:
    url = _git(repo, "remote", "get-url", "origin")
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    if match is None:
        raise ValueError(f"the remote 'origin' ({url}) is not a github.com address")
    return match.group(1)


def screenshots_section(repo: Path, issue: int, addresses: dict[str, str]) -> str:
    images = repo / "docs" / "images"
    prefix = f"{issue}-"
    befores = sorted(p.name[len(prefix):-len("-before.png")] for p in images.glob(f"{prefix}*-before.png"))
    afters = sorted(p.name[len(prefix):-len("-after.png")] for p in images.glob(f"{prefix}*-after.png"))
    if not befores:
        raise ValueError(f"no docs/images/{prefix}*-before.png files")
    for what in sorted(set(befores) ^ set(afters)):
        missing = f"{prefix}{what}-after.png" if what in befores else f"{prefix}{what}-before.png"
        raise ValueError(f"{missing} is missing: a pair needs both images")
    for what in sorted(set(addresses) - set(befores)):
        raise ValueError(f"{what}={addresses[what]}: no docs/images/{prefix}{what}-before.png")

    github = _github_repo(repo)

    def link(name: str, alt: str) -> str:
        path = f"docs/images/{name}"
        # The last commit that touched the file: an image taken again is linked in its new version.
        sha = _git(repo, "log", "--format=%H", "-1", "--", path)
        if not sha or _git(repo, "status", "--porcelain", "--", path):
            raise ValueError(f"{path} is not committed as it is now: commit it first, the link needs its SHA")
        if not _git(repo, "branch", "-r", "--contains", sha):
            print(f"warning: {sha[:12]} is on no remote branch yet; push it, or the image does not show", file=sys.stderr)
        return f"![{alt}]({IMAGE_LINK.format(repo=github, sha=sha, name=name)})"

    blocks = ["## Screenshots"]
    for what in befores:
        where = f"Address: `{addresses[what]}`" if what in addresses else f"Screenshot: `{what}`"
        blocks.append(
            f"{where}\n\n| Before | After |\n|---|---|\n"
            f"| {link(f'{prefix}{what}-before.png', 'before')} | {link(f'{prefix}{what}-after.png', 'after')} |\n\n"
            # A subtle change is easy to miss between two images (#562): the session fills this in.
            "Changed: <what the owner should look at>"
        )
    return "\n\n".join(blocks) + "\n"


def _link_directory(target: Path, link: Path) -> None:
    if os.name == "nt":
        # A junction needs no privilege, and no shell rewrites its arguments (`mklink /J` under Git Bash did).
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def _unlink_directory(link: Path) -> None:
    # Never rmtree a link: that could delete the real node_modules it points to.
    if os.name == "nt":
        os.rmdir(link)
    else:
        link.unlink()


@contextlib.contextmanager
def checkout(repo: Path, ref: str):
    """Yield a tree of `ref` with frontend/node_modules linked from `repo`; remove it afterwards.

    The link is made only when both have the same package-lock.json: other
    packages build another page, so that tree gets its own `npm ci` instead.
    """

    if ref == "HEAD":
        yield repo
        return
    scratch = Path(tempfile.mkdtemp(prefix="wizsat-shots-"))
    tree = scratch / "tree"
    linked = tree / "frontend" / "node_modules"
    try:
        _git(repo, "worktree", "add", "--detach", str(tree), ref)
        modules = repo / "frontend" / "node_modules"
        lock = "frontend/package-lock.json"
        same_lock = (repo / lock).is_file() and (tree / lock).is_file() and (repo / lock).read_bytes() == (tree / lock).read_bytes()
        if modules.is_dir() and same_lock:
            linked.parent.mkdir(exist_ok=True)
            _link_directory(modules, linked)
        yield tree
    finally:
        if linked.is_symlink() or (os.name == "nt" and linked.exists()):
            _unlink_directory(linked)
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=repo, capture_output=True)
        subprocess.run(["git", "worktree", "prune"], cwd=repo, capture_output=True)
        shutil.rmtree(scratch, ignore_errors=True)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


STEP_KEYS = ("post", "delete", "wait")
# The job statuses of sat_web/lifecycle.py after which a job never changes again.
FAILED_STATUSES = ("failed", "cancelled", "interrupted")


def load_setup(path: Path) -> list[dict]:
    """Read a setup file: a JSON list of {"post", "body"}, {"delete"} and {"wait"} steps."""

    steps = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(steps, list):
        raise ValueError(f"{path}: a setup file holds a list of steps")
    for step in steps:
        keys = [key for key in STEP_KEYS if isinstance(step, dict) and key in step]
        extra = set(step) - {"body", *keys} if isinstance(step, dict) else set()
        if len(keys) != 1 or extra:
            raise ValueError(f"{path}: {step!r} is not one of {{\"post\": path, \"body\": {{...}}}}, {{\"delete\": path}}, {{\"wait\": job id}}")
        kind = keys[0]
        if kind == "wait" and (not isinstance(step["wait"], int) or isinstance(step["wait"], bool)):
            raise ValueError(f"{path}: {step!r}: wait takes a job id (a number)")
        if kind != "wait" and not isinstance(step[kind], str):
            raise ValueError(f"{path}: {step!r}: {kind} takes a path such as /api/jobs")
        if "body" in step and kind != "post":
            raise ValueError(f"{path}: {step!r}: only post takes a body")
    return steps


def _call(url: str, method: str, path: str, body: object = None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            raw = reply.read()
    except urllib.error.HTTPError as exc:
        raise ValueError(f"{method} {path}: HTTP {exc.code} {exc.read().decode(errors='replace')}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ValueError(f"{method} {path}: no answer ({exc})") from None
    return json.loads(raw) if raw else None  # a reply that is not JSON raises JSONDecodeError, a ValueError


def run_setup(url: str, steps: list[dict], poll: float = 0.25, timeout: float = 180) -> None:
    for step in steps:
        if "post" in step:
            _call(url, "POST", step["post"], step.get("body"))
        elif "delete" in step:
            _call(url, "DELETE", step["delete"])
        else:
            job, deadline = step["wait"], time.monotonic() + timeout
            while (status := _call(url, "GET", f"/api/jobs/{job}")["status"]) != "done":
                if status in FAILED_STATUSES:
                    raise ValueError(f"setup: job {job} ended as {status}, not done")
                if time.monotonic() > deadline:
                    raise ValueError(f"setup: job {job} not finished after {timeout:g} s (status {status})")
                time.sleep(poll)


def build_cache(repo: Path) -> Path:
    """The builds live in the clone's shared git folder, so every worktree of the clone reuses them."""

    return (repo / _git(repo, "rev-parse", "--git-common-dir")).resolve() / "wizsat-screenshot-builds"


def cached_dist(cache: Path, key: str, build: Callable[[Path], None], keep: int = 5) -> Path:
    """The built frontend of `key` (a commit): `build(folder)` fills a folder once, later calls reuse it.

    Two runs may build the same commit at once: each builds into its own folder, and the
    second to finish drops its copy (os.replace onto an existing folder fails on Windows).
    """

    final = cache / key
    if final.is_dir():
        os.utime(final)  # a build in use stays among the newest, and young
        return final
    partial = cache / f"{key}.partial-{os.getpid()}"
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    try:
        build(partial)
        if not final.is_dir():
            try:
                os.replace(partial, final)
            except OSError:
                if not final.is_dir():  # not the other run's finished build: a real failure
                    raise
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    os.utime(final)
    young = time.time() - BUILD_MIN_AGE
    entries = sorted((p for p in cache.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    builds = [p for p in entries if ".partial-" not in p.name]
    # A partial folder older than the limit belongs to a run that crashed.
    stale = [p for p in entries if ".partial-" in p.name] + builds[keep:]
    for old in stale:
        if old.stat().st_mtime < young:
            shutil.rmtree(old, ignore_errors=True)
    return final


def png_size(path: Path) -> tuple[int, int]:
    head = Path(path).read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise ValueError(f"{path} is not a PNG file")
    return struct.unpack(">II", head[16:24])


class PairReport(NamedTuple):
    saved: list[str]
    identical: list[str]
    lines: list[str]
    removed: list[str]  # file names an earlier run saved for a pair that is identical now


def save_pairs(issue: int, whats: list[str], before_dir: Path, after_dir: Path, images: Path) -> PairReport:
    """Copy the shots into docs/images as <issue>-<what>-before.png and -after.png; leave out equal pairs.

    The shot files are numbered in the order of the paths, so the nth file belongs to the nth `what`.
    """

    befores, afters = sorted(Path(before_dir).glob("*.png")), sorted(Path(after_dir).glob("*.png"))
    if not len(whats) == len(befores) == len(afters):
        raise ValueError(f"{len(whats)} addresses gave {len(befores)} image(s) before and {len(afters)} after")
    images.mkdir(parents=True, exist_ok=True)
    report = PairReport([], [], [], [])
    for what, before, after in zip(whats, befores, afters):
        if hashlib.sha256(before.read_bytes()).digest() == hashlib.sha256(after.read_bytes()).digest():
            report.identical.append(what)
            report.lines.append(
                f"WARNING: {what}: before and after are identical (same bytes), so the pair is left out. "
                "The page shows no change, or the address is wrong."
            )
            for kind in ("before", "after"):
                stale = images / f"{issue}-{what}-{kind}.png"
                if stale.exists():
                    stale.unlink()
                    report.removed.append(stale.name)
            continue
        report.saved.append(what)
        for kind, source in (("before", before), ("after", after)):
            target = images / f"{issue}-{what}-{kind}.png"
            shutil.copyfile(source, target)
            width, height = png_size(target)
            report.lines.append(f"{target.name}: {width}x{height} px, {target.stat().st_size:,} bytes")
    return report


def commit_images(repo: Path, issue: int, names: list[str]) -> None:
    """Commit only these files of docs/images (what is staged elsewhere stays staged); skip when nothing changed."""

    # A removed file that git never knew needs no commit (and `git add` would refuse its path).
    paths = [p for p in (f"docs/images/{name}" for name in names) if (repo / p).exists() or _git(repo, "ls-files", "--", p)]
    if not paths:
        return
    # --sparse: a checkout may hide the before and after images, and a plain `git add` refuses hidden paths.
    _git(repo, "add", "-A", "--sparse", "--", *paths)
    if _git(repo, "status", "--porcelain", "--", *paths):
        _git(repo, "commit", "-q", "-m", f"#{issue}: screenshots", "--", *paths)


@contextlib.contextmanager
def server(tree: Path, data_dir: Path, dist: Path | None = None):
    """Run `python -m sat_web` of `tree` on a free port; yield (url, pid); stop it by PID.

    It serves `dist`, by default the build in the tree.
    """

    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    python = sys.executable
    command = ["-m", "sat_web", "--skip-build", "--no-browser", "--strict-port", "--port", str(port)]
    # The dist folder is set too: an inherited WIZSAT_FRONTEND_DIST would serve another build.
    env = {**os.environ, "WIZSAT_DATA_DIR": str(data_dir), "WIZSAT_FRONTEND_DIST": str(dist or tree / "frontend" / "dist")}
    base = getattr(sys, "_base_executable", python)
    if sys.platform == "win32" and base != python:
        # The python.exe of a venv only starts the real one, which outlives it for a moment and holds the
        # database. Start the real one, as multiprocessing does (popen_spawn_win32.py).
        env["__PYVENV_LAUNCHER__"] = python
        python = base
    proc = subprocess.Popen([python, *command], cwd=tree, env=env)
    try:
        deadline = time.monotonic() + 60
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"the server exited with code {proc.returncode} before it answered")
            try:
                with urllib.request.urlopen(f"{url}/api/health", timeout=2):
                    break
            except OSError:
                if time.monotonic() > deadline:
                    raise RuntimeError(f"no answer from {url}/api/health after 60 s") from None
                time.sleep(0.25)
        yield url, proc.pid
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _install(npm: str, frontend: Path) -> None:
    # The build and the screenshot script both need it, also when the build is reused.
    if not os.path.lexists(frontend / "node_modules"):
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=frontend, check=True)


def shoot(ref: str, out_dir: Path, paths: list[str], dark: bool, setup: Path | None = None, script: Path | None = None) -> None:
    out_dir = out_dir.resolve()
    steps = load_setup(setup) if setup else []  # read first: a wrong file costs no build
    npm, node = shutil.which("npm"), shutil.which("node")
    if npm is None or node is None:
        raise SystemExit("Node.js (npm and node) was not found on the PATH.")
    if ref == "main" and subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT).returncode != 0:
        print("warning: git fetch origin main failed; the before shots use the origin/main this clone has", file=sys.stderr)
    resolved = resolve_ref(ROOT, ref)
    with checkout(ROOT, resolved) as tree, tempfile.TemporaryDirectory(prefix="wizsat-data-") as data:
        frontend = tree / "frontend"
        _install(npm, frontend)
        if ref == "HEAD":
            dist = frontend / "dist"
            if frontend_is_stale():
                subprocess.run([npm, "run", "build"], cwd=frontend, check=True)
            else:
                print("HEAD: frontend/dist is fresh, build skipped")
        else:
            commit = _git(ROOT, "rev-parse", resolved)

            def build_into(target: Path) -> None:
                print(f"{ref}: building {commit[:12]}")
                subprocess.run([npm, "run", "build"], cwd=frontend, check=True)
                shutil.copytree(frontend / "dist", target, dirs_exist_ok=True)

            dist = cached_dist(build_cache(ROOT), commit, build_into)
        with server(tree, Path(data), dist) as (url, _pid):
            run_setup(url, steps)
            program = str(Path(script).resolve()) if script else "e2e/screenshot.mjs"
            command = [node, program, *(["--dark"] if dark else []), url, str(out_dir), *paths]
            subprocess.run(command, cwd=frontend, check=True)


def pair(issue: int, addresses: dict[str, str], dark: bool, setup: Path | None, script: Path | None) -> None:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="wizsat-pair-") as folder:
        before, after = Path(folder) / "before", Path(folder) / "after"
        for ref, out in (("main", before), ("HEAD", after)):
            shoot(ref, out, list(addresses.values()), dark, setup, script)
        report = save_pairs(issue, list(addresses), before, after, ROOT / "docs" / "images")
    print("\n".join(report.lines))
    commit_images(ROOT, issue, [f"{issue}-{what}-{kind}.png" for what in report.saved for kind in ("before", "after")] + report.removed)
    if not report.saved:
        raise ValueError("nothing saved. When the change is truly not visible, write `No visible change: <reason>` under `## Screenshots`.")
    print(f"\n(took {time.monotonic() - started:.0f} s)\n")
    print(screenshots_section(ROOT, issue, {what: addresses[what] for what in report.saved}), end="")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    pair_parser = commands.add_parser("pair", help="shoot main and HEAD, save and commit the images, print the section")
    shoot_parser = commands.add_parser("shoot", help="screenshot pages of a ref")
    for each in (pair_parser, shoot_parser):
        each.add_argument("--dark", action="store_true")
        each.add_argument("--setup", type=Path, help="JSON list of API steps that run before the shots")
        each.add_argument("--script", type=Path, help="a click script in place of frontend/e2e/screenshot.mjs")
    pair_parser.add_argument("issue", type=int)
    pair_parser.add_argument("addresses", nargs="+", metavar="what=path")
    shoot_parser.add_argument("ref", help="main, HEAD or any git ref")
    shoot_parser.add_argument("out_dir", type=Path)
    shoot_parser.add_argument("paths", nargs="+")
    print_parser = commands.add_parser("print", help="print the Screenshots section of a pull request")
    print_parser.add_argument("issue", type=int)
    print_parser.add_argument("addresses", nargs="*", metavar="what=path")
    args = parser.parse_args(argv[1:])

    try:
        if args.command == "pair":
            pair(args.issue, parse_addresses(args.addresses), args.dark, args.setup, args.script)
        elif args.command == "shoot":
            shoot(args.ref, args.out_dir, args.paths, args.dark, args.setup, args.script)
        else:
            print(screenshots_section(ROOT, args.issue, parse_addresses(args.addresses)), end="")
    except ValueError as exc:
        print(f"screenshots.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
