"""The running heavy jobs of all sessions and whether another one fits beside them.

Each job has a file in the jobs folder, named by the id of its process. A file whose job has ended stays until the
next reservation deletes it, since a job that was killed cannot clean up.
"""
import contextlib
import dataclasses
import enum
import json
import os
import time
from pathlib import Path

from memory_guard import systemd
from memory_guard.files import write_whole_file
from memory_guard.settings import GIGABYTE, Settings
from memory_guard.systems import get_job_tree, hold_lock

MAX_ENDED_LINES = 20
# What a finished command left running below this, such as the adb server, holds no reservation.
MIN_LEFT_OPEN_BYTES = GIGABYTE // 4
# A program is small right after its start, so what a command left running counts whole until its job is this old.
SETTLE_SECONDS = 30
# Programs that run until someone closes them, although their command has not ended.
STAYING_PROGRAMS = ("emulator", "emulator.exe")


@dataclasses.dataclass(frozen=True)
class Job:
    name: str
    reserved_gb: int
    pid: int
    start: str
    # The systemd unit that limits the job, "" when `heavy` watches it or nothing limits it.
    unit: str = ""
    # The Claude Code process whose session started the job, 0 outside Claude Code.
    claude_pid: int = 0
    # What the command left running when it ended, as {process id: start}, for a job without a unit.
    left_running: dict[str, str] = dataclasses.field(default_factory=dict)
    # When the session was last asked to close what it left open, in seconds since 1970.
    reminded_at: float = 0
    # When the job started, in seconds since 1970.
    started_at: float = 0


class Owner(enum.Enum):
    """The session that started a job, seen from the session that asks."""

    THIS_SESSION = enum.auto()
    OTHER_SESSION = enum.auto()
    CLOSED_SESSION = enum.auto()
    NO_SESSION = enum.auto()


@dataclasses.dataclass(frozen=True)
class RunningJob:
    job: Job
    used_bytes: int
    # A program worth closing stays after its command, or never ends by itself: a Unity Editor, an emulator, a daemon.
    is_left_open: bool
    owner: Owner
    # The name of the other session that started the job, "" for every other owner and when the name is unknown.
    session_name: str


def get_cache_folder() -> Path:
    return Path.home() / ".cache" / "memory-guard"


def get_job_path(pid: int) -> Path:
    return get_cache_folder() / "jobs" / f"{pid}.json"


@contextlib.contextmanager
def hold_queue():
    """Holds the queue, so that no other job starts between a look at the running jobs and a reservation."""
    folder = get_cache_folder()
    (folder / "jobs").mkdir(parents=True, exist_ok=True)
    with hold_lock(folder / "lock"):
        yield


def get_own_claude_pid() -> int:
    claude_pid = os.environ.get("CLAUDE_PID", "")
    return int(claude_pid) if claude_pid.isdigit() else 0


def find_owner(claude_pid: int, processes) -> Owner:
    if not claude_pid:
        return Owner.NO_SESSION
    if claude_pid == get_own_claude_pid():
        return Owner.THIS_SESSION
    return Owner.OTHER_SESSION if claude_pid in processes else Owner.CLOSED_SESSION


