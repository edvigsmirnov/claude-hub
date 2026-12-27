import contextlib
import io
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
import setup_limits
from memory_guard import files, jobs, systemd
from memory_guard.settings import GIGABYTE, Settings, get_settings_path, save_settings
from memory_guard.systems import Process, get_system

LIMITS = Settings(jobs_gb=8, free_gb=2, command_gb=6, swap_gb=6)


class HeavyCase(MemoryCase):
    def setUp(self):
        super().setUp()
        save_settings(LIMITS)
        self.start_patch(mock.patch.object(heavy, "get_system", lambda: self.system))

    def run_heavy(self, *arguments):
        return self.run_main(heavy, *arguments)


class QueueTest(HeavyCase):
    def test_a_job_that_fits_runs_and_returns_the_exit_code_of_its_command(self):
        code, _, errors = self.run_heavy(2, sys.executable, "-c", "raise SystemExit(7)")
        self.assertEqual((code, errors), (7, ""))

    def test_a_finished_job_frees_its_reservation(self):
        self.run_heavy(8, sys.executable, "-c", "")
        self.assertEqual(self.run_heavy("--list")[1], "no heavy job is running\n")

    def test_the_next_job_deletes_the_file_of_a_job_that_was_killed(self):
        self.add_running_job("build", 4)
        del self.system.processes[1001]
        self.run_heavy(1, sys.executable, "-c", "")
        self.assertFalse(jobs.get_job_path(1001).exists())

    def test_a_job_that_does_not_fit_beside_the_others_does_not_start(self):
        self.add_running_job("unity", 6, used_gb=4.5)
        marker = self.home / "started"
        code, _, errors = self.run_heavy("--wait", 0, 3, sys.executable, "-c", f"open({str(marker)!r}, 'w')")
        self.assertEqual(code, 75)
        self.assertIn("3 GB do not fit into the 8 GB for heavy jobs", errors)
        self.assertIn("unity (reserves 6 GB, uses 4.5 GB)", errors)
        self.assertFalse(marker.exists())

    def test_a_job_that_fills_the_reservations_exactly_starts(self):
        self.add_running_job("unity", 6, used_gb=6)
        self.assertEqual(self.run_heavy("--wait", 0, 2, sys.executable, "-c", "")[0], 0)

    def test_memory_that_a_running_job_reserved_but_does_not_use_yet_is_not_available(self):
        self.add_running_job("build", 4, used_gb=1)
        self.system.available_gb = 6.9
        code, _, errors = self.run_heavy("--wait", 0, 2, sys.executable, "-c", "")
        self.assertEqual(code, 75)
        self.assertIn("3.9 GB of memory are available and 4 GB are needed", errors)

    def test_a_job_starts_when_exactly_the_needed_memory_is_available(self):
        self.add_running_job("build", 4, used_gb=1)
        self.system.available_gb = 7
        self.assertEqual(self.run_heavy("--wait", 0, 2, sys.executable, "-c", "")[0], 0)

    def test_a_waiting_job_starts_when_there_is_room(self):
        self.add_running_job("build", 8)

        def end_build(_seconds):
            del self.system.processes[1001]
        errors = io.StringIO()
        with mock.patch.object(heavy.time, "sleep", end_build), contextlib.redirect_stderr(errors):
            job = heavy.reserve("test", mock.Mock(wait=90, reserved_gb=2, limit=2), LIMITS, self.system)
        self.assertEqual(job.reserved_gb, 2)
        self.assertIn("waiting up to 90 s: 2 GB do not fit", errors.getvalue())

    def test_a_job_whose_process_id_belongs_to_a_later_process_does_not_count(self):
        self.add_running_job("build", 8)
        self.system.processes[1001] = Process(0, "later", 0)
        self.assertEqual(self.run_heavy("--check", 8)[0], 0)

    def test_check_starts_nothing_and_names_what_is_in_the_way(self):
        self.add_running_job("build", 5)
        self.assertEqual(self.run_heavy("--check", 3), (0, "", ""))
        code, output, _ = self.run_heavy("--check", 4)
        self.assertEqual(code, 75)
        self.assertIn("build (reserves 5 GB", output)

    def test_a_job_counts_while_its_file_is_rewritten(self):
        self.add_running_job("build", 6)
        job = jobs.read_job(jobs.get_job_path(1001))
        replace, codes = files.os.replace, []

        def replace_after_a_look(source, target):
            codes.append(self.run_heavy("--check", 8)[0])
            replace(source, target)
        with mock.patch.object(files.os, "replace", replace_after_a_look), jobs.hold_queue():
            jobs.write_job(job)
        self.assertEqual(codes, [75])

    def test_a_damaged_job_file_is_ignored(self):
        self.add_running_job("build", 5)
        jobs.get_job_path(1002).write_text("{", encoding="utf-8")
        self.assertEqual(self.run_heavy("--check", 3)[0], 0)


