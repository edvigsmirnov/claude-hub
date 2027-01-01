"""Every tool result of one session with its size and call, until the context passes a token cap.

Usage: until.py <transcript> <token cap>
The size leaves pictures out; a line ends with their number. Also lists user text parts over 3000 characters.
"""
import json
import sys

from session_stats import get_context
from transcripts import measure_result, read_records

LARGE_TEXT = 3000


def describe_call(part):
    arguments = part["input"]
    target = arguments.get("command") or arguments.get("file_path") or arguments.get("skill") or json.dumps(arguments)
    return part["name"], target[:150].replace("\n", " ")


def main():
    path = sys.argv[1]
    cap = int(sys.argv[2])
    calls = {}
    for record in read_records(path):
        if record.get("type") == "assistant":
            context = get_context(record["message"].get("usage") or {})
            if context > cap:
                print("CAP", context)
                break
            for part in record["message"]["content"]:
                if part.get("type") == "tool_use":
                    calls[part["id"]] = describe_call(part)
        elif record.get("type") == "user" and isinstance(record["message"]["content"], list):
            for part in record["message"]["content"]:
                if part.get("type") == "tool_result":
                    size, picture_count = measure_result(part.get("content"))
                    name, target = calls.get(part["tool_use_id"], ("?", ""))
                    pictures = f" [pictures: {picture_count}]" if picture_count else ""
                    print(f"{size:>7} {name} {target}{pictures}")
                elif part.get("type") == "text" and len(part["text"]) > LARGE_TEXT:
                    print(f"{len(part['text']):>7}", "TEXT", part["text"][:80].replace("\n", " "))


if __name__ == "__main__":
    main()
