"""The memory groups of systemd, through which Linux itself limits a job. Only for Linux."""
import os
import shutil
import sys
from pathlib import Path

SLICE = "app-claude.slice"
GROUPS = Path("/sys/fs/cgroup")
RUNTIME = Path("/run/user")


def get_apps_group() -> Path:
    user = os.getuid()
    return GROUPS / "user.slice" / f"user-{user}.slice" / f"user@{user}.service" / "app.slice"


def is_available() -> bool:
    """Whether the systemd of this user runs and may limit memory; false in most containers."""
    if sys.platform != "linux" or shutil.which("systemd-run") is None:
        return False
    if not (RUNTIME / str(os.getuid()) / "systemd" / "private").exists():
        return False
    try:
        controllers = (get_apps_group().parent / "cgroup.controllers").read_text()
    except OSError:
        return False
    return "memory" in controllers.split()


def build_scope_command(command: list[str], unit: str, limit_gb: int) -> list[str]:
    return [
        "systemd-run", "--user", "--scope", "--quiet", "--collect", "--expand-environment=no",
        f"--slice={SLICE}", f"--unit={unit}", "-p", f"MemoryMax={limit_gb}G", "--", *command,
    ]  # fmt: skip


def read_used_bytes(unit: str) -> int | None:
    """The memory of the unit without the file cache, which Linux takes back when another program needs memory.

    None when the unit does not exist: not started yet, or all its processes have ended.
    """
    group = get_apps_group() / SLICE / unit
    try:
        total_bytes = int((group / "memory.current").read_text())
        kinds = dict(line.split() for line in (group / "memory.stat").read_text().splitlines())
    except OSError:
        return None
    # `file` holds the shared memory of programs too, which is no cache.
    return total_bytes - int(kinds["file"]) + int(kinds["shmem"])