class ArgumentsTest(HeavyCase):
    def test_wrong_arguments_are_refused_with_the_reason(self):
        cases = [
            ((), "GB is a whole number from 1 to 8"),
            ((0, "command"), "GB is a whole number from 1 to 8"),
            ((9, "command"), "GB is a whole number from 1 to 8"),
            (("--limit", 2, 3, "command"), "--limit lies between GB and 8"),
            (("--limit", 9, 3, "command"), "--limit lies between GB and 8"),
            ((2,), "name the command to start"),
            ((2, "no-such-command-here"), "command not found: no-such-command-here"),
            (("--limit", 3, "--no-limit", 2, "command"), "not allowed with"),
        ]
        for arguments, reason in cases:
            with self.subTest(arguments=arguments):
                code, _, errors = self.run_heavy(*arguments)
                self.assertEqual(code, 2)
                self.assertIn(reason, errors)

    def test_broken_settings_are_named(self):
        get_settings_path().write_text("{", encoding="utf-8")
        code, _, errors = self.run_heavy("--list")
        self.assertEqual(code, 1)
        self.assertIn("settings.json is not valid JSON", errors)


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

    def test_a_job_over_its_limit_is_ended_with_everything_it_started(self):
        self.report_memory(1.5)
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
        self.assertRegex(errors, r"ENDED at \d+\.\d GB, over its limit of 1 GB")
        child_pid = int(marker.read_text())
        self.wait_until(lambda: child_pid not in get_system().list_processes(), "end of the child process")

    def test_a_job_without_a_limit_runs_to_its_end(self):
        self.report_memory(9)
        self.assertEqual(self.run_heavy("--no-limit", 1, sys.executable, "-c", "raise SystemExit(3)"), (3, "", ""))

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
        self.assertEqual(self.run_heavy("--list")[1], "no heavy job is running\n")

        self.add_running_job("build", 8)
        with mock.patch.dict(os.environ, MEMORY_GUARD_JOB="1001"):
            self.assertEqual(self.run_heavy(1, script), (126, "", errors))

    def test_a_job_within_a_higher_limit_runs_to_its_end(self):
        self.report_memory(1.5)
        script = "import time; time.sleep(0.5); raise SystemExit(3)"
        self.assertEqual(self.run_heavy("--limit", 8, 1, sys.executable, "-c", script)[0], 3)

    def test_status_names_a_job_that_was_ended(self):
        self.report_memory(1.5)
        self.run_heavy(1, sys.executable, "-c", "import time; time.sleep(60)")
        with mock.patch.object(setup_limits, "get_system", lambda: self.system):
            output = self.run_main(setup_limits, "status")[1]
        self.assertRegex(output, r"ended over a limit lately:\n\S+ \S+ ENDED at \d+\.\d GB, over its limit of 1 GB: ")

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
    """Starts heavy.py as its users do; the memory is that of the computer the tests run on."""

    def run_script(self, *arguments):
        command = [sys.executable, "-I", str(SKILL / "heavy.py"), *map(str, arguments)]
        return subprocess.run(command, capture_output=True, encoding="utf-8", check=False)

    def test_no_limit_reserves_and_passes_output_and_exit_code_on(self):
        save_settings(Settings(jobs_gb=1, free_gb=0, command_gb=1, swap_gb=0))
        nested = [sys.executable, "-I", str(SKILL / "heavy.py")]
        # The second command asks for all memory, which only a command inside the job gets without a wait.
        script = (
            "import subprocess, sys\n"
            f"subprocess.run({[*nested, '--list']!r})\n"
            f"subprocess.run({[*nested, '--wait', '0', '1', sys.executable, '-c', 'print(1234)']!r})\n"
            "sys.exit(5)\n"
        )
        result = self.run_script("--no-limit", 1, sys.executable, "-c", script)
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertRegex(result.stdout, r"^running: \S+ \(reserves 1 GB, uses 0\.\d GB\)\n1234\n$")
        self.assertEqual(self.run_script("--list").stdout, "no heavy job is running\n")

    def test_a_session_name_in_another_alphabet_is_printed_as_utf8(self):
        pid = os.getpid()
        start = get_system().list_processes()[pid].start
        with jobs.hold_queue():
            jobs.add_job(jobs.Job("build", 1, pid, start, claude_pid=pid), [])
        sessions = self.home / ".claude" / "sessions"
        sessions.mkdir(parents=True)
        (sessions / f"{pid}.json").write_text(json.dumps({"name": "Тест ✓"}), encoding="utf-8")
        self.assertIn('by session "Тест ✓"', self.run_script("--list").stdout)


