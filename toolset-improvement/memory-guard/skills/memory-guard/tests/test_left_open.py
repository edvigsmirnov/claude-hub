import dataclasses
import io
import json
import os
import sys
import time
import unittest
from unittest import mock

from memory_case import MemoryCase
import heavy
import remind_left_open
from memory_guard import jobs
from memory_guard.settings import GIGABYTE, Settings, get_settings_path, save_settings
from memory_guard.systems import Process, get_system

OWN_SESSION = 501
OTHER_SESSION = 502


class LeftOpenCase(MemoryCase):
    def setUp(self):
        super().setUp()
        save_settings(Settings(jobs_gb=8, free_gb=2, command_gb=6, swap_gb=6))
        os.environ.update(CLAUDE_PID=str(OWN_SESSION), CLAUDE_CODE_ENTRYPOINT="cli")
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        for module in (heavy, remind_left_open):
            self.start_patch(mock.patch.object(module, "get_system", lambda: self.system))
        for pid, name in ((OWN_SESSION, "own"), (OTHER_SESSION, "unity-migration")):
            self.system.processes[pid] = Process(0, "claude", 0)
            path = self.home / ".claude" / "sessions" / f"{pid}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"pid": pid, "name": name}), encoding="utf-8")

    def add_job(self, name="unity", claude_pid=OWN_SESSION, used_gb=5.5, has_ended=True, started_at=0):
        """A job of 6 GB; when its command has ended, the program 2001 it started still runs."""
        job = jobs.Job(name, 6, 2000, "command", claude_pid=claude_pid, started_at=started_at)
        used_bytes = int(used_gb * GIGABYTE)
        self.system.processes.pop(2000, None)
        if has_ended:
            self.system.processes[2001] = Process(1, "program", used_bytes)
            job = dataclasses.replace(job, left_running={"2001": "program"})
        else:
            self.system.processes[2000] = Process(claude_pid, "command", used_bytes)
        with jobs.hold_queue():
            jobs.add_job(job, [])


class SessionOfJobTest(LeftOpenCase):
    def describe(self):
        return self.run_main(heavy, "--list")[1]

    def test_the_list_names_the_session_that_left_a_program_open(self):
        cases = {
            OWN_SESSION: "left open, by this session)",
            OTHER_SESSION: 'left open, by session "unity-migration")',
            599: "left open, by a closed session)",
            0: "uses 5.5 GB, left open)",
        }
        for claude_pid, expected in cases.items():
            with self.subTest(claude_pid=claude_pid):
                self.add_job(claude_pid=claude_pid)
                self.assertIn(expected, self.describe())

    def test_a_job_counts_without_the_name_of_its_session(self):
        self.add_job(claude_pid=OTHER_SESSION)
        path = self.home / ".claude" / "sessions" / f"{OTHER_SESSION}.json"
        for text in ("{", "[]", '{"name": 3}'):
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(self.describe(), "running: unity (reserves 6 GB, uses 5.5 GB, left open)\n")

    def test_a_small_program_that_an_ended_command_left_holds_no_reservation(self):
        self.add_job(name="adb", used_gb=0.1)
        self.assertEqual(self.describe(), "no heavy job is running\n")

    def test_a_program_that_has_just_started_counts_while_it_is_small(self):
        self.add_job(used_gb=0.1, started_at=10_000)
        cases = {
            10_000: "running: unity (reserves 6 GB, uses 0.1 GB, by this session)\n",
            10_029: "running: unity (reserves 6 GB, uses 0.1 GB, by this session)\n",
            10_030: "no heavy job is running\n",
            9_000: "no heavy job is running\n",
        }
        for now, expected in cases.items():
            with self.subTest(now=now), mock.patch.object(jobs.time, "time", lambda now=now: now):
                self.assertEqual(self.describe(), expected)

    def test_without_room_the_way_out_depends_on_who_left_the_program_open(self):
        cases = {
            OWN_SESSION: "this session left unity open; close it",
            OTHER_SESSION: 'ask session "unity-migration" once, with SendMessage, to close unity',
            599: "ask the user whether to close it",
        }
        for claude_pid, expected in cases.items():
            with self.subTest(claude_pid=claude_pid):
                self.add_job(claude_pid=claude_pid)
                code, _, errors = self.run_main(heavy, "--wait", 0, 5, sys.executable, "-c", "")
                self.assertEqual(code, 75)
                self.assertIn(expected, errors)

    def test_the_name_of_a_session_does_not_decide_whose_program_it_is(self):
        self.add_job(claude_pid=OTHER_SESSION)
        path = self.home / ".claude" / "sessions" / f"{OTHER_SESSION}.json"
        for name in ("this session", "a closed session"):
            with self.subTest(name=name):
                path.write_text(json.dumps({"name": name}), encoding="utf-8")
                self.assertIn(f'left open, by session "{name}")', self.describe())
                errors = self.run_main(heavy, "--wait", 0, 5, sys.executable, "-c", "")[2]
                self.assertIn(f'ask session "{name}" once, with SendMessage, to close unity', errors)

    def test_no_session_is_asked_to_end_a_job_that_still_works(self):
        self.add_job(name="flutter", claude_pid=OTHER_SESSION, has_ended=False)
        errors = self.run_main(heavy, "--wait", 0, 5, sys.executable, "-c", "")[2]
        self.assertIn('flutter (reserves 6 GB, uses 5.5 GB, by session "unity-migration")', errors)
        self.assertNotIn("SendMessage", errors)


