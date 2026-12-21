"""Shell file edits against Edit/Write calls, before and after a cut time, over all transcripts since a date.

Usage: shell_edits.py <since ISO> <cut ISO, UTC> [--samples N]
A Bash call counts as a shell edit when it runs sed -i or perl -i, tees or redirects into a file outside
temporary folders, or runs inline Python that opens a file for writing.
"""
import collections
import glob
import json
import os
import re
import sys

from transcripts import get_projects_dir

TEMPORARY = ("/dev/null", "/tmp/", "claude-tmp", "scratchpad", "/.cache/")
IN_PLACE = re.compile(r"\b(sed|perl)\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*i")
QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
REDIRECT = re.compile(r"(?<![0-9&<>=-])>>?\s*([^\s&|;)<>]+)")
TEE = re.compile(r"\btee\s+(-a\s+)?([^\s&|;)]+)")
PYTHON_WRITE = re.compile(r"python3?\b.*(open\([^)]*['\"][wa]b?['\"]|write_text\(|write_bytes\()", re.S)
TASK_STATE = re.compile(r"\.claude/tasks\b|\.git/hey-review-my-(code|work)\b|\b(LOG|STATUS|PLAN|NOTES|candidates)\.md\b")
TEMPORARY_VARIABLE = re.compile(r"\b[A-Z]+=\S*(" + "|".join(re.escape(part) for part in TEMPORARY) + ")")
FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def is_permanent(target, command):
    if target.startswith("&") or any(part in target for part in TEMPORARY):
        return False
    return not (target.startswith("$") and TEMPORARY_VARIABLE.search(command))


def get_kind(command):
    if IN_PLACE.search(command):
        return "in-place"
    first_line = QUOTED.sub("''", command.split("\n", 1)[0])
    if any(is_permanent(m.group(1), command) for m in REDIRECT.finditer(first_line)):
        return "redirect"
    if any(is_permanent(m.group(2), command) for m in TEE.finditer(first_line)):
        return "tee"
    if PYTHON_WRITE.search(command):
        return "python"
    return None


def get_target_class(command):
    if TASK_STATE.search(command):
        return "task state"
    if TEMPORARY_VARIABLE.search(command) or any(part in command for part in TEMPORARY[1:]):
        return "temporary"
    return "source"


def main():
    since, cut = sys.argv[1], sys.argv[2]
    sample_count = int(sys.argv[sys.argv.index("--samples") + 1]) if "--samples" in sys.argv else 0
    counts = collections.Counter()
    samples = collections.defaultdict(list)
    root = str(get_projects_dir())
    for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        for line in open(path, encoding="utf-8"):
            if '"tool_use"' not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            stamp = record.get("timestamp", "")
            if stamp < since:
                continue
            period = "after" if stamp >= cut else "before"
            content = (record.get("message") or {}).get("content") or []
            if not isinstance(content, list):
                continue
            for part in content:
                if not isinstance(part, dict) or part.get("type") != "tool_use":
                    continue
                name = part.get("name")
                if name in FILE_TOOLS:
                    counts[(period, "file tool")] += 1
                elif name == "Bash":
                    command = part["input"].get("command", "")
                    kind = get_kind(command)
                    if not kind:
                        continue
                    target_class = get_target_class(command)
                    counts[(period, target_class)] += 1
                    if target_class == "source":
                        counts[(period, kind)] += 1
                        samples[period].append((os.path.basename(path)[:8], command[:140]))
    for period in ("before", "after"):
        source = counts[(period, "source")]
        tools = counts[(period, "file tool")]
        share = 100.0 * source / (source + tools) if source + tools else 0.0
        kinds = {kind: counts[(period, kind)] for kind in ("in-place", "redirect", "tee", "python")}
        print(f"{period}: source shell edits {source} {kinds}, task state {counts[(period, 'task state')]}, "
              f"temporary {counts[(period, 'temporary')]}; Edit/Write {tools}; source shell share {share:.1f}%")
        for session, command in samples[period][-sample_count:] if sample_count else []:
            print("   ", session, command.replace("\n", " "))


if __name__ == "__main__":
    main()
