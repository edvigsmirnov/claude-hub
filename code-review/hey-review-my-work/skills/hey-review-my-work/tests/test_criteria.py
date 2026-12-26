"""Tests for review_tool/criteria.py: python3 -m unittest discover -s tests"""
import json
import unittest

from review_case import (
    APPROVED_HEADER, LEVEL_DESIGN_CRITERIA, LEVEL_DESIGN_PATH, WORK_AREAS, OtherWorkScriptTest, OtherWorkTriageBase,
    judge_by_all,
)
from review_tool.criteria import check_criteria, get_criteria_path
from review_tool.scope import BYTES_PER_TOKEN


class CriteriaFileTest(unittest.TestCase):
    def test_valid_file_gives_header_and_criteria_with_wrapped_lines_joined(self):
        header, criteria, problems = check_criteria(LEVEL_DESIGN_CRITERIA)

        self.assertEqual(problems, [])
        self.assertEqual((header["Field"], header["Approved"]), ("level design", "2026-12-20"))
        self.assertEqual(criteria, [{"number": 1, "name": "Landmarks orient the player", "entries": {
            "Check": "each area has a landmark visible from its entries.",
            "Sources": "Unity, <https://unity.com/blog/level-design-basics> § Landmarks.",
            "Proof": "quote of the level's layout data.",
            "Added": "2026-12-20",
        }}])

    def test_draft_needs_no_approval_date(self):
        draft = LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, "")

        self.assertEqual(check_criteria(draft, is_draft=True)[2], [])

    def test_broken_files_name_their_problem(self):
        second = "\n## 1. Paths lead somewhere\n\n- Check: x\n- Sources: y\n- Proof: z\n- Added: 2026-12-21\n"
        cases = [
            ("not approved", LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""), "header Approved: missing"),
            ("bad date", LEVEL_DESIGN_CRITERIA.replace("Built: 2026-12-20", "Built: today"),
             "header Built: today is not a date like 2026-12-20"),
            ("no criteria", LEVEL_DESIGN_CRITERIA.split("## 1.")[0],
             "no criteria: each is a heading like '## 1. <name>'"),
            ("entry missing", LEVEL_DESIGN_CRITERIA.replace("- Proof: quote of the level's layout data.\n", ""),
             "criterion 1: '- Proof:' missing"),
            ("number reused", LEVEL_DESIGN_CRITERIA + second,
             "criterion 1: numbers must rise in the order the criteria were added"),
            ("unknown entry", LEVEL_DESIGN_CRITERIA + "- Severity: high\n", "criterion 1: unknown entries Severity"),
            ("understood value", LEVEL_DESIGN_CRITERIA + "- Understood: partly\n",
             "criterion 1: Understood may only say 'named only'"),
        ]
        for name, text, problem in cases:
            with self.subTest(name):
                self.assertEqual(check_criteria(text)[2], [problem])

    def test_saved_path_follows_the_field_area_id(self):
        self.assertEqual(get_criteria_path("Level Design"), LEVEL_DESIGN_PATH)