class CommandThatLeavesAProgramTest(LeftOpenCase):
    def test_the_job_counts_until_the_program_has_ended(self):
        for option in (["--limit", 8], ["--no-limit"]):
            with self.subTest(option=option):
                self.run_launcher_and_end_its_program(*option)

    def run_launcher_and_end_its_program(self, *option):
        """The launcher ends as soon as its program runs, long before the regular look at the processes."""
        real = get_system()
        marker, stop = self.home / "program", self.home / "stop"
        program = (
            f"import os, pathlib, time\npathlib.Path({str(marker)!r}).write_text(str(os.getpid()))\n"
            f"end = time.time() + 30\nwhile time.time() < end and not os.path.exists({str(stop)!r}): time.sleep(0.02)"
        )
        command = (
            "import os, subprocess, sys, time\n"
            f"subprocess.Popen([sys.executable, '-c', {program!r}], stdout=subprocess.DEVNULL)\n"
            f"while not os.path.exists({str(marker)!r}): time.sleep(0.02)\ntime.sleep(0.4)"
        )

        def list_processes():
            return {pid: dataclasses.replace(process, memory_bytes=GIGABYTE // 2)
                    for pid, process in real.list_processes().items()}
        self.system.list_processes = list_processes
        self.assertEqual(self.run_main(heavy, *option, 6, sys.executable, "-c", command)[0], 0)
        self.assertIn("left open", self.run_main(heavy, "--list")[1])
        stop.touch()
        deadline = time.monotonic() + 20
        while int(marker.read_text()) in real.list_processes():
            self.assertLess(time.monotonic(), deadline, "the program did not end")
            time.sleep(0.02)
        self.assertEqual(self.run_main(heavy, "--list")[1], "no heavy job is running\n")
        marker.unlink()
        stop.unlink()


class ReminderTest(LeftOpenCase):
    def run_hook(self, now=10_000, **fields):
        """Returns the reason that keeps Claude going, or None when the turn may end."""
        text = json.dumps({"hook_event_name": "Stop", **fields}, ensure_ascii=False)
        # The encoding Python gives stdin on a Windows in English.
        stdin = io.TextIOWrapper(io.BytesIO(text.encode()), encoding="cp1252")
        with mock.patch.object(sys, "stdin", stdin), \
                mock.patch.object(remind_left_open.time, "time", lambda: now):
            code, output, _ = self.run_main(remind_left_open)
        self.assertEqual(code, 0)
        if not output:
            return None
        answer = json.loads(output)
        self.assertEqual(answer["decision"], "block")
        return answer["reason"]

    def test_a_program_this_session_left_open_is_named_with_its_memory(self):
        self.add_job()
        self.assertIn("This session left open: unity (5.5 GB).", self.run_hook())

    def test_a_reply_in_another_alphabet_does_not_keep_the_question_away(self):
        self.add_job()
        self.assertIsNotNone(self.run_hook(last_assistant_message="тест"))

    def test_the_question_comes_again_only_after_half_an_hour(self):
        self.add_job()
        self.assertIsNotNone(self.run_hook(now=10_000))
        self.assertIsNone(self.run_hook(now=10_000 + 1799))
        self.assertIsNotNone(self.run_hook(now=10_000 + 1800))

    def test_an_emulator_is_asked_about_although_its_command_still_runs(self):
        self.add_job(name="emulator", has_ended=False)
        self.assertIn("emulator (5.5 GB)", self.run_hook())

    def test_the_turn_ends_without_a_question(self):
        cases = {
            "a test run still works": {"job": {"name": "flutter", "has_ended": False}},
            "the program belongs to another session": {"job": {"claude_pid": OTHER_SESSION}},
            "a hook has already prolonged the turn": {"job": {}, "input": {"stop_hook_active": True}},
        }
        for reason, case in cases.items():
            with self.subTest(reason=reason):
                self.add_job(**case["job"])
                self.assertIsNone(self.run_hook(**case.get("input", {})))

    def test_a_run_whose_last_reply_a_script_reads_ends_without_a_question(self):
        self.add_job()
        for entrypoint in ("sdk-cli", "sdk-ts", "sdk-py"):
            with self.subTest(entrypoint=entrypoint), \
                    mock.patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": entrypoint}):
                self.assertIsNone(self.run_hook())

    def test_nothing_is_asked_while_the_limits_are_off(self):
        self.add_job()
        get_settings_path().unlink()
        self.assertIsNone(self.run_hook())


if __name__ == "__main__":
    unittest.main()
