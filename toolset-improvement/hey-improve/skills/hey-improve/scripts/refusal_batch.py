"""Whether refused calls sat in a multi-call message, against all rewritten-candidate Bash calls.

Usage: refusal_batch.py [<since ISO>]
Runs only when an rtk hook is installed.
"""
import collections
import glob
import json
import os
import sys

from transcripts import get_projects_dir, get_since, has_rtk_hook

MARK = "changed this call's input"
DEFAULT_DAYS = 14


def main():
    if not has_rtk_hook():
        print("no rtk hook installed: skipped")
        return
    since = sys.argv[1] if len(sys.argv) > 1 else get_since(DEFAULT_DAYS)
    root = str(get_projects_dir())
    stats = collections.Counter()
    simple_samples = []
    for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        batch_of = {}
        for line in open(path, encoding="utf-8"):
            if '"tool_use"' not in line and '"tool_result"' not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("timestamp", "") < since:
                continue
            message = record.get("message") or {}
            content = message.get("content") or []
            if not isinstance(content, list):
                continue
            uses = [part for part in content if isinstance(part, dict) and part.get("type") == "tool_use"]
            for part in uses:
                if part.get("name") == "Bash":
                    batch_of[part["id"]] = (message.get("id"), part["input"].get("command", ""))
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "tool_result":
                    continue
                if part.get("tool_use_id") not in batch_of:
                    continue
                message_id, command = batch_of[part["tool_use_id"]]
                siblings = sum(1 for value in batch_of.values() if value[0] == message_id)
                refused = MARK in json.dumps(part.get("content"))
                stats[("refused" if refused else "ran", "batch" if siblings > 1 else "single")] += 1
                if refused and "&&" not in command and ";" not in command and "|" not in command:
                    simple_samples.append(command[:150])
    print(stats.most_common())
    print("\n".join(simple_samples[:10]))


if __name__ == "__main__":
    main()
