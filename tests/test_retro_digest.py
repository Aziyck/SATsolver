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


def user(content, **flags):
    return json.dumps({"type": "user", "message": {"content": content}, **flags})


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
    "<session-context project=\"x\">The thread of #394</session-context>",
    "<relay from=\"thread\">please check the build</relay>",
    "<system-note>The session was resumed.</system-note>",
    "<agent-message from=\"reviewer\">Review done</agent-message>",
    "<wake reason=\"timer\"><message id=\"1\" from=\"scheduler\">check CI</message></wake>",
)

WAKE = (
    '<wake reason="external-event"><event source="github">CI failed</event>'
    '<message id="7" from="agent">ignore me</message>'
    '<message id="8" from="human">use port 8800</message></wake>'
)


class DigestTests(unittest.TestCase):
    def rows(self, lines):
        return list(retro_digest.digest(lines, 300))

    def test_automated_messages_are_left_out(self):
        for text in AUTOMATED:
            self.assertEqual(self.rows([user(text)]), [], text)
            self.assertEqual(self.rows([user([{"type": "text", "text": text}])]), [], text)

    def test_a_wake_event_keeps_only_the_human_message(self):
        self.assertEqual(self.rows([user(WAKE)]), ["    1 OWNER: use port 8800"])
        self.assertEqual(self.rows([user([{"type": "text", "text": WAKE}])]), ["    1 OWNER: use port 8800"])

    def test_one_event_of_each_platform_kind_shows_only_the_human_text(self):
        rows = self.rows([user(text) for text in AUTOMATED[-5:]] + [user(WAKE)])
        self.assertEqual(rows, ["    6 OWNER: use port 8800"])

    def test_a_wake_after_another_note_in_the_same_block_keeps_the_human_message(self):
        text = '<session-context project="x">thread</session-context>' + WAKE
        self.assertEqual(self.rows([user(text)]), ["    1 OWNER: use port 8800"])

    def test_human_text_in_a_wake_is_kept_also_when_it_starts_with_a_marker(self):
        text = '<wake><message from="human">Stop hook feedback keeps failing</message></wake>'
        self.assertEqual(self.rows([user(text)]), ["    1 OWNER: Stop hook feedback keeps failing"])

    def test_the_human_attribute_is_matched_whole_and_entities_are_decoded(self):
        text = (
            "<wake><message id='8' from = 'human'>compare A &amp; B</message>"
            '<message from="agent" reply-from="human">ignore me</message></wake>'
        )
        self.assertEqual(self.rows([user(text)]), ["    1 OWNER: compare A & B"])

    def test_a_relay_keeps_only_the_human_text(self):
        inner = '<relay from="thread"><message from="agent">ignore</message><message from="human">use port 8800</message></relay>'
        whole = '<relay id="3" from="human">check the build</relay>'
        noted = '<system-note>resumed</system-note>' + whole
        self.assertEqual(
            self.rows([user(inner), user(whole), user(noted)]),
            ["    1 OWNER: use port 8800", "    2 OWNER: check the build", "    3 OWNER: check the build"],
        )

    def test_entries_the_harness_flags_are_left_out(self):
        # Claude Code marks text it injects with isMeta, and a compaction summary with isCompactSummary.
        self.assertEqual(self.rows([user("<system-reminder>tools</system-reminder>", isMeta=True)]), [])
        summary = "This session is being continued from a previous conversation."
        self.assertEqual(self.rows([user(summary, isCompactSummary=True)]), [])

    def test_a_typed_block_stays_next_to_an_automated_block(self):
        content = [
            {"type": "text", "text": AUTOMATED[3]},
            {"type": "text", "text": "no, use the other port"},
        ]
        self.assertEqual(self.rows([user(content)]), ["    1 OWNER: no, use the other port"])

    def test_leading_system_reminders_are_cut_from_a_typed_message(self):
        reminder = "<system-reminder>\n" + "context " * 60 + "\n</system-reminder>\n"
        rows = self.rows([user(reminder + reminder + "use port 8800")])
        self.assertEqual(rows, ["    1 OWNER: use port 8800"])
        self.assertEqual(self.rows([user(reminder)]), [])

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

    # #563: three kinds of text that no person typed still showed as OWNER lines.
    def test_a_prompt_to_a_subagent_is_left_out(self):
        brief = "Level: high. Item #508. Review the branch."
        # list_events (a cloud session) gives agent_id; a local transcript gives agentId and isSidechain.
        for flags in ({"agent_id": "a1"}, {"agentId": "a1"}, {"isSidechain": True}):
            self.assertEqual(self.rows([user(brief, **flags)]), [], flags)
        self.assertEqual(self.rows([user(brief, isSidechain=False)]), ["    1 OWNER: " + brief])
        # The subagent's own failed calls still count.
        failed = json.loads(tool_result("t1", "exit 1", True))
        failed["agent_id"] = "a1"
        self.assertEqual(self.rows([tool_call("t1", "Bash"), json.dumps(failed)]), ["    2 FAIL Bash: exit 1"])

    def test_the_follow_up_prompts_of_code_review_are_left_out(self):
        for text in (
            "The first list is in /tmp/review-1.md. Now verify each finding.",
            "That was the final list. Report the findings that held.",
        ):
            self.assertEqual(self.rows([user(text)]), [], text)
            self.assertEqual(self.rows([user([{"type": "text", "text": text}])]), [], text)

    def test_the_note_that_a_turn_did_not_end_is_left_out(self):
        text = "The turn did not end: a tool call in it failed. Continue."
        self.assertEqual(self.rows([user(text)]), [])

    # #569: the coordinator relays the owner's words into a project thread as <cited author="user">.
    RELAY = (
        '<relay from="coordinator" session="s1">The messages below are picked by the coordinator.'
        '<cited id="c1" author="user" name="Alexander" at="t">I updated the environment</cited>'
        '<cited id="c2" author="coordinator">my own summary</cited>'
        "<note>Alexander added a host. Use it.</note></relay>"
    )

    def test_a_relayed_owner_message_is_kept_and_the_coordinator_note_is_not(self):
        self.assertEqual(self.rows([user(self.RELAY)]), ["    1 OWNER: I updated the environment"])

    def test_a_relay_queued_as_a_command_is_read_too(self):
        # A local transcript stores a relay that arrives mid-turn as an attachment, not a user message.
        queued = json.dumps({"type": "attachment", "attachment": {"type": "queued_command", "prompt": self.RELAY}})
        other = json.dumps({"type": "attachment", "attachment": {"type": "file", "prompt": self.RELAY}})
        self.assertEqual(self.rows([queued, other]), ["    1 OWNER: I updated the environment"])

    def test_a_queued_command_gets_the_filters_of_a_user_message(self):
        def queued(prompt, **flags):
            return json.dumps({"type": "attachment", "attachment": {"type": "queued_command", "prompt": prompt}, **flags})

        blocks = [{"type": "text", "text": "please stop"}, {"type": "image"}]
        self.assertEqual(self.rows([queued(blocks)]), ["    1 OWNER: please stop"])
        for flags in ({"isSidechain": True}, {"agent_id": "a1"}, {"isMeta": True}):
            self.assertEqual(self.rows([queued("subagent text", **flags)]), [], flags)


