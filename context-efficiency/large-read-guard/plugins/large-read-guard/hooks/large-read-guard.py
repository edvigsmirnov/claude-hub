#!/usr/bin/env python3
"""PostToolUse hook: warn after a whole-file read that returned more than 20k characters.

Warn-only. Covers Read without a limit and Bash commands that start with cat,
nl, head, tail, sed -n or rtk read, after an optional cd. Other large Bash
output (tests, diffs, a read chained after them) is not flagged.
"""
import json
import re
import sys

LIMIT = 20_000
READ_COMMAND = re.compile(
    r"^\s*(?:cd\s+\S+\s*&&\s*)?(?:rtk\s+read|(?:rtk\s+(?:proxy\s+)?)?(?:cat|nl|head|tail|sed\s+-n))\b"
)
NOTE = ("Large read: {what} returned {size}k characters. Outline first (with the ast-grep-outline skill "
        "when installed), then read only the needed range with "
        "Read offset/limit or `sed -n 'A,Bp'`. A whole-file read is fine when every line is needed, "
        "as in a whole-repo review.")


def measure_read(tool_input, tool_response):
    if tool_input.get("limit"):
        return None
    content = ""
    if isinstance(tool_response, dict):
        content = (tool_response.get("file") or {}).get("content") or ""
    elif isinstance(tool_response, str):
        content = tool_response
    return tool_input.get("file_path", "a file"), len(content)


def measure_bash(tool_input, tool_response):
    command = tool_input.get("command", "")
    if not READ_COMMAND.search(command):
        return None
    if isinstance(tool_response, dict):
        output = tool_response.get("stdout") or ""
    else:
        output = str(tool_response or "")
    first_line = command.strip().splitlines()[0] if command.strip() else command
    return f"`{first_line[:80]}`", len(output)


def build_note(payload):
    tool_input = payload.get("tool_input") or {}
    tool_response = payload.get("tool_response")
    tool_name = payload.get("tool_name")
    if tool_name == "Read":
        measured = measure_read(tool_input, tool_response)
    elif tool_name == "Bash":
        measured = measure_bash(tool_input, tool_response)
    else:
        measured = None
    if measured is None or measured[1] <= LIMIT:
        return None
    what, size = measured
    return NOTE.format(what=what, size=size // 1000)


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    note = build_note(payload)
    if note:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": note}}))


if __name__ == "__main__":
    main()
