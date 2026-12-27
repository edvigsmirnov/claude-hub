"""A test case with a home folder of its own and a computer whose memory and processes the test sets."""
import contextlib
import io
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL))

from memory_guard import jobs, systemd
from memory_guard.settings import GIGABYTE
from memory_guard.systems import Process


class FakeSystem:
    """16 GB, of which available_gb are free; this process is the only one until a test adds others."""

    def __init__(self, available_gb=12.0):
        self.available_gb = available_gb
        self.processes = {os.getpid(): Process(0, "test", 0)}

    def get_total_bytes(self):
        return 16 * GIGABYTE

    def get_available_bytes(self):
        return int(self.available_gb * GIGABYTE)

    def list_processes(self):
        return dict(self.processes)


class MemoryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.start_patch(mock.patch.dict(os.environ, {"HOME": folder.name, "USERPROFILE": folder.name}))
        # Set when the tests run inside a heavy job or a Claude Code session.
        for name in ("MEMORY_GUARD_JOB", "CLAUDE_PID"):
            os.environ.pop(name, None)
        self.set_systemd(False)
        self.system = FakeSystem()
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            if hasattr(signal, name):
                number = getattr(signal, name)
                self.addCleanup(signal.signal, number, signal.getsignal(number))

    def start_patch(self, patch):
        started = patch.start()
        self.addCleanup(patch.stop)
        return started

    def set_systemd(self, is_available):
        self.start_patch(mock.patch.object(systemd, "is_available", lambda: is_available))

    def add_running_job(self, name, reserved_gb, used_gb=0.0, pid=1001):
        """A job of another session whose process runs."""
        self.system.processes[pid] = Process(0, "other", int(used_gb * GIGABYTE))
        with jobs.hold_queue():
            running = jobs.find_running_jobs(self.system.list_processes())
            jobs.add_job(jobs.Job(name, reserved_gb, pid, "other"), running)

    def run_main(self, module, *arguments):
        """Runs main of the module with the arguments; returns its exit code, output and error output."""
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["script", *map(str, arguments)]), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            try:
                code = module.main()
            except SystemExit as stop:
                code = stop.code
        if isinstance(code, str):
            errors.write(code)
            code = 1
        return code or 0, output.getvalue(), errors.getvalue()
