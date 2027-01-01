import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from memory_case import SKILL, MemoryCase
import heavy
from memory_guard.systems import GIGABYTE, Process, get_system


class HeavyCase(MemoryCase):
    def setUp(self):
        super().setUp()
        self.start_patch(mock.patch.object(heavy, "get_system", lambda: self.system))

    def run_heavy(self, *arguments):
        return self.run_main(heavy, *arguments)


class ArgumentsTest(HeavyCase):
    def test_wrong_arguments_are_refused_with_the_reason(self):
        cases = [
            ((), "GB is a whole number from 1"),
            ((0, "command"), "GB is a whole number from 1"),
            (("npm", "test"), "invalid int value: 'npm'"),
            ((2,), "name the command to start"),
            ((2, "no-such-command-here"), "command not found: no-such-command-here"),
        ]
        for arguments, reason in cases:
            with self.subTest(arguments=arguments):
                code, _, errors = self.run_heavy(*arguments)
                self.assertEqual(code, 2)
                self.assertIn(reason, errors)

    def test_options_after_the_command_belong_to_the_command(self):
        script = "import sys; raise SystemExit(len(sys.argv))"
        self.assertEqual(self.run_heavy(1, sys.executable, "-c", script, "--list", "--help"), (3, "", ""))


class ListTest(HeavyCase):
    def test_the_list_shows_the_memory_and_the_programs_of_each_session(self):
        self.add_session(502, "map-editor")
        self.add_process(601, "Unity", 5.5, claude_pid=502)
        self.assertEqual(self.run_heavy("--list"), (0, (
            "12.0 of 16.0 GB of memory available, 6.0 of 8.0 GB of swap free\n"
            'session "map-editor": Unity 5.5 GB (left open)\n'
        ), ""))


class ShortageTest(MemoryCase):
    def find_shortage(self, pressures):
        """What the watch finds after one reading of the pressure, in percent, each second."""
        watch = heavy.ShortageWatch(self.system)
        for second, percent in enumerate(pressures):
            self.system.pressure_percent = percent
            watch.update_pressure(second)
        return watch.find_shortage(len(pressures) - 1)

    def test_memory_runs_out_when_a_tenth_of_both_memory_and_swap_is_left(self):
        cases = [
            (1.6, 0.8, "memory was nearly used up: 1.6 of 16.0 GB of memory available, 0.8 of 8.0 GB of swap free"),
            (1.6, 0.9, None),
            (1.7, 0.8, None),
        ]
        for available_gb, swap_free_gb, expected in cases:
            with self.subTest(available_gb=available_gb, swap_free_gb=swap_free_gb):
                self.system.available_gb, self.system.swap_free_gb = available_gb, swap_free_gb
                self.assertEqual(self.find_shortage([0]), expected)

    def test_memory_runs_out_when_programs_wait_for_it_more_than_half_of_the_time_for_10_seconds(self):
        self.system.available_gb = 2.0
        shortage = ("programs waited for memory 74 % of the time: "
                    "2.0 of 16.0 GB of memory available, 6.0 of 8.0 GB of swap free")
        cases = {
            "for 10 seconds": ([74] * 11, shortage),
            "for 9 seconds": ([74] * 10, None),
            "exactly half of the time": ([50] * 30, None),
            "twice for 8 seconds": ([74] * 9 + [50] + [74] * 9, None),
            "until a second ago": ([74] * 30 + [50], None),
        }
        for name, (pressures, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.find_shortage(pressures), expected)


