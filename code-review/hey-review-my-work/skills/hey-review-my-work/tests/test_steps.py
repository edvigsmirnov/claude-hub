"""Tests for review_tool/steps.py: python3 -m unittest discover -s tests"""
import json
import unittest

from review_case import GROUP_COUNTS, RepositoryTestCase, load_steps, write_steps


class StepsTest(RepositoryTestCase):
    def test_mark_fixes_refuses_until_earlier_steps_are_marked(self):
        all_groups = ["triage", "baseline", "group-1", "group-2"]
        cases = (
            ("nothing marked", {"areas": ["correctness"]}, [], "triage, baseline, group-1, group-2, seams"),
            ("one group left", {"areas": ["correctness"]}, ["triage", "baseline", "group-1", "seams"], "group-2"),
            ("seams left", {"areas": ["correctness"]}, all_groups, "seams"),
            ("test pass left", {"areas": ["correctness", "tests"]}, [*all_groups, "seams"], "tests"),
        )
        for name, fields, steps, missing in cases:
            with self.subTest(name=name):
                work = self.write_marked_review(fields, steps)

                error = self.read_review_error("mark", "fixes")

                self.assertIn(f"mark fixes comes after {missing}; finish and mark them first", error)
                self.assertEqual(load_steps(work), steps)

    def test_mark_fixes_needs_no_test_pass_when_tests_area_does_not_apply(self):
        cases = (
            ("not in areas", {"areas": ["correctness"]}),
            ("skipped", {"areas": ["correctness", "tests"], "areasSkipped": {"tests": "no test code"}}),
            ("section does not apply",
             {"areas": ["correctness", "tests"], "sections": {"tests": {"applies": False, "reason": "no tests"}}}),
        )
        for name, fields in cases:
            with self.subTest(name=name):
                work = self.write_marked_review(fields, ["triage", "baseline", "group-1", "group-2", "seams"])

                output = self.review("mark", "fixes")

                self.assertEqual(output, "steps done: triage, baseline, group-1, group-2, seams, fixes\n")
                self.assertEqual(load_steps(work), ["triage", "baseline", "group-1", "group-2", "seams", "fixes"])

    def test_mark_fixes_refuses_without_reading_groups(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"areas": ["correctness"]}))

        error = self.read_review_error("mark", "fixes")

        self.assertIn("record the reading groups in review.json before mark fixes", error)

    def test_mark_report_refuses_before_fixes(self):
        steps = ["triage", "baseline", "group-1", "group-2", "seams"]
        work = self.write_marked_review({"areas": ["correctness"]}, steps)

        error = self.read_review_error("mark", "report")

        self.assertIn("mark report comes after fixes; finish and mark them first", error)
        self.assertNotIn("report", load_steps(work))

    def test_mark_report_follows_fixes(self):
        steps = ["triage", "baseline", "group-1", "group-2", "seams", "fixes"]
        work = self.write_marked_review({"areas": ["correctness"]}, steps)

        output = self.review("mark", "report")

        self.assertEqual(output, f"steps done: {', '.join(steps)}, report\n")
        self.assertEqual(load_steps(work), [*steps, "report"])

    def test_mark_refuses_a_step_before_the_steps_ahead_of_it(self):
        cases = (
            ("baseline", [], "triage"),
            ("group-2", ["triage"], "baseline"),
            ("seams", ["triage", "baseline", "group-2"], "group-1"),
            ("tests", ["triage", "baseline", "group-1", "group-2"], "seams"),
        )
        for step, steps, missing in cases:
            with self.subTest(step=step):
                work = self.write_marked_review({"areas": ["correctness", "tests"]}, steps)

                error = self.read_review_error("mark", step)

                self.assertEqual(error, f"error: mark {step} comes after {missing}; finish and mark them first\n")
                self.assertEqual(load_steps(work), steps)

    def test_planned_overview_comes_before_the_groups(self):
        work = self.write_marked_review({"areas": ["correctness"], "overview": True}, ["triage", "baseline"])

        error = self.read_review_error("now", "group-1", "reading")

        self.assertEqual(error, "error: mark group-1 comes after overview; finish and mark them first\n")
        states = self.read_step_states(work)
        self.assertEqual((states["overview"], states["group-1"]), ("now", "ahead"))
        self.assertIn("\noverview: planned\n", self.review("status"))

    def test_mark_overview_refuses_until_the_review_holds_it(self):
        steps = ["triage", "baseline"]
        fields = {"areas": ["correctness"], "overview": True}
        work = self.write_marked_review(fields, steps)

        error = self.read_review_error("mark", "overview")

        self.assertEqual(error, "error: save the overview as \"structure\" in review.json before mark overview\n")
        self.assertEqual(load_steps(work), steps)

    def test_mark_overview_records_an_overview_the_review_holds(self):
        structure = {"applies": False, "reason": "The project is one file."}
        fields = {"areas": ["correctness"], "overview": True, "structure": structure}
        work = self.write_marked_review(fields, ["triage", "baseline"])

        self.review("mark", "overview")

        self.assertEqual(load_steps(work), ["triage", "baseline", "overview"])
        self.assertEqual(self.read_step_states(work)["group-1"], "now")

    def test_mark_refuses_an_unknown_step(self):
        work = self.write_marked_review({"areas": ["correctness"]}, ["triage"])

        error = self.read_review_error("mark", "code")

        self.assertEqual(error, "error: unknown step code; steps: triage, baseline, overview, group-N, seams, tests, "
                                "fixes, report\n")
        self.assertEqual(load_steps(work), ["triage"])

    def test_mark_group_refuses_while_an_area_has_not_judged_every_group_file(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "tests/test_app.py"]
        group = {"name": "app", "files": files, "judged": {"correctness": files, "naming": ["src/app.py"]}}
        review = {"groups": [group], "areas": ["correctness", "naming", "comments", "tests"]}
        (work / "review.json").write_text(json.dumps(review))
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("group 1 is not judged by every area; list the files each area judged in groups[0].judged",
                      error)
        self.assertIn("naming (1):\n  tests/test_app.py", error)
        self.assertIn("comments (2):\n  src/app.py\n  tests/test_app.py", error)
        self.assertNotIn("correctness (", error)
        self.assertNotIn("tests (", error)
        self.assertNotIn("group-1", load_steps(work))

    def test_mark_group_asks_each_area_only_for_the_files_of_its_lenses(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "README.md"]
        judged = {"correctness": ["src/app.py"], "clarity": ["README.md"], "task": ["src/app.py"]}
        group = {"name": "app and readme", "files": files, "judged": judged}
        areas = ["task", "correctness", "compatibility", "clarity", "field-level-design"]
        (work / "review.json").write_text(json.dumps({"groups": [group], "areas": areas}))
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("mark", "group-1", *GROUP_COUNTS)

        self.assertEqual(error.splitlines()[1:], [
            "task (1):", "  README.md",
            "compatibility (1):", "  src/app.py",
            "field-level-design (1):", "  README.md",
        ])
        self.assertNotIn("group-1", load_steps(work))

    def test_mark_group_records_step_and_status_counts_judged_files_per_area(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "tests/test_app.py"]
        groups = [
            {"name": "app", "files": files, "judged": {"correctness": files, "naming": files}},
            {"name": "extra", "files": ["src/extra file.py"], "judged": {"correctness": ["src/extra file.py"]}},
        ]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["correctness", "naming", "tests"]}))
        write_steps(work, ["triage", "baseline"])

        output = self.review("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("steps done: triage, baseline, group-1", output)
        self.assertIn("files judged: correctness 3 of 3, naming 2 of 3\n", self.review("status"))

    def test_mark_group_refuses_without_groups_areas_or_the_group(self):
        work, _state = self.init_review("--whole")
        write_steps(work, ["triage", "baseline"])
        group = {"name": "app", "files": ["src/app.py"], "judged": {"correctness": ["src/app.py"]}}
        cases = [
            ({"areas": ["correctness"]}, "group-1", "record the reading groups in review.json before mark group-1"),
            ({"groups": [group]}, "group-1", 'record "areas" in review.json before mark group-1'),
            ({"groups": [group], "areas": ["correctness"]}, "group-2",
             "review.json has no group 2; groups recorded: 1"),
        ]
        for review, step, message in cases:
            with self.subTest(step=step, message=message):
                (work / "review.json").write_text(json.dumps(review))
                self.assertIn(message, self.read_review_error("mark", step, *GROUP_COUNTS))
        self.assertEqual(load_steps(work), ["triage", "baseline"])

    def test_mark_group_refuses_high_risk_group_without_second_pass(self):
        work, _state = self.init_review("--whole")
        group = {"name": "app", "files": ["src/app.py"], "judged": {"correctness": ["src/app.py"]}, "risk": "high"}
        (work / "review.json").write_text(json.dumps({"groups": [group], "areas": ["correctness"]}))
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("group 1 is high-risk; record groups[0].secondPass ('Ran: ...' or 'Not run: <reason>') "
                      "before mark group-1", error)
        self.assertEqual(load_steps(work), ["triage", "baseline"])
        group["secondPass"] = "Ran: second reader on the cache code."
        (work / "review.json").write_text(json.dumps({"groups": [group], "areas": ["correctness"]}))
        self.assertIn("steps done: triage, baseline, group-1", self.review("mark", "group-1", *GROUP_COUNTS))


if __name__ == "__main__":
    unittest.main()
