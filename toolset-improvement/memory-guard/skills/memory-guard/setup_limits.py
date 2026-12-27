#!/usr/bin/env python3
"""Turns the memory limits on and off for this user and shows their state.

Usage:
  setup_limits.py propose        the limits that fit this computer, and what `on` would change; changes nothing
  setup_limits.py on [options]   writes the limits, the `heavy` command and, on Linux with systemd, the systemd files
  setup_limits.py off            removes what `on` wrote
  setup_limits.py status         the limits, the running jobs and the last commands ended over a limit

Options of `on`, in whole GB; a value left out stays as set, or is the proposed one:
  --jobs GB      what all heavy jobs may use together
  --free GB      what stays free for the desktop when a job starts
  --command GB   Linux with systemd: the memory of one ordinary command
  --swap GB      Linux with systemd: the swap of all commands together
  --cpus LIST    Linux: the processors heavy jobs may use, such as 2-7,14-19; "" for all
"""
import argparse
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent
sys.path.insert(0, str(SKILL))

from memory_guard import jobs, linux_files, systemd
from memory_guard.files import write_whole_file
from memory_guard.settings import (
    GIGABYTE, Settings, SettingsError, check_settings, get_settings_path, load_settings, propose_settings,
    save_settings,
)
from memory_guard.systems import get_system, print_utf8

KILL_LOG_COMMAND = ("journalctl", "-k", "-g", "Killed process", "--since", "-7d", "-n", "5", "--no-pager",
                    "-o", "short-iso")
# Names the Python that ran `on`, the only one known to work: the first `python3` on PATH may be the older one of a
# project, and Windows often has none.
SHELL_LAUNCHER_TEXT = """#!/bin/sh
{marker}
python="{python}"
# An update or a deleted environment can remove that Python.
[ -x "$python" ] || python=python3
exec "$python" -I "{script}" "$@"
"""


class SetupError(Exception):
    """The setup stopped before it changed anything; the message says why and what to do."""


def get_launcher_path() -> Path:
    return Path.home() / ".local" / "bin" / "heavy"


def get_claude_settings_path() -> Path:
    folder = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(folder) if folder else Path.home() / ".claude") / "settings.json"


def get_claude_settings_backup_path() -> Path:
    """The settings of Claude Code from before `on` changed them."""
    return get_claude_settings_path().with_name("settings.json.before-memory-guard")


def quote_for_cmd(path: str) -> str:
    """The path in quotes for a .cmd file, with the home folder as a variable.

    cmd.exe reads the file in the code page of the computer, which garbles a user name such as Jürgen.
    """
    home = Path.home()
    start = ""
    if Path(path).is_relative_to(home):
        start, path = "%USERPROFILE%/", Path(path).relative_to(home).as_posix()
    return f'"{start}{path.replace("%", "%%")}"'


def build_launchers(python: str) -> dict[Path, str]:
    script = (SKILL / "heavy.py").as_posix()
    launcher = get_launcher_path()
    launchers = {launcher: SHELL_LAUNCHER_TEXT.format(marker=linux_files.MARKER, python=python, script=script)}
    if sys.platform == "win32":
        command = f"{quote_for_cmd(python)} -I {quote_for_cmd(script)} %*"
        launchers[launcher.with_suffix(".cmd")] = f"@rem {linux_files.MARKER}\n@{command}\n"
    return launchers


def read_launcher_python() -> str:
    """The Python that the `heavy` command starts, or the one that runs this script when no command names one."""
    try:
        match = re.search(r'^python="(.+)"$', get_launcher_path().read_text(encoding="utf-8"), re.MULTILINE)
    except OSError:
        match = None
    return match[1] if match else Path(sys.executable).as_posix()


def read_claude_settings() -> dict:
    path = get_claude_settings_path()
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise SetupError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(settings, dict) or not isinstance(settings.get("env", {}), dict):
        raise SetupError(f"{path} is no Claude Code settings file: it, or its env, is no JSON object")
    return settings


def write_claude_settings(settings: dict) -> None:
    write_whole_file(get_claude_settings_path(), json.dumps(settings, indent=2, ensure_ascii=False) + "\n")


def set_shell_prefix(is_on: bool) -> None:
    settings = read_claude_settings()
    environment = settings.get("env", {})
    wanted = str(linux_files.get_shell_prefix_path())
    current = environment.get(linux_files.SHELL_PREFIX_VARIABLE)
    if is_on and current != wanted:
        if get_claude_settings_path().exists():
            shutil.copy2(get_claude_settings_path(), get_claude_settings_backup_path())
        write_claude_settings({**settings, "env": {**environment, linux_files.SHELL_PREFIX_VARIABLE: wanted}})
    elif not is_on and current == wanted:
        del environment[linux_files.SHELL_PREFIX_VARIABLE]
        if not environment:
            del settings["env"]
        write_claude_settings(settings)


