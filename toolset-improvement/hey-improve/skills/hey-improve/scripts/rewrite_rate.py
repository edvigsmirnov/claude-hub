"""Share of rtk-rewritten Bash calls that auto mode refused, per permission mode, since a given date.

Usage: rewrite_rate.py [<since ISO>]
Runs only when an rtk hook is installed; calls `rtk hook check` per command, so it is slow over many days.
"""
import collections
import glob
import json
import os
import subprocess
import sys

from transcripts import get_projects_dir, get_since, has_rtk_hook

MARK = "changed this call's input"
DEFAULT_DAYS = 14


def classify(command):
    if "\n" in command:
        return "multiline"
    if any(token in command for token in ("&&", ";", "|")):
        return "compound"
    return "simple"


def main():
    if not has_rtk_hook():
        print("no rtk hook installed: skipped")
        return
    since = sys.argv[1] if len(sys.argv) > 1 else get_since(DEFAULT_DAYS)
    root = str(get_projects_dir())
    counts = collections.Counter()
    refused_kinds = collections.Counter()
    passed_kinds = collections.Counter()
    for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        mode = None
        calls = {}
        for line in open(path, encoding="utf-8"):
            if '"permissionMode"' in line:
                try:
                    mode = json.loads(line).get("permissionMode") or mode
                except ValueError:
                    pass
            if '"tool_use"' not in line and '"tool_result"' not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("timestamp", "") < since:
                continue
            for part in (record.get("message") or {}).get("content") or []:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "tool_use" and part.get("name") == "Bash":
                    calls[part["id"]] = (part["input"].get("command", ""), mode)
                elif part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                    command, call_mode = calls.pop(part["tool_use_id"])
                    check = subprocess.run(["rtk", "hook", "check", command], capture_output=True, text=True)
                    rewritten = not check.stdout.startswith("No rewrite")
                    refused = MARK in json.dumps(part.get("content"))
                    counts[(call_mode, rewritten, refused)] += 1
                    if rewritten:
                        (refused_kinds if refused else passed_kinds)[classify(command)] += 1
    for key, value in sorted(counts.items(), key=str):
        print("mode=%s rewritten=%s refused=%s: %d" % (key + (value,)))
    print("refused by shape", refused_kinds.most_common())
    print("passed by shape", passed_kinds.most_common())


if __name__ == "__main__":
    main()
