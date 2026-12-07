"""Every tool result of one session with its size and call, until the context passes a token cap.

Usage: until.py <transcript> <token cap>
Also lists user text parts over 3000 characters.
"""
import json
import sys

from session_stats import get_context

LARGE_TEXT = 3000


def describe_call(part):
    arguments = part["input"]
    target = arguments.get("command") or arguments.get("file_path") or arguments.get("skill") or json.dumps(arguments)
    return part["name"], target[:150].replace("\n", " ")


def main():
    path = sys.argv[1]
    cap = int(sys.argv[2])
    calls = {}
    for line in open(path, encoding="utf-8"):
        record = json.loads(line)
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
                    size = len(json.dumps(part.get("content")))
                    name, target = calls.get(part["tool_use_id"], ("?", ""))
                    print(f"{size:>7}", name, target)
                elif part.get("type") == "text" and len(part["text"]) > LARGE_TEXT:
                    print(f"{len(part['text']):>7}", "TEXT", part["text"][:80].replace("\n", " "))


if __name__ == "__main__":
    main()