def check_cpu_list(cpu_list: str) -> None:
    """Lets `taskset` judge the list, since it starts every heavy job with it and knows the processors of this computer."""
    if not cpu_list or sys.platform != "linux":
        return
    try:
        result = subprocess.run(["taskset", "-c", cpu_list, "true"], capture_output=True, text=True, check=False)
    except FileNotFoundError as error:
        raise SetupError("--cpus needs the program `taskset`, which this computer does not have") from error
    if result.returncode != 0:
        reason = result.stderr.strip().partition("\n")[0]
        raise SetupError(f"heavy jobs cannot run on the processors \"{cpu_list}\" ({reason}); a list looks like 0-3 or "
                         "2-7,14-19, and \"\" stands for all")


def check_can_turn_on(files: dict[Path, str], has_systemd: bool) -> None:
    foreign = [path for path in files if path.exists() and not linux_files.is_own_file(path)]
    if foreign:
        raise SetupError("these files exist and were not written by /memory-guard on; move them away first: "
                         + ", ".join(map(str, foreign)))
    if not has_systemd:
        return
    prefix = read_claude_settings().get("env", {}).get(linux_files.SHELL_PREFIX_VARIABLE)
    if prefix not in (None, str(linux_files.get_shell_prefix_path())):
        raise SetupError(f"{get_claude_settings_path()} already sets {linux_files.SHELL_PREFIX_VARIABLE} to {prefix}; "
                         "remove it first, since only one program can start the commands")


def reload_systemd() -> list[str]:
    """Lets systemd read its files again; returns the note for the report when it does not answer."""
    try:
        result = subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, text=True, check=False)
    except OSError as error:
        reason = str(error)
    else:
        if result.returncode == 0:
            return []
        reason = result.stderr.strip() or f"exit code {result.returncode}"
    return [f"note: systemd did not read its files again ({reason}); the change to them applies from the next login on"]


def turn_on(settings: Settings) -> list[str]:
    check_settings(settings)
    check_cpu_list(settings.cpu_list)
    has_systemd = systemd.is_available()
    terminal_prefix = linux_files.read_terminal_prefix() if has_systemd else None
    files = build_launchers(Path(sys.executable).as_posix())
    if has_systemd:
        files |= linux_files.build_unit_files(settings, terminal_prefix)
        files[linux_files.get_shell_prefix_path()] = linux_files.build_shell_prefix(settings)
    check_can_turn_on(files, has_systemd)
    save_settings(settings)
    for path, text in files.items():
        write_whole_file(path, text, 0o755 if path.parent == get_launcher_path().parent else None)
    report = [f"wrote {path}" for path in (get_settings_path(), *files)]
    if has_systemd:
        report += reload_systemd()
        # Last, so that no session starts its commands through a file that does not exist yet.
        set_shell_prefix(True)
        report.append(f"set {linux_files.SHELL_PREFIX_VARIABLE} in {get_claude_settings_path()}")
        if not any(path.suffix == ".conf" for path in linux_files.find_unit_files()):
            report.append("note: Claude Code runs in no known terminal here, so terminals get no protection from "
                          "systemd-oomd; run `on` in a terminal to add it")
    if any(path.suffix == ".cmd" and not text.isascii() for path, text in files.items()):
        report.append("note: `heavy` works in Git Bash, but not in PowerShell and cmd, since the path of Python or of "
                      "this skill has special letters outside your user folder; move it to use `heavy` there")
    if shutil.which("heavy") is None:
        report.append(f"note: {get_launcher_path().parent} is not on PATH, so `heavy` is not found; add it to PATH")
    return report


def turn_off() -> list[str]:
    set_shell_prefix(False)
    launcher = get_launcher_path()
    unit_files = linux_files.find_unit_files()
    paths = [path for path in (launcher, launcher.with_suffix(".cmd"), *unit_files) if linux_files.is_own_file(path)]
    report = []
    settings_path = get_settings_path()
    if settings_path.exists():
        values = " ".join(settings_path.read_text(encoding="utf-8").split())
        settings_path.unlink()
        report.append(f"removed {settings_path}, which held {values}")
    for path in paths:
        path.unlink()
        report.append(f"removed {path}")
        if path.parent.name.endswith(".scope.d") and not any(path.parent.iterdir()):
            path.parent.rmdir()
    if unit_files:
        report += reload_systemd()
    prefix = linux_files.get_shell_prefix_path()
    if linux_files.is_own_file(prefix):
        report.append(f"kept {prefix}: running sessions still start their commands through it; delete it after every "
                      "Claude Code session has been restarted")
    backup = get_claude_settings_backup_path()
    if backup.exists():
        report.append(f"kept {backup}: the Claude Code settings from before `on`; delete it when you do not need them")
    return report or ["the memory limits were not on"]


