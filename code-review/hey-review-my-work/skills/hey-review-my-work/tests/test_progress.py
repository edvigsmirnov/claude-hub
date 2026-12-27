"""Tests for review_tool/progress.py: python3 -m unittest discover -s tests"""
import datetime
import json
import unittest

from review_case import GROUP_COUNTS, RepositoryTestCase, write_steps


class ProgressTest(RepositoryTestCase):
    def test_progress_lists_every_step_with_its_state(self):
        work = self.write_two_group_review(40_000)

        progress = self.read_progress("--work", str(work))

        self.assertEqual(
            {step["id"]: step["state"] for step in progress["steps"]},
            {"triage": "done", "baseline": "done", "group-1": "now", "group-2": "ahead", "seams": "ahead",
             "fixes": "ahead", "report": "ahead"},
        )
        self.assertEqual((progress["root"], progress["groupsDone"], progress["groups"], progress["findings"]),
                         ("user repo", 0, 2, 0))

    def test_progress_names_the_recorded_activity_and_the_group_begun_before_it(self):
        work = self.write_two_group_review(40_000)

        self.review("now", "group-2", "proving")

        steps = {step["id"]: step for step in self.read_progress("--work", str(work))["steps"]}
        recorded = json.loads((work / "state.json").read_text())["now"]["time"]
        self.assertEqual(steps["group-1"]["state"], "begun")
        self.assertEqual((steps["group-2"]["state"], steps["group-2"]["activity"]), ("now", "proving"))
        self.assertEqual(steps["group-2"]["since"], datetime.datetime.fromisoformat(recorded).timestamp())

    def test_same_activity_recorded_again_keeps_its_start(self):
        work = self.write_two_group_review(40_000)
        self.review("now", "group-1", "reading")
        state = json.loads((work / "state.json").read_text())
        state["now"]["time"] = "2026-01-02T03:04:05"
        (work / "state.json").write_text(json.dumps(state))

        self.assertEqual(self.review("now", "group-1", "reading"), "now: group-1 reading, since 2026-01-02T03:04:05\n")
        self.assertNotIn("2026-01-02T03:04:05", self.review("now", "group-1", "proving"))

    def test_progress_gives_the_start_of_the_part_beside_that_of_its_activity(self):
        work = self.write_two_group_review(40_000)
        self.review("now", "group-1", "reading")
        state = json.loads((work / "state.json").read_text())
        state["now"].update(time="2026-01-02T03:04:05", step_time="2026-01-02T03:04:05")
        (work / "state.json").write_text(json.dumps(state))
        part_start = datetime.datetime(2026, 1, 2, 3, 4, 5).timestamp()

        self.review("now", "group-1", "proving")
        first_part = self.read_progress("--work", str(work))["steps"][2]
        self.review("now", "group-2", "reading")
        second_part = self.read_progress("--work", str(work))["steps"][3]

        self.assertEqual(first_part["stepSince"], part_start)
        self.assertGreater(first_part["since"], part_start)
        self.assertEqual(second_part["stepSince"], second_part["since"])

    def test_progress_after_a_return_to_a_part_keeps_its_earlier_time_without_that_of_other_parts(self):
        work = self.write_two_group_review(40_000)

        def record_now(step, activity, minutes):
            """Records the activity and dates its start this many minutes back."""
            self.review("now", step, activity)
            state = json.loads((work / "state.json").read_text())
            for name in ("time", "step_time"):
                start = datetime.datetime.fromisoformat(state["now"][name]) - datetime.timedelta(minutes=minutes)
                state["now"][name] = start.isoformat(timespec="seconds")
            (work / "state.json").write_text(json.dumps(state))

        record_now("group-1", "reading", 30)
        record_now("group-2", "reading", 10)
        record_now("group-1", "proving", 5)
        part = self.read_progress("--work", str(work))["steps"][2]

        self.assertAlmostEqual(part["since"] - part["stepSince"], 30 * 60, delta=10)

    def test_progress_of_a_part_recorded_without_its_start_uses_the_start_of_the_activity(self):
        work = self.write_two_group_review(40_000)
        state = json.loads((work / "state.json").read_text())
        state["now"] = {"step": "group-1", "activity": "reading", "time": "2026-01-02T03:04:05"}
        (work / "state.json").write_text(json.dumps(state))
        start = datetime.datetime(2026, 1, 2, 3, 4, 5).timestamp()

        self.assertEqual(self.read_progress("--work", str(work))["steps"][2]["stepSince"], start)
        self.review("now", "group-1", "proving")
        self.assertEqual(self.read_progress("--work", str(work))["steps"][2]["stepSince"], start)

    def test_progress_counts_findings_per_report_section_largest_first(self):
        work = self.write_two_group_review(40_000)
        review = json.loads((work / "review.json").read_text())
        review["fields"] = ["Level design"]
        counts = {"naming": 1, "field-level-design": 2, "security": 0, "tests": 3, "correctness": 2}
        review["sections"] = {area: {"findings": [{"id": f"{area}-{n}"} for n in range(count)]}
                              for area, count in counts.items()}
        (work / "review.json").write_text(json.dumps(review))

        progress = self.read_progress("--work", str(work))

        self.assertEqual(progress["findings"], 8)
        self.assertEqual(progress["findingsPerSection"], [
            {"name": "Tests", "count": 3}, {"name": "Correctness", "count": 2}, {"name": "Level design", "count": 2},
            {"name": "Naming", "count": 1},
        ])

    def write_review_in_fixes(self, findings):
        """Writes a review whose steps before fixes are done, with these correctness findings; returns its folder."""
        return self.write_marked_review(
            {"areas": ["correctness"], "sections": {"correctness": {"findings": findings}}},
            ["triage", "baseline", "group-1", "group-2", "seams"],
        )

    def read_fixes_step(self, work):
        steps = {step["id"]: step for step in self.read_progress("--work", str(work))["steps"]}
        self.assertIn("fixes", steps)
        return steps["fixes"]

    def test_progress_counts_the_findings_with_a_ready_fix(self):
        work = self.write_review_in_fixes([
            {"id": "B1", "solutions": [{"title": "own patch, not yet in review.json"}]},
            {"id": "B2", "solutions": [{"patch": "fixes/B1.patch", "verified": "Ran"}]},
            {"id": "B3", "solutions": [{"verified": "Not run: needs a device"}]},
            {"id": "B4", "solutions": [{"patch": "fixes/B4.patch", "verified": "Ran"}]},
            {"id": "B5", "solutions": [{"title": "a fix nobody checked"}]},
            {"id": "B6"},
        ])
        (work / "fixes").mkdir(exist_ok=True)
        (work / "fixes" / "B1.patch").write_text("diff --git a/a b/a\n")

        step = self.read_fixes_step(work)

        self.assertEqual((step["fixesReady"], step["fixesTotal"]), (3, 6))

    def test_progress_names_the_finding_in_work_until_its_fix_is_ready(self):
        work = self.write_review_in_fixes([{"id": "B1", "title": "Token is lost"}, {"id": "B2", "title": "Slow list"}])
        self.review("now", "fixes")
        state = json.loads((work / "state.json").read_text())
        state["now"].update(time="2026-01-02T03:04:05", step_time="2026-01-02T03:04:05")
        (work / "state.json").write_text(json.dumps(state))
        fixes_start = datetime.datetime(2026, 1, 2, 3, 4, 5).timestamp()

        self.assertIn("now: fixes B1, since", self.review("now", "fixes", "--finding", "B1"))
        in_work = self.read_fixes_step(work)
        (work / "fixes").mkdir(exist_ok=True)
        (work / "fixes" / "B1.patch").write_text("diff --git a/a b/a\n")
        after_save = self.read_fixes_step(work)

        self.assertEqual(in_work["finding"], {"id": "B1", "title": "Token is lost"})
        self.assertEqual(in_work["stepSince"], fixes_start)
        self.assertGreater(in_work["since"], fixes_start)
        self.assertNotIn("finding", after_save)
        self.assertEqual(after_save["since"], fixes_start)

    def test_now_fixes_refuses_a_finding_the_review_does_not_have(self):
        self.write_review_in_fixes([{"id": "B1"}])

        self.assertIn("review.json has no finding B9", self.read_review_error("now", "fixes", "--finding", "B9"))

    def test_mark_ends_the_recorded_activity_of_its_group_only(self):
        work = self.write_two_group_review(40_000)
        self.review("now", "group-2", "reading")

        self.review("mark", "group-1", *GROUP_COUNTS)
        self.assertEqual(self.read_step_states(work)["group-2"], "now")
        self.assertIn("now: group-2 reading, since", self.review("status"))

        self.review("mark", "group-2", *GROUP_COUNTS)
        self.assertEqual(self.read_step_states(work)["seams"], "now")
        self.assertNotIn("now:", self.review("status"))

    def test_now_refuses_a_step_that_cannot_be_worked_on(self):
        cases = (
            (["baseline"], "baseline is already marked as finished"),
            (["group-3", "reading"], "review.json has no group 3; groups recorded: 2"),
            (["seams"], "comes after group-1, group-2"),
            (["seams", "reading"], "only a group has an activity"),
            (["group-1", "sleeping"], "invalid choice: 'sleeping'"),
            (["group-1", "reading", "--finding", "B1"], "--finding belongs to now fixes; run now group-1"),
        )
        self.write_two_group_review(40_000)
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                self.assertIn(message, self.read_review_error("now", *arguments))

    def test_progress_says_whether_the_review_takes_several_sessions(self):
        # Two groups grow the context by ~156.8k each, from ~53.0k at a session start.
        for budget, expected in (("900000", False), ("300000", True)):
            with self.subTest(budget=budget):
                self.env["CONTEXT_GUARD_FIRST_WARNING"] = budget
                work = self.write_two_group_review(40_000)
                self.assertIs(self.read_progress("--work", str(work))["hasSeveralSessions"], expected)

    def test_review_that_ran_over_two_sessions_counts_as_several_whatever_the_forecast(self):
        self.env["CONTEXT_GUARD_FIRST_WARNING"] = "900000"
        work = self.write_two_group_review(40_000)
        for session_id in ("session-a", "session-b"):
            self.review("status", env={**self.env, "CLAUDE_CODE_SESSION_ID": session_id})

        self.assertIs(self.read_progress("--work", str(work))["hasSeveralSessions"], True)

    def test_progress_shows_only_the_review_its_session_holds_and_changes_nothing(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        work = self.write_two_group_review(40_000)
        self.review("status", env=first_env)
        self.review("--work", str(work), "take", env=first_env)
        before = (work / "state.json").read_bytes()

        self.assertEqual(self.read_progress(env=first_env)["work"], str(work))
        self.assertIsNone(self.read_progress(env=second_env))
        self.assertEqual((work / "state.json").read_bytes(), before)

    def test_progress_is_null_before_the_triage_is_marked(self):
        work = self.write_two_group_review(40_000)
        write_steps(work, [])

        self.assertIsNone(self.read_progress("--work", str(work)))

    def test_status_first_line_names_review_state(self):
        self.assertEqual(self.review("status"), "state: none\n")
        work, _state = self.init_review()
        self.assertTrue(self.review("status").startswith("state: in-progress\n"))
        finding = {"id": "B1", "severity": "blocker"}
        (work / "review.json").write_text(json.dumps({"sections": {"correctness": {"findings": [finding]}}}))
        write_steps(work, ["fixes", "report"])
        self.assertTrue(self.review("status").startswith("state: findings-open\n"))
        finding["status"] = "fixed"
        (work / "review.json").write_text(json.dumps({"sections": {"correctness": {"findings": [finding]}}}))
        self.assertTrue(self.review("status").startswith("state: fixed\n"))

    def test_status_of_merge_request_review_does_not_compare_code(self):
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.init_review("--mr", "7")

        output = self.review("status")

        self.assertIn("code since init: not compared (merge request; run init --mr again after new pushes)", output)


if __name__ == "__main__":
    unittest.main()
