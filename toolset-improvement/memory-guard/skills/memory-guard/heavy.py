#!/usr/bin/env python3
"""Starts a memory-hungry command once enough memory is free, and ends it when it goes over its limit.

Usage:
  heavy [--wait SECONDS] [--limit GB | --no-limit] GB COMMAND [ARGUMENT ...]
  heavy --check GB     exit code 0 when GB fit beside the running jobs, starts nothing
  heavy --list         the running jobs

GB is the memory the job reserves while it runs. --limit is the memory at which the job is ended, GB when left out;
--no-limit only reserves, for a command that starts a systemd group with a limit of its own; on Linux with systemd any
other command keeps the limit of an ordinary command. The settings file ~/.config/memory-guard/settings.json holds how
much all jobs may reserve together and how much stays free for the desktop.

On Linux with systemd the limit does not count swap. On other systems the job is measured every second, so a fast one
can pass its limit for a moment, and memory that its processes share counts once for each of them.

Exit codes: the command's own; 75 when there was no room after --wait seconds (default 90) and nothing started; 137
when the job went over its limit, or 143 when it ran in a shell on Linux with systemd.
"""
import argparse
import dataclasses
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from memory_guard import jobs, systemd
from memory_guard.settings import GIGABYTE, Settings, SettingsError, load_settings
from memory_guard.systems import get_job_tree, get_system, print_utf8

NO_ROOM_EXIT_CODE = 75
# What a shell returns for a file that it cannot run.
CANNOT_START_EXIT_CODE = 126
OVER_LIMIT_EXIT_CODE = 137
QUEUE_POLL_SECONDS = 2
WATCH_SECONDS = 1
# The first looks follow quickly, since a launcher may end at once and leave its program running.
FIRST_WATCH_SECONDS = 0.05
LOGGED_COMMAND_LENGTH = 100
# Set for the command of a job, so that a script in it that calls `heavy` again does not wait for its own job.
JOB_VARIABLE = "MEMORY_GUARD_JOB"


def is_inside_job(processes) -> bool:
    job_pid = os.environ.get(JOB_VARIABLE, "")
    if not job_pid.isdigit():
        return False
    return any(entry.job.pid == int(job_pid) for entry in jobs.find_running_jobs(processes))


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


def report_no_start(command: list[str], error: OSError) -> int:
    print(f"heavy: cannot start {command[0]}: {error.strerror}; a script needs a first line such as #!/bin/sh",
          file=sys.stderr)
    return CANNOT_START_EXIT_CODE


def run_unlimited(command: list[str]) -> int:
    try:
        if sys.platform != "win32":
            os.execvp(command[0], command)
        return subprocess.run(resolve_command(command), check=False).returncode
    except OSError as error:
        return report_no_start(command, error)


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


def keep_left_running(job: jobs.Job, members: dict[int, str], system) -> None:
    """Lets the job count on while something its ended command started, such as a Unity Editor, still runs."""
    left = get_job_tree(system.list_processes(), members)
    if left:
        with jobs.hold_queue():
            jobs.write_job(dataclasses.replace(job, left_running={str(pid): start for pid, start in left.items()}))


def run_watched(command: list[str], job: jobs.Job, limit_gb: int | None, system) -> int:
    """Runs the command, measures it and everything it started every second, and ends it over the limit.

    None is no limit. A limit ends with the command: nothing watches what it leaves running.
    """
    try:
        process = subprocess.Popen(resolve_command(command))
    except OSError as error:
        return report_no_start(command, error)
    # Ctrl-C reaches the command from the terminal too; `heavy` stays to return its exit code.
    signal.signal(signal.SIGINT, lambda *_: None)
    if sys.platform != "win32":
        for number in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, lambda received, _: process.send_signal(received))
    members: dict[int, str] = {}
    pause_seconds = min(FIRST_WATCH_SECONDS, WATCH_SECONDS)
    while True:
        processes = system.list_processes()
        if not members and process.pid in processes:
            members = {process.pid: processes[process.pid].start}
        members = get_job_tree(processes, members)
        used_bytes = sum(processes[pid].memory_bytes for pid in members)
        if limit_gb is not None and used_bytes > limit_gb * GIGABYTE:
            end_processes(system, members)
            process.wait()
            message = f"ENDED at {used_bytes / GIGABYTE:.1f} GB, over its limit of {limit_gb} GB"
            jobs.log_ended_job(f"{message}: {' '.join(command)[:LOGGED_COMMAND_LENGTH]}")
            print(f"heavy: {message}", file=sys.stderr)
            return OVER_LIMIT_EXIT_CODE
        try:
            exit_code = process.wait(timeout=pause_seconds)
        except subprocess.TimeoutExpired:
            pause_seconds = min(2 * pause_seconds, WATCH_SECONDS)
            continue
        keep_left_running(job, members, system)
        return exit_code if exit_code >= 0 else 128 - exit_code


