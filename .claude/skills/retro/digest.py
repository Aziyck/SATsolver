"""Print the owner's messages and the failed tool calls of a Claude Code transcript.

Usage: python .claude/skills/retro/digest.py SESSION.jsonl [--width N]

A transcript is one JSON object per line. This keeps a retro from reading
megabytes of tool output: it prints only what the owner typed and every tool
result marked as an error, each cut to --width characters (default 300).
Text that the harness sends as a user message is left out: the entry is
flagged isMeta or isCompactSummary, it is a prompt to a subagent
(SUBAGENT_KEYS), or a text block starts with one of the AUTOMATED markers. A block that starts with a marker, <wake or <relay and
holds a <wake or <relay keeps only its from="human" text.
"""

import argparse
import html
import json
import re

# Hook feedback, skill text, a subagent's hand-back, a task notification, an
# interrupt notice, the platform notes of a project thread, the follow-up
# prompts of the code-review skill and the note that a turn did not end are
# user messages in the transcript, but no person typed them (#371, #563).
# The subagent prompt in SKILL.md step 1 lists the same markers: change both.
AUTOMATED = (
    "Stop hook feedback",
    "Base directory for this skill",
    "Another Claude session sent a message",
    "<task-notification>",
    "[Request interrupted by user",
    "<session-context",
    "<system-note>",
    "<agent-message",
    "The first list is in",
    "That was the final list",
    "The turn did not end",
)

# A session's prompt to its subagent (a reviewer brief) is a user event of
# that subagent, and reads like an owner instruction (#563). list_events marks
# it with agent_id; a local transcript with agentId and isSidechain.
SUBAGENT_KEYS = ("agent_id", "agentId", "isSidechain")

# A <wake> or <relay> note can carry the owner's words: in a
# <message ... from="human"> element, a relay can itself be from="human", and
# the coordinator relays them as <cited ... author="user"> (#569).
# Another note can come first in the same block.
CARRIERS = ("<wake", "<relay")
HUMAN_TEXT = re.compile(
    r"<(message|relay|cited)\b[^>]*\s(?:from\s*=\s*[\"']human|author\s*=\s*[\"']user)[\"'][^>]*>(.*?)</\1>",
    re.S,
)

# The harness can put context in front of a typed message; it would fill the width cut.
LEADING_REMINDERS = re.compile(r"^(\s*<system-reminder>.*?</system-reminder>)+", re.S)


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif isinstance(block, str):
                parts.append(block)
        return " ".join(parts)
    return ""


def typed_text(block):
    """The text a person typed in one block: all of a plain block, none of a
    platform note, and only the from="human" text of a block with a carrier."""
    text = " ".join(LEADING_REMINDERS.sub("", text_of([block])).split())
    if not text.startswith(AUTOMATED + CARRIERS):
        return text
    if not any(mark in text for mark in CARRIERS):
        return ""
    return " ".join(" ".join(html.unescape(m).split()) for _, m in HUMAN_TEXT.findall(text))


def digest(lines, width):
    tool_names = {}
    for number, line in enumerate(lines, 1):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        attachment = entry.get("attachment")
        if entry.get("type") == "attachment" and isinstance(attachment, dict):
            # A relay that arrives during a turn is stored as a queued command (#569).
            # The same filters as a user message: a subagent's or flagged prompt is not the owner's.
            subagent = any(entry.get(key) for key in SUBAGENT_KEYS)
            if attachment.get("type") == "queued_command" and not subagent and not entry.get("isMeta"):
                prompt = attachment.get("prompt")
                parts = (typed_text(b) for b in (prompt if isinstance(prompt, list) else [prompt]))
                text = " ".join(p for p in parts if p)
                if text:
                    yield f"{number:>5} OWNER: {text[:width]}"
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        blocks = content if isinstance(content, list) else []
        if entry.get("type") == "assistant":
            for block in blocks:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    tool_names[block.get("id")] = block.get("name", "?")
            continue
        if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):
            continue
        failed = [
            b for b in blocks
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error")
        ]
        for block in failed:
            name = tool_names.get(block.get("tool_use_id"), "?")
            text = " ".join(text_of(block.get("content")).split())
            yield f"{number:>5} FAIL {name}: {text[:width]}"
        # A subagent's failed calls stay above; only its prompt is not the owner's.
        subagent = any(entry.get(key) for key in SUBAGENT_KEYS)
        if not subagent and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
            # Check each text block alone: a typed block can follow an automated one.
            parts = (typed_text(b) for b in (blocks or [content]))
            text = " ".join(p for p in parts if p)
            if text:
                yield f"{number:>5} OWNER: {text[:width]}"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("transcript")
    parser.add_argument("--width", type=int, default=300)
    args = parser.parse_args()
    with open(args.transcript, encoding="utf-8") as handle:
        for row in digest(handle, args.width):
            print(row)


if __name__ == "__main__":
    main()
