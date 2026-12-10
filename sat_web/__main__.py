"""
Start WizSAT in the browser.

    python -m sat_web              build the web UI if needed, start the server, open the browser
    python -m sat_web --no-browser
    python -m sat_web --port 8080
    python -m sat_web --build      force a rebuild of the web UI first
    python -m sat_web --dev        auto-reload the Python server (run `npm run dev` in frontend/ for the UI)
    python -m sat_web --strict-port   fail instead of moving to the next free port

The server only listens on 127.0.0.1 (this machine) unless --host is given.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

from sat_web.config import Settings


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
DIST_INDEX = FRONTEND / "dist" / "index.html"
# Every input of `vite build` belongs here: the entry pages (rollupOptions.input in vite.config.ts:
# index.html and processes/) and the config files it reads.
SOURCE_PATHS = (
    "src", "public", "index.html", "processes", "package.json", "package-lock.json",
    "vite.config.ts", "tsconfig.json", "postcss.config.cjs",
)


def _newest_mtime(paths) -> float:
    newest = 0.0
    for path in paths:
        if path.is_file():
            newest = max(newest, path.stat().st_mtime)
        elif path.is_dir():
            for child in path.rglob("*"):
                if child.is_file():
                    newest = max(newest, child.stat().st_mtime)
    return newest


def frontend_is_stale() -> bool:
    if not DIST_INDEX.is_file():
        return True
    sources = [FRONTEND / name for name in SOURCE_PATHS] + [ROOT / "docs" / "algorithms"]
    return _newest_mtime(sources) > DIST_INDEX.stat().st_mtime


def build_frontend() -> bool:
    npm = shutil.which("npm")
    if npm is None:
        print(
            "\n[wizsat] Node.js was not found, so the web interface cannot be built.\n"
            "         Install Node.js 20 or newer from https://nodejs.org and run this command again.\n"
            "         The server will still start, but the page will ask you to build the UI.\n"
        )
        return False
    node_modules = FRONTEND / "node_modules"
    lock = FRONTEND / "package-lock.json"
    needs_install = not node_modules.is_dir() or (lock.is_file() and lock.stat().st_mtime > node_modules.stat().st_mtime)
    try:
        if needs_install:
            print("[wizsat] Installing web UI dependencies (first run only, this can take a minute)...")
            subprocess.run([npm, "ci" if lock.is_file() else "install", "--no-audit", "--no-fund"], cwd=FRONTEND, check=True)
            node_modules.touch()
        print("[wizsat] Building the web UI...")
        subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
        return True
    except subprocess.CalledProcessError as exc:
        print(f"\n[wizsat] Building the web UI failed ({exc}). See the npm output above.\n")
        return False


def wizsat_answers(host: str, port: int, data_dir: Path) -> bool:
    """True when the server on the port answers /api/health as a WizSAT on data_dir does."""

    # A server on every interface is reached through this machine's own address.
    host = {"": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    url = f"http://[{host}]:{port}/api/health" if ":" in host else f"http://{host}:{port}/api/health"
    # No proxy: a proxy from the environment would answer for a port on another machine.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=0.5) as response:
            body = json.loads(response.read())
    except (OSError, ValueError):
        return False
    # A WizSAT on another data folder (a test run, a second project) is not this one.
    return isinstance(body, dict) and body.get("ok") is True and body.get("data_dir") == str(data_dir.resolve())


def pick_port(host: str, port: int, data_dir: Path, attempts: int = 20) -> tuple[int, bool]:
    """The port to start on, and whether a WizSAT on data_dir already runs there.

    A second server on the same database would mark the first one's running
    jobs as interrupted (audit item A8), so a busy port where WizSAT answers
    stops the search.
    """

    for candidate in range(port, min(port + attempts, 65536)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if os.name != "nt":
                # uvicorn binds with SO_REUSEADDR, so a port that only has
                # TIME_WAIT connections left from a previous run is free for it.
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, candidate))
            except OSError:
                pass
            else:
                return candidate, False
        if wizsat_answers(host, candidate, data_dir):
            return candidate, True
    if attempts == 1:
        raise SystemExit(f"[wizsat] Port {port} is already in use. Stop the other server or pass --port.")
    raise SystemExit(f"[wizsat] No free port between {port} and {port + attempts - 1}.")


def allow_host(host: str) -> None:
    """Make the app answer for the --host name too (sat_web.config reads the variable)."""

    # uvicorn creates the app itself, with --dev in a child process, so the
    # environment is the one channel that reaches it. "Every interface" is
    # not a name anyone addresses the server by.
    if host not in ("", "0.0.0.0", "::"):
        os.environ["WIZSAT_ALLOWED_HOSTS"] = f"{os.environ.get('WIZSAT_ALLOWED_HOSTS', '')},{host}"


def main(argv: list[str] | None = None) -> None:
    if sys.version_info < (3, 10):
        raise SystemExit("WizSAT needs Python 3.10 or newer.")

    parser = argparse.ArgumentParser(prog="python -m sat_web", description="Start the WizSAT web app.")
    parser.add_argument("--host", default="127.0.0.1", help="interface to listen on (default: 127.0.0.1, this machine only)")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000, or the next free one)")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    parser.add_argument("--build", action="store_true", help="rebuild the web UI before starting")
    parser.add_argument("--skip-build", action="store_true", help="never build the web UI")
    parser.add_argument("--dev", action="store_true", help="auto-reload the server when Python files change (implies --strict-port)")
    parser.add_argument("--strict-port", action="store_true", help="exit if the port is busy instead of trying the next one")
    args = parser.parse_args(argv)

    try:
        import uvicorn
    except ImportError:
        raise SystemExit("[wizsat] Missing dependencies. Run: python -m pip install -r requirements.txt") from None

    if not args.skip_build and (args.build or frontend_is_stale()):
        build_frontend()

    allow_host(args.host)
    try:
        settings = Settings()
    except ValueError as exc:
        raise SystemExit(f"[wizsat] {exc}") from None

    # The Vite dev server proxies to a fixed port, so --dev never moves.
    strict = args.strict_port or args.dev
    port, running = pick_port(args.host, args.port, settings.data_dir, attempts=1 if strict else 20)
    shown_host = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    url = f"http://{shown_host}:{port}"
    if running:
        if strict:
            # The caller wants its own server on this port (a test run, --dev), not the running one.
            raise SystemExit(f"[wizsat] WizSAT already runs at {url}. Stop it first.")
        print(f"\n[wizsat] WizSAT already runs at {url}. Use that one, or stop it first.\n")
        if not args.no_browser:
            webbrowser.open(url)
        return
    print(f"\n[wizsat] WizSAT is starting at {url}  (press Ctrl+C to stop)\n")
    if args.host in ("", "0.0.0.0", "::"):
        print(
            "[wizsat] Listening on every interface. Other machines are answered only under the names\n"
            "         listed in WIZSAT_ALLOWED_HOSTS (comma-separated, for example 192.168.1.20,my-pc).\n"
        )
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()

    try:
        uvicorn.run(
            "sat_web.api:create_app",
            factory=True,
            host=args.host,
            port=port,
            reload=args.dev,
            reload_dirs=[str(ROOT / name) for name in ("sat_web", "sat_core", "problems", "solvers")] if args.dev else None,
            log_level="warning",
        )
    except KeyboardInterrupt:
        # Some Uvicorn versions re-raise SIGINT after the lifespan has shut down.
        pass
    print("[wizsat] Stopped.")


if __name__ == "__main__":
    main()
