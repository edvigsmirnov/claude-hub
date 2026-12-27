import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import memory_case  # noqa: F401  (puts the skill folder on the import path)
from memory_guard import systemd
from memory_guard.settings import GIGABYTE
from memory_guard.systems import Process, get_job_tree, get_system, hold_lock, parse_ps, parse_vm_stat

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

    def test_ps_lines_become_processes(self):
        self.assertEqual(parse_ps(PS), {
            1: Process(0, "Sat Dec 27 09:00:00 2026", 12000 * 1024),
            501: Process(1, "Sat Dec 27 09:05:10 2026", 200 * MEGABYTE),
        })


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

    def test_available_memory_is_part_of_the_total(self):
        total = self.system.get_total_bytes()
        available = self.system.get_available_bytes()
        self.assertGreater(total, GIGABYTE // 2)
        self.assertGreater(available, 0)
        self.assertLess(available, total)

    def test_a_child_shows_its_parent_a_fixed_start_and_its_memory(self):
        script = "data = bytearray(b'x') * (80 * 1024**2); print('ready', flush=True); input()"
        child = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL)
        self.addCleanup(child.communicate)
        self.assertEqual(child.stdout.readline().strip(), b"ready")
        processes = self.system.list_processes()
        self.assertIn(child.pid, get_job_tree(processes, {os.getpid(): processes[os.getpid()].start}))
        # A virtual environment on Windows puts a starter process between the test and the script.
        tree = get_job_tree(processes, {child.pid: processes[child.pid].start})
        used_bytes = sum(processes[pid].memory_bytes for pid in tree)
        self.assertGreaterEqual(used_bytes, 80 * MEGABYTE)
        self.assertLess(used_bytes, 400 * MEGABYTE)
        self.assertEqual(self.system.list_processes()[child.pid].start, processes[child.pid].start)


@unittest.skipUnless(sys.platform == "linux", "only Linux has systemd")
class SystemdAvailabilityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        user = os.getuid()
        self.connection = root / "run" / str(user) / "systemd" / "private"
        self.controllers = (root / "groups" / "user.slice" / f"user-{user}.slice" / f"user@{user}.service"
                            / "cgroup.controllers")
        for path, text in ((self.connection, ""), (self.controllers, "cpu memory pids\n")):
            path.parent.mkdir(parents=True)
            path.write_text(text)
        for patch in (mock.patch.object(systemd, "RUNTIME", root / "run"),
                      mock.patch.object(systemd, "GROUPS", root / "groups"),
                      mock.patch.object(systemd.shutil, "which", lambda name: f"/bin/{name}")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_systemd_that_may_limit_memory_is_available(self):
        self.assertTrue(systemd.is_available())

    def test_systemd_without_the_right_to_limit_memory_is_not_available(self):
        self.controllers.write_text("cpu pids\n")
        self.assertFalse(systemd.is_available())

    def test_systemd_with_a_missing_part_is_not_available(self):
        for path in (self.controllers, self.connection):
            with self.subTest(missing=path.name):
                path.unlink()
                self.assertFalse(systemd.is_available())
                path.write_text("memory\n")
        with mock.patch.object(systemd.shutil, "which", lambda name: None):
            self.assertFalse(systemd.is_available())


class LockTest(unittest.TestCase):
    def test_a_second_holder_waits_until_the_first_lets_go(self):
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "lock"
            has_entered = threading.Event()

            def enter():
                with hold_lock(lock):
                    has_entered.set()
            second = threading.Thread(target=enter, daemon=True)
            with hold_lock(lock):
                second.start()
                # With the lock this always runs the full time; without it the second holder enters at once.
                self.assertFalse(has_entered.wait(0.5))
            self.assertTrue(has_entered.wait(20))
            second.join()


if __name__ == "__main__":
    unittest.main()