class SystemdTest(HeavyCase):
    def test_with_systemd_the_job_starts_in_a_unit_with_its_limit(self):
        self.set_systemd(True)
        # Only Linux has os.execvp in the sense used here, but the test needs no real one.
        with mock.patch.object(heavy.os, "getpid", lambda: 1001), \
                mock.patch.object(heavy.os, "execvp", side_effect=SystemExit(0)) as execvp:
            self.system.processes[1001] = Process(0, "this", 0)
            self.run_heavy("--limit", 8, 6, sys.executable, "-c", "")
        program, command = execvp.call_args.args
        self.assertEqual(program, "systemd-run")
        self.assertIn("MemoryMax=8G", command)
        self.assertIn(f"--unit=heavy-6g-{os.path.basename(sys.executable)}-1001.scope", command)
        self.assertEqual(command[command.index("--") + 1:], [sys.executable, "-c", ""])

    def test_file_cache_does_not_count_as_used(self):
        group = self.home / systemd.SLICE / "heavy-6g-unity-1.scope"
        group.mkdir(parents=True)
        (group / "memory.current").write_text("6400\n", encoding="utf-8")
        (group / "memory.stat").write_text("anon 4600\nfile 1600\nkernel 200\nshmem 700\n", encoding="utf-8")
        with mock.patch.object(systemd, "get_apps_group", lambda: self.home):
            self.assertEqual(systemd.read_used_bytes(group.name), 5500)
            self.assertIsNone(systemd.read_used_bytes("heavy-6g-unity-2.scope"))

    def test_a_job_counts_while_its_unit_exists(self):
        with jobs.hold_queue():
            jobs.add_job(jobs.Job("gradlew", 5, 1003, "ended", "heavy-5g-gradlew-1003.scope"), [])
        with mock.patch.object(systemd, "read_used_bytes", lambda unit: 2 * GIGABYTE):
            self.assertIn("gradlew (reserves 5 GB, uses 2.0 GB, left open)", self.run_heavy("--list")[1])
        with mock.patch.object(systemd, "read_used_bytes", lambda unit: None):
            self.assertEqual(self.run_heavy("--list")[1], "no heavy job is running\n")


@unittest.skipUnless(sys.platform == "linux", "taskset is a Linux tool")
class ProcessorTest(HeavyCase):
    def test_jobs_run_on_the_processors_of_the_settings(self):
        processor = min(os.sched_getaffinity(0))
        save_settings(Settings(jobs_gb=8, free_gb=2, command_gb=6, swap_gb=6, cpu_list=str(processor)))
        script = f"import os; raise SystemExit(11 if os.sched_getaffinity(0) == {{{processor}}} else 1)"
        self.assertEqual(self.run_heavy(1, sys.executable, "-c", script)[0], 11)


if __name__ == "__main__":
    unittest.main()
