"""What each operating system tells about its memory and its processes, and output that Claude Code can read."""
import dataclasses
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

GIGABYTE = 1024**3
# Below this share of the memory, another heavy program is likely to push others into swap.
SHORT_SHARE = 1 / 4
# With at most this share of both memory and swap left, earlyoom, which some Linux systems run, ends programs.
NEARLY_USED_UP_SHARE = 1 / 10
# Claude Code sets it for the commands of its Bash tool, and everything they start inherits it.
SESSION_VARIABLE = re.compile(r"(?:^|[\0\s])CLAUDE_PID=(\d+)(?=[\0\s]|$)")
# Some programs write one text over their whole command line: "/opt/chrome --type=gpu" or "nginx: worker process".
END_OF_PROGRAM_PATH = re.compile(r"\0| -|: ")
# The control group with all programs of a user, whose memory pressure systemd-oomd watches.
USER_GROUP = re.compile(r"^0::/(.*?/user@\d+\.service)(?=/|$)", re.MULTILINE)


@dataclasses.dataclass(frozen=True)
class Memory:
    total_bytes: int
    # What programs can still get without moving others to swap.
    available_bytes: int
    # macOS enlarges its swap when it needs more, so there it is only the current size.
    swap_total_bytes: int
    swap_free_bytes: int

    def is_short(self, needed_bytes: int = 0) -> bool:
        return self.available_bytes < max(needed_bytes, self.total_bytes * SHORT_SHARE)

    def is_nearly_used_up(self) -> bool:
        return (self.available_bytes <= self.total_bytes * NEARLY_USED_UP_SHARE
                and self.swap_free_bytes <= self.swap_total_bytes * NEARLY_USED_UP_SHARE)


@dataclasses.dataclass(frozen=True)
class Process:
    parent: int
    # Differs between two processes that had the same id one after the other. Only ever compared for equality.
    start: str
    memory_bytes: int


@dataclasses.dataclass(frozen=True)
class Origin:
    """What a process runs and which session started it."""

    name: str
    # The Claude Code process named in its environment, 0 when there is none or the system does not show it.
    claude_pid: int


def parse_kilobytes(text: str) -> dict[str, int]:
    """The lines "Name:  123 kB" of a Linux status file, in bytes."""
    return {name: int(size) * 1024 for name, size in re.findall(r"^(\w+):\s+(\d+) kB$", text, re.MULTILINE)}


def find_claude_pid(environment: str) -> int:
    """environment: variables separated by NUL or spaces, which may follow a command line."""
    found = SESSION_VARIABLE.findall(environment)
    return int(found[-1]) if found else 0


class Linux:
    def __init__(self, proc: Path = Path("/proc"), control_groups: Path = Path("/sys/fs/cgroup")):
        self.proc = proc
        self.control_groups = control_groups

    def read_file(self, pid: int | str, name: str) -> str:
        """The text, "" when the process has ended or belongs to another user."""
        try:
            return (self.proc / str(pid) / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def read_memory(self) -> Memory:
        sizes = parse_kilobytes((self.proc / "meminfo").read_text())
        return Memory(sizes["MemTotal"], sizes["MemAvailable"], sizes["SwapTotal"], sizes["SwapFree"])

    def read_memory_pressure(self) -> float:
        """Percent of the last 10 seconds in which all programs of the user waited for memory at the same time, or all
        programs of the computer where users have no group of their own; 0 when the system does not tell."""
        group = USER_GROUP.search(self.read_file("self", "cgroup"))
        path = self.control_groups / group[1] / "memory.pressure" if group else self.proc / "pressure" / "memory"
        try:
            share = re.search(r"^full avg10=([\d.]+)", path.read_text(), re.MULTILINE)
        except OSError:
            return 0.0
        return float(share[1]) if share else 0.0

    def list_processes(self) -> dict[int, Process]:
        processes = {}
        for folder in self.proc.iterdir():
            if not folder.name.isdigit():
                continue
            pid = int(folder.name)
            # The name in parentheses may hold spaces, so fields count from its end: state, parent, ...
            fields = self.read_file(pid, "stat").rsplit(")", 1)[-1].split()
            if not fields:
                continue
            sizes = parse_kilobytes(self.read_file(pid, "status"))
            # Without files, which Linux can drop; with swap, or a job would shrink while Linux moves it there.
            memory_bytes = sum(sizes.get(name, 0) for name in ("RssAnon", "RssShmem", "VmSwap"))
            processes[pid] = Process(int(fields[1]), fields[19], memory_bytes)
        return processes

    def read_origins(self, pids: Iterable[int]) -> dict[int, Origin]:
        origins = {}
        for pid in pids:
            path = END_OF_PROGRAM_PATH.split(self.read_file(pid, "cmdline"), maxsplit=1)[0]
            name = os.path.basename(path).lstrip("-") or self.read_file(pid, "comm").strip()
            if name:
                origins[pid] = Origin(name, find_claude_pid(self.read_file(pid, "environ")))
        return origins


def run_tool(*command: str) -> str:
    """Runs a tool of the system with English output."""
    environment = {**os.environ, "LC_ALL": "C"}
    return subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", check=True,
                          env=environment).stdout


