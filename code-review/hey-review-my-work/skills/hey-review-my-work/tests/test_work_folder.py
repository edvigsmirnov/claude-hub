"""Tests for review_tool/work_folder.py: python3 -m unittest discover -s tests"""
import datetime
import json
import os
import subprocess
import sys
import unittest

from review_case import RepositoryTestCase


class HeldReviewTest(RepositoryTestCase):
    def init_session_review(self, env, path):
        return self.init_review("--base", "HEAD", "--path", path, env=env)[0]

    def expect_held_line(self, work, session_id, process):
        """Returns the held: line of a review whose holder's session has no transcript, so it was last active when
        the hold began."""
        since = json.loads((work / "state.json").read_text())["holder"]["time"]
        return f"held: {work} by session {session_id} (pid {process.pid}), since {since}, last active {since}\n"

    def test_init_in_second_session_keeps_first_sessions_review_open(self):
        first_env, first_process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertNotIn("archived", output)
        self.assertIn(self.expect_held_line(first, "session-a", first_process), output)
        self.assertTrue((first / "state.json").is_file())

    def test_each_session_lists_only_its_own_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        self.init_session_review(first_env, "README.md")
        self.init_session_review(second_env, "src/new mod.py")

        first_list = self.review("list", env=first_env)
        second_list = self.review("list", env=second_env)

        self.assertEqual((("README.md" in first_list), ("src/new mod.py" in first_list)), (True, False))
        self.assertEqual((("README.md" in second_list), ("src/new mod.py" in second_list)), (False, True))

    def test_init_archives_review_of_ended_session(self):
        first_env, first_process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        self.end_session(first_process)

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertIn(f"archived the earlier review {first.name} (in-progress)", output)

    def test_init_archives_review_whose_holder_pid_runs_with_another_start_time(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        # A pid reused by a later process shows as the same pid with another start time.
        state = json.loads((first / "state.json").read_text())
        state["holder"]["start"] = "0"
        (first / "state.json").write_text(json.dumps(state))

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertIn(f"archived the earlier review {first.name} (in-progress)", output)

    def test_init_keeps_review_of_running_session_whose_memory_use_grew(self):
        # Stands in for a session that allocates memory once it reads a line, and says when it has.
        program = "import sys; sys.stdin.readline(); grown = bytearray(64_000_000); print('grown', flush=True); " \
                  "sys.stdin.read()"
        first_process = subprocess.Popen([sys.executable, "-c", program], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, text=True)
        self.addCleanup(first_process.stdout.close)
        self.addCleanup(self.end_session, first_process)
        first_env = {**self.env, "CLAUDE_PID": str(first_process.pid), "CLAUDE_CODE_SESSION_ID": "session-a"}
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        first_process.stdin.write("grow\n")
        first_process.stdin.flush()
        self.assertEqual(first_process.stdout.readline(), "grown\n")
        held_line = self.expect_held_line(first, "session-a", first_process)

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertIn(held_line, output)

    def test_command_outside_claude_code_picks_newest_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        output = self.review("status")

        self.assertIn(f"work dir: {second}\n", output)

    def make_other_folder(self):
        """Returns a folder outside the reviewed repository, as the start folder of a session that reviews it."""
        folder = self.top / "other folder"
        folder.mkdir()
        return folder

    def test_session_finds_its_review_of_another_folder_after_a_clear(self):
        env, _process = self.start_session("session-a")
        work = self.init_session_review(env, "README.md")
        cleared_env = {**env, "CLAUDE_CODE_SESSION_ID": "session-a-cleared"}

        output = self.review("status", cwd=self.make_other_folder(), env=cleared_env)

        self.assertIn(f"work dir: {work}\nreviewed folder: {self.repo} (not the current folder)\n", output)

    def test_session_finds_no_review_of_another_folder_once_it_is_finished(self):
        env, _process = self.start_session("session-a")
        self.init_session_review(env, "README.md")
        self.review("finish", env=env)

        output = self.review("status", cwd=self.make_other_folder(), env=env)

        self.assertEqual(output, "state: none\n")

    def test_session_finds_no_review_of_another_folder_that_another_session_took(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        work = self.init_session_review(first_env, "README.md")
        self.review("--work", str(work), "take", env=second_env)

        output = self.review("status", cwd=self.make_other_folder(), env=first_env)

        self.assertEqual(output, "state: none\n")

    def test_init_outside_claude_code_keeps_review_a_running_session_holds(self):
        first_env, _process = self.start_session("session-a")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py")

        self.assertNotIn("archived", output)
        self.assertTrue((first / "state.json").is_file())

    def test_session_after_clear_goes_on_with_its_own_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        self.init_session_review(second_env, "src/new mod.py")
        cleared_env = {**first_env, "CLAUDE_CODE_SESSION_ID": "session-a-cleared"}

        output = self.review("status", env=cleared_env)

        self.assertIn(f"work dir: {first}\n", output)

    def test_session_takes_over_review_of_ended_session(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")
        self.end_session(first_process)

        output = self.review("status", env=third_env)

        self.assertIn(f"work dir: {first}\n", output)

    def test_status_of_session_without_review_names_reviews_other_sessions_hold(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("status", env=third_env)

        self.assertEqual(output, "state: none\n" + self.expect_held_line(first, "session-a", first_process))

    def test_held_line_shows_last_change_of_holder_transcript_as_last_active(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")
        transcript = self.top / "home" / ".claude" / "projects" / "user-repo" / "session-a.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("{}\n")
        last_change = datetime.datetime(2026, 1, 2, 3, 4, 5)
        os.utime(transcript, (last_change.timestamp(), last_change.timestamp()))
        since = json.loads((first / "state.json").read_text())["holder"]["time"]

        output = self.review("status", env=third_env)

        self.assertEqual(output, f"state: none\nheld: {first} by session session-a (pid {first_process.pid}), "
                                 f"since {since}, last active 2026-01-02T03:04:05\n")

    def test_status_names_reviews_other_sessions_hold_beside_this_sessions_review(self):
        first_env, first_process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        output = self.review("status", env=second_env)

        self.assertIn(f"work dir: {second}\n" + self.expect_held_line(first, "session-a", first_process), output)

    def test_command_of_session_without_review_names_reviews_other_sessions_hold(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")

        error = self.read_review_error("list", env=third_env)

        self.assertIn("no review of this session here; run init, or take a held review:\n"
                      + self.expect_held_line(first, "session-a", first_process), error)

    def test_take_moves_review_another_session_holds_to_this_session(self):
        first_env, first_process = self.start_session("session-a")
        second_env, second_process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("take", env=second_env)

        self.assertEqual(output, f"took: {first} from session session-a (pid {first_process.pid})\n")
        self.assertIn(f"work dir: {first}\n", self.review("status", env=second_env))
        self.assertEqual(self.review("status", env=first_env),
                         "state: none\n" + self.expect_held_line(first, "session-b", second_process))

    def test_take_of_review_no_session_holds_says_so(self):
        first = self.init_session_review(self.env, "README.md")
        second_env, _process = self.start_session("session-b")

        output = self.review("--work", str(first), "take", env=second_env)

        self.assertEqual(output, f"took: {first} (not held)\n")

    def test_take_of_review_this_session_holds_keeps_hold(self):
        first_env, _process = self.start_session("session-a")
        first = self.init_session_review(first_env, "README.md")
        holder = json.loads((first / "state.json").read_text())["holder"]

        output = self.review("--work", str(first), "take", env=first_env)

        self.assertEqual(output, f"took: {first} (already this session's)\n")
        self.assertEqual(json.loads((first / "state.json").read_text())["holder"], holder)

    def test_take_refuses(self):
        first_env, _process = self.start_session("session-a")
        finished = self.init_session_review(first_env, "README.md")
        self.review("finish", env=first_env)
        archived = finished.parent / "_done" / finished.name
        cases = [
            ("outside Claude Code", [], self.env, "take runs only inside a Claude Code session (no CLAUDE_PID)"),
            ("no held review", [], first_env, "no review held by another session here"),
            ("archived review", ["--work", str(archived)], first_env, f"{archived} is already archived"),
        ]
        for name, work_arguments, env, message in cases:
            with self.subTest(name):
                self.assertIn(message, self.read_review_error(*work_arguments, "take", env=env))

    def test_take_by_session_holding_its_own_review_refuses_and_leaves_held_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        error = self.read_review_error("take", env=second_env)

        self.assertIn(f"this session holds the review {second}; finish it first, then take", error)
        self.assertIn(f"work dir: {first}\n", self.review("status", env=first_env))

    def test_finish_archives_only_this_sessions_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        self.review("finish", env=first_env)

        self.assertTrue((first.parent / "_done" / first.name / "state.json").is_file())
        self.assertIn(f"work dir: {second}\n", self.review("status", env=second_env))


if __name__ == "__main__":
    unittest.main()
