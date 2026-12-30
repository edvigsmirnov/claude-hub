"""Tests for review_tool/handoff.py: python3 -m unittest discover -s tests"""
import datetime
import json
import os
import shutil
import time
import unittest
from unittest import mock

from review_case import RepositoryTestCase, load_steps, write_steps
from review_tool import handoff
from review_tool.handoff import decide_handoff
from review_tool.work_folder import lock_state


class HandoffTest(RepositoryTestCase):
    def start_auto_review(self, *auto_args):
        """Inits a review inside session `session-1`, switches auto on and marks one step as progress; returns the
        work folder."""
        work = self.write_one_group_review()
        write_steps(work, ["triage"])
        self.env["CLAUDE_CODE_SESSION_ID"] = "session-1"
        self.review("auto", "on", *auto_args)
        self.review("mark", "baseline")
        return work

    def stop_hook(self, background_tasks, session_id="session-1"):
        hook_input = json.dumps({"session_id": session_id, "hook_event_name": "Stop",
                                 "background_tasks": background_tasks})
        return self.review("hook", "stop", input_text=hook_input)

    def read_question_runs(self, background_tasks):
        """Runs the Stop hook, which has to ask Claude; returns the lines of its question that name a command."""
        answer = json.loads(self.stop_hook(background_tasks))
        self.assertEqual(answer["decision"], "block")
        return [line for line in answer["reason"].splitlines() if line.startswith("- b")]

    def take_handoff(self, reason="answer", *extra):
        return self.review("handoff", "take", "--session", "session-1", "--reason", reason, *extra)

    def test_auto_is_off_by_default_and_switches_on_and_off(self):
        self.write_one_group_review()
        self.assertIn("automatic sessions: off\n", self.review("status"))

        self.assertEqual(self.review("auto", "on"), "automatic sessions: on, 0 in a row, no limit\n")
        self.assertEqual(self.review("auto", "on", "--max", "3"), "automatic sessions: on, 0 of 3 in a row\n")
        self.assertIn("automatic sessions: on, 0 of 3 in a row\n", self.review("status"))
        self.assertEqual(self.review("auto", "off"), "automatic sessions: off\n")
        self.assertEqual(self.review("auto"), "automatic sessions: off\n")

    def test_auto_on_rejects_max_below_one(self):
        for value in ("0", "-2"):
            with self.subTest(value=value):
                self.write_one_group_review()

                error = self.read_review_error("auto", "on", "--max", value)

                self.assertIn(f"--max must be at least 1, not {value}", error)
                self.assertIn("automatic sessions: off\n", self.review("status"))

    def test_handoff_refuses_outside_a_claude_code_session(self):
        work = self.write_one_group_review()
        write_steps(work, ["triage"])
        self.review("auto", "on")
        self.review("mark", "baseline")

        error = self.read_review_error("handoff")

        self.assertIn("handoff runs only inside a Claude Code session (no CLAUDE_CODE_SESSION_ID)", error)

    def test_handoff_refuses_while_auto_is_off_without_progress_or_after_the_report(self):
        cases = (
            ("off", [], ["auto", "off"], "no handoff: automatic sessions are off"),
            ("no progress", [], [], None),
            ("finished", ["triage", "baseline", "group-1", "seams", "fixes"], ["mark", "report"],
             "no handoff: the review is finished"),
        )
        for name, steps_done, command, expected in cases:
            with self.subTest(name=name):
                work = self.write_one_group_review()
                write_steps(work, steps_done)
                self.env["CLAUDE_CODE_SESSION_ID"] = "session-1"
                self.review("auto", "on")
                if command:
                    self.review(*command)

                error = self.read_review_error("handoff")

                self.assertIn(expected or "no handoff: no step, fix, finding, judged file or test check saved since the "
                              "last automatic session started; auto mode stops without progress", error)
                self.assertEqual(self.take_handoff(), "handoff: none\n")

    def write_reported_review(self, statuses):
        """Inits a review with its report done, auto on and one finding per id with the given status; returns the
        work folder."""
        work = self.write_one_group_review()
        write_steps(work, ["triage", "baseline", "group-1", "seams", "fixes", "report"])
        self.env["CLAUDE_CODE_SESSION_ID"] = "session-1"
        self.write_statuses(work, statuses)
        self.review("auto", "on")
        return work

    def write_statuses(self, work, statuses):
        review = json.loads((work / "review.json").read_text(encoding="utf-8"))
        findings = [{"id": finding_id, "status": status} for finding_id, status in statuses.items()]
        review["sections"] = {"correctness": {"findings": findings}}
        (work / "review.json").write_text(json.dumps(review), encoding="utf-8")

    def test_handoff_after_the_report_goes_on_until_the_picked_fixes_are_made_and_reviewed(self):
        work = self.write_reported_review({"B1": "open", "B2": "open", "B3": "open"})
        self.write_statuses(work, {"B1": "fixed", "B2": "open", "B3": "open"})

        self.assertIn("handoff: set;", self.review("handoff", "--fixes", "B2"))
        self.assertIn("picked fixes still open: B2; continue makes them\n", self.review("status"))
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")

        self.write_statuses(work, {"B1": "fixed", "B2": "fixed", "B3": "open"})
        self.assertNotIn("picked fixes still open", self.review("status"))
        self.assertIn("handoff: set;", self.review("handoff"))

    def test_handoff_fixes_all_picks_every_open_finding(self):
        work = self.write_reported_review({"B1": "open", "B2": "open", "B3": "skipped"})
        self.write_statuses(work, {"B1": "fixed", "B2": "open", "B3": "skipped"})

        self.review("handoff", "--fixes", "all")

        self.assertIn("picked fixes still open: B2; continue makes them\n", self.review("status"))

    def test_handoff_fixes_refuses_an_id_without_an_open_finding(self):
        self.write_reported_review({"B1": "fixed", "B2": "open"})

        for finding_id in ("B1", "Z9"):
            with self.subTest(finding_id=finding_id):
                error = self.read_review_error("handoff", "--fixes", "B2", finding_id)

                self.assertIn(f"--fixes: no open finding {finding_id}", error)
                self.assertNotIn("picked fixes still open", self.review("status"))

    def test_handoff_after_the_report_refuses_while_the_user_picked_no_fix(self):
        self.write_reported_review({"B1": "open"})

        error = self.read_review_error("handoff")

        self.assertIn("no handoff: the review is finished; to go on with fixes the user asked for, name them with "
                      "--fixes", error)

    def test_handoff_holds_only_for_running_tasks_that_are_not_kept(self):
        running = [{"id": task_id, "type": "shell", "status": "running"} for task_id in ("b1", "b2")]
        cases = (
            (["--keep", "b1", "b2"], "handoff: go\n"),
            (["--keep", "b1"], "handoff: held (waits for: b2)\n"),
            ([], "handoff: held (waits for: b1; b2)\n"),
        )
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                self.start_auto_review()
                self.review("handoff", *arguments)
                self.stop_hook(running)

                self.assertEqual(self.take_handoff(), expected)

    def test_handoff_goes_after_a_stop_hook_without_background_runs(self):
        self.start_auto_review()

        self.assertIn("handoff: set;", self.review("handoff"))
        self.stop_hook([{"id": "b1", "type": "shell", "status": "completed"}])

        self.assertEqual(self.take_handoff(), "handoff: go\n")
        self.assertIn("automatic sessions: on, 1 in a row, no limit\n", self.review("status"))
        self.assertEqual(self.take_handoff(), "handoff: none\n")

    def test_handoff_refuses_when_an_automatic_session_saved_nothing(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.take_handoff()

        error = self.read_review_error("handoff")

        self.assertIn("no handoff: no step, fix, finding, judged file or test check saved", error)

    def test_handoff_goes_on_inside_a_step_when_the_session_saved_a_result(self):
        def save_finding(review):
            review["sections"] = {"correctness": {"findings": [{"id": "B1"}]}}

        def save_judged_file(review):
            review["groups"][0]["judged"] = {"clarity": ["src/app.py"]}

        def save_test_check(review):
            review["sections"] = {"tests": {"mutations": [{"result": "caught"}]}}

        for save_result in (save_finding, save_judged_file, save_test_check):
            with self.subTest(result=save_result.__name__):
                work = self.start_auto_review()
                review = json.loads((work / "review.json").read_text())
                review["groups"][0]["judged"] = {}
                review["sections"] = {}
                (work / "review.json").write_text(json.dumps(review))
                self.review("handoff")
                self.stop_hook([])
                self.assertEqual(self.take_handoff(), "handoff: go\n")
                self.assertIn("no handoff:", self.read_review_error("handoff"))

                save_result(review)
                (work / "review.json").write_text(json.dumps(review))

                self.assertIn("handoff: set;", self.review("handoff"))

    def test_handoff_goes_on_after_a_fix_was_added_while_two_patches_became_one(self):
        def write_fixes(work, solutions, patch_ids):
            findings = [{"id": finding_id, "solutions": [solution]} for finding_id, solution in solutions.items()]
            review = json.loads((work / "review.json").read_text())
            review["sections"] = {"correctness": {"findings": findings}}
            (work / "review.json").write_text(json.dumps(review))
            shutil.rmtree(work / "fixes", ignore_errors=True)
            (work / "fixes").mkdir()
            for patch_id in patch_ids:
                (work / "fixes" / f"{patch_id}.patch").write_text("patch\n")

        unchecked = {"title": "not tried yet"}
        fixed_together = {"patch": "fixes/B1.patch"}
        added_fixes = (
            ("with a patch", {}, ["B1", "B3"]),
            ("without a patch", {"verified": "Ran on the device"}, ["B1"]),
        )
        for name, solution, patch_ids in added_fixes:
            with self.subTest(added_fix=name):
                work = self.start_auto_review()
                write_fixes(work, {"B1": {}, "B2": {}, "B3": unchecked}, ["B1", "B2"])
                self.review("handoff")
                self.stop_hook([])
                self.assertEqual(self.take_handoff(), "handoff: go\n")
                write_fixes(work, {"B1": {}, "B2": fixed_together, "B3": unchecked}, ["B1"])
                self.assertIn("no handoff:", self.read_review_error("handoff"))

                write_fixes(work, {"B1": {}, "B2": fixed_together, "B3": solution}, patch_ids)

                self.assertIn("handoff: set;", self.review("handoff"))

    def test_handoff_refuses_after_max_automatic_sessions_in_a_row(self):
        work = self.start_auto_review("--max", "1")
        self.review("handoff")
        self.stop_hook([])
        self.take_handoff()
        write_steps(work, [*load_steps(work), "group-1"])
        self.review("mark", "seams")

        error = self.read_review_error("handoff")

        self.assertIn("no handoff: 1 automatic sessions in a row; run auto on to go on", error)

    def test_handoff_without_a_limit_goes_on_after_many_sessions_in_a_row(self):
        work = self.start_auto_review()
        state = json.loads((work / "state.json").read_text(encoding="utf-8"))
        state["auto"]["sessions"] = 500
        (work / "state.json").write_text(json.dumps(state), encoding="utf-8")

        self.assertIn("handoff: set;", self.review("handoff"))

    def test_handoff_holds_while_a_background_run_goes_then_goes(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([{"id": "b1", "type": "shell", "status": "running", "command": "sleep 30"}])

        self.assertEqual(self.take_handoff(), "handoff: held (waits for: sleep 30)\n")

        self.stop_hook([{"id": "b1", "type": "shell", "status": "completed"}])
        self.assertEqual(self.take_handoff(), "handoff: go\n")

    def test_stop_hook_asks_claude_about_each_running_command_with_its_id_and_command(self):
        self.start_auto_review()
        self.review("handoff", "--keep", "b3")

        runs = self.read_question_runs([
            {"id": "b1", "type": "shell", "status": "running", "description": "Search the assets",
             "command": "cd /work;\ncat $(git ls-files)"},
            {"id": "b2", "type": "shell", "status": "running", "command": "sleep 900"},
            {"id": "b3", "type": "shell", "status": "running", "command": "make build"},
            {"id": "b4", "type": "shell", "status": "completed", "command": "make lint"},
        ])

        self.assertEqual(runs, ["- b1: Search the assets | cd /work; cat $(git ls-files)", "- b2: sleep 900 | sleep 900"])

    def test_stop_hook_asks_only_once_about_a_command_also_after_another_handoff(self):
        first, second = ({"id": task_id, "type": "shell", "status": "running"} for task_id in ("b1", "b2"))
        self.start_auto_review()
        self.review("handoff")
        self.assertEqual(self.read_question_runs([first]), ["- b1: b1"])
        self.assertEqual(self.stop_hook([first]), "")
        self.review("handoff")
        self.assertEqual(self.stop_hook([first]), "")

        self.assertEqual(self.read_question_runs([first, second]), ["- b2: b2"])

    def test_handoff_goes_when_the_command_was_kept_after_the_question(self):
        running = [{"id": "b1", "type": "shell", "status": "running"}]
        self.start_auto_review()
        self.review("handoff")
        self.read_question_runs(running)
        self.review("handoff", "--keep", "b1")

        self.assertEqual(self.stop_hook(running), "")

        self.assertEqual(self.take_handoff(), "handoff: go\n")

    def test_handoff_goes_while_only_monitors_run(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([{"id": "m1", "type": "monitor", "status": "running",
                         "description": "live updates for artifact (auto-armed on publish)"}])

        self.assertEqual(self.take_handoff(), "handoff: go\n")

    def test_handoff_take_drops_the_marker_when_the_turn_gave_no_answer(self):
        cases = (
            ("aborted", [], "handoff: dropped (the turn ended: aborted)\n"),
            ("error", [], "handoff: dropped (the turn ended: error)\n"),
            ("refusal", [], "handoff: dropped (the turn ended: refusal)\n"),
            ("answer", ["--empty-answer"], "handoff: dropped (the turn ended without an answer)\n"),
        )
        for reason, extra, expected in cases:
            with self.subTest(reason=reason, extra=extra):
                self.start_auto_review()
                self.review("handoff")
                self.stop_hook([])

                self.assertEqual(self.take_handoff(reason, *extra), expected)
                self.assertEqual(self.take_handoff(), "handoff: none\n")
                self.assertIn("automatic sessions: on, 0 in a row, no limit\n", self.review("status"))

    def test_handoff_take_drops_the_marker_without_a_stop_hook_record(self):
        self.start_auto_review()
        self.review("handoff")

        self.assertEqual(self.take_handoff(), "handoff: dropped (no Stop hook record for the turn)\n")
        self.assertEqual(self.take_handoff(), "handoff: none\n")

    def set_stop_age(self, seconds):
        """Dates the marker's Stop hook record this many seconds back."""
        path = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff" / "session-1.json"
        marker = json.loads(path.read_text())
        self.assertIsInstance(marker["stop"], dict)
        moment = datetime.datetime.now().astimezone() - datetime.timedelta(seconds=seconds)
        marker["stop"]["time"] = moment.isoformat(timespec="seconds")
        path.write_text(json.dumps(marker))

    def test_handoff_take_after_a_plugin_reload_goes_only_right_after_the_turn_end(self):
        cases = (
            (0, "handoff: go\n"),
            (50, "handoff: go\n"),
            (70, "handoff: dropped (the turn ended too long before the plugin loaded)\n"),
        )
        for age, expected in cases:
            with self.subTest(age=age):
                self.start_auto_review()
                self.review("handoff")
                self.stop_hook([])
                self.set_stop_age(age)

                self.assertEqual(self.take_handoff("reload"), expected)
                self.assertEqual(self.take_handoff(), "handoff: none\n")

    def test_handoff_take_after_a_plugin_reload_drops_the_marker_without_a_stop_hook_record(self):
        self.start_auto_review()
        self.review("handoff")

        self.assertEqual(self.take_handoff("reload"), "handoff: dropped (no Stop hook record for the turn)\n")
        self.assertEqual(self.take_handoff(), "handoff: none\n")

    def test_plugin_reload_goes_again_for_a_taken_marker_and_counts_one_session(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")

        self.assertEqual(self.take_handoff("reload"), "handoff: go\n")
        self.assertIn("automatic sessions: on, 1 in a row, no limit\n", self.review("status"))

    def test_plugin_loaded_long_after_a_taken_marker_does_not_go(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")
        self.set_stop_age(70)

        self.assertEqual(self.take_handoff("reload"), "handoff: none\n")

    def test_plugin_reload_goes_when_the_replaced_version_takes_the_marker_first(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        path = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff" / "session-1.json"

        def lock_after_other_take(work):
            self.assertEqual(self.take_handoff(), "handoff: go\n")
            return lock_state(work)

        with mock.patch.object(handoff, "lock_state", lock_after_other_take):
            self.assertEqual(decide_handoff(path, "reload", False), "go")
        self.assertIn("automatic sessions: on, 1 in a row, no limit\n", self.review("status"))

    def test_plugin_reload_after_a_later_turn_does_not_go_for_a_used_marker(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")
        self.stop_hook([])

        self.assertEqual(self.take_handoff("reload"), "handoff: none\n")

    def test_handoff_deletes_only_markers_older_than_30_days(self):
        self.start_auto_review()
        markers = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff"
        markers.mkdir(parents=True)
        for name, days in (("old", 31), ("recent", 29)):
            (markers / f"{name}.json").write_text("{}\n")
            age = time.time() - days * 24 * 3600
            os.utime(markers / f"{name}.json", (age, age))

        self.review("handoff")

        self.assertEqual({path.name for path in markers.iterdir()}, {"recent.json", "session-1.json"})

    def test_held_handoff_outlasts_a_plugin_reload_and_goes_at_the_next_turn_end(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([{"id": "b1", "status": "running"}])
        self.assertEqual(self.take_handoff(), "handoff: held (waits for: b1)\n")

        self.assertEqual(self.take_handoff("reload"), "handoff: none\n")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")

    def test_handoff_take_drops_the_marker_when_auto_was_switched_off_after_handoff(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.review("auto", "off")

        self.assertEqual(self.take_handoff(), "handoff: dropped (automatic sessions are off)\n")

    def test_handoff_take_refuses_without_session_or_reason(self):
        for args in (["--session", "session-1"], ["--reason", "answer"]):
            with self.subTest(args=args):
                error = self.read_review_error("handoff", "take", *args)

                self.assertIn("handoff take needs --session and --reason", error)

    def test_stop_hook_is_silent_without_a_marker_or_with_bad_input(self):
        handoff_folder = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff"
        cases = ("not json", json.dumps({"session_id": "../escape"}), json.dumps({"session_id": "session-9"}),
                 json.dumps(["a list"]))
        for hook_input in cases:
            with self.subTest(hook_input=hook_input):
                output = self.review("hook", "stop", input_text=hook_input)

                self.assertEqual(output, "")
                self.assertFalse(handoff_folder.exists(), f"hook created {handoff_folder}")


if __name__ == "__main__":
    unittest.main()