def parse_vm_stat(text: str) -> int:
    """The bytes macOS can hand out without compressing or swapping: free, cached file and purgeable pages."""
    page_bytes = int(re.search(r"page size of (\d+) bytes", text)[1])
    pages = dict(re.findall(r"^(.+?):\s+(\d+)\.?$", text, re.MULTILINE))
    return page_bytes * sum(int(pages[name]) for name in ("Pages free", "File-backed pages", "Pages purgeable"))


def parse_swap_usage(text: str) -> tuple[int, int]:
    """The total and the free bytes of a line such as "total = 2048.00M  used = 512.50M  free = 1535.50M"."""
    megabytes = dict(re.findall(r"(\w+) = ([\d.]+)M", text))
    return tuple(int(float(megabytes[name]) * 1024**2) for name in ("total", "free"))


def parse_ps(text: str) -> dict[int, Process]:
    processes = {}
    for line in text.splitlines():
        pid, parent, resident_kilobytes, start = line.split(None, 3)
        processes[int(pid)] = Process(int(parent), start.strip(), int(resident_kilobytes) * 1024)
    return processes


def parse_ps_texts(text: str) -> dict[int, str]:
    """The lines "  123 any text" as {123: "any text"}."""
    return {int(pid): value.strip() for pid, value in re.findall(r"^\s*(\d+) (.*)$", text, re.MULTILINE)}


class MacOS:
    def read_memory(self) -> Memory:
        total_bytes = int(run_tool("/usr/sbin/sysctl", "-n", "hw.memsize"))
        swap_total_bytes, swap_free_bytes = parse_swap_usage(run_tool("/usr/sbin/sysctl", "-n", "vm.swapusage"))
        return Memory(total_bytes, parse_vm_stat(run_tool("/usr/bin/vm_stat")), swap_total_bytes, swap_free_bytes)

    def read_memory_pressure(self) -> float:
        """Always 0: macOS has no such figure."""
        return 0.0

    def list_processes(self) -> dict[int, Process]:
        return parse_ps(run_tool("/bin/ps", "-axo", "pid=,ppid=,rss=,lstart="))

    def read_origins(self, pids: Iterable[int]) -> dict[int, Origin]:
        paths = parse_ps_texts(run_tool("/bin/ps", "-axo", "pid=,comm="))
        # -E adds the environment to the command line, except for the programs of macOS itself.
        commands = parse_ps_texts(run_tool("/bin/ps", "-axEwwo", "pid=,command="))
        return {pid: Origin(os.path.basename(paths[pid]).lstrip("-"), find_claude_pid(commands.get(pid, "")))
                for pid in pids if paths.get(pid)}


def get_system():
    if sys.platform == "win32":
        from memory_guard.windows import Windows

        return Windows()
    return MacOS() if sys.platform == "darwin" else Linux()


def print_utf8() -> None:
    """Lets print write what Claude Code reads. Python on Windows would fail on a session name in another alphabet."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")


def get_job_tree(processes: dict[int, Process], members: dict[int, str]) -> dict[int, str]:
    """The processes of a job as {id: start}: its members that still run and everything they started.

    Pass the result of the last call as members: a process whose parent has ended is known only from there.
    """
    tree = {pid: start for pid, start in members.items() if pid in processes and processes[pid].start == start}
    children: dict[int, list[int]] = {}
    for pid, process in processes.items():
        children.setdefault(process.parent, []).append(pid)
    open_pids = list(tree)
    while open_pids:
        for child in children.get(open_pids.pop(), []):
            if child not in tree:
                tree[child] = processes[child].start
                open_pids.append(child)
    return tree
