#!/usr/bin/env python3
"""Runs a command with a memory limit, or shows the free memory and the programs of each Claude Code session.

Usage:
  heavy GB COMMAND [ARGUMENT ...]   ends the command when it uses more than GB and memory runs out
  heavy --list                      free memory and swap, then the programs of each session

Memory runs out when at most a tenth of both memory and swap is left or, on Linux, when all programs have waited for
memory more than half of the time for 10 seconds. Until then a command over its limit goes on.

The command starts at once. It is measured every second together with everything it started, so a fast one can pass its
limit for a moment, and memory that its processes share can count once for each of them. What it leaves running when it
ends has no limit.

Exit codes: the command's own; 137 when it was ended over its limit; 126 when it cannot be started.
"""
import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from memory_guard.sessions import describe_memory, describe_sessions, find_sessions
from memory_guard.systems import GIGABYTE, get_job_tree, get_system, print_utf8

# What a shell returns for a file that it cannot run.
CANNOT_START_EXIT_CODE = 126
OVER_LIMIT_EXIT_CODE = 137
WATCH_SECONDS = 1
# On Ubuntu, systemd-oomd ends programs of a user after 20 seconds above 50 %; its own default is 30 seconds above 60 %.
HIGH_PRESSURE_PERCENT = 50
# The pressure is a mean over 10 seconds and needs up to 7 to fall below 50 % once the command has ended.
HIGH_PRESSURE_SECONDS = 10


def find_program(name: str) -> str | None:
    program = shutil.which(name)
    if program is None and sys.platform == "win32":
        # From Python 3.12 on, only a search for any file finds a script without an ending, such as gradlew.
        program = shutil.which(name, mode=os.F_OK)
    return program


def names_interpreter(program: str) -> bool:
    """Whether the file is a script whose first line names what runs it, such as #!/bin/sh."""
    try:
        with open(program, "rb") as file:
            return file.read(2) == b"#!"
    except OSError:
        # Windows starts the aliases of Microsoft Store programs, often `python3`, but lets nobody read them.
        return False


def find_git_bash() -> str | None:
    """The shell of Git for Windows; the first `bash` on PATH may be that of WSL, which has other paths and programs."""
    chosen = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if chosen:
        return chosen
    git = shutil.which("git")
    for folder in Path(git).parents if git else ():
        shell = folder / "bin" / "bash.exe"
        if shell.exists():
            return str(shell)
    return shutil.which("bash")


def resolve_command(command: list[str]) -> list[str]:
    """On Windows, names the file to start; the shell starts a script, since Windows does not read its first line."""
    if sys.platform != "win32":
        return command
    program = find_program(command[0]) or command[0]
    shell = find_git_bash() if names_interpreter(program) else None
    if shell is None:
        return [program, *command[1:]]
    # With `exec`, the interpreter of the first line reads the script; `bash SCRIPT` would read Python as shell code.
    return [shell, "-c", 'exec "$0" "$@"', program.replace("\\", "/"), *command[1:]]


def end_processes(system, members: dict[int, str]) -> None:
    kill_signal = getattr(signal, "SIGKILL", signal.SIGTERM)
    # A second look finds what the job started while its first processes were being ended.
    for _ in range(2):
        members = get_job_tree(system.list_processes(), members)
        for pid in members:
            try:
                os.kill(pid, kill_signal)
            except OSError:
                continue


class ShortageWatch:
    """Tells that memory runs out, shortly before the system ends programs itself."""

    def __init__(self, system):
        self.system = system
        self.pressure_percent = 0.0
        self.high_pressure_start_seconds: float | None = None

    def update_pressure(self, now_seconds: float) -> None:
        """Call it every second, also while the command is within its limit, since it measures how long a high pressure
        lasts."""
        self.pressure_percent = self.system.read_memory_pressure()
        if self.pressure_percent <= HIGH_PRESSURE_PERCENT:
            self.high_pressure_start_seconds = None
        elif self.high_pressure_start_seconds is None:
            self.high_pressure_start_seconds = now_seconds

    def find_shortage(self, now_seconds: float) -> str | None:
        """What shows that memory runs out, None while it does not."""
        memory = self.system.read_memory()
        if memory.is_nearly_used_up():
            return f"memory was nearly used up: {describe_memory(memory)}"
        start_seconds = self.high_pressure_start_seconds
        if start_seconds is None or now_seconds - start_seconds < HIGH_PRESSURE_SECONDS:
            return None
        return f"programs waited for memory {self.pressure_percent:.0f} % of the time: {describe_memory(memory)}"


def run_limited(command: list[str], limit_gb: int, system) -> int:
    """Runs the command, measures it and everything it started every second, and ends it when it is over the limit and
    memory runs out."""
    try:
        process = subprocess.Popen(resolve_command(command))
    except OSError as error:
        print(f"heavy: cannot start {command[0]}: {error.strerror}; a script needs a first line such as #!/bin/sh",
              file=sys.stderr)
        return CANNOT_START_EXIT_CODE
    # Ctrl-C reaches the command from the terminal too; `heavy` stays to return its exit code.
    signal.signal(signal.SIGINT, lambda *_: None)
    if sys.platform != "win32":
        for number in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, lambda received, _: process.send_signal(received))
    members: dict[int, str] = {}
    watch = ShortageWatch(system)
    while True:
        now_seconds = time.monotonic()
        watch.update_pressure(now_seconds)
        processes = system.list_processes()
        if not members and process.pid in processes:
            members = {process.pid: processes[process.pid].start}
        members = get_job_tree(processes, members)
        used_bytes = sum(processes[pid].memory_bytes for pid in members)
        if used_bytes > limit_gb * GIGABYTE and (shortage := watch.find_shortage(now_seconds)):
            end_processes(system, members)
            process.wait()
            print(f"heavy: ENDED at {used_bytes / GIGABYTE:.1f} GB, over its limit of {limit_gb} GB, "
                  f"because {shortage}", file=sys.stderr)
            return OVER_LIMIT_EXIT_CODE
        try:
            exit_code = process.wait(timeout=WATCH_SECONDS)
        except subprocess.TimeoutExpired:
            continue
        return exit_code if exit_code >= 0 else 128 - exit_code


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="heavy", usage="heavy GB COMMAND [ARGUMENT ...]\n       heavy --list",
                                     description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("limit_gb", type=int, nargs="?", metavar="GB", help=argparse.SUPPRESS)
    parser.add_argument("command", nargs=argparse.REMAINDER, metavar="COMMAND", help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    if arguments.list:
        return arguments
    if arguments.limit_gb is None or arguments.limit_gb < 1:
        parser.error("GB is a whole number from 1, the memory at which the command is ended")
    if not arguments.command:
        parser.error("name the command to start")
    if find_program(arguments.command[0]) is None:
        parser.error(f"command not found: {arguments.command[0]}")
    return arguments


def main() -> int:
    arguments = parse_arguments()
    system = get_system()
    if arguments.list:
        print(describe_memory(system.read_memory()))
        print(describe_sessions(find_sessions(system)))
        return 0
    return run_limited(arguments.command, arguments.limit_gb, system)


if __name__ == "__main__":
    print_utf8()
    sys.exit(main())
