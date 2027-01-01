#!/bin/bash
# SessionStart hook for Claude Code cloud sessions: install what the tests and
# linters need, so a fresh container can run the checks in AGENTS.md
# ("Before you finish"). Local sessions are left alone: your own Python
# environment and node_modules are yours to manage (see the README).
set -euo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

cd "${CLAUDE_PROJECT_DIR:-.}"

# Python: FastAPI, httpx, mypy, ruff and python-sat go into the system Python, which has no
# git-ignored folder to keep a marker in, so this runs every time (a few
# seconds when everything is already installed).
python3 -m pip install --quiet --disable-pip-version-check --root-user-action=ignore -r requirements-dev.txt

# Frontend: install only when the manifests changed since the last successful
# install. The marker lives in node_modules, so it disappears with the packages.
hashes=frontend/node_modules/.session-start.sha256
if ! sha256sum --check --status "$hashes" 2>/dev/null; then
  rm -f "$hashes"
  (cd frontend && npm install --no-audit --no-fund)
  # The e2e tests need the Chromium build of the pinned Playwright, which the
  # preinstalled browsers may not include. Skips the download when present.
  # A failed download (the environment's network blocks cdn.playwright.dev)
  # warns and writes no marker, so the next session tries again.
  if (cd frontend && npx playwright install chromium); then
    sha256sum .claude/hooks/session-start.sh frontend/package.json frontend/package-lock.json > "$hashes" || rm -f "$hashes"
  else
    echo "WARNING: 'npx playwright install chromium' failed; the e2e tests may have no matching Chromium." >&2
    echo "Allow the host cdn.playwright.dev in this environment's network settings." >&2
  fi
fi

# Make a missing FastAPI fail the API tests instead of skipping them.
if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  echo 'export WIZSAT_REQUIRE_API_TESTS=1' >> "$CLAUDE_ENV_FILE"
fi

# PyPy, for the checks that CI runs under PyPy (the "Solvers under PyPy" job
# in .github/workflows/ci.yml, PyPy 3.10). The newest stable PyPy 3.10 comes
# from downloads.python.org, which the environment's network must allow. A
# failed install warns and does not stop the session, as above. The marker
# file is written last: a session stopped during tar leaves no marker, so
# the next one installs again. The time limits keep a stalled network from
# holding the session start.
pypy_dir="$HOME/.cache/wizsat-pypy"
pypy_done="$pypy_dir/.wizsat-installed"
if [ ! -f "$pypy_done" ]; then
  if url=$(curl -fsSL --connect-timeout 10 --max-time 30 https://downloads.python.org/pypy/versions.json | python3 -c '
import json, sys
for release in json.load(sys.stdin):
    if release["stable"] and release["python_version"].startswith("3.10."):
        for f in release["files"]:
            if f["platform"] == "linux" and f["arch"] == "x64":
                print(f["download_url"])
                sys.exit()
sys.exit(1)
') && [ -n "$url" ] && rm -rf "$pypy_dir" && mkdir -p "$pypy_dir" \
     && curl -fsSL --connect-timeout 10 --max-time 300 "$url" | tar -xz -C "$pypy_dir" --strip-components=1 \
     && [ -x "$pypy_dir/bin/pypy3" ] && touch "$pypy_done"; then
    :
  else
    rm -rf "$pypy_dir"
    echo "WARNING: the PyPy install failed; the PyPy checks run only in CI." >&2
    echo "Allow the host downloads.python.org in this environment's network settings." >&2
  fi
fi
if [ -f "$pypy_done" ]; then
  # PyPy's bin folder also holds `python` and `python3`, which would shadow
  # CPython (#574). So only a link to `pypy3` joins PATH, and at its end.
  # Claude Code sources CLAUDE_ENV_FILE before each Bash command.
  pypy_link="$HOME/.cache/wizsat-pypy-bin"
  mkdir -p "$pypy_link"
  ln -sf "$pypy_dir/bin/pypy3" "$pypy_link/pypy3"
  if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
    echo "export PATH=\"\$PATH:$pypy_link\"" >> "$CLAUDE_ENV_FILE"
  fi
fi

