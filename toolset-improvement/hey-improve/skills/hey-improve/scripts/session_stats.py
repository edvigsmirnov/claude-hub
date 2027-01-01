"""Per-session context numbers for every transcript that starts at or after a time (UTC ISO).

Usage: session_stats.py <since ISO> [<until ISO>]
Prints session id, project, start, first-turn context, peak context, assistant turns, tool-result characters,
results over 20k characters, pictures, result characters before the first Edit/Write call, and the first prompt.
Pictures are not part of the characters.
"""
import glob
import json
import os
import sys

from transcripts import get_home_prefix, get_projects_dir, measure_result

LARGE_RESULT = 20000
FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def get_context(usage):
    return (usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
            + usage.get("cache_creation_input_tokens", 0))


def get_prompt(record):
    content = record.get("message", {}).get("content")
    if isinstance(content, str):
        return content
    for part in content or []:
        if isinstance(part, dict) and part.get("type") == "text":
            return part["text"]
    return ""


def read_session(path):
    start = None
    prompt = None
    first = None
    peak = 0
    turns = 0
    result_chars = 0
    large_results = 0
    pictures = 0
    orientation = None
    for line in open(path, encoding="utf-8"):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if start is None and record.get("timestamp"):
            start = record["timestamp"]
        kind = record.get("type")
        if kind == "user" and not record.get("isMeta"):
            content = record.get("message", {}).get("content")
            parts = content if isinstance(content, list) else []
            results = [part for part in parts if isinstance(part, dict) and part.get("type") == "tool_result"]
            if prompt is None and not results:
                prompt = get_prompt(record) or None
            for part in results:
                size, picture_count = measure_result(part.get("content"))
                result_chars += size
                large_results += size > LARGE_RESULT
                pictures += picture_count
        elif kind == "assistant":
            calls = [part for part in record.get("message", {}).get("content") or []
                     if isinstance(part, dict) and part.get("type") == "tool_use"]
            if orientation is None and any(call.get("name") in FILE_TOOLS for call in calls):
                orientation = result_chars
            usage = record.get("message", {}).get("usage")
            if not usage:
                continue
            context = get_context(usage)
            if first is None:
                first = context
            peak = max(peak, context)
            turns += 1
    return start, prompt, first, peak, turns, result_chars, large_results, pictures, orientation


def main():
    since = sys.argv[1]
    until = sys.argv[2] if len(sys.argv) > 2 else "9999"
    root = str(get_projects_dir())
    home_prefix = get_home_prefix()
    rows = []
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        start, prompt, first, peak, turns, result_chars, large_results, pictures, orientation = read_session(path)
        if not start or start < since or start >= until or not turns:
            continue
        project = os.path.basename(os.path.dirname(path)).replace(home_prefix, "", 1)[-28:]
        rows.append((start[:16], os.path.basename(path)[:8], project or "-", first, peak, turns,
                     result_chars, large_results, pictures, orientation, (prompt or "").replace("\n", " ")[:50]))
    rows.sort()
    print("start | session | project | first | peak | turns | result chars | >20k | pictures | before first edit | "
          "prompt")
    for row in rows:
        print(*row, sep=" | ")


if __name__ == "__main__":
    main()
