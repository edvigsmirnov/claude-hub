"""The programs that each Claude Code session runs, and the memory they use."""
import dataclasses
import enum
import json
import os
import sys
from pathlib import Path

from memory_guard.systems import GIGABYTE, Memory, Process

# Smaller programs, such as language servers and shells, are not worth closing.
MIN_PROGRAM_BYTES = GIGABYTE // 4


class Owner(enum.IntEnum):
    """Whose programs they are, seen from the session that asks; in the order of the list."""

    THIS_SESSION = enum.auto()
    OTHER_SESSION = enum.auto()
    CLOSED_SESSION = enum.auto()


@dataclasses.dataclass(frozen=True)
class Program:
    """All processes of one name that one session started."""

    name: str
    memory_bytes: int
    process_count: int
    # The command that started it has ended, as after a Unity Editor or a build daemon went to the background.
    is_left_open: bool


@dataclasses.dataclass(frozen=True)
class Session:
    claude_pid: int
    owner: Owner
    # "" when it is unknown.
    name: str
    # The largest first.
    programs: list[Program]

    @property
    def memory_bytes(self) -> int:
        return sum(program.memory_bytes for program in self.programs)


def get_own_claude_pid() -> int:
    """The Claude Code process this runs in, 0 outside Claude Code."""
    claude_pid = os.environ.get("CLAUDE_PID", "")
    return int(claude_pid) if claude_pid.isdigit() else 0


def read_session_names(processes: dict[int, Process]) -> dict[int, str]:
    """The names of the running sessions by the id of their Claude Code process, "" for one without a name."""
    # Claude Code documents neither the files nor their fields, so a change there may only cost the names.
    folder = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "sessions"
    names = {}
    for path in folder.glob("*.json"):
        if not path.stem.isdigit() or int(path.stem) not in processes:
            continue
        claude_pid = int(path.stem)
        try:
            session = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            session = None
        if not isinstance(session, dict):
            session = {}
        start = session.get("procStart")
        # A crash leaves the file, and a later process can get the id. Only on Linux both starts have the same form.
        if sys.platform == "linux" and start and start != processes[claude_pid].start:
            continue
        name = session.get("name")
        names[claude_pid] = name if isinstance(name, str) else ""
    return names


def list_ancestors(pid: int, processes: dict[int, Process]) -> list[int]:
    """The running parents of the process, the nearest first."""
    ancestors = []
    parent = processes[pid].parent
    while parent in processes and parent != pid and parent not in ancestors:
        ancestors.append(parent)
        parent = processes[parent].parent
    return ancestors


def find_sessions(system) -> list[Session]:
    """The sessions that run programs from MIN_PROGRAM_BYTES on: this one, then the others, then closed ones."""
    processes = system.list_processes()
    origins = system.read_origins(processes)
    names = read_session_names(processes)
    own_claude_pid = get_own_claude_pid()
    claude_pids = {*names, own_claude_pid} - {0}
    groups: dict[int, dict[tuple[str, bool], list[int]]] = {}
    for pid, origin in origins.items():
        ancestors = list_ancestors(pid, processes)
        claude_pid = next((ancestor for ancestor in ancestors if ancestor in claude_pids), 0)
        is_left_open = not claude_pid
        if is_left_open:
            # The variable inherited from the session is all that is left. Browsers clear it in their child processes.
            inherited = (origins[member].claude_pid for member in (pid, *ancestors) if member in origins)
            claude_pid = next(filter(None, inherited), 0)
        if claude_pid:
            sizes = groups.setdefault(claude_pid, {}).setdefault((origin.name, is_left_open), [])
            sizes.append(processes[pid].memory_bytes)
    sessions = []
    for claude_pid, group in groups.items():
        programs = [Program(name, sum(sizes), len(sizes), is_left_open)
                    for (name, is_left_open), sizes in group.items() if sum(sizes) >= MIN_PROGRAM_BYTES]
        if not programs:
            continue
        programs.sort(key=lambda program: -program.memory_bytes)
        if claude_pid == own_claude_pid:
            owner = Owner.THIS_SESSION
        else:
            owner = Owner.OTHER_SESSION if claude_pid in processes else Owner.CLOSED_SESSION
        sessions.append(Session(claude_pid, owner, names.get(claude_pid, ""), programs))
    return sorted(sessions, key=lambda session: (session.owner, -session.memory_bytes))


def describe_memory(memory: Memory) -> str:
    text = f"{memory.available_bytes / GIGABYTE:.1f} of {memory.total_bytes / GIGABYTE:.1f} GB of memory available"
    if not memory.swap_total_bytes:
        return f"{text}, no swap"
    swap = f"{memory.swap_free_bytes / GIGABYTE:.1f} of {memory.swap_total_bytes / GIGABYTE:.1f} GB of swap free"
    return f"{text}, {swap}"


def describe_program(program: Program) -> str:
    facts = []
    if program.process_count > 1:
        facts.append(f"{program.process_count} processes")
    if program.is_left_open:
        facts.append("left open")
    text = f"{program.name} {program.memory_bytes / GIGABYTE:.1f} GB"
    return f"{text} ({', '.join(facts)})" if facts else text


def describe_session(session: Session) -> str:
    if session.owner is Owner.THIS_SESSION:
        title = "this session"
    elif session.owner is Owner.CLOSED_SESSION:
        title = "a closed session"
    else:
        title = f'session "{session.name}"' if session.name else f"session of process {session.claude_pid}"
    return f"{title}: {', '.join(map(describe_program, session.programs))}"


def describe_sessions(sessions: list[Session]) -> str:
    if not sessions:
        return f"no session runs a program of {MIN_PROGRAM_BYTES / GIGABYTE} GB or more"
    return "\n".join(map(describe_session, sessions))
