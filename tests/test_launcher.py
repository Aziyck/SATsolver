"""The launcher's stale-build check (sat_web/__main__.py)."""

from __future__ import annotations

import fnmatch
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sat_web.__main__ as launcher


class FrontendIsStaleTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        self.frontend = root / "frontend"
        self.dist_index = self.frontend / "dist" / "index.html"
        for name, value in (("ROOT", root), ("FRONTEND", self.frontend), ("DIST_INDEX", self.dist_index)):
            patcher = mock.patch.object(launcher, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sources = {
            "src": self.frontend / "src" / "main.tsx",
            "processes": self.frontend / "processes" / "index.html",
            # The config files `vite build` reads (#197 found postcss.config.cjs missing).
            "postcss.config.cjs": self.frontend / "postcss.config.cjs",
        }
        for path in self.sources.values():
            self.write(path, 1_000)
        self.write(self.dist_index, 2_000)

    def write(self, path: Path, mtime: float) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        os.utime(path, (mtime, mtime))

    def test_a_build_newer_than_every_source_is_fresh(self):
        self.assertFalse(launcher.frontend_is_stale())

    def test_no_build_is_stale(self):
        self.dist_index.unlink()
        self.assertTrue(launcher.frontend_is_stale())

    def test_an_edited_entry_page_makes_the_build_stale(self):
        # Each Vite entry (vite.config.ts rollupOptions.input) is a source; #194 found processes/ missing.
        for name, path in self.sources.items():
            with self.subTest(name):
                os.utime(path, (3_000, 3_000))
                try:
                    self.assertTrue(launcher.frontend_is_stale())
                finally:
                    # A failed subtest must not leave a newer file for the next one.
                    os.utime(path, (1_000, 1_000))


# Top-level entries of frontend/ that `vite build` does not read: dependencies, its own output,
# the e2e suite, and files the .gitignore names (test reports, tsc's build info).
NOT_BUILD_INPUTS = (
    "node_modules", "dist", "e2e", "playwright.config.ts", "eslint.config.js", "AGENTS.md", "CLAUDE.md",
    "test-results", "playwright-report", "*.tsbuildinfo",
)


def unlisted_entries(names) -> list[str]:
    return sorted(
        name for name in names
        if name not in launcher.SOURCE_PATHS and not any(fnmatch.fnmatch(name, p) for p in NOT_BUILD_INPUTS)
    )


class SourcePathsCoverFrontendTests(unittest.TestCase):
    """SOURCE_PATHS is hand-kept; #194 (processes/) and #197 (postcss.config.cjs) each missed it."""

    def test_every_top_level_entry_of_frontend_is_a_source_or_named_as_not_one(self):
        names = [entry.name for entry in (Path(launcher.__file__).resolve().parents[1] / "frontend").iterdir()]
        missing = unlisted_entries(names)
        self.assertEqual(
            missing, [],
            f"frontend/ entries {missing} are in neither SOURCE_PATHS (sat_web/__main__.py: inputs of "
            f"`vite build`, so a change rebuilds) nor NOT_BUILD_INPUTS (tests/test_launcher.py: not read "
            f"by the build). Add each to the list it belongs to.",
        )

    def test_a_new_unlisted_entry_is_reported_and_known_ones_are_not(self):
        self.assertEqual(unlisted_entries(["src", "node_modules", "app.tsbuildinfo", "tailwind.config.js"]), ["tailwind.config.js"])


if __name__ == "__main__":
    unittest.main()
