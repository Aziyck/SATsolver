#!/usr/bin/env bash
# Setup script for Antigravity Remote Agents cloud environments
# (.agents/environment.json). Installs what the tests and linters need so a
# fresh VM can run the checks in AGENTS.md ("Before you finish").
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

# Non-interactive shells source ~/.bashrc via BASH_ENV in Remote Agents.
# Remove the default interactive-only guard so exports below take effect.
if [ -f "$HOME/.bashrc" ]; then
  sed -i '/case \$- in/,/esac/d' "$HOME/.bashrc" 2>/dev/null || true
else
  touch "$HOME/.bashrc"
fi

add_bashrc_line() {
  local line="$1"
  grep -qxF "$line" "$HOME/.bashrc" || echo "$line" >> "$HOME/.bashrc"
}

# Python: FastAPI, httpx, mypy, ruff and python-sat.
python -m pip install --quiet --disable-pip-version-check --root-user-action=ignore -r requirements-dev.txt
add_bashrc_line 'export WIZSAT_REQUIRE_API_TESTS=1'

# Frontend: install only when the manifests changed since the last run.
hashes="frontend/node_modules/.agents-setup.sha256"
if ! sha256sum --check --status "$hashes" 2>/dev/null; then
  rm -f "$hashes"
  (cd frontend && npm install --no-audit --no-fund)
  if (cd frontend && npx playwright install chromium); then
    sha256sum .agents/setup-env.sh frontend/package.json frontend/package-lock.json > "$hashes" || rm -f "$hashes"
  else
    echo "WARNING: 'npx playwright install chromium' failed; e2e tests may lack matching Chromium." >&2
    echo "Allow cdn.playwright.dev in this environment's network settings." >&2
  fi
fi

# PyPy 3.10 for the solver checks that CI runs under PyPy.
pypy_dir="$HOME/.cache/wizsat-pypy"
pypy_done="$pypy_dir/.wizsat-installed"
if [ ! -f "$pypy_done" ]; then
  if url=$(curl -fsSL --connect-timeout 10 --max-time 30 https://downloads.python.org/pypy/versions.json | python -c '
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
    echo "WARNING: PyPy install failed; PyPy checks will run only in CI." >&2
    echo "Allow downloads.python.org in this environment's network settings." >&2
  fi
fi
if [ -f "$pypy_done" ]; then
  # Expose only pypy3 (not python/python3) so CPython is never shadowed (#574).
  pypy_link="$HOME/.cache/wizsat-pypy-bin"
  mkdir -p "$pypy_link"
  ln -sfn "$pypy_dir/bin/pypy3" "$pypy_link/pypy3"
  add_bashrc_line "export PATH=\"\$PATH:$pypy_link\""
fi
