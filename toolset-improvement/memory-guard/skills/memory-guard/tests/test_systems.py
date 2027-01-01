import contextlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import memory_case  # noqa: F401  (puts the skill folder on the import path)
from memory_guard.systems import (
    GIGABYTE, Linux, Memory, Origin, Process, find_claude_pid, get_job_tree, get_system, parse_ps, parse_ps_texts,
    parse_swap_usage, parse_vm_stat,
)  # fmt: skip

MEGABYTE = 1024**2
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               10000.
Pages active:                            300000.
Pages inactive:                          290000.
Pages speculative:                         5000.
Pages wired down:                        100000.
Pages purgeable:                           2000.
"Translation faults":                 123456789.
File-backed pages:                        88000.
Anonymous pages:                         400000.
Pages occupied by compressor:            200000.
"""
PS = """    1     0  12000 Sat Dec 27 09:00:00 2026
  501     1 204800 Sat Dec 27 09:05:10 2026
"""


class ParseMacOutputTest(unittest.TestCase):
    def test_available_memory_is_free_cached_and_purgeable_pages(self):
        self.assertEqual(parse_vm_stat(VM_STAT), 100_000 * 16384)

    def test_swap_is_its_total_and_free_size(self):
        text = "total = 2048.00M  used = 512.50M  free = 1535.50M  (encrypted)\n"
        self.assertEqual(parse_swap_usage(text), (2048 * MEGABYTE, 3071 * MEGABYTE // 2))

    def test_ps_lines_become_processes(self):
        self.assertEqual(parse_ps(PS), {
            1: Process(0, "Sat Dec 27 09:00:00 2026", 12000 * 1024),
            501: Process(1, "Sat Dec 27 09:05:10 2026", 200 * MEGABYTE),
        })

    def test_ps_texts_keep_their_spaces(self):
        text = "    1 /sbin/launchd\n  501 /Applications/My App.app/My App\n  502 \n"
        self.assertEqual(parse_ps_texts(text), {1: "/sbin/launchd", 501: "/Applications/My App.app/My App", 502: ""})


class FindClaudePidTest(unittest.TestCase):
    def test_the_session_is_read_from_the_environment(self):
        cases = {
            "LANG=C\0CLAUDE_PID=501\0PATH=/bin\0": 501,
            "CLAUDE_PID=501\0": 501,
            "node server.js LANG=C CLAUDE_PID=501 PATH=/bin": 501,
            "grep CLAUDE_PID=7 file CLAUDE_PID=501": 501,
            "OLD_CLAUDE_PID=7\0CLAUDE_PID=\0": 0,
            "CLAUDE_PID=7x\0": 0,
            "": 0,
        }
        for environment, expected in cases.items():
            with self.subTest(environment=environment):
                self.assertEqual(find_claude_pid(environment), expected)


class LinuxTest(unittest.TestCase):
    """Reads a /proc folder that the test writes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.proc = Path(folder.name)
        self.control_groups = self.proc / "control-groups"
        self.system = Linux(self.proc, self.control_groups)

    def add_process(self, pid, **files):
        folder = self.proc / str(pid)
        folder.mkdir()
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8")

    def test_memory_and_swap_are_read(self):
        (self.proc / "meminfo").write_text(
            "MemTotal: 16 kB\nMemFree: 1 kB\nMemAvailable: 7 kB\nSwapTotal: 32 kB\nSwapFree: 25 kB\nHugePages_Total: 0\n")
        self.assertEqual(self.system.read_memory(), Memory(16 * 1024, 7 * 1024, 32 * 1024, 25 * 1024))

    def write_pressure(self, path, percent):
        path.parent.mkdir(parents=True)
        path.write_text(f"some avg10=90.00 avg60=3.00 avg300=4.00 total=9\n"
                        f"full avg10={percent} avg60=1.00 avg300=2.00 total=8\n")

    def test_the_memory_pressure_is_that_of_the_user_where_users_have_a_group(self):
        user_group = "user.slice/user-1000.slice/user@1000.service"
        self.write_pressure(self.control_groups / user_group / "memory.pressure", "74.02")
        self.write_pressure(self.proc / "pressure" / "memory", "12.50")
        cases = {
            f"/{user_group}/app.slice/run-1.scope": 74.02,
            f"/{user_group}": 74.02,
            "/system.slice/ssh.service": 12.5,
        }
        (self.proc / "self").mkdir()
        for group, expected in cases.items():
            with self.subTest(group=group):
                (self.proc / "self" / "cgroup").write_text(f"0::{group}\n")
                self.assertEqual(self.system.read_memory_pressure(), expected)

    def test_the_memory_pressure_is_0_where_the_system_does_not_tell_it(self):
        self.assertEqual(self.system.read_memory_pressure(), 0.0)

    def test_a_process_counts_its_own_and_shared_memory_and_swap_without_files(self):
        stat = f"601 (a) b) S 501 {' '.join(map(str, range(5, 22)))} 8400 0"
        status = "Name:\ta) b\nVmRSS:\t 700 kB\nRssAnon:\t 400 kB\nRssFile:\t 200 kB\nRssShmem:\t 100 kB\nVmSwap:\t 50 kB\n"
        self.add_process(601, stat=stat, status=status)
        self.assertEqual(self.system.list_processes(), {601: Process(501, "8400", 550 * 1024)})

    def test_a_process_that_ends_during_the_look_is_left_out(self):
        self.add_process(601)
        self.assertEqual(self.system.list_processes(), {})
        self.assertEqual(self.system.read_origins([601]), {})

    def test_the_name_is_that_of_the_program(self):
        cases = {
            "/usr/bin/java\0-Xmx2g\0-jar\0a.jar\0": "java",
            "/opt/google/chrome/chrome --type=gpu-process": "chrome",
            "nginx: worker process": "nginx",
            "-bash\0": "bash",
            "/srv/My Tools/run\0": "run",
            "": "kernel task",
        }
        for number, (command_line, expected) in enumerate(cases.items(), start=601):
            with self.subTest(command_line=command_line):
                self.add_process(number, cmdline=command_line, comm="kernel task\n", environ="CLAUDE_PID=501\0")
                self.assertEqual(self.system.read_origins([number]), {number: Origin(expected, 501)})


