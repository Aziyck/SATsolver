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
import os
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from sat_web.config import Settings
from sat_web.data_lock import running_server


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


def free_port(host: str, port: int, attempts: int = 20) -> int:
    """The first free port from port on."""

    # The family uvicorn binds with: IPv6 for a host with a colon ("::1", "::"), else IPv4 (#444).
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    for candidate in range(port, min(port + attempts, 65536)):
        try:
            probe = socket.socket(family, socket.SOCK_STREAM)
        except OSError as exc:
            # A machine without IPv6 has no socket for "::1"; no other port would help.
            raise SystemExit(f"[wizsat] Cannot listen on {host}: {exc}") from None
        with probe:
            if os.name != "nt":
                # uvicorn binds with SO_REUSEADDR, so a port that only has
                # TIME_WAIT connections left from a previous run is free for it.
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, candidate))
            except OSError:
                continue
            return candidate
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


def port_number(text: str) -> int:
    """An argparse type: a TCP port a server can listen on."""

    try:
        port = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"{port} is not a port: use a number from 1 to 65535")
    return port


def shown_host(host: str) -> str:
    """The host as the address of the server shows it: a loopback name for this machine or every interface."""

    if host in ("", "127.0.0.1", "0.0.0.0"):
        return "localhost"
    if host == "::":
        # asyncio listens on "::" for IPv6 only, and localhost may resolve to 127.0.0.1.
        return "[::1]"
    # A URL writes an IPv6 address in brackets: http://[::1]:8000 (#444).
    return f"[{host}]" if ":" in host else host


def main(argv: list[str] | None = None) -> None:
    if sys.version_info < (3, 10):
        raise SystemExit("WizSAT needs Python 3.10 or newer.")

    parser = argparse.ArgumentParser(prog="python -m sat_web", description="Start the WizSAT web app.")
    parser.add_argument("--host", default="127.0.0.1", help="interface to listen on (default: 127.0.0.1, this machine only)")
    parser.add_argument("--port", type=port_number, default=8000, help="port to listen on (default: 8000, or the next free one)")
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

    allow_host(args.host)
    try:
        settings = Settings()
    except ValueError as exc:
        raise SystemExit(f"[wizsat] {exc}") from None

    # The Vite dev server proxies to a fixed port, so --dev never moves.
    strict = args.strict_port or args.dev
    # Before the build: Vite empties frontend/dist, which a running server serves (#443).
    running = running_server(settings.data_dir)
    if running is not None:
        where = f"at {running}" if running else f"on the data folder {settings.data_dir}"
        if strict:
            # The caller wants its own server (a test run, --dev), not the running one.
            raise SystemExit(f"[wizsat] WizSAT already runs {where}. Stop it first.")
        print(f"\n[wizsat] WizSAT already runs {where}. Use that one, or stop it first.\n")
        # Anyone who can write the data folder can write the file: open only a web address.
        if running.startswith(("http://", "https://")) and not args.no_browser:
            webbrowser.open(running)
        return

    if not args.skip_build and (args.build or frontend_is_stale()):
        build_frontend()

    port = free_port(args.host, args.port, attempts=1 if strict else 20)
    url = f"http://{shown_host(args.host)}:{port}"
    # The server publishes it in the lock of its data folder, for a second start (#498).
    os.environ["WIZSAT_ADDRESS"] = url
    print(f"\n[wizsat] WizSAT is starting at {url}  (press Ctrl+C to stop)\n")
    if args.host in ("", "0.0.0.0", "::"):
        print(
            "[wizsat] Listening on every interface. Other machines are answered only under the names\n"
            "         listed in WIZSAT_ALLOWED_HOSTS (comma-separated, for example 192.168.1.20,my-pc).\n"
        )
    browser = threading.Timer(1.5, webbrowser.open, [url])
    if not args.no_browser:
        browser.start()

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
    finally:
        # A server that could not start has no page to open (#750).
        browser.cancel()
    print("[wizsat] Stopped.")


if __name__ == "__main__":
    main()
