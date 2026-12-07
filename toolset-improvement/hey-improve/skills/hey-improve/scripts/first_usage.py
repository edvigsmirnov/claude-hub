"""Last 40 sessions of one project folder: start, first-turn context, assistant records, first prompt.

Usage: first_usage.py <project folder>
"""
import glob
import json
import os
import sys

from session_stats import get_context, get_prompt


def read_session(path):
    start = None
    prompt = None
    first = None
    records = 0
    for line in open(path, encoding="utf-8"):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if start is None and record.get("timestamp"):
            start = record["timestamp"]
        if prompt is None and record.get("type") == "user" and not record.get("isMeta"):
            prompt = get_prompt(record)[:70] or None
        if record.get("type") == "assistant":
            usage = record.get("message", {}).get("usage")
            if usage and first is None:
                first = get_context(usage)
            records += 1
    return start or "", first, records, (prompt or "").replace("\n", " ")


def main():
    folder = sys.argv[1]
    rows = []
    for path in glob.glob(os.path.join(folder, "*.jsonl")):
        start, first, records, prompt = read_session(path)
        rows.append((start, os.path.basename(path)[:8], first, records, prompt))
    rows.sort()
    for row in rows[-40:]:
        print(*row, sep=" | ")


if __name__ == "__main__":
    main()
