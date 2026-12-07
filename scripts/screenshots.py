"""Screenshots for a pull request: take the shots, and print the `## Screenshots` section.

    python scripts/screenshots.py shoot [--dark] <main|HEAD|ref> <out-dir> <path>...
    python scripts/screenshots.py print <issue> [<what>=<path>]...

`shoot` builds the frontend of the ref, starts its server on a temporary
data folder, runs frontend/e2e/screenshot.mjs and stops everything again. A
ref other than HEAD gets a temporary `git worktree`; HEAD is the working
tree. Take the "before" shots from `main` and the "after" shots from `HEAD`;
`main` means where this branch left origin/main, fetched first.
In Git Bash, set MSYS_NO_PATHCONV=1 so a path such as `/jobs` stays as typed.

`print` reads docs/images/<issue>-<what>-before.png and `-after.png`, which
must be committed, and prints one address line and one `| Before | After |`
table per pair, each image linked by the commit that added it. The optional
`<what>=<path>` arguments give the address of a pair; without one the line
shows the file label.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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
            f"| {link(f'{prefix}{what}-before.png', 'before')} | {link(f'{prefix}{what}-after.png', 'after')} |"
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


@contextlib.contextmanager
def server(tree: Path, data_dir: Path):
    """Run `python -m sat_web` of `tree` on a free port; yield (url, pid); stop it by PID."""

    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    command = [sys.executable, "-m", "sat_web", "--skip-build", "--no-browser", "--strict-port", "--port", str(port)]
    # The dist folder is set too: an inherited WIZSAT_FRONTEND_DIST would serve another build.
    env = {**os.environ, "WIZSAT_DATA_DIR": str(data_dir), "WIZSAT_FRONTEND_DIST": str(tree / "frontend" / "dist")}
    proc = subprocess.Popen(command, cwd=tree, env=env)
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


def shoot(ref: str, out_dir: Path, paths: list[str], dark: bool) -> None:
    out_dir = out_dir.resolve()
    npm, node = shutil.which("npm"), shutil.which("node")
    if npm is None or node is None:
        raise SystemExit("Node.js (npm and node) was not found on the PATH.")
    if ref == "main" and subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT).returncode != 0:
        print("warning: git fetch origin main failed; the before shots use the origin/main this clone has", file=sys.stderr)
    with checkout(ROOT, resolve_ref(ROOT, ref)) as tree, tempfile.TemporaryDirectory(prefix="wizsat-data-") as data:
        frontend = tree / "frontend"
        if not os.path.lexists(frontend / "node_modules"):
            subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=frontend, check=True)
        subprocess.run([npm, "run", "build"], cwd=frontend, check=True)
        with server(tree, Path(data)) as (url, _pid):
            command = [node, "e2e/screenshot.mjs", *(["--dark"] if dark else []), url, str(out_dir), *paths]
            subprocess.run(command, cwd=frontend, check=True)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    shoot_parser = commands.add_parser("shoot", help="screenshot pages of a ref")
    shoot_parser.add_argument("--dark", action="store_true")
    shoot_parser.add_argument("ref", help="main, HEAD or any git ref")
    shoot_parser.add_argument("out_dir", type=Path)
    shoot_parser.add_argument("paths", nargs="+")
    print_parser = commands.add_parser("print", help="print the Screenshots section of a pull request")
    print_parser.add_argument("issue", type=int)
    print_parser.add_argument("addresses", nargs="*", metavar="what=path")
    args = parser.parse_args(argv[1:])

    try:
        if args.command == "shoot":
            shoot(args.ref, args.out_dir, args.paths, args.dark)
        else:
            print(screenshots_section(ROOT, args.issue, parse_addresses(args.addresses)), end="")
    except ValueError as exc:
        print(f"screenshots.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