def describe_settings(settings: Settings, has_systemd: bool) -> list[str]:
    lines = [
        f"--jobs {settings.jobs_gb}: heavy jobs use at most {settings.jobs_gb} GB together",
        f"--free {settings.free_gb}: a job starts only when {settings.free_gb} GB stay free for the desktop",
    ]
    if has_systemd:
        lines += [
            f"--command {settings.command_gb}: one ordinary command ends at {settings.command_gb} GB",
            f"--swap {settings.swap_gb}: all commands together use at most {settings.swap_gb} GB of swap",
        ]
    if sys.platform == "linux":
        lines.append(f"--cpus \"{settings.cpu_list}\": processors for heavy jobs" + ("" if settings.cpu_list else ": all"))
    return lines


def describe_proposal(system) -> list[str]:
    total_bytes = system.get_total_bytes()
    has_systemd = systemd.is_available()
    lines = [f"memory: {total_bytes / GIGABYTE:.1f} GB, {system.get_available_bytes() / GIGABYTE:.1f} GB available"]
    lines += describe_settings(propose_settings(total_bytes), has_systemd)
    lines.append("systemd: " + ("limits every command of Claude Code" if has_systemd else
                                "not available, so only jobs started through heavy are limited"))
    return lines


def shorten_kill_line(line: str) -> str:
    """The time, name and memory from a line of the Linux log about a process ended over a limit."""
    match = re.match(r"(\S{10})T(\d\d:\d\d).*Killed process \d+ \((.+?)\).*anon-rss:(\d+)kB", line)
    return f"{match[1]} {match[2]} {match[3]} at {int(match[4]) / 1024**2:.1f} GB" if match else line


def read_ended_commands() -> list[str]:
    log = jobs.get_ended_log_path()
    lines = log.read_text(encoding="utf-8").splitlines()[-5:] if log.exists() else []
    if systemd.is_available() and shutil.which("journalctl"):
        result = subprocess.run(KILL_LOG_COMMAND, capture_output=True, text=True, check=False)
        lines += [shorten_kill_line(line) for line in result.stdout.splitlines() if "Killed process" in line]
    return lines


def describe_status(system) -> list[str]:
    if not get_settings_path().exists():
        return ["the memory limits are off; /memory-guard on turns them on"]
    settings = load_settings(system.get_total_bytes())
    has_systemd = systemd.is_available()
    lines = ["the memory limits are on", *describe_settings(settings, has_systemd)]
    expected = build_launchers(read_launcher_python())
    if has_systemd:
        expected[linux_files.get_shell_prefix_path()] = linux_files.build_shell_prefix(settings)
        expected |= linux_files.build_unit_files(settings, None)
        prefix = read_claude_settings().get("env", {}).get(linux_files.SHELL_PREFIX_VARIABLE)
        if prefix != str(linux_files.get_shell_prefix_path()):
            lines.append(f"problem: {linux_files.SHELL_PREFIX_VARIABLE} is not set, so ordinary commands have no limit")
    for path, text in expected.items():
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            lines.append(f"problem: {path} is missing or differs from these limits; run /memory-guard on again")
    if shutil.which("heavy") is None:
        lines.append(f"problem: `heavy` is not found; add {get_launcher_path().parent} to PATH")
    lines.append(jobs.describe_jobs(jobs.find_running_jobs(system.list_processes())))
    ended = read_ended_commands()
    lines += ["ended over a limit lately:", *ended] if ended else ["no command was ended over a limit lately"]
    return lines


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("propose", "off", "status"):
        actions.add_parser(name)
    on = actions.add_parser("on")
    for option in ("jobs", "free", "command", "swap"):
        on.add_argument(f"--{option}", type=int, dest=f"{option}_gb", metavar="GB")
    on.add_argument("--cpus", dest="cpu_list", metavar="LIST")
    return parser.parse_args()


def main() -> int:
    arguments = parse_arguments()
    system = get_system()
    try:
        if arguments.action == "propose":
            lines = describe_proposal(system)
        elif arguments.action == "on":
            chosen = {field.name: getattr(arguments, field.name) for field in dataclasses.fields(Settings)}
            chosen = {name: value for name, value in chosen.items() if value is not None}
            lines = turn_on(dataclasses.replace(load_settings(system.get_total_bytes()), **chosen))
        elif arguments.action == "off":
            lines = turn_off()
        else:
            lines = describe_status(system)
    except (SetupError, SettingsError) as error:
        sys.exit(f"memory-guard: {error}")
    except OSError as error:
        sys.exit(f"memory-guard: stopped before the end: {error}; solve this and run the same action again")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    print_utf8()
    sys.exit(main())