class JobTreeTest(unittest.TestCase):
    PROCESSES = {
        1: Process(0, "a", 0), 10: Process(1, "b", 0), 11: Process(10, "c", 0), 12: Process(11, "d", 0),
        20: Process(1, "e", 0),
    }

    def test_tree_holds_everything_the_job_started_and_nothing_else(self):
        self.assertEqual(get_job_tree(self.PROCESSES, {10: "b"}), {10: "b", 11: "c", 12: "d"})

    def test_a_process_whose_parent_ended_stays_in_the_job(self):
        left = {1: Process(0, "a", 0), 12: Process(1, "d", 0)}
        self.assertEqual(get_job_tree(left, {10: "b", 11: "c", 12: "d"}), {12: "d"})

    def test_a_later_process_with_the_same_id_is_not_in_the_job(self):
        self.assertEqual(get_job_tree(self.PROCESSES, {10: "earlier"}), {})


class ThisSystemTest(unittest.TestCase):
    """Reads the computer the tests run on, whichever system that is."""

    def setUp(self):
        self.system = get_system()

    @contextlib.contextmanager
    def start_child(self, script, **environment):
        """A Python process that has run the script and waits; yields its process id."""
        child = subprocess.Popen([sys.executable, "-c", f"{script}; print('ready', flush=True); input()"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 env={**os.environ, **environment})
        try:
            self.assertEqual(child.stdout.readline().strip(), b"ready")
            yield child.pid
        finally:
            child.communicate()

    def test_available_memory_and_free_swap_are_part_of_their_totals(self):
        memory = self.system.read_memory()
        self.assertGreater(memory.total_bytes, GIGABYTE // 2)
        self.assertGreater(memory.available_bytes, 0)
        self.assertLess(memory.available_bytes, memory.total_bytes)
        self.assertGreaterEqual(memory.swap_free_bytes, 0)
        self.assertLessEqual(memory.swap_free_bytes, memory.swap_total_bytes)

    def test_a_child_shows_its_parent_a_fixed_start_and_its_memory(self):
        with self.start_child("data = bytearray(b'x') * (80 * 1024**2)") as pid:
            processes = self.system.list_processes()
            self.assertIn(pid, get_job_tree(processes, {os.getpid(): processes[os.getpid()].start}))
            # A virtual environment on Windows puts a starter process between the test and the script.
            tree = get_job_tree(processes, {pid: processes[pid].start})
            used_bytes = sum(processes[member].memory_bytes for member in tree)
            self.assertGreaterEqual(used_bytes, 80 * MEGABYTE)
            self.assertLess(used_bytes, 400 * MEGABYTE)
            self.assertEqual(self.system.list_processes()[pid].start, processes[pid].start)

    def test_a_child_shows_its_name(self):
        with self.start_child("pass") as pid:
            self.assertIn("python", self.system.read_origins([pid])[pid].name.lower())

    @unittest.skipIf(sys.platform == "win32", "Windows does not show the environment of another process")
    def test_a_child_shows_the_session_in_its_environment(self):
        with self.start_child("pass", CLAUDE_PID="4321") as pid:
            self.assertEqual(self.system.read_origins([pid])[pid].claude_pid, 4321)


if __name__ == "__main__":
    unittest.main()
