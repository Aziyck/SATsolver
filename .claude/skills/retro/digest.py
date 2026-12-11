"""Print the owner's messages and the failed tool calls of a Claude Code transcript.

Usage: python .claude/skills/retro/digest.py SESSION.jsonl [--width N]

A transcript is one JSON object per line. This keeps a retro from reading
megabytes of tool output: it prints only what the owner typed and every tool
result marked as an error, each cut to --width characters (default 300).
Text that the harness sends as a user message is left out: the entry is
flagged isMeta or isCompactSummary, or a text block starts with one of the
AUTOMATED markers. A block that starts with a marker or <wake and holds a
<wake keeps only the text of its from="human" messages.
"""

import argparse
import html
import json
import re

# Hook feedback, skill text, a subagent's hand-back, a task notification, an
# interrupt notice and the platform notes of a project thread are user
# messages in the transcript, but no person typed them.
# The subagent prompt in SKILL.md step 1 lists the same markers: change both.
AUTOMATED = (
    "Stop hook feedback",
    "Base directory for this skill",
    "Another Claude session sent a message",
    "<task-notification>",
    "[Request interrupted by user",
    "<session-context",
    "<relay",
    "<system-note>",
    "<agent-message",
)

# A <wake> event is a platform note that can carry the owner's words in a
# <message ... from="human"> element. A note can come first in the same block.
WAKE_MARK = "<wake"
HUMAN_MESSAGE = re.compile(
    r"<message\b[^>]*\sfrom\s*=\s*[\"']human[\"'][^>]*>(.*?)</message>", re.S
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
    platform note, and only the from="human" messages of a block with a wake."""
    text = " ".join(LEADING_REMINDERS.sub("", text_of([block])).split())
    if not text.startswith(AUTOMATED + (WAKE_MARK,)):
        return text
    if WAKE_MARK not in text:
        return ""
    return " ".join(" ".join(html.unescape(m).split()) for m in HUMAN_MESSAGE.findall(text))


def digest(lines, width):
    tool_names = {}
    for number, line in enumerate(lines, 1):
        try:
            entry = json.loads(line)
        except ValueError:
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
        if not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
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
