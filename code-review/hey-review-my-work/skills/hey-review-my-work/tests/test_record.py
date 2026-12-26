"""Tests for review_tool/record.py: python3 -m unittest discover -s tests"""
import datetime
import json
import unittest

from review_case import (
    BOTH_LENS_AREAS, CODE_AREAS, CODE_PROFILE, GITIGNORE_CONFIRMED, TRIAGE_PARTS, OtherWorkTriageBase,
    RepositoryTestCase, load_steps,
)
from review_tool.scope import format_tokens


class TriageRecordTest(RepositoryTestCase):
    def test_mark_triage_refuses_until_groups_cover_every_file_with_a_lens(self):
        work, state = self.init_review("--whole")
        lenses = {entry["path"]: (entry["class"], entry["lens"]) for entry in state["files"]}
        self.assertEqual(lenses["tests/test_app.py"], ("test", "code"))
        self.assertEqual(lenses[".gitignore"], ("config", "code"))
        self.assertEqual(lenses["README.md"], ("prose", "work"))
        self.assertIn("record the triage in review.json", self.read_review_error("mark", "triage"))

        review_path = work / "review.json"
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "src/missing.py"]}]
        excluded = {"src/extra file.py": " ", "src/new mod.py": "generated stub"}
        review_path.write_text(json.dumps({"groups": groups, "excluded": excluded}))
        error = self.read_review_error("mark", "triage")
        self.assertIn("both in a group and excluded (1):\n  src/new mod.py", error)
        self.assertIn("code files in no group and not excluded (2):\n  .gitignore\n  tests/test_app.py", error)
        self.assertIn("other work files in no group and not excluded (1):\n  README.md", error)
        self.assertIn("excluded without a reason (1):\n  src/extra file.py", error)
        self.assertIn("not under review (1):\n  src/missing.py", error)
        self.assertNotIn("triage", load_steps(work))

        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        review_path.write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                           "classMoves": [GITIGNORE_CONFIRMED]}))
        output = self.review("mark", "triage")
        self.assertIn("read 4 of 6 files: code 3 of 5, other work 1 of 1; excluded: 2", output)
        self.assertIn("triage", load_steps(work))
        self.assertIn("read 4 of 6 files: code 3 of 5, other work 1 of 1; excluded: 2", self.review("status"))

    def test_mark_triage_names_every_missing_part_of_the_triage_record(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "all", "files": ["src/app.py", "src/new mod.py", "src/extra file.py", "tests/test_app.py",
                                            ".gitignore", "README.md"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["correctness", "bugs", 3],
                                                      "classMoves": [GITIGNORE_CONFIRMED]}))

        error = self.read_review_error("mark", "triage")

        known = ("task, research, correctness, robustness, evidence, security, performance, compatibility, fit, ux, "
                 "design, simplicity, conventions, clarity, tests, comments, naming")
        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            "\"task\": the goal the work is checked against, from the task or the Goal question",
            "\"fields\": the list of fields the other work belongs to, such as [\"level design\"]",
            f"\"areas\": unknown bugs, 3; known: {known}, field-<name>",
            "\"reportPage\": true or false, the answer to the Report page question",
        ])
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_of_a_code_only_review_needs_no_fields(self):
        self.commit("start")
        self.write("src/app.py", "def run():\n    return 3\n")
        work, state = self.init_review("--base", "HEAD")
        self.assertEqual([entry["lens"] for entry in state["files"]], ["code"])
        review = {"task": "Return 3.", "areas": CODE_AREAS, "profile": CODE_PROFILE, "reportPage": True,
                  "groups": [{"name": "app", "files": ["src/app.py"]}]}
        (work / "review.json").write_text(json.dumps(review))

        output = self.review("mark", "triage")

        self.assertEqual(output, "read 1 of 1 files: code 1 of 1; excluded: 0\nsteps done: triage\n")

    def test_mark_triage_refuses_areas_and_profile_the_report_would_refuse(self):
        self.commit("start")
        self.write("src/app.py", "def run():\n    return 3\n")
        work, _state = self.init_review("--base", "HEAD")
        without_naming = [area for area in CODE_AREAS if area != "naming"]
        cases = [
            ("required area missing", {"areas": without_naming},
             '"areas": missing naming; each judges every group'),
            ("profile missing", {"profile": None}, '"profile": the review profile, since the review reads code'),
        ]
        for name, changes, problem in cases:
            with self.subTest(name):
                review = {"task": "Return 3.", "areas": CODE_AREAS, "profile": CODE_PROFILE, "reportPage": True,
                          "groups": [{"name": "app", "files": ["src/app.py"]}]}
                review.update(changes)
                (work / "review.json").write_text(json.dumps({key: value for key, value in review.items()
                                                              if value is not None}))

                error = self.read_review_error("mark", "triage")

                self.assertIn(problem, error.splitlines())
        self.assertEqual(load_steps(work), [])

    def test_mark_triage_refuses_a_required_area_in_areas_skipped(self):
        self.commit("start")
        self.write("src/app.py", "def run():\n    return 3\n")
        work, _state = self.init_review("--base", "HEAD")
        review = {"task": "Return 3.", "areas": CODE_AREAS, "profile": CODE_PROFILE, "reportPage": True,
                  "areasSkipped": {"naming": "no new names"}, "groups": [{"name": "app", "files": ["src/app.py"]}]}
        (work / "review.json").write_text(json.dumps(review))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            '"areasSkipped": naming may not be skipped; only research, security, performance, compatibility, ux, '
            "tests and field areas may",
        ])

    def test_mark_triage_reads_the_lens_of_the_class_the_triage_moves_a_file_to(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = [{"glob": "README.md", "class": "config", "reason": "lists the command line options"},
                 {"glob": ".gitignore", "class": "prose", "reason": "release checklist"}]
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        output = self.review("mark", "triage")

        self.assertIn("read 4 of 6 files: code 4 of 5, other work 0 of 1; excluded: 2", output)

    def test_mark_triage_refuses_class_moves_it_cannot_apply(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = [GITIGNORE_CONFIRMED,
                 {"glob": "src/missing/**", "class": "source", "reason": "gone"},
                 {"glob": "README.md", "class": "docs", "reason": "x"},
                 {"glob": "src/app.py", "class": "data"},
                 {"class": "source", "reason": "no glob"},
                 {"glob": "src/new mod.py", "class": "submodule", "reason": "a git kind"}]
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        error = self.read_review_error("mark", "triage")

        classes = "binary, config, data, generated, image, prose, source, test"
        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            f'class moves without "glob", a "reason" and a "class" of {classes} (4):',
            "  README.md", "  src/app.py", "  classMoves[4]", "  src/new mod.py",
            "class moves whose glob matches no file under review (1):",
            "  src/missing/**",
        ])
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_refuses_class_moves_that_are_not_a_list(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = {"README.md": {"lens": "code", "reason": "lists the command line options"}}
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        error = self.read_review_error("mark", "triage")

        self.assertIn('"classMoves": a list of {"glob": "<pattern>", "class": "<class>", "reason": "...", '
                      '"save": true or false}', error.splitlines())
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_refuses_class_guesses_no_move_covers(self):
        self.write("package-lock.json", "{}\n")
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded}))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            'class guesses that no "classMoves" glob confirms or corrects; add a move per pattern, with the guessed '
            "class to confirm it (2):",
            "  **/.gitignore (config, configuration file name)",
            "  **/package-lock.json (generated, lock file name)",
        ])
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_reads_a_guessed_generated_file_the_triage_corrects(self):
        self.write("package-lock.json", "{}\n")
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = [GITIGNORE_CONFIRMED, {"glob": "**/*.json", "class": "config", "reason": "hand-pinned versions"}]
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            "code files in no group and not excluded (1):",
            "  package-lock.json",
        ])

    def add_triage_fields(self, work, fields):
        review = json.loads((work / "review.json").read_text())
        (work / "review.json").write_text(json.dumps({**review, **fields}))

    def test_mark_triage_refuses_a_whole_review_with_user_experience_without_a_real_use_answer(self):
        for name, answer in (("no answer", {}), ("answer in words", {"realUse": "yes"})):
            with self.subTest(case=name):
                work = self.write_two_group_triage("manual")
                self.add_triage_fields(work, {"areas": [*TRIAGE_PARTS["areas"], "ux"], **answer})

                error = self.read_review_error("mark", "triage")

                self.assertEqual(error.splitlines()[1:], [
                    "\"realUse\": true or false, the answer to the Real use question",
                ])

    def test_mark_triage_accepts_either_real_use_answer(self):
        for answer in (True, False):
            with self.subTest(answer=answer):
                work = self.write_two_group_triage("manual")
                self.add_triage_fields(work, {"areas": [*TRIAGE_PARTS["areas"], "ux"], "realUse": answer})

                self.review("mark", "triage")

                self.assertEqual(load_steps(work), ["triage"])

    def test_mark_triage_refuses_a_review_without_a_report_page_answer(self):
        for name, answer in (("no answer", None), ("answer in words", "yes")):
            with self.subTest(case=name):
                work = self.write_two_group_triage("manual")
                self.add_triage_fields(work, {"reportPage": answer})

                error = self.read_review_error("mark", "triage")

                self.assertEqual(error.splitlines()[1:], [
                    "\"reportPage\": true or false, the answer to the Report page question",
                ])

    def test_mark_triage_accepts_an_upgraded_review_without_a_report_page_answer(self):
        work = self.write_two_group_triage("manual")
        self.add_triage_fields(work, {"reportPage": None, "upgradedTriage": True})

        self.review("mark", "triage")

        self.assertEqual(load_steps(work), ["triage"])

    def test_status_names_a_report_for_the_chat_only(self):
        cases = ((None, "artifact: none"), (True, "artifact: none"), (False, "artifact: none (chat only)"))
        for answer, line in cases:
            with self.subTest(answer=answer):
                work = self.write_two_group_triage("manual")
                self.add_triage_fields(work, {"reportPage": answer})

                status = self.review("status")

                self.assertEqual([text for text in status.splitlines() if text.startswith("artifact:")], [line])

    def test_mark_triage_refuses_an_overview_answer_that_is_no_truth_value(self):
        work = self.write_two_group_triage("manual")
        review = json.loads((work / "review.json").read_text())
        (work / "review.json").write_text(json.dumps({**review, "overview": "yes"}))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines()[1:], [
            "\"overview\": true when the overview of how the project is built runs, else leave it out",
        ])

    def write_two_group_triage(self, sessions_answer=None):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "src/extra file.py", "README.md"]},
                  {"name": "tests", "files": ["tests/test_app.py", ".gitignore"]}]
        review = {**TRIAGE_PARTS, "groups": groups, "classMoves": [GITIGNORE_CONFIRMED]}
        if sessions_answer is not None:
            review["sessions"] = sessions_answer
        (work / "review.json").write_text(json.dumps(review))
        return work

    def test_mark_triage_refuses_several_groups_without_a_valid_sessions_answer(self):
        for answer in (None, "sometimes"):
            with self.subTest(answer=answer):
                work = self.write_two_group_triage(answer)

                error = self.read_review_error("mark", "triage")

                self.assertIn("\"sessions\": \"manual\" or \"auto\", the answer to the Sessions question for 2 "
                              "reading groups", error)
                self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_accepts_several_groups_with_a_sessions_answer(self):
        cases = (("manual", []), ("auto", ["auto", "on"]))
        for answer, setup in cases:
            with self.subTest(answer=answer):
                work = self.write_two_group_triage(answer)
                if setup:
                    self.review(*setup)

                self.review("mark", "triage")

                self.assertIn("triage", load_steps(work))

    def test_mark_triage_refuses_an_auto_answer_while_automatic_sessions_are_off(self):
        work = self.write_two_group_triage("auto")

        error = self.read_review_error("mark", "triage")

        self.assertIn("\"sessions\": \"auto\" needs automatic sessions on; run auto on before mark triage", error)
        self.assertNotIn("triage", load_steps(work))

    def test_status_counts_judged_files_of_each_area_over_its_own_lens(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "README.md"]
        judged = {"correctness": ["src/app.py", "README.md"], "clarity": ["README.md"], "task": files}
        groups = [{"name": "app and readme", "files": files, "judged": judged}]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["task", "correctness", "clarity"]}))

        status = self.review("status")

        self.assertIn("files judged: task 2 of 2, correctness 1 of 1, clarity 1 of 1\n", status)

    def test_status_counts_files_a_cross_area_judged_in_the_other_lens(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "README.md"]
        groups = [{"name": "app and readme", "files": files, "judged": {"conventions": files}}]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["conventions"]}))

        status = self.review("status")

        self.assertIn("files judged: conventions 2 of 2\n", status)

    def write_old_review(self, work):
        """Writes a review recorded with the nine old areas: integration finding I1 with its applied patch."""
        files = ["src/app.py"]
        finding = {"id": "I1", "severity": "nit", "solutions": [{"title": "Use the helper", "patch": "fixes/I1.patch"}]}
        review = {
            "groups": [{"name": "app", "files": files,
                        "judged": {"bugs": files, "integration": files, "naming": files}}],
            "areas": ["task", "bugs", "integration", "naming"],
            "areasSkipped": {"security": "No input."},
            "labels": {"sections": {"bugs": "Fehler", "integration": "Einbindung"}},
            "sections": {
                "task": {"checked": ["Task."], "findings": []},
                "bugs": {"checked": ["Cache."], "findings": [{"id": "B1", "severity": "nit"}]},
                "integration": {"checked": ["Helpers."], "findings": [finding]},
                "security": {"applies": False, "reason": "No input."},
            },
        }
        (work / "review.json").write_text(json.dumps(review))
        (work / "fixes").mkdir()
        (work / "fixes" / "I1.patch").write_text("diff --git a/src/app.py b/src/app.py\n")
        state = json.loads((work / "state.json").read_text())
        state["applied"] = ["I1"]
        (work / "state.json").write_text(json.dumps(state))

    def test_status_upgrades_review_with_old_area_ids(self):
        work, _state = self.init_review("--whole")
        self.write_old_review(work)

        status = self.review("status")

        added = "added after this review's triage"
        self.assertIn("upgrade: area bugs is now correctness\n"
                      "upgrade: area integration is now conventions\n"
                      "upgrade: finding I1 is now V1\n"
                      "upgrade: fixes/I1.patch is now fixes/V1.patch\n"
                      f"upgrade: performance, compatibility, ux skipped: {added}\n"
                      "upgrade: conventions holds the old integration findings V1; refile reuse or breaking-change "
                      "findings by hand\n", status)
        self.assertIn("patches: V1; applied: V1", status)
        review = json.loads((work / "review.json").read_text())
        self.assertEqual(review["areas"], ["task", "correctness", "conventions", "naming"])
        self.assertEqual(review["areasSkipped"], {"security": "No input.", "performance": added,
                                                  "compatibility": added, "ux": added})
        self.assertEqual(review["groups"][0]["judged"], {"correctness": ["src/app.py"], "conventions": ["src/app.py"],
                                                         "naming": ["src/app.py"]})
        self.assertEqual(review["labels"]["sections"], {"correctness": "Fehler", "conventions": "Einbindung"})
        self.assertEqual(list(review["sections"]), ["task", "correctness", "conventions", "security", "performance",
                                                    "compatibility", "ux"])
        self.assertEqual(review["sections"]["ux"], {"applies": False, "reason": added})
        converted = review["sections"]["conventions"]["findings"][0]
        self.assertEqual((converted["id"], converted["solutions"][0]["patch"]), ("V1", "fixes/V1.patch"))
        self.assertIs(review["upgradedTriage"], True)
        self.assertEqual(sorted(path.name for path in (work / "fixes").iterdir()), ["V1.patch"])
        self.assertEqual(json.loads((work / "state.json").read_text())["applied"], ["V1"])

    def test_status_upgrade_runs_once_and_leaves_current_reviews_alone(self):
        work, _state = self.init_review("--whole")
        self.write_old_review(work)
        self.review("status")
        upgraded = (work / "review.json").read_bytes()

        status = self.review("status")

        self.assertNotIn("upgrade:", status)
        self.assertEqual((work / "review.json").read_bytes(), upgraded)

    def test_status_upgrade_leaves_triage_only_review_without_sections(self):
        work, _state = self.init_review("--whole")
        review = {"groups": [{"name": "app", "files": ["src/app.py"], "judged": {"bugs": ["src/app.py"]}}],
                  "areas": ["bugs"]}
        (work / "review.json").write_text(json.dumps(review))

        status = self.review("status")

        self.assertIn("upgrade: area bugs is now correctness\n", status)
        self.assertNotIn("conventions holds", status)
        review = json.loads((work / "review.json").read_text())
        self.assertNotIn("sections", review)
        self.assertEqual(sorted(review["areasSkipped"]), ["compatibility", "performance", "ux"])

    def test_status_prints_triage_record_for_resume(self):
        work, _state = self.init_review()
        review = {
            "task": "Cache the parsed config.",
            "taskSource": "ticket APP-7",
            "profile": {"kinds": ["feature", "fix"], "emergency": False, "stage": "released"},
            "areas": ["task", "correctness"],
            "areasSkipped": {"ux": "No user-facing change."},
        }
        (work / "review.json").write_text(json.dumps(review))
        status = self.review("status")
        self.assertIn("task: Cache the parsed config. (source: ticket APP-7)\n", status)
        self.assertIn("profile: kinds feature, fix; emergency False; stage released\n", status)
        self.assertIn("areas: task, correctness\n", status)
        self.assertIn("areas skipped:\n  ux: No user-facing change.\n", status)

    def test_status_prints_fields_and_criteria_files_of_the_triage_record(self):
        work, _state = self.init_review()
        review = {"task": "Tune wave 3.", "fields": ["level design"], "areas": ["task", "field-level-design"],
                  "criteriaFiles": {"level design": ".claude/review-criteria/level-design.md"}}
        (work / "review.json").write_text(json.dumps(review))

        status = self.review("status")

        self.assertIn("fields: level design\nareas: task, field-level-design\n"
                      "criteria files: level design .claude/review-criteria/level-design.md\n", status)

    def test_review_of_the_earlier_work_skill_is_outdated_and_only_status_and_finish_accept_it(self):
        work, state = self.init_review()
        for entry in state["files"]:
            del entry["lens"]
        (work / "state.json").write_text(json.dumps(state))
        expected_note = ("recorded by the earlier hey-review-my-work, which this version cannot continue; run finish, "
                         "then init to start the review again")

        status = self.review("status")
        error = self.read_review_error("mark", "triage")

        self.assertEqual(status, f"state: outdated\nwork dir: {work}\nreview: {expected_note}\n")
        self.assertEqual(error, f"error: {work}: {expected_note}\n")
        self.assertEqual(self.review("finish"), f"archived: {work.parent / '_done' / work.name} (in-progress)\n")

    def test_status_without_triage_record_prints_no_triage_lines(self):
        self.init_review()
        status = self.review("status")
        self.assertNotIn("task:", status)
        self.assertNotIn("profile:", status)
        self.assertNotIn("areas", status)

    def test_status_prints_areas_list_with_non_text_entry(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"areas": ["task", 3]}))
        status = self.review("status")
        self.assertIn("areas: task, 3\n", status)