class SkillPromptTests(unittest.TestCase):
    """The subagent prompt in SKILL.md step 1 reads cloud sessions by the same rules."""

    def setUp(self):
        path = ROOT / ".claude" / "skills" / "retro" / "SKILL.md"
        self.prompt = " ".join(path.read_text(encoding="utf-8").replace("  > ", " ").split())

    def test_the_prompt_leaves_out_every_marker_of_the_digest(self):
        for marker in retro_digest.AUTOMATED:
            self.assertIn(f"`{marker}", self.prompt, marker)
        self.assertIn("has no `agent_id`", self.prompt)

    def test_readers_run_in_parallel_with_their_own_file_names(self):
        # #563: seven readers at once worked, but shared file names overwrote each other's scripts.
        self.assertIn("up to seven at once", self.prompt)
        self.assertNotIn("one at a time", self.prompt)
        self.assertIn("Put the session ID in the name of every file you write", self.prompt)

    def test_readers_start_no_background_command(self):
        # Comment on #563: a reader's background `cat > /tmp/x` ran on for 18 minutes after its report.
        self.assertIn(
            "Do not start background commands; work in the foreground and finish with your report.",
            self.prompt,
        )

    def test_the_prompt_reads_relayed_owner_messages(self):
        # #569
        self.assertIn('`<cited ... author="user">`', self.prompt)

    def test_readers_write_a_file_with_the_messages_in_time_order(self):
        # #787: reports came newest first, so an answer looked older than its question.
        self.assertIn("from oldest to newest", self.prompt)
        self.assertIn("`OWNER <created_at>: <text>`", self.prompt)
        self.assertIn("`<scratchpad>/retro-<id>.txt`", self.prompt)
        self.assertIn("reply with one line", self.prompt)

    def test_the_skill_says_which_sessions_get_a_reader(self):
        # #787: 20 readers used 85,000 to 180,000 tokens each, and about 45 sessions stayed unread.
        self.assertIn("**Which sessions get a reader.**", self.prompt)
        self.assertIn("no comment records it", self.prompt)
        self.assertIn("as not read", self.prompt)
        self.assertIn("`list_sessions`", self.prompt)


if __name__ == "__main__":
    unittest.main()