class LimitTest(HeavyCase):
    def setUp(self):
        super().setUp()
        self.start_patch(mock.patch.object(heavy, "WATCH_SECONDS", 0.05))

    def report_memory(self, used_gb):
        """Lets each process of this computer, all of them real, appear to use used_gb."""
        real = get_system()

        def list_processes():
            return {pid: Process(process.parent, process.start, int(used_gb * GIGABYTE))
                    for pid, process in real.list_processes().items()}
        self.system.list_processes = list_processes

    def wait_until(self, condition, what):
        deadline = time.monotonic() + 20
        while not condition():
            self.assertLess(time.monotonic(), deadline, f"no {what} after 20 s")
            time.sleep(0.02)

    def test_a_job_returns_the_exit_code_of_its_command(self):
        self.assertEqual(self.run_heavy(2, sys.executable, "-c", "raise SystemExit(7)"), (7, "", ""))

    def test_a_job_starts_at_once_although_no_memory_is_free(self):
        self.system.available_gb = 0
        self.assertEqual(self.run_heavy(2, sys.executable, "-c", "raise SystemExit(7)"), (7, "", ""))

    def test_a_job_over_its_limit_goes_on_while_memory_is_left(self):
        self.report_memory(1.5)
        self.system.available_gb = 2.0
        script = "import time; time.sleep(0.5); raise SystemExit(3)"
        self.assertEqual(self.run_heavy(1, sys.executable, "-c", script), (3, "", ""))

    def test_a_job_over_its_limit_is_ended_when_programs_wait_for_memory(self):
        self.report_memory(1.5)
        self.start_patch(mock.patch.object(heavy, "HIGH_PRESSURE_SECONDS", 0.1))
        self.system.pressure_percent = 74.0
        code, _, errors = self.run_heavy(1, sys.executable, "-c", "import time; time.sleep(60)")
        self.assertEqual(code, 137)
        self.assertRegex(errors, r"^heavy: ENDED at \d+\.\d GB, over its limit of 1 GB, because programs waited for "
                                 r"memory 74 % of the time: ")

    def test_a_job_over_its_limit_is_ended_with_everything_it_started(self):
        self.report_memory(1.5)
        self.system.available_gb, self.system.swap_free_gb = 1.5, 0.5
        marker = self.home / "child"
        child = f"import os, time; open({str(marker)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
        parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
        start_process = subprocess.Popen

        def start_with_child(command, **options):
            process = start_process(command, **options)
            # Without the wait, the job would be ended before it has a second process.
            if parent in command:
                self.wait_until(lambda: marker.exists() and marker.read_text(), "child process")
            return process
        with mock.patch.object(heavy.subprocess, "Popen", start_with_child):
            code, _, errors = self.run_heavy(1, sys.executable, "-c", parent)
        self.assertEqual(code, 137)
        self.assertRegex(errors, r"^heavy: ENDED at \d+\.\d GB, over its limit of 1 GB, because memory was nearly "
                                 r"used up: 1\.5 of 16\.0 GB of memory available, 0\.5 of 8\.0 GB of swap free\n$")
        child_pid = int(marker.read_text())
        self.wait_until(lambda: child_pid not in get_system().list_processes(), "end of the child process")

    def test_a_job_within_its_limit_runs_to_its_end_although_memory_runs_out(self):
        self.report_memory(1.5)
        self.system.available_gb, self.system.swap_free_gb = 1.5, 0.5
        script = "import time; time.sleep(0.5); raise SystemExit(3)"
        self.assertEqual(self.run_heavy(8, sys.executable, "-c", script), (3, "", ""))

    def test_a_script_runs_with_the_interpreter_its_first_line_names(self):
        cases = {
            "/bin/sh": 'exit "$1"\n',
            Path(sys.executable).as_posix(): "import sys\nsys.exit(int(sys.argv[1]))\n",
        }
        script = self.home / "script"
        for interpreter, text in cases.items():
            with self.subTest(interpreter=interpreter):
                script.write_text(f"#!{interpreter}\n{text}", encoding="utf-8", newline="\n")
                script.chmod(0o755)
                self.assertEqual(self.run_heavy(1, script, 6), (6, "", ""))

    @unittest.skipIf(sys.platform == "win32", "Windows starts programs by the ending of their name")
    def test_a_script_without_a_first_line_for_its_shell_is_named(self):
        script = self.home / "script"
        script.write_text("exit 6\n", encoding="utf-8")
        script.chmod(0o755)
        code, _, errors = self.run_heavy(1, script)
        self.assertEqual(code, 126)
        self.assertIn(f"heavy: cannot start {script}: ", errors)

    @unittest.skipIf(sys.platform == "win32", "Windows ends a process without telling it")
    def test_a_stop_signal_reaches_the_command(self):
        marker = self.home / "ready"
        script = (
            "import signal, sys, time\nsignal.signal(signal.SIGTERM, lambda *_: sys.exit(9))\n"
            f"open({str(marker)!r}, 'w').close()\ntime.sleep(20)"
        )
        find_tree, has_stopped = heavy.get_job_tree, []

        def stop_once(processes, members):
            # `heavy` looks at the processes only after it is ready for signals.
            if not has_stopped:
                self.wait_until(marker.exists, "command that is ready for the signal")
                has_stopped.append(True)
                os.kill(os.getpid(), signal.SIGTERM)
            return find_tree(processes, members)
        with mock.patch.object(heavy, "get_job_tree", stop_once):
            self.assertEqual(self.run_heavy(1, sys.executable, "-c", script)[0], 9)


class RealProcessTest(MemoryCase):
    """Runs heavy.py with real processes that use real memory."""

    def run_script(self, *arguments):
        command = [sys.executable, "-I", str(SKILL / "heavy.py"), *map(str, arguments)]
        return subprocess.run(command, capture_output=True, encoding="utf-8", check=False)

    def test_a_job_inside_a_job_passes_output_and_exit_code_on(self):
        nested = [sys.executable, "-I", str(SKILL / "heavy.py"), "1", sys.executable, "-c"]
        result = self.run_script(2, *nested, "print(1234); raise SystemExit(5)")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (5, "1234\n", ""))

    def test_a_job_that_takes_more_memory_than_its_limit_is_ended(self):
        script = "import time; data = bytearray(b'x') * (1200 * 1024**2); time.sleep(60)"
        system = get_system()
        self.system.available_gb, self.system.swap_free_gb = 1.5, 0.5
        with mock.patch.object(type(system), "read_memory", lambda _: self.system.read_memory()):
            code, _, errors = self.run_main(heavy, 1, sys.executable, "-c", script)
        self.assertEqual(code, 137)
        self.assertRegex(errors, r"^heavy: ENDED at 1\.\d GB, over its limit of 1 GB, because memory was ")

    def test_a_session_name_in_another_alphabet_is_printed_as_utf8(self):
        script = "import sys; data = bytearray(b'x') * (300 * 1024**2); print('ready', flush=True); sys.stdin.read()"
        program = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(program.communicate)
        self.assertEqual(program.stdout.readline().strip(), b"ready")
        # This process stands for the Claude Code process of another session.
        self.write_session_file(os.getpid(), json.dumps({"name": "Тест ✓"}))
        self.assertIn('session "Тест ✓": ', self.run_script("--list").stdout)


if __name__ == "__main__":
    unittest.main()