def reserve(name: str, arguments: argparse.Namespace, settings: Settings, system) -> jobs.Job:
    """Waits for room and reserves it for this process; exits when there is none after the wait."""
    deadline = time.monotonic() + arguments.wait
    has_reported = False
    while True:
        with jobs.hold_queue():
            processes = system.list_processes()
            running = jobs.find_running_jobs(processes)
            available_bytes = system.get_available_bytes()
            obstacle = jobs.find_obstacle(arguments.reserved_gb, running, settings, available_bytes)
            if obstacle is None:
                pid = os.getpid()
                has_unit = arguments.limit is not None and systemd.is_available()
                unit = f"heavy-{arguments.reserved_gb}g-{name}-{pid}.scope" if has_unit else ""
                job = jobs.Job(name, arguments.reserved_gb, pid, processes[pid].start, unit,
                               jobs.get_own_claude_pid(), started_at=time.time())
                jobs.add_job(job, running)
                return job
        if time.monotonic() >= deadline:
            print(f"heavy: NOT STARTED after {arguments.wait} s: {obstacle}", file=sys.stderr)
            print("heavy: do other work and try again later, or run it in the background with --wait 1800.",
                  file=sys.stderr)
            for way in jobs.suggest_ways_to_room(running):
                print(f"heavy: {way}", file=sys.stderr)
            sys.exit(NO_ROOM_EXIT_CODE)
        if not has_reported:
            print(f"heavy: waiting up to {arguments.wait} s: {obstacle}", file=sys.stderr, flush=True)
            has_reported = True
        time.sleep(QUEUE_POLL_SECONDS)


def start(arguments: argparse.Namespace, settings: Settings, system) -> int:
    command = arguments.command
    name = re.sub(r"[^A-Za-z0-9_.]+", "_", os.path.basename(command[0]))
    job = reserve(name, arguments, settings, system)
    os.environ[JOB_VARIABLE] = str(job.pid)
    if settings.cpu_list and sys.platform == "linux":
        command = ["taskset", "-c", settings.cpu_list, *command]
    try:
        if job.unit:
            command = systemd.build_scope_command(command, job.unit, arguments.limit)
            os.execvp(command[0], command)
        return run_watched(command, job, arguments.limit, system)
    finally:
        jobs.remove_ended_job(job)


def parse_arguments(settings: Settings) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="heavy", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wait", type=int, default=90, metavar="SECONDS")
    limits = parser.add_mutually_exclusive_group()
    limits.add_argument("--limit", type=int, metavar="GB")
    limits.add_argument("--no-limit", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("reserved_gb", type=int, nargs="?", metavar="GB")
    parser.add_argument("command", nargs=argparse.REMAINDER, metavar="COMMAND")
    arguments = parser.parse_args()
    if arguments.list:
        return arguments
    if arguments.reserved_gb is None or not 1 <= arguments.reserved_gb <= settings.jobs_gb:
        parser.error(f"GB is a whole number from 1 to {settings.jobs_gb}, the memory for all heavy jobs together")
    if not arguments.no_limit:
        if arguments.limit is None:
            arguments.limit = arguments.reserved_gb
        if not arguments.reserved_gb <= arguments.limit <= settings.jobs_gb:
            parser.error(f"--limit lies between GB and {settings.jobs_gb}")
    if not arguments.check:
        if not arguments.command:
            parser.error("name the command to start")
        if find_program(arguments.command[0]) is None:
            parser.error(f"command not found: {arguments.command[0]}")
    return arguments


def main() -> int:
    system = get_system()
    try:
        settings = load_settings(system.get_total_bytes())
    except SettingsError as error:
        sys.exit(f"heavy: {error}")
    arguments = parse_arguments(settings)
    if arguments.list:
        print(jobs.describe_jobs(jobs.find_running_jobs(system.list_processes())))
        return 0
    if arguments.check:
        running = jobs.find_running_jobs(system.list_processes())
        obstacle = jobs.find_reservation_obstacle(arguments.reserved_gb, running, settings)
        if obstacle:
            print(obstacle)
            return NO_ROOM_EXIT_CODE
        return 0
    if is_inside_job(system.list_processes()):
        return run_unlimited(arguments.command)
    return start(arguments, settings, system)


if __name__ == "__main__":
    print_utf8()
    sys.exit(main())
