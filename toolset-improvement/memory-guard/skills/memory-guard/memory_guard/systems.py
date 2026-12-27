"""What the queue needs from each operating system: free memory, the running processes, a file lock
and output that Claude Code can read."""
import contextlib
import dataclasses
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LOCK_POLL_SECONDS = 0.05


@dataclasses.dataclass(frozen=True)
class Process:
    parent: int
    # Differs between two processes that had the same id one after the other. Only ever compared for equality.
    start: str
    memory_bytes: int


class Linux:
    def __init__(self, proc: Path = Path("/proc")):
        self.proc = proc

    def read_memory(self, name: str) -> int:
        for line in (self.proc / "meminfo").read_text().splitlines():
            if line.startswith(f"{name}:"):
                return int(line.split()[1]) * 1024
        raise RuntimeError(f"{self.proc}/meminfo has no {name} line")

    def get_total_bytes(self) -> int:
        return self.read_memory("MemTotal")

    def get_available_bytes(self) -> int:
        return self.read_memory("MemAvailable")

    def list_processes(self) -> dict[int, Process]:
        page_bytes = os.sysconf("SC_PAGE_SIZE")
        processes = {}
        for folder in self.proc.iterdir():
            if not folder.name.isdigit():
                continue
            try:
                stat = (folder / "stat").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            # The name in parentheses may hold spaces, so fields count from its end: state, parent, ...
            fields = stat.rsplit(")", 1)[-1].split()
            processes[int(folder.name)] = Process(int(fields[1]), fields[19], int(fields[21]) * page_bytes)
        return processes


def run_tool(*command: str) -> str:
    """Runs a tool of the system with English output."""
    environment = {**os.environ, "LC_ALL": "C"}
    return subprocess.run(command, capture_output=True, text=True, check=True, env=environment).stdout


def parse_vm_stat(text: str) -> int:
    """The bytes macOS can hand out without compressing or swapping: free, cached file and purgeable pages."""
    page_bytes = int(re.search(r"page size of (\d+) bytes", text)[1])
    pages = dict(re.findall(r"^(.+?):\s+(\d+)\.?$", text, re.MULTILINE))
    return page_bytes * sum(int(pages[name]) for name in ("Pages free", "File-backed pages", "Pages purgeable"))


def parse_ps(text: str) -> dict[int, Process]:
    processes = {}
    for line in text.splitlines():
        pid, parent, resident_kilobytes, start = line.split(None, 3)
        processes[int(pid)] = Process(int(parent), start.strip(), int(resident_kilobytes) * 1024)
    return processes


class MacOS:
    def get_total_bytes(self) -> int:
        return int(run_tool("/usr/sbin/sysctl", "-n", "hw.memsize"))

    def get_available_bytes(self) -> int:
        return parse_vm_stat(run_tool("/usr/bin/vm_stat"))

    def list_processes(self) -> dict[int, Process]:
        return parse_ps(run_tool("/bin/ps", "-axo", "pid=,ppid=,rss=,lstart="))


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


@contextlib.contextmanager
def hold_lock(path: Path):
    """Waits for the lock on the file and holds it for the block; it also ends with the process."""
    with open(path, "a+b") as file:
        if sys.platform == "win32":
            import msvcrt

            file.seek(0)
            while True:
                try:
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(LOCK_POLL_SECONDS)
            try:
                yield
            finally:
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX)
            yield
