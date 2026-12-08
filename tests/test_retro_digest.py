"""The retro digest lists only what a person typed and the failed tool calls (#371)."""

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "retro_digest", ROOT / ".claude" / "skills" / "retro" / "digest.py"
)
retro_digest = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retro_digest)


def user(content):
    return json.dumps({"type": "user", "message": {"content": content}})


def tool_call(call_id, name):
    block = {"type": "tool_use", "id": call_id, "name": name}
    return json.dumps({"type": "assistant", "message": {"content": [block]}})


def tool_result(call_id, text, is_error):
    block = {"type": "tool_result", "tool_use_id": call_id, "content": text, "is_error": is_error}
    return json.dumps({"type": "user", "message": {"content": [block]}})


AUTOMATED = (
    "Stop hook feedback:\n[check.sh]: tests are red",
    "Base directory for this skill: /repo/.claude/skills/do-item\n\nWork one item",
    "Another Claude session sent a message: the review is done",
    "<task-notification><task-id>b1</task-id><status>completed</status></task-notification>",
    "[Request interrupted by user]",
    "[Request interrupted by user for tool use]",
    "  \n[Request interrupted by user]",
)


class DigestTests(unittest.TestCase):
    def rows(self, lines):
        return list(retro_digest.digest(lines, 300))

    def test_automated_messages_are_left_out(self):
        for text in AUTOMATED:
            self.assertEqual(self.rows([user(text)]), [], text)
            self.assertEqual(self.rows([user([{"type": "text", "text": text}])]), [], text)

    def test_a_typed_message_stays_also_when_it_names_a_marker(self):
        lines = [
            user("fix the retro"),
            user([{"type": "text", "text": "why did Stop hook feedback show up as mine?"}]),
        ]
        self.assertEqual(
            self.rows(lines),
            [
                "    1 OWNER: fix the retro",
                "    2 OWNER: why did Stop hook feedback show up as mine?",
            ],
        )

    def test_a_failed_tool_call_stays_and_a_passed_one_does_not(self):
        lines = [
            tool_call("t1", "Bash"),
            tool_result("t1", "exit 1", True),
            tool_call("t2", "Read"),
            tool_result("t2", "fine", False),
        ]
        self.assertEqual(self.rows(lines), ["    2 FAIL Bash: exit 1"])

    def test_a_mixed_transcript_keeps_only_the_typed_message_and_the_failure(self):
        lines = [
            user("go"),
            user(AUTOMATED[1]),
            tool_call("t1", "Bash"),
            tool_result("t1", "boom", True),
            user(AUTOMATED[0]),
            user(AUTOMATED[4]),
        ]
        self.assertEqual(self.rows(lines), ["    1 OWNER: go", "    4 FAIL Bash: boom"])


if __name__ == "__main__":
    unittest.main()
