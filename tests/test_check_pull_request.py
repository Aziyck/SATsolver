"""The rules of .github/workflows/pr-check.yml (scripts/check_pull_request.py).

A pull request that changes what a user sees needs before and after
screenshots, its title must carry the issue's ID, and a closing word
before an issue reference is allowed only at the start of a `Fixes #N` line,
in the body and in the commit messages.
"""

import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_pull_request.py"


def load():
    spec = importlib.util.spec_from_file_location("check_pull_request", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load().check

IMAGES = "| Before | After |\n|---|---|\n| ![b](https://x/b.png?raw=true) | ![a](https://x/a.png?raw=true) |"
WITH_SHOTS = f"Fixes #5\n\nText.\n\n## Screenshots\n\n/solve\n\n{IMAGES}\n\n## Evidence\n\nOk.\n"
WITHOUT_SHOTS = "Fixes #5\n\nText.\n\n## Evidence\n\nOk.\n"
TITLES = {5: "A4. Something", 6: "Plain title", 272: "PLP-3. Another", 7: "MEM-4. Memory"}


def run(title="#6: fix", body=WITHOUT_SHOTS, files=(), commits=""):
    return check(title, body, list(files), TITLES.__getitem__, commits)


class ScreenshotRuleTests(unittest.TestCase):
    def test_a_tsx_change_without_the_section_fails(self):
        problems = run("A4 (#5): x", WITHOUT_SHOTS, ["frontend/src/pages/Solve.tsx"])
        self.assertEqual(len(problems), 1)
        self.assertIn("## Screenshots", problems[0])

    def test_a_tsx_change_with_the_section_passes(self):
        self.assertEqual(run("A4 (#5): x", WITH_SHOTS, ["frontend/src/pages/Solve.tsx"]), [])

    def test_a_css_change_needs_the_section(self):
        self.assertTrue(run("A4 (#5): x", WITHOUT_SHOTS, ["frontend/src/theme.css"]))

    def test_any_file_under_processes_needs_the_section(self):
        # The narration text is in .ts files.
        self.assertTrue(run("A4 (#5): x", WITHOUT_SHOTS, ["frontend/src/processes/scenarios.ts"]))

    def test_plain_ts_logic_passes_without_the_section(self):
        files = ["frontend/src/lib/params.ts", "frontend/src/api/client.ts"]
        self.assertEqual(run("A4 (#5): x", WITHOUT_SHOTS, files), [])

    def test_test_files_and_other_folders_pass_without_the_section(self):
        files = [
            "frontend/src/pages/Solve.test.tsx",
            "frontend/src/processes/catalogue.test.ts",
            "frontend/src/test/render.tsx",
            "frontend/e2e/solve.spec.ts",
            "docs/guide/user-guide.md",
        ]
        self.assertEqual(run("A4 (#5): x", WITHOUT_SHOTS, files), [])

    def test_known_gaps_do_not_replace_the_section(self):
        body = WITHOUT_SHOTS + "\n## Known gaps\n\nOnly text changed, so no screenshots.\n"
        self.assertTrue(run("A4 (#5): x", body, ["frontend/src/components/Hint.tsx"]))

    def test_the_section_needs_both_images(self):
        only_after = "Fixes #5\n\n## Screenshots\n\n| Before | After |\n|---|---|\n| - | ![a](https://x/a.png) |\n"
        self.assertTrue(run("A4 (#5): x", only_after, ["frontend/src/pages/Solve.tsx"]))

    def test_the_words_without_images_fail(self):
        words = "Fixes #5\n\n## Screenshots\n\nBefore and after look the same.\n"
        self.assertTrue(run("A4 (#5): x", words, ["frontend/src/pages/Solve.tsx"]))

    def test_images_in_another_section_do_not_count(self):
        body = f"Fixes #5\n\n## Screenshots\n\nSoon.\n\n## Evidence\n\n{IMAGES}\n"
        self.assertTrue(run("A4 (#5): x", body, ["frontend/src/pages/Solve.tsx"]))

    def test_html_images_count(self):
        body = (
            "Fixes #5\n\n## Screenshots\n\nBefore:\n<img src='https://x/b.png'>\n\n"
            "After:\n<img src='https://x/a.png'>\n"
        )
        self.assertEqual(run("A4 (#5): x", body, ["frontend/src/pages/Solve.tsx"]), [])

    def test_windows_line_endings(self):
        self.assertEqual(run("A4 (#5): x", WITH_SHOTS.replace("\n", "\r\n"), ["frontend/src/pages/Solve.tsx"]), [])

    def test_a_heading_with_more_text_counts(self):
        body = WITH_SHOTS.replace("## Screenshots", "## Screenshots (dark scheme)")
        self.assertEqual(run("A4 (#5): x", body, ["frontend/src/pages/Solve.tsx"]), [])

    def test_an_empty_body(self):
        self.assertTrue(run("A4 (#5): x", None, ["frontend/src/pages/Solve.tsx"]))


class NoVisibleChangeTests(unittest.TestCase):
    """`No visible change: <reason>` in the section stands in for the images (#368)."""

    FILES = ["frontend/src/pages/Solve.tsx"]

    def body(self, section: str) -> str:
        return f"Fixes #6\n\n## Screenshots\n\n{section}\n\n## Evidence\n\nOk.\n"

    def test_a_reason_replaces_the_images(self):
        body = self.body("No visible change: only a comment changed in Solve.tsx.")
        self.assertEqual(run("#6: x", body, self.FILES), [])

    def test_an_empty_reason_fails(self):
        for section in ("No visible change:", "No visible change:   ", "No visible change", "No visible change -", "No visible change: <reason>"):
            self.assertTrue(run("#6: x", self.body(section), self.FILES), section)

    def test_the_reason_must_be_in_the_screenshots_section(self):
        body = "Fixes #6\n\nNo visible change: x.\n\n## Screenshots\n\nSoon.\n"
        self.assertTrue(run("#6: x", body, self.FILES))
        elsewhere = "Fixes #6\n\n## Screenshots\n\nSoon.\n\n## Evidence\n\nNo visible change: x.\n"
        self.assertTrue(run("#6: x", elsewhere, self.FILES))

    def test_the_words_inside_a_sentence_do_not_count(self):
        body = self.body("I saw No visible change: nothing.")
        self.assertTrue(run("#6: x", body, self.FILES))

    def test_case_and_list_marker_do_not_matter(self):
        self.assertEqual(run("#6: x", self.body("- no visible change: text only"), self.FILES), [])

    def test_the_reason_is_read_from_the_body(self):
        reason = load().no_visible_change_reason
        self.assertEqual(reason("\nNo visible change:  only a comment. \n"), "only a comment.")
        self.assertIsNone(reason("No visible change:  \n"))
        self.assertIsNone(reason("Before and after look the same."))


class TitleRuleTests(unittest.TestCase):
    def test_an_id_issue_needs_the_id_in_the_title(self):
        problems = run("#272: x", "Fixes #272\n")
        self.assertEqual(len(problems), 1)
        self.assertIn("PLP-3 (#272):", problems[0])

    def test_the_id_form_passes(self):
        self.assertEqual(run("PLP-3 (#272): x", "Fixes #272\n"), [])
        self.assertEqual(run("A4 (#5): x", WITHOUT_SHOTS), [])

    def test_a_wrong_id_or_issue_number_fails(self):
        self.assertTrue(run("PLP-4 (#272): x", "Fixes #272\n"))
        self.assertTrue(run("PLP-3 (#273): x", "Fixes #272\n"))
        self.assertTrue(run("PLP-3: x", "Fixes #272\n"))

    def test_the_first_fixes_line_names_the_issue(self):
        body = "Fixes #7\nFixes #272\n"
        self.assertEqual(run("MEM-4 (#7): x", body), [])
        self.assertTrue(run("PLP-3 (#272): x", body))

    def test_an_issue_without_an_id_is_not_checked(self):
        self.assertEqual(run("whatever", "Fixes #6\n"), [])

    def test_no_fixes_line_is_not_checked(self):
        self.assertEqual(run("whatever", "Just text.\n"), [])

    def test_an_unreadable_issue_is_reported(self):
        module = load()
        failed = subprocess.CompletedProcess([], 1, "", "HTTP 404: Not Found")
        with mock.patch.object(module.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(module.IssueLookupError, "#99999.*HTTP 404"):
                module.gh_issue_title(99999)

    def test_both_rules_report_together(self):
        problems = run("#5: x", WITHOUT_SHOTS, ["frontend/src/pages/Solve.tsx"])
        self.assertEqual(len(problems), 2)


class ClosingWordTests(unittest.TestCase):
    """GitHub closes an issue when a closing word precedes `#N`, an
    `owner/repo#N` reference or an issue URL, also inside a sentence and with
    a colon (#966, #975). Only a line that starts with `Fixes #N` is allowed."""

    def test_a_to_fix_line_fails_and_names_the_line(self):
        body = "Fixes #6\n\n## Known gaps\n\n- To fix: #891 builds the table\n"
        problems = run("#6: x", body)
        self.assertEqual(len(problems), 1)
        self.assertIn("To fix: #891 builds the table", problems[0])

    def test_a_closing_word_inside_a_sentence_fails(self):
        body = "Fixes #6\n\nThis fixes #5 when the pull request merges.\n"
        self.assertTrue(run("#6: x", body))

    def test_every_closing_word_form_fails(self):
        for word in ("close", "closes", "closed", "fix", "fixes", "fixed", "resolve", "resolves", "resolved"):
            for separator in (" #5", ": #5", ":#5"):
                body = f"Fixes #6\n\nPlease {word}{separator} later.\n"
                self.assertTrue(run("#6: x", body), f"{word}{separator}")

    def test_fixes_lines_at_the_start_of_a_line_pass(self):
        self.assertEqual(run("#6: x", "Fixes #6\nFixes #5\n"), [])
        self.assertEqual(run("#6: x", "Fixes #6\n  fixes #5\n"), [])

    def test_a_second_closing_word_on_a_fixes_line_fails(self):
        self.assertTrue(run("#6: x", "Fixes #6 and fixes #5\n"))

    def test_a_closing_word_before_an_owner_repo_reference_fails(self):
        body = "Fixes #6\n\n## Known gaps\n\n- To fix: Aziyck/SATsolver#891 builds the table\n"
        problems = run("#6: x", body)
        self.assertEqual(len(problems), 1)
        self.assertIn("To fix: Aziyck/SATsolver#891 builds the table", problems[0])

    def test_a_closing_word_before_an_issue_url_fails(self):
        body = "Fixes #6\n\ncloses https://github.com/Aziyck/SATsolver/issues/891\n"
        problems = run("#6: x", body)
        self.assertEqual(len(problems), 1)
        self.assertIn("closes https://github.com/Aziyck/SATsolver/issues/891", problems[0])

    def test_a_reference_without_a_closing_word_passes(self):
        body = "Fixes #6\n\nSee Aziyck/SATsolver#891 or https://github.com/Aziyck/SATsolver/issues/891 for context.\n"
        self.assertEqual(run("#6: x", body), [])


class CommitMessageTests(unittest.TestCase):
    """GitHub also closes an issue from a closing word in a commit message
    that reaches the default branch (#967)."""

    def test_a_commit_message_line_fails_and_names_the_line(self):
        problems = run("#6: x", "Fixes #6\n", commits="To fix: #891 builds the table\n")
        self.assertEqual(len(problems), 1)
        self.assertIn("To fix: #891 builds the table", problems[0])
        self.assertIn("commit message", problems[0])

    def test_a_closing_word_inside_a_commit_sentence_fails(self):
        self.assertTrue(run("#6: x", "Fixes #6\n", commits="This fixes #5 when merged.\n"))

    def test_commit_fixes_lines_pass(self):
        self.assertEqual(run("#6: x", "Fixes #6\n", commits="Fixes #6\nFixes #5\n"), [])

    def test_a_body_without_commit_messages_is_unchanged(self):
        self.assertEqual(run("#6: x", "Fixes #6\nFixes #5\n"), [])

    def test_a_commit_message_with_an_owner_repo_reference_fails(self):
        problems = run("#6: x", "Fixes #6\n", commits="To fix: Aziyck/SATsolver#891 builds the table\n")
        self.assertEqual(len(problems), 1)
        self.assertIn("To fix: Aziyck/SATsolver#891 builds the table", problems[0])
        self.assertIn("commit message", problems[0])

    def test_a_commit_message_with_an_issue_url_fails(self):
        problems = run("#6: x", "Fixes #6\n", commits="closes https://github.com/Aziyck/SATsolver/issues/891\n")
        self.assertEqual(len(problems), 1)
        self.assertIn("closes https://github.com/Aziyck/SATsolver/issues/891", problems[0])
        self.assertIn("commit message", problems[0])


if __name__ == "__main__":
    unittest.main()