class OtherWorkTriageTest(OtherWorkTriageBase):

    def test_complete_triage_is_marked_with_its_coverage(self):
        self.write_review()

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "read 2 of 3 files: code 0 of 1, other work 2 of 2; excluded: 1",
            "steps done: triage",
        ])

    def test_triage_saves_the_class_moves_marked_save_as_project_rules(self):
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        self.work, self.state = self.init_work("--whole")
        rules_path = self.repo / ".claude/review-criteria/classes.json"
        kept = {"glob": "art/**", "class": "image", "reason": "concept art", "approved": "2026-01-05"}
        replaced = {"glob": "config/**", "class": "config", "reason": "loader settings", "approved": "2026-01-05"}
        self.write(self.repo, ".claude/review-criteria/classes.json", json.dumps({"rules": [replaced, kept]}))
        move = {"glob": "config/**", "class": "data", "reason": "balance tables designers edit", "save": True}
        self.write_review(groups=[{"name": "Level 1",
                                   "files": ["docs/design.md", "data/level 1.json", "config/units.json"]}],
                          classMoves=[move])

        # The date may change while the command runs, so the date before and the date after are both right.
        approval_dates = [datetime.date.today().isoformat()]
        result = self.mark("triage")
        approval_dates.append(datetime.date.today().isoformat())

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "saved 1 class rule to .claude/review-criteria/classes.json")
        rules = json.loads(rules_path.read_text())["rules"]
        self.assertIn(rules[-1].pop("approved"), approval_dates)
        self.assertEqual(rules, [
            kept, {"glob": "config/**", "class": "data", "reason": "balance tables designers edit"},
        ])

    def test_triage_without_moves_marked_save_writes_no_project_rules(self):
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        self.work, self.state = self.init_work("--whole")
        move = {"glob": "config/**", "class": "data", "reason": "balance tables designers edit"}
        self.write_review(groups=[{"name": "Level 1",
                                   "files": ["docs/design.md", "data/level 1.json", "config/units.json"]}],
                          classMoves=[move])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("saved", result.stdout)
        self.assertFalse((self.repo / ".claude/review-criteria/classes.json").exists())

    def test_saved_project_rule_classes_files_without_a_guess_in_the_next_init(self):
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        rule = {"glob": "config/**", "class": "data", "reason": "balance tables", "approved": "2026-01-05"}
        self.write(self.repo, ".claude/review-criteria/classes.json", json.dumps({"rules": [rule]}))

        result = self.run_review("init", "--whole", "--path", "config")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\n  data +work  \+1 -0  ~\S+  config/units\.json  "
                                        r"\(by project rule config/\*\*\)\n")
        self.assertNotIn("class guesses", result.stdout)

    def test_invalid_saved_class_rule_stops_init_naming_the_file_and_rule(self):
        rules_path = self.repo / ".claude/review-criteria/classes.json"
        rules = [{"glob": "config/**", "class": "data", "reason": "balance tables"},
                 {"glob": "art/**", "class": "pictures", "reason": "concept art"}]
        self.write(self.repo, ".claude/review-criteria/classes.json", json.dumps({"rules": rules}))

        result = self.run_review("init", "--whole", "--path", "docs")

        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(result.stderr, f'error: {rules_path}: rules[1] needs a "glob", a "reason" and a "class" of '
                                        "binary, config, data, generated, image, prose, source, test\n")

    def test_file_in_no_group_is_refused(self):
        self.write_review(groups=[{"name": "Design", "files": ["docs/design.md"]}])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "other work files in no group and not excluded (1):", "  data/level 1.json",
        ])

    def test_code_file_in_no_group_and_not_excluded_is_refused(self):
        self.write_review(excluded={})

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "code files in no group and not excluded (1):", "  tools/build.py",
        ])

    def test_code_file_in_a_group_counts_as_read(self):
        self.write_review(
            groups=[{"name": "Level 1", "files": ["docs/design.md", "data/level 1.json", "tools/build.py"]}],
            excluded={}, areas=BOTH_LENS_AREAS, profile=CODE_PROFILE,
        )

        result = self.mark("triage")

        self.assertEqual((result.returncode, result.stdout.splitlines()[0]),
                         (0, "read 3 of 3 files: code 1 of 1, other work 2 of 2; excluded: 0"))

    def test_missing_goal_fields_and_areas_are_named(self):
        self.write_review(task="", fields=None, areas=[])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines(), [
            "error: the triage record in review.json is not complete:",
            "\"task\": the goal the work is checked against, from the task or the Goal question",
            "\"fields\": the list of fields the other work belongs to, such as [\"level design\"]",
            "\"areas\": the ids of the areas that judge every group",
        ])

    def test_two_groups_need_the_sessions_answer(self):
        two_groups = [{"name": "Design", "files": ["docs/design.md"]}, {"name": "Data", "files": ["data/level 1.json"]}]
        self.write_review(groups=two_groups)

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "\"sessions\": \"manual\" or \"auto\", the answer to the Sessions question for 2 reading groups",
        ])

    def test_two_groups_with_the_sessions_answer_pass(self):
        two_groups = [{"name": "Design", "files": ["docs/design.md"]}, {"name": "Data", "files": ["data/level 1.json"]}]
        self.write_review(groups=two_groups, sessions="manual")

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_status_shows_the_session_plan_and_the_next_group_fit(self):
        self.write_review()
        tokens = sum(entry["tokens"] for entry in self.state["files"] if entry["class"] in ("prose", "data"))

        result = self.run_review("status")

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "state: in-progress")
        self.assertEqual(lines[3:], [
            "code since init: unchanged",
            "steps done: none",
            "automatic sessions: off",
            "task: Level 1 matches the design",
            "fields: level design",
            "areas: task, robustness, evidence, fit, simplicity, clarity",
            "findings: 0",
            "groups: 0 of 1 done; sessions planned: 1",
            "context budget per session: ~350.0k tokens (CONTEXT_GUARD_FIRST_WARNING)",
            "read 2 of 3 files: code 0 of 1, other work 2 of 2; excluded: 1",
            "files judged: task 0 of 2, robustness 0 of 2, evidence 0 of 2, fit 0 of 2, simplicity 0 of 2, "
            "clarity 0 of 2",
            f"  group-1 ~{format_tokens(tokens)} session 1  Level 1",
            "next: group-1 Level 1 (session 1 of 1)",
            "next group expected context growth: ~43.3k tokens (provisional, from 5 runs); context now: unknown",
            "patches: none; applied: none",
            "artifact: none",
            "worktree: none",
        ])

    def test_group_before_triage_is_refused(self):
        self.write_review(groups=[self.judged_group()])

        result = self.mark("group-1")

        self.assertEqual((result.returncode, result.stderr),
                         (2, "error: mark group-1 comes after triage, baseline; finish and mark them first\n"))

    def test_group_not_judged_by_every_area_is_refused(self):
        group = self.judged_group()
        group["judged"]["evidence"] = ["docs/design.md"]
        self.write_review(groups=[group])
        self.mark_in_order("triage", "baseline")

        result = self.mark("group-1")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], ["evidence (1):", "  data/level 1.json"])

    def test_closing_steps_follow_every_group_in_order(self):
        self.write_review(groups=[self.judged_group()])

        self.mark_in_order("triage", "baseline", "group-1", "seams", "fixes")
        result = self.mark("report")

        self.assertEqual(result.stdout, "steps done: triage, baseline, group-1, seams, fixes, report\n")

    def test_seams_before_every_group_is_refused(self):
        self.write_review(groups=[self.judged_group()])
        self.mark_in_order("triage", "baseline")

        result = self.mark("seams")

        self.assertEqual(result.stderr, "error: mark seams comes after group-1; finish and mark them first\n")

    def test_report_names_every_missing_closing_step(self):
        self.write_review(groups=[self.judged_group()])
        self.mark_in_order("triage", "baseline", "group-1")

        result = self.mark("report")

        self.assertEqual(result.stderr, "error: mark report comes after seams, fixes; finish and mark them first\n")

    def test_unknown_step_is_refused(self):
        result = self.mark("code")

        self.assertEqual(result.stderr,
                         "error: unknown step code; steps: triage, baseline, overview, group-N, seams, tests, fixes, "
                         "report\n")

    def test_recorded_report_page_shows_in_status(self):
        self.write_review()

        recorded = self.run_review("artifact", "a1b2-page", "v3")
        result = self.run_review("status")

        self.assertEqual(recorded.stdout, "artifact: a1b2-page version v3\n")
        self.assertIn("artifact: a1b2-page version v3", result.stdout.splitlines())

    def test_status_without_a_review(self):
        folder = self.top / "empty folder"
        folder.mkdir()

        result = self.run_review("status", cwd=folder)

        self.assertEqual((result.returncode, result.stdout), (0, "state: none\n"))

    def test_status_with_a_damaged_state_names_the_file(self):
        (self.work / "state.json").write_text("{broken")

        result = self.run_review("status")

        expected = (f"error: state.json in {self.work} is damaged (Expecting property name enclosed in double quotes: "
                    "line 1 column 2 (char 1)); restore it or delete the work folder\n")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (2, "", expected))


if __name__ == "__main__":
    unittest.main()
