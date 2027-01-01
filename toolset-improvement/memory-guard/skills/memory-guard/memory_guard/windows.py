"""Memory and processes on Windows, read through its system libraries."""
import contextlib
import ctypes
from collections.abc import Iterable
from ctypes import wintypes

from memory_guard.systems import Memory, Origin, Process

SNAPSHOT_PROCESSES = 0x2
QUERY_LIMITED_INFORMATION = 0x1000
INVALID_HANDLE = ctypes.c_void_p(-1).value


class MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD), ("load_percent", wintypes.DWORD),
        ("total_physical", ctypes.c_ulonglong), ("available_physical", ctypes.c_ulonglong),
        ("total_page_file", ctypes.c_ulonglong), ("available_page_file", ctypes.c_ulonglong),
        ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong),
        ("available_extended_virtual", ctypes.c_ulonglong),
    ]  # fmt: skip


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
        ("name", wintypes.WCHAR * 260),
    ]  # fmt: skip


class MemoryCounters(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("page_faults", wintypes.DWORD),
        ("peak_working_set", ctypes.c_size_t), ("working_set", ctypes.c_size_t),
        ("peak_paged_pool", ctypes.c_size_t), ("paged_pool", ctypes.c_size_t),
        ("peak_nonpaged_pool", ctypes.c_size_t), ("nonpaged_pool", ctypes.c_size_t),
        ("page_file", ctypes.c_size_t), ("peak_page_file", ctypes.c_size_t),
        ("private", ctypes.c_size_t),
    ]  # fmt: skip


def load_kernel():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MemoryStatus)]
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for name in ("Process32FirstW", "Process32NextW"):
        getattr(kernel, name).argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    return kernel


class Windows:
    def __init__(self):
        self.kernel = load_kernel()

    def read_memory_status(self) -> MemoryStatus:
        status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
        if not self.kernel.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise ctypes.WinError(ctypes.get_last_error())
        return status

    def read_memory(self) -> Memory:
        """The swap is estimated: Windows tells how much programs may ask for in all, not what is in its page files."""
        status = self.read_memory_status()
        swap_total_bytes = max(0, status.total_page_file - status.total_physical)
        swap_free_bytes = max(0, status.available_page_file - status.available_physical)
        return Memory(status.total_physical, status.available_physical, swap_total_bytes,
                      min(swap_free_bytes, swap_total_bytes))

    def read_memory_pressure(self) -> float:
        """Always 0: Windows has no such figure."""
        return 0.0

    def list_processes(self) -> dict[int, Process]:
        processes = {pid: self.read_process(pid, parent) for pid, (parent, _) in self.read_snapshot().items()}
        # Windows keeps the parent id after the parent has ended, and a newer process may have that id by then.
        for pid, process in processes.items():
            parent = processes.get(process.parent)
            if parent and int(parent.start) > int(process.start):
                processes[pid] = Process(0, process.start, process.memory_bytes)
        return processes

    def read_origins(self, pids: Iterable[int]) -> dict[int, Origin]:
        """Without sessions, since Windows does not show the environment of another process."""
        snapshot = self.read_snapshot()
        return {pid: Origin(snapshot[pid][1], 0) for pid in pids if pid in snapshot}

    def read_snapshot(self) -> dict[int, tuple[int, str]]:
        """The parent and the name of every process."""
        snapshot = self.kernel.CreateToolhelp32Snapshot(SNAPSHOT_PROCESSES, 0)
        if snapshot == INVALID_HANDLE:
            raise ctypes.WinError(ctypes.get_last_error())
        entries = {}
        with contextlib.closing(Handle(self.kernel, snapshot)):
            entry = ProcessEntry(size=ctypes.sizeof(ProcessEntry))
            found = self.kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            while found:
                entries[entry.pid] = (entry.parent, entry.name)
                found = self.kernel.Process32NextW(snapshot, ctypes.byref(entry))
        return entries

    def read_process(self, pid: int, parent: int) -> Process:
        """Start "0" and no memory for a process of the system or another user, which Windows does not open."""
        process = self.kernel.OpenProcess(QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return Process(parent, "0", 0)
        with contextlib.closing(Handle(self.kernel, process)):
            created, ended, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
            times = (ctypes.byref(time) for time in (created, ended, kernel_time, user_time))
            has_times = self.kernel.GetProcessTimes(process, *times)
            start = (created.dwHighDateTime << 32) + created.dwLowDateTime if has_times else 0
            counters = MemoryCounters(size=ctypes.sizeof(MemoryCounters))
            has_memory = self.kernel.K32GetProcessMemoryInfo(process, ctypes.byref(counters), counters.size)
            return Process(parent, str(start), counters.private if has_memory else 0)


class Handle:
    def __init__(self, kernel, handle):
        self.kernel, self.handle = kernel, handle

    def close(self):
        self.kernel.CloseHandle(self.handle)
