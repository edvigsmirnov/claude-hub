import os
import unittest
from unittest import mock

from memory_case import MemoryCase
import remind_left_open

OWN = 501
OTHER = 502


class ReminderTest(MemoryCase):
    def setUp(self):
        super().setUp()
        os.environ.update(CLAUDE_PID=str(OWN), CLAUDE_CODE_ENTRYPOINT="cli")
        self.start_patch(mock.patch.object(remind_left_open, "get_system", lambda: self.system))
        self.add_session(OWN, "own")
        self.add_session(OTHER, "map-editor")
        self.system.available_gb = 3.9

    def run_reminder(self, now=10_000, **fields):
        """Returns the reason that keeps Claude going, or None when the turn may end."""
        with mock.patch.object(remind_left_open.time, "time", lambda: now):
            answer = self.run_hook(remind_left_open, hook_event_name="Stop", **fields)
        if answer is None:
            return None
        self.assertEqual(answer["decision"], "block")
        return answer["reason"]

    def test_a_program_this_session_left_open_is_named_with_its_memory(self):
        self.add_process(601, "Unity", 5.5, claude_pid=OWN)
        self.assertIn("This session left open: Unity (5.5 GB).", self.run_reminder())

    def test_the_question_comes_only_below_a_quarter_of_the_memory(self):
        self.add_process(601, "Unity", 5.5, claude_pid=OWN)
        self.system.available_gb = 4
        self.assertIsNone(self.run_reminder())
        self.system.available_gb = 3.9
        self.assertIn("Memory is short: 3.9 of 16.0 GB of memory available", self.run_reminder())

    def test_a_reply_in_another_alphabet_does_not_keep_the_question_away(self):
        self.add_process(601, "Unity", 5.5, claude_pid=OWN)
        self.assertIsNotNone(self.run_reminder(last_assistant_message="тест"))

    def test_the_question_comes_again_only_after_half_an_hour(self):
        self.add_process(601, "Unity", 5.5, claude_pid=OWN)
        self.assertIsNotNone(self.run_reminder(now=10_000))
        self.assertIsNone(self.run_reminder(now=10_000 + 1799))
        self.assertIsNotNone(self.run_reminder(now=10_000 + 1800))

    def test_a_program_left_open_later_is_asked_about_alone(self):
        self.add_process(601, "Unity", 5.5, claude_pid=OWN)
        self.run_reminder()
        self.add_process(602, "java", 1, claude_pid=OWN)
        self.assertIn("This session left open: java (1.0 GB).", self.run_reminder())

    def test_the_question_of_one_session_does_not_silence_another(self):
        for claude_pid in (OWN, OTHER):
            with self.subTest(claude_pid=claude_pid):
                self.add_process(600 + claude_pid, "Unity", 5.5, claude_pid=claude_pid)
                os.environ["CLAUDE_PID"] = str(claude_pid)
                self.assertIsNotNone(self.run_reminder())

    def test_a_damaged_file_of_reminders_only_brings_the_question_again(self):
        self.add_process(601, "Unity", 5.5, claude_pid=OWN)
        self.run_reminder()
        for text in ("{", "[]", '{"501 Unity": "x"}'):
            with self.subTest(text=text):
                remind_left_open.get_reminders_path().write_text(text, encoding="utf-8")
                self.assertIsNotNone(self.run_reminder())

    def test_an_emulator_is_asked_about_although_its_command_still_runs(self):
        self.add_process(601, "qemu-system-x86_64-headless", 3, parent=OWN)
        self.assertIn("qemu-system-x86_64-headless (3.0 GB)", self.run_reminder())

    def test_the_turn_ends_without_a_question(self):
        cases = {
            "a test run still works": ({"parent": OWN}, {}),
            "the program belongs to another session": ({"claude_pid": OTHER}, {}),
            "a hook has already prolonged the turn": ({"claude_pid": OWN}, {"stop_hook_active": True}),
        }
        for reason, (process, hook_input) in cases.items():
            with self.subTest(reason=reason):
                self.add_process(601, "java", 2, **process)
                self.assertIsNone(self.run_reminder(**hook_input))

    def test_a_run_whose_last_reply_a_script_reads_ends_without_a_question(self):
        self.add_process(601, "Unity", 5.5, claude_pid=OWN)
        for entrypoint in ("sdk-cli", "sdk-ts", "sdk-py"):
            with self.subTest(entrypoint=entrypoint):
                os.environ["CLAUDE_CODE_ENTRYPOINT"] = entrypoint
                self.assertIsNone(self.run_reminder())


if __name__ == "__main__":
    unittest.main()
