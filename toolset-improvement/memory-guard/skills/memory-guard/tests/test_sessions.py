import json
import os
import sys
import unittest

from memory_case import MemoryCase
from memory_guard import sessions
from memory_guard.systems import GIGABYTE, Memory

OWN = 501
OTHER = 502


class SessionsCase(MemoryCase):
    def setUp(self):
        super().setUp()
        os.environ["CLAUDE_PID"] = str(OWN)
        self.add_session(OWN, "own")
        self.add_session(OTHER, "map-editor")

    def describe(self):
        return sessions.describe_sessions(sessions.find_sessions(self.system))


class FindSessionsTest(SessionsCase):
    def test_a_program_belongs_to_the_session_among_its_parents(self):
        self.add_process(600, "bash", parent=OTHER)
        self.add_process(601, "java", 2, parent=600)
        self.assertEqual(self.describe(), 'session "map-editor": java 2.0 GB')

    def test_a_program_whose_command_ended_belongs_to_the_session_in_its_environment(self):
        self.add_process(601, "Unity", 5.5, parent=1, claude_pid=OTHER)
        self.add_process(602, "worker", 1, parent=601, claude_pid=OTHER)
        self.assertEqual(self.describe(), 'session "map-editor": Unity 5.5 GB (left open), worker 1.0 GB (left open)')

    def test_processes_without_an_environment_belong_to_the_session_of_the_program_that_started_them(self):
        self.add_process(601, "chrome", 0.5, parent=1, claude_pid=OTHER)
        self.add_process(602, "chrome", 0.5, parent=601)
        self.add_process(603, "chrome", 1, parent=602)
        self.assertEqual(self.describe(), 'session "map-editor": chrome 2.0 GB (3 processes, left open)')

    def test_a_program_of_a_session_inside_a_session_belongs_to_the_inner_one(self):
        self.add_process(OTHER, "claude", 0.4, parent=OWN)
        self.add_process(601, "java", 2, parent=OTHER, claude_pid=OTHER)
        self.assertEqual(self.describe(), 'this session: claude 0.4 GB\nsession "map-editor": java 2.0 GB')

    def test_a_program_without_a_session_is_not_listed(self):
        self.add_process(601, "chrome", 3)
        self.assertEqual(self.describe(), "no session runs a program of 0.25 GB or more")

    def test_processes_of_one_name_count_together(self):
        for pid in (601, 602, 603):
            self.add_process(pid, "node", 0.125, parent=OWN)
        self.assertEqual(self.describe(), "this session: node 0.4 GB (3 processes)")

    def test_what_still_works_is_apart_from_what_was_left_open(self):
        self.add_process(601, "java", 1, parent=OWN)
        self.add_process(602, "java", 2, claude_pid=OWN)
        self.add_process(603, "java", 1, claude_pid=OWN)
        self.assertEqual(self.describe(), "this session: java 3.0 GB (2 processes, left open), java 1.0 GB")

    def test_programs_are_listed_from_a_quarter_of_a_gigabyte_on(self):
        self.add_process(601, "small", 0.2499, parent=OWN)
        self.add_process(602, "listed", 0.25, parent=OWN)
        self.assertEqual(self.describe(), "this session: listed 0.2 GB")

    def test_this_session_comes_first_and_closed_ones_last(self):
        self.add_session(503, "tests")
        self.add_process(601, "adb", 8, claude_pid=599)
        self.add_process(602, "java", 2, parent=OTHER)
        self.add_process(603, "node", 4, parent=503)
        self.add_process(604, "python3", 1, parent=OWN)
        self.assertEqual(self.describe().splitlines(), [
            "this session: python3 1.0 GB",
            'session "tests": node 4.0 GB',
            'session "map-editor": java 2.0 GB',
            "a closed session: adb 8.0 GB (left open)",
        ])

    def test_a_session_whose_file_cannot_be_read_is_listed_by_its_process(self):
        self.add_process(601, "java", 2, parent=OTHER)
        for text in ("{", "[]", "{}", '{"name": 3}', '{"name": ""}'):
            with self.subTest(text=text):
                self.write_session_file(OTHER, text)
                self.assertEqual(self.describe(), "session of process 502: java 2.0 GB")

    def test_the_file_of_an_ended_session_is_ignored(self):
        self.write_session_file(599, '{"name": "ended"}')
        self.add_process(601, "java", 2, claude_pid=599)
        self.assertEqual(self.describe(), "a closed session: java 2.0 GB (left open)")

    @unittest.skipUnless(sys.platform == "linux", "only on Linux the file and the system give the start in one form")
    def test_the_file_of_a_crashed_session_does_not_name_a_later_process_with_its_id(self):
        self.add_process(601, "java", 2, parent=OTHER)
        cases = {"start of 502": 'session "map-editor": java 2.0 GB',
                 "earlier": "no session runs a program of 0.25 GB or more"}
        for start, expected in cases.items():
            with self.subTest(start=start):
                self.write_session_file(OTHER, json.dumps({"name": "map-editor", "procStart": start}))
                self.assertEqual(self.describe(), expected)

    def test_session_files_are_read_from_the_chosen_claude_folder(self):
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / "work")
        folder = self.home / "work" / "sessions"
        folder.mkdir(parents=True)
        (folder / f"{OTHER}.json").write_text('{"name": "from work"}', encoding="utf-8")
        self.add_process(601, "java", 2, parent=OTHER)
        self.assertEqual(self.describe(), 'session "from work": java 2.0 GB')

    def test_processes_that_name_each_other_as_parent_end_the_search(self):
        self.add_process(601, "java", 2, parent=602)
        self.add_process(602, "java", 2, parent=601)
        self.assertEqual(self.describe(), "no session runs a program of 0.25 GB or more")


class DescribeMemoryTest(unittest.TestCase):
    def test_memory_and_swap_are_named(self):
        memory = Memory(16 * GIGABYTE, 7 * GIGABYTE, 32 * GIGABYTE, GIGABYTE * 51 // 2)
        self.assertEqual(sessions.describe_memory(memory),
                         "7.0 of 16.0 GB of memory available, 25.5 of 32.0 GB of swap free")

    def test_a_computer_without_swap(self):
        self.assertEqual(sessions.describe_memory(Memory(16 * GIGABYTE, 7 * GIGABYTE, 0, 0)),
                         "7.0 of 16.0 GB of memory available, no swap")


if __name__ == "__main__":
    unittest.main()
