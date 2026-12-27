#!/usr/bin/env python3
"""Hook for SessionStart and PreToolUse: tells Claude about `heavy` and refuses heavy commands started without it.

Silent until `/memory-guard on` has written the settings file and the `heavy` command.
"""
import json
import re
import sys
from pathlib import Path

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?^\s*\2\s*$", re.DOTALL | re.MULTILINE)
QUOTED = re.compile(r"'([^']*)'|\"((?:\\.|[^\"\\])*)\"", re.DOTALL)
COMMENT = re.compile(r"(?:^|(?<=\s))#[^\n]*")
SEPARATOR = re.compile(r"\|\||&&|[;|\n()]|(?<!\S)[{}](?!\S)|(?<![>&\d])&(?!>)")
LAUNCHER = re.compile(
    r"""\s*(?:
        \w+=\S*                                          # environment variable
        | (?:do|then|else|if|while|until|!|time|exec|env|nohup|setsid|command|rtk|proxy)(?=\s)
        | timeout(?:\s+-\S+)*\s+\S+
        | nice(?:\s+-n\s*-?\d+|\s+-\d+)?(?=\s)
        | taskset\s+(?:-c\s+)?\S+
        | systemd-run(?:\s+(?:-p|-u)\s+\S+|\s+-\S+)*
        | sudo(?:\s+-[ughp]\s+\S+|\s+-\S+)*
        | xargs(?:\s+-[nPLIsd]\s+\S+|\s+-\S+)*
        | (?:uv|poetry|pipenv|pdm|hatch)\s+run(?:\s+-\S+)*
        | bundle\s+exec
    )\s+""",
    re.VERBOSE,
)
HEAVY_COMMAND = re.compile(
    r"""(?:\S*/)?(?:
        flutter\s+(?:test|build|run|analyze|drive)
        | flutter\s+emulators\s+--launch
        | dart\s+(?:test|analyze)
        | gradlew?(?:\.bat)?
        | mvnw?
        | (?:npm|pnpm|yarn|bun)\s+(?:t|test|build|lint|run\s+(?:test|check|build|lint))
        | (?:(?:npx|pnpm\s+exec|yarn)\s+)?(?:jest|vitest|playwright\s+test|eslint|tsc)
        | node\s+(?:\S+\s+)*?--test
        | (?:python3?|python3?\.\d+|py)\s+(?:-\w\s+)*-m\s+(?:unittest|pytest)
        | pytest
        | phpunit
        | rspec
        | make
        | ninja
        | cmake\s+--build
        | ctest
        | go\s+(?:build|test)
        | cargo\s+(?:build|test|check|clippy|run)
        | swift\s+(?:build|test)
        | xcodebuild
        | dotnet\s+(?:build|test|publish|run)
        | msbuild(?:\.exe)?
        | unity\s+(?:run|test|open)
        | (?:Editor|MacOS)/Unity(?:\.exe)?
        | emulator(?:\.exe)?\s+(?:\S+\s+)*?-avd
    )(?=\s|$|:)""",
    re.VERBOSE,
)
THROUGH_HEAVY = re.compile(r"(?:^|[\s/])heavy\s+(?:--(?:wait|limit)\s+\d+\s+|--no-limit\s+)*\d+\s")
RESERVATIONS = (
    ("Unity Editor", 6), ("all tests of an app", 5), ("Android or iOS build", 5), ("emulator", 4), ("browsers", 3),
    ("other build", 3), ("small test or linter", 2),
)  # fmt: skip
SESSION_NOTE = """Memory limits are on. Start tests, builds, linters, Unity, emulators and browser batches with \
`heavy GB COMMAND`, where GB is the memory the job needs; the jobs of all sessions together get {jobs_gb} GB.
- One heavy job at a time per session: never tests, linters and builds side by side.
- Exit code 75: there was no room and nothing started. Do other work and try again, or run it in the background with \
`heavy --wait 1800 GB COMMAND`. Never start the command without `heavy` instead, and never stop another session's job.
- Exit code 137 or "Killed", or 143 when nobody stopped the command: it went over its limit. Use fewer workers or a \
smaller part, not the same command again.
- Close a Unity Editor, emulator or server that you started once its checks are done; keep it open only when the \
current step needs it again. While it is open, the other sessions cannot use its memory.
- When there is no room because another session left a program open, send that session one message with SendMessage: \
the GB you need, and to close the program if its step no longer needs it. When such a message reaches you, close the \
program or answer what it is still needed for.
- `heavy --list` shows the running jobs and their sessions."""
REFUSAL = """Start this through `heavy`, which waits for free memory and limits the job: heavy GB COMMAND
Usual GB: {reservations}.
One heavy job at a time per session: never tests, linters and builds side by side. Refused: {command}"""


def read_jobs_gb() -> int | None:
    """What all heavy jobs may use together, or None while the limits are off or cannot be read."""
    home = Path.home()
    if not (home / ".local" / "bin" / "heavy").exists():
        return None
    try:
        jobs_gb = json.loads((home / ".config" / "memory-guard" / "settings.json").read_text(encoding="utf-8"))["jobs_gb"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return jobs_gb if type(jobs_gb) is int and jobs_gb > 0 else None


def join_quoted_words(match: re.Match) -> str:
    """Keeps a quoted program path readable as one word and hides separators inside quotes."""
    text = match[1] if match[1] is not None else match[2]
    return re.sub(r"[^\w./:=-]", "_", text.replace("\\", "/")) or "_"


def find_unguarded_command(script: str) -> str | None:
    script = HEREDOC.sub(r"\3\n", script)
    script = script.replace("\\\n", " ")
    script = QUOTED.sub(join_quoted_words, script)
    script = COMMENT.sub("", script)
    for segment in SEPARATOR.split(script):
        if THROUGH_HEAVY.search(segment):
            continue
        # A wrapper such as `progress.py run "name" -- flutter build` names the real command after the dashes.
        for candidate in (segment, *re.split(r"\s--\s", segment)[1:]):
            while match := LAUNCHER.match(candidate):
                candidate = candidate[match.end():]
            candidate = candidate.strip()
            if HEAVY_COMMAND.match(candidate):
                return candidate[:120]
    return None


def build_refusal(command: str, jobs_gb: int) -> str:
    reservations = ", ".join(f"{kind} {min(usual_gb, jobs_gb)}" for kind, usual_gb in RESERVATIONS)
    return REFUSAL.format(reservations=reservations, command=command)


def main() -> None:
    # Claude Code writes UTF-8, which the text form of stdin would read in another encoding on Windows.
    hook_input = json.load(sys.stdin.buffer)
    jobs_gb = read_jobs_gb()
    if jobs_gb is None:
        return
    event = hook_input.get("hook_event_name")
    if event == "SessionStart":
        output = {"additionalContext": SESSION_NOTE.format(jobs_gb=jobs_gb)}
    else:
        refused = find_unguarded_command(hook_input.get("tool_input", {}).get("command", ""))
        if not refused:
            return
        output = {"permissionDecision": "deny", "permissionDecisionReason": build_refusal(refused, jobs_gb)}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **output}}))


if __name__ == "__main__":
    main()
