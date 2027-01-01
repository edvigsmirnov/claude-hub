#!/usr/bin/env python3
"""Hook for SessionStart and PreToolUse: tells Claude how to share the memory, and the figures when it is short.

Refuses nothing. Claude reads a text from PreToolUse together with the result of the command.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from memory_guard.sessions import describe_memory, describe_sessions, find_sessions
from memory_guard.systems import GIGABYTE, get_system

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
THROUGH_HEAVY = re.compile(r"(?:^|[\s/])heavy\s+(\d+)\s")
SESSION_NOTE = """Several sessions share the memory of this computer; nothing queues or refuses your commands. Before \
you start tests, builds, Unity, an emulator or a browser batch, run `heavy --list` in the Bash tool: it shows the free \
memory and what each session runs. Then decide:
- Enough is free: start the command as it is, also beside programs of other sessions, such as the Unity Editor of \
another project. Ask no session for permission and do not wait for its programs to close.
- A release build, a full asset import or a performance measurement is running in another session, or you are about to \
start one: agree on turns with one message, for that run only. Never promise to start nothing until another session \
writes: work that fits into the free memory goes on.
- Memory is short: use fewer workers or a smaller part, or start it as `heavy GB COMMAND`, which ends it when it uses \
more than GB and the computer is about to run out of memory. When it was ended (exit code 137), use fewer workers or a \
smaller part, not the same command again.
- Another session left a program open and you need its memory: send that session one message with SendMessage that says \
how much you need. Never end a program of another session yourself. Ask the user about a program of a closed session.
- One heavy command at a time in this session: no tests, linters and builds side by side.
Close a Unity Editor, emulator or server that you started once its checks are done, unless the current step needs it \
again. When another session asks for memory, close what you no longer need or answer what it is still needed for."""
SHORT_NOTE = """Memory was short when this command started: {memory}.
{sessions}
If it was slow or ended, use fewer workers or a smaller part, or set a limit with `heavy GB COMMAND`. Close what this \
session no longer needs, or ask another session with SendMessage to close what it left open."""


def join_quoted_words(match: re.Match) -> str:
    """Keeps a quoted program path readable as one word and hides separators inside quotes."""
    text = match[1] if match[1] is not None else match[2]
    return re.sub(r"[^\w./:=-]", "_", text.replace("\\", "/")) or "_"


def find_heavy_limits(script: str) -> list[int]:
    """The limit in GB of each heavy command in the shell script, 0 for one that runs without a limit."""
    script = HEREDOC.sub(r"\3\n", script)
    script = script.replace("\\\n", " ")
    script = QUOTED.sub(join_quoted_words, script)
    script = COMMENT.sub("", script)
    limits = []
    for segment in SEPARATOR.split(script):
        if through_heavy := THROUGH_HEAVY.search(segment):
            limits.append(int(through_heavy[1]))
            continue
        # A wrapper such as `progress.py run "name" -- flutter build` names the real command after the dashes.
        for candidate in (segment, *re.split(r"\s--\s", segment)[1:]):
            while match := LAUNCHER.match(candidate):
                candidate = candidate[match.end():]
            if HEAVY_COMMAND.match(candidate.strip()):
                limits.append(0)
                break
    return limits


def build_short_note(script: str, system) -> str | None:
    """The figures when the script starts a heavy command while memory is short, else None."""
    limits = find_heavy_limits(script)
    if not limits:
        return None
    memory = system.read_memory()
    if not memory.is_short(needed_bytes=max(limits) * GIGABYTE):
        return None
    return SHORT_NOTE.format(memory=describe_memory(memory), sessions=describe_sessions(find_sessions(system)))


def main() -> int:
    # Claude Code writes UTF-8, which the text form of stdin would read in another encoding on Windows.
    hook_input = json.load(sys.stdin.buffer)
    event = hook_input.get("hook_event_name")
    if event == "SessionStart":
        note = SESSION_NOTE
    else:
        note = build_short_note(hook_input.get("tool_input", {}).get("command", ""), get_system())
    if note:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": note}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