def find_session_name(claude_pid: int) -> str:
    """The name of the session that runs in this Claude Code process, "" when it is unknown."""
    # Claude Code documents neither the file nor its fields, so a change there only costs the name.
    folder = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        name = json.loads((folder / "sessions" / f"{claude_pid}.json").read_text(encoding="utf-8"))["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return name if isinstance(name, str) else ""


def read_job(path: Path) -> Job | None:
    try:
        return Job(**json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def find_running_jobs(processes) -> list[RunningJob]:
    running = []
    for path in sorted(get_job_path(0).parent.glob("*.json")):
        job = read_job(path)
        if job is None:
            continue
        # A unit outlives the process that started it for as long as something the job left behind runs in it.
        used_bytes = systemd.read_used_bytes(job.unit) if job.unit else None
        if used_bytes is None:
            members = {int(pid): start for pid, start in job.left_running.items()} or {job.pid: job.start}
            tree = get_job_tree(processes, members)
            if not tree:
                continue
            used_bytes = sum(processes[pid].memory_bytes for pid in tree)
        is_command_running = job.pid in processes and processes[job.pid].start == job.start
        has_ended = bool(job.left_running) or not is_command_running
        has_left_small = has_ended and used_bytes < MIN_LEFT_OPEN_BYTES
        if has_left_small and not 0 <= time.time() - job.started_at < SETTLE_SECONDS:
            continue
        is_left_open = has_ended and not has_left_small or job.name in STAYING_PROGRAMS
        owner = find_owner(job.claude_pid, processes)
        session_name = find_session_name(job.claude_pid) if owner is Owner.OTHER_SESSION else ""
        running.append(RunningJob(job, used_bytes, is_left_open, owner, session_name))
    return running


def add_job(job: Job, running: list[RunningJob]) -> None:
    """Reserves the memory of the job and deletes the files of ended jobs. Only inside hold_queue."""
    kept = {get_job_path(other.job.pid) for other in running}
    for path in get_job_path(0).parent.glob("*.json"):
        if path not in kept:
            path.unlink(missing_ok=True)
    write_job(job)


def write_job(job: Job) -> None:
    """Only inside hold_queue. The file is replaced whole, since `heavy --check` reads it without the queue."""
    write_whole_file(get_job_path(job.pid), json.dumps(dataclasses.asdict(job)))


def remove_ended_job(job: Job) -> None:
    """Frees the reservation at the end of `heavy`, unless the command left something running."""
    path = get_job_path(job.pid)
    with hold_queue():
        current = read_job(path)
        if current is None or not current.left_running:
            path.unlink(missing_ok=True)


def get_ended_log_path() -> Path:
    return get_cache_folder() / "ended.log"


def log_ended_job(message: str) -> None:
    """Keeps the newest jobs that `heavy` ended over their limit, for `/memory-guard status`."""
    path = get_ended_log_path()
    with hold_queue():
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        lines.append(f"{time.strftime('%Y-%m-%d %H:%M')} {message}")
        write_whole_file(path, "\n".join(lines[-MAX_ENDED_LINES:]) + "\n")


def describe_job(entry: RunningJob) -> str:
    facts = [f"reserves {entry.job.reserved_gb} GB", f"uses {entry.used_bytes / GIGABYTE:.1f} GB"]
    if entry.is_left_open:
        facts.append("left open")
    if entry.owner is Owner.THIS_SESSION:
        facts.append("by this session")
    elif entry.owner is Owner.CLOSED_SESSION:
        facts.append("by a closed session")
    elif entry.session_name:
        facts.append(f'by session "{entry.session_name}"')
    return f"{entry.job.name} ({', '.join(facts)})"


def describe_jobs(running: list[RunningJob]) -> str:
    if not running:
        return "no heavy job is running"
    return "running: " + ", ".join(map(describe_job, running))


def suggest_ways_to_room(running: list[RunningJob]) -> list[str]:
    """What the session that got no room can do about the programs that only stay open."""
    ways = []
    for entry in running:
        if not entry.is_left_open:
            continue
        name = entry.job.name
        if entry.owner is Owner.THIS_SESSION:
            ways.append(f"this session left {name} open; close it when the current step no longer needs it")
        elif entry.owner is Owner.CLOSED_SESSION:
            ways.append(f"{name} was left open by a session that is closed; ask the user whether to close it")
        elif entry.session_name:
            ways.append(f'ask session "{entry.session_name}" once, with SendMessage, to close {name} if it no longer '
                        "needs it; do not close it yourself")
    return ways


def find_reservation_obstacle(wanted_gb: int, running: list[RunningJob], settings: Settings) -> str | None:
    reserved_gb = sum(entry.job.reserved_gb for entry in running)
    if reserved_gb + wanted_gb <= settings.jobs_gb:
        return None
    return f"{wanted_gb} GB do not fit into the {settings.jobs_gb} GB for heavy jobs; {describe_jobs(running)}"


def find_obstacle(wanted_gb: int, running: list[RunningJob], settings: Settings, available_bytes: int) -> str | None:
    """Why the job cannot start now, or None when it can."""
    obstacle = find_reservation_obstacle(wanted_gb, running, settings)
    if obstacle:
        return obstacle
    still_to_grow = sum(max(0, entry.job.reserved_gb * GIGABYTE - entry.used_bytes) for entry in running)
    left_bytes = available_bytes - still_to_grow
    needed_gb = wanted_gb + settings.free_gb
    if left_bytes >= needed_gb * GIGABYTE:
        return None
    return (
        f"{left_bytes / GIGABYTE:.1f} GB of memory are available and {needed_gb} GB are needed "
        f"({settings.free_gb} of them stay free for the desktop); {describe_jobs(running)}"
    )
