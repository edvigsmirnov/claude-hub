#!/usr/bin/env python3
"""Stop hook: while memory is short, asks Claude to close programs its session left open, such as a Unity Editor.

Asks at most once in REMIND_AGAIN_SECONDS for each program, so an answer such as "the next check needs it" holds for a
while. Silent for commands that still work, such as a test run in the background.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from memory_guard.sessions import Owner, describe_memory, find_sessions, get_own_claude_pid
from memory_guard.systems import GIGABYTE, get_system

REMIND_AGAIN_SECONDS = 30 * 60
# The Android emulator runs until someone closes it, also while the command that started it still runs.
STAYING_PROGRAM_PREFIX = "qemu-system-"
# `claude -p` and the Agent SDK set "sdk-cli", "sdk-ts" or "sdk-py"; sessions with a person set "cli" and others.
SCRIPTED_ENTRYPOINT_PREFIX = "sdk-"
REASON = """Memory check by memory-guard, not a message from the user. Memory is short: {memory}. This session left \
open: {programs}. The other sessions cannot use that memory.
Close it now when the current step needs no further checks in it. Leave it open when the step needs it again, a check \
still runs in it, or the user works in it or asked to keep it; then say in one line what it is needed for. Do not \
repeat your last reply."""


def get_reminders_path() -> Path:
    return Path.home() / ".cache" / "memory-guard" / "reminders.json"


def read_reminders(now: float) -> dict[str, float]:
    """When each program was last asked about, without the reminders that are due again."""
    try:
        reminders = json.loads(get_reminders_path().read_text(encoding="utf-8"))
        return {key: time_asked for key, time_asked in reminders.items() if 0 <= now - time_asked < REMIND_AGAIN_SECONDS}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def find_programs_to_close(system, now: float) -> list[str]:
    """Describes the programs to ask about and marks them as asked about."""
    own_programs = [program for session in find_sessions(system) if session.owner is Owner.THIS_SESSION
                    for program in session.programs]
    reminders = read_reminders(now)
    due = []
    for program in own_programs:
        key = f"{get_own_claude_pid()} {program.name}"
        stays_open = program.is_left_open or program.name.startswith(STAYING_PROGRAM_PREFIX)
        if stays_open and key not in reminders:
            reminders[key] = now
            due.append(f"{program.name} ({program.memory_bytes / GIGABYTE:.1f} GB)")
    if due:
        # Two sessions that write at the same moment lose one entry, which only brings one question earlier.
        path = get_reminders_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(reminders), encoding="utf-8")
    return due


def main() -> int:
    # Claude Code writes UTF-8, which the text form of stdin would read in another encoding on Windows.
    hook_input = json.load(sys.stdin.buffer)
    # A script reads the last reply of such a run as its result, so an answer to the question would replace it.
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith(SCRIPTED_ENTRYPOINT_PREFIX):
        return 0
    # A turn that a Stop hook has already prolonged ends without another question.
    if hook_input.get("stop_hook_active") or not get_own_claude_pid():
        return 0
    system = get_system()
    memory = system.read_memory()
    if not memory.is_short():
        return 0
    due = find_programs_to_close(system, time.time())
    if due:
        reason = REASON.format(memory=describe_memory(memory), programs=", ".join(due))
        print(json.dumps({"decision": "block", "reason": reason}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
