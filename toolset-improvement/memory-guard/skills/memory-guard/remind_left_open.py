#!/usr/bin/env python3
"""Stop hook: asks Claude to close the programs its session left open through `heavy`, such as a Unity Editor.

Asks at most once in REMIND_AGAIN_SECONDS for each program, so an answer such as "the next check needs it" holds for a
while. Silent for jobs that still work, such as a test run in the background.
"""
import dataclasses
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from memory_guard import jobs
from memory_guard.settings import GIGABYTE, get_settings_path
from memory_guard.systems import get_system

REMIND_AGAIN_SECONDS = 30 * 60
# `claude -p` and the Agent SDK set "sdk-cli", "sdk-ts" or "sdk-py"; sessions with a person set "cli" and others.
SCRIPTED_ENTRYPOINT_PREFIX = "sdk-"
REASON = """Memory check by memory-guard, not a message from the user. This session left open: {programs}. The other \
sessions cannot use that memory.
Close it now when the current step needs no further checks in it. Leave it open when the step needs it again, a check \
still runs in it, or the user works in it or asked to keep it; then say in one line what it is needed for. Do not \
repeat your last reply."""


def find_programs_to_close(processes, now: float) -> list[jobs.RunningJob]:
    """Marks the programs it returns as asked about."""
    due = []
    with jobs.hold_queue():
        for entry in jobs.find_running_jobs(processes):
            is_own = entry.owner is jobs.Owner.THIS_SESSION and entry.is_left_open
            if is_own and now - entry.job.reminded_at >= REMIND_AGAIN_SECONDS:
                jobs.write_job(dataclasses.replace(entry.job, reminded_at=now))
                due.append(entry)
    return due


def main() -> int:
    # Claude Code writes UTF-8, which the text form of stdin would read in another encoding on Windows.
    hook_input = json.load(sys.stdin.buffer)
    # A script reads the last reply of such a run as its result, so an answer to the question would replace it.
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith(SCRIPTED_ENTRYPOINT_PREFIX):
        return 0
    # A turn that a Stop hook has already prolonged ends without another question.
    if hook_input.get("stop_hook_active") or not jobs.get_own_claude_pid() or not get_settings_path().exists():
        return 0
    due = find_programs_to_close(get_system().list_processes(), time.time())
    if due:
        programs = ", ".join(f"{entry.job.name} ({entry.used_bytes / GIGABYTE:.1f} GB)" for entry in due)
        print(json.dumps({"decision": "block", "reason": REASON.format(programs=programs)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
