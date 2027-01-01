"""A test case with a home folder of its own and a computer whose memory, processes and sessions the test sets."""
import contextlib
import io
import json
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL))

from memory_guard.systems import GIGABYTE, Memory, Origin, Process


class FakeSystem:
    """16 GB of memory and 8 GB of swap, available_gb and swap_free_gb of them left. A test adds the processes."""

    def __init__(self, available_gb=12.0):
        self.available_gb = available_gb
        self.swap_free_gb = 6.0
        self.pressure_percent = 0.0
        self.processes = {}
        self.origins = {}

    def read_memory(self):
        return Memory(16 * GIGABYTE, int(self.available_gb * GIGABYTE), 8 * GIGABYTE, int(self.swap_free_gb * GIGABYTE))

    def read_memory_pressure(self):
        return self.pressure_percent

    def list_processes(self):
        return dict(self.processes)

    def read_origins(self, pids):
        return {pid: self.origins[pid] for pid in pids}


class MemoryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.start_patch(mock.patch.dict(os.environ, {"HOME": folder.name, "USERPROFILE": folder.name}))
        # Set when the tests run inside a Claude Code session.
        for name in ("CLAUDE_PID", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_ENTRYPOINT"):
            os.environ.pop(name, None)
        self.system = FakeSystem()
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            if hasattr(signal, name):
                number = getattr(signal, name)
                self.addCleanup(signal.signal, number, signal.getsignal(number))

    def start_patch(self, patch):
        started = patch.start()
        self.addCleanup(patch.stop)
        return started

    def add_process(self, pid, name, used_gb=0.0, parent=1, claude_pid=0):
        """claude_pid: the session in the environment of the process."""
        self.system.processes[pid] = Process(parent, f"start of {pid}", int(used_gb * GIGABYTE))
        self.system.origins[pid] = Origin(name, claude_pid)

    def add_session(self, pid, name):
        """A Claude Code process with the file that Claude Code keeps about it."""
        self.add_process(pid, "claude", 0.4)
        self.write_session_file(pid, json.dumps({"pid": pid, "name": name}))

    def write_session_file(self, pid, text):
        path = self.home / ".claude" / "sessions" / f"{pid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_main(self, module, *arguments):
        """Runs main of the module with the arguments; returns its exit code, output and error output."""
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["script", *map(str, arguments)]), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            try:
                code = module.main()
            except SystemExit as stop:
                code = stop.code
        return code or 0, output.getvalue(), errors.getvalue()

    def run_hook(self, module, **fields):
        """Runs the hook with the fields as its input; returns its answer, or None when it stays silent."""
        text = json.dumps(fields, ensure_ascii=False)
        # The encoding Python gives stdin on a Windows in English.
        stdin = io.TextIOWrapper(io.BytesIO(text.encode()), encoding="cp1252")
        with mock.patch.object(sys, "stdin", stdin):
            code, output, errors = self.run_main(module)
        self.assertEqual((code, errors), (0, ""))
        return json.loads(output) if output else None