class FieldCriteriaTriageTest(OtherWorkTriageBase):
    def write_field_review(self, **changes):
        review = {"areas": [*WORK_AREAS, "field-level-design"],
                  "criteriaFiles": {"level design": LEVEL_DESIGN_PATH}}
        review.update(changes)
        self.write_review(**review)

    def test_field_area_with_approved_criteria_is_marked(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        self.write_field_review()

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "steps done: triage")

    def test_field_area_in_a_linked_worktree_uses_the_main_worktree_criteria(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        linked = self.top / "linked worktree"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked))
        self.work, self.state = self.init_work("--whole", cwd=linked)
        self.write_field_review()

        result = self.run_review("mark", "triage", cwd=linked)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "steps done: triage")

    def test_group_in_a_linked_worktree_records_the_main_worktree_criteria_size(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        linked = self.top / "linked worktree"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked))
        self.work, self.state = self.init_work("--whole", cwd=linked)
        files = ["docs/design.md", "data/level 1.json"]
        group = {"name": "Level 1", "files": files, "judged": judge_by_all(files, [*WORK_AREAS, "field-level-design"])}
        self.write_field_review(groups=[group])
        self.mark_in_order("triage", "baseline", cwd=linked)

        self.mark_in_order("group-1", cwd=linked)

        records = json.loads((self.work / "state.json").read_text())["groups"]
        self.assertEqual(records["group-1"]["criteria_tokens"],
                         -(-len(LEVEL_DESIGN_CRITERIA.encode()) // BYTES_PER_TOKEN))

    def test_field_area_without_approved_criteria_is_refused(self):
        cases = [
            ("no file named", {"criteriaFiles": {}}, None,
             f"\"criteriaFiles\": must hold {{\"level design\": \"{LEVEL_DESIGN_PATH}\"}}, the approved criteria "
             "the area applies"),
            ("list in place of an object", {"criteriaFiles": [LEVEL_DESIGN_PATH]}, None,
             "\"criteriaFiles\": must be an object of {\"<field>\": \"<saved criteria path>\"}"),
            ("file not saved", {}, None,
             f"\"criteriaFiles\": \"level design\": {LEVEL_DESIGN_PATH} does not exist; save the approved criteria "
             "there first"),
            ("not approved", {}, LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""),
             f"\"criteriaFiles\": \"level design\": {LEVEL_DESIGN_PATH}: header Approved: missing"),
            ("another field", {}, LEVEL_DESIGN_CRITERIA.replace("Field: level design", "Field: economy"),
             f"\"criteriaFiles\": \"level design\": {LEVEL_DESIGN_PATH} is for the field 'economy'"),
            ("area of no field", {"fields": []}, None, "\"areas\": field-level-design names no field of \"fields\""),
        ]
        for name, changes, text, problem in cases:
            with self.subTest(name):
                saved = self.repo / LEVEL_DESIGN_PATH
                saved.unlink(missing_ok=True)
                if text is not None:
                    self.write(self.repo, LEVEL_DESIGN_PATH, text)
                self.write_field_review(**changes)

                result = self.mark("triage")

                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr.splitlines(),
                                 ["error: the triage record in review.json is not complete:", problem])


class CriteriaCommandTest(OtherWorkScriptTest):
    def test_list_names_each_saved_file_with_its_state(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        self.write(self.repo, ".claude/review-criteria/economy.md", "Field: economy\n")

        result = self.run_review("criteria")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            ".claude/review-criteria/economy.md: economy, not approved, 0 criteria; 6 problems, shown by: criteria "
            ".claude/review-criteria/economy.md",
            f"{LEVEL_DESIGN_PATH}: level design, approved 2026-12-20, 1 criterion",
        ])

    def test_list_names_files_without_field_criteria_by_their_content(self):
        self.write(self.repo, ".claude/review-criteria/structure.md", "# Structure\n\nDate: 2026-12-26\n")
        self.write(self.repo, ".claude/review-criteria/earlier-misses.md", "- 2026-12-26: empty cart; order it.\n")

        result = self.run_review("criteria")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "checks from earlier misses: .claude/review-criteria/earlier-misses.md",
            "saved overview: .claude/review-criteria/structure.md",
        ])

    def test_list_names_one_problem_in_the_singular(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""))

        result = self.run_review("criteria")

        self.assertEqual((result.returncode, result.stdout), (0, f"{LEVEL_DESIGN_PATH}: level design, not approved, "
                                                                 f"1 criterion; 1 problem, shown by: criteria "
                                                                 f"{LEVEL_DESIGN_PATH}\n"))

    def test_list_in_a_linked_worktree_reads_the_main_worktree_criteria(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        linked = self.top / "linked worktree"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked))

        result = self.run_review("criteria", cwd=linked)

        self.assertEqual(result.returncode, 0, result.stderr)
        main = self.repo.resolve()
        self.assertEqual(result.stdout.splitlines(), [
            f"saved criteria live in the main worktree: {main}",
            f"{main / LEVEL_DESIGN_PATH}: level design, approved 2026-12-20, 1 criterion",
        ])

    def test_list_without_saved_files_says_so(self):
        result = self.run_review("criteria")

        self.assertEqual((result.returncode, result.stdout), (0, "no saved criteria in .claude/review-criteria/\n"))

    def test_draft_check_passes_without_approval_and_a_saved_check_refuses_it(self):
        draft = self.top / "draft.md"
        draft.write_text(LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""))

        as_draft = self.run_review("criteria", str(draft), "--draft")
        as_saved = self.run_review("criteria", str(draft))

        self.assertEqual((as_draft.returncode, as_draft.stdout),
                         (0, "criteria ok: level design, not approved, 1 criterion\n"))
        self.assertEqual((as_saved.returncode, as_saved.stderr),
                         (2, f"error: {draft} is not valid criteria:\nheader Approved: missing\n"))


if __name__ == "__main__":
    unittest.main()
