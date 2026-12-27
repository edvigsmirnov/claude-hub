"""The files through which systemd limits every command of Claude Code, not only the heavy ones."""
import os
import re
from pathlib import Path

from memory_guard.settings import Settings
from memory_guard.systemd import SLICE

# Stands in one of the first two lines of each command and systemd file that `on` writes; `on` and `off` leave such a
# file alone without it.
MARKER = "# Written by /memory-guard on; /memory-guard off removes it."
SHELL_PREFIX_VARIABLE = "CLAUDE_CODE_SHELL_PREFIX"

SLICE_TEXT = """{marker}
[Unit]
Description=Commands of Claude Code sessions

[Slice]
MemoryMax={jobs_gb}G
MemorySwapMax={swap_gb}G
# Ordinary programs have 100, so the desktop stays usable while the commands are busy.
CPUWeight=30
"""

TERMINAL_TEXT = """{marker}
# Under memory pressure systemd-oomd ends other groups first, and a terminal only when nothing else is left.
[Scope]
ManagedOOMPreference=avoid
"""

# A copy with fixed numbers, not a link: sessions that still run after the item is removed start every command
# through this file and would have no working shell without it.
SHELL_PREFIX_TEXT = """#!/bin/bash
{marker}
# Runs one shell command for Claude Code ({variable}), which passes the whole command line as $1.
# Hooks, the status line and MCP servers start unchanged: only commands of the Bash tool load a shell snapshot.
if [[ $1 == *shell-snapshots* && -S /run/user/$UID/systemd/private ]]; then
  exec systemd-run --user --scope --quiet --collect --expand-environment=no --slice={slice} \\
    -p MemoryMax={command_gb}G -- bash -c "$1"
fi
exec bash -c "$1"
"""


def get_units_folder() -> Path:
    return Path.home() / ".config" / "systemd" / "user"


def get_shell_prefix_path() -> Path:
    return Path.home() / ".local" / "bin" / "claude-limited"


def find_terminal_prefix(group_text: str) -> str | None:
    """The part of the unit name that all windows of the terminal share, from the /proc/<pid>/cgroup of Claude Code.

    "ptyxis-spawn-" for ".../ptyxis-spawn-6b50d660-01bd-4351-a9f7-ea5b57e4d167.scope"; None when Claude Code runs in
    no unit of a terminal, as in the desktop app or over SSH.
    """
    name = group_text.strip().rsplit("/", 1)[-1]
    match = re.fullmatch(r"([\w.\\-]+-)(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|\d+)\.scope", name)
    if match is None or match[1].startswith(("run-", "session-", "heavy-")):
        return None
    return match[1]


def read_terminal_prefix() -> str | None:
    claude_pid = os.environ.get("CLAUDE_PID", "")
    if not claude_pid.isdigit():
        return None
    try:
        return find_terminal_prefix(Path(f"/proc/{claude_pid}/cgroup").read_text())
    except OSError:
        return None


def build_unit_files(settings: Settings, terminal_prefix: str | None) -> dict[Path, str]:
    folder = get_units_folder()
    files = {
        folder / SLICE: SLICE_TEXT.format(marker=MARKER, jobs_gb=settings.jobs_gb, swap_gb=settings.swap_gb),
    }
    if terminal_prefix:
        path = folder / f"{terminal_prefix}.scope.d" / "memory-guard.conf"
        files[path] = TERMINAL_TEXT.format(marker=MARKER)
    return files


def find_unit_files() -> list[Path]:
    """The unit files that an earlier `on` wrote."""
    folder = get_units_folder()
    candidates = [folder / SLICE, *folder.glob("*.scope.d/memory-guard.conf")]
    return [path for path in candidates if is_own_file(path)]


def is_own_file(path: Path) -> bool:
    try:
        return MARKER in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def build_shell_prefix(settings: Settings) -> str:
    return SHELL_PREFIX_TEXT.format(
        marker=MARKER, variable=SHELL_PREFIX_VARIABLE, slice=SLICE, command_gb=settings.command_gb
    )
