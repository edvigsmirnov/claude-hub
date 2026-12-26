"""Tests for review_tool/patches.py: python3 -m unittest discover -s tests"""
import json
import unittest
from pathlib import Path

from review_case import OtherWorkScriptTest, RepositoryTestCase, load_steps, write_steps


class PatchesTest(RepositoryTestCase):
    def test_patch_save_resets_worktree_and_apply_changes_user_tree(self):
        work, _state = self.init_review()
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.write("src/fix helper.py", "HELP = 1\n", folder=worktree)
        output = self.review("patch", "save", "B1")
        self.assertIn("src/app.py", output)
        self.assertIn("src/fix helper.py", output)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((worktree / "src/fix helper.py").exists())

        staged_before = self.capture_user_state()[1]
        self.assertIn("applied: B1", self.review("apply", "B1"))
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")
        self.assertEqual((self.repo / "src/fix helper.py").read_text(), "HELP = 1\n")
        self.assertEqual((self.repo / "README.md").read_text(), "# App\n\nUsage.\n")
        self.assertEqual(self.capture_user_state()[1], staged_before)
        self.assertEqual(json.loads((work / "state.json").read_text())["applied"], ["B1"])
        self.review("worktree", "remove")

    def test_apply_keeps_finding_order_and_reports_failures(self):
        self.init_review()
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/new mod.py", "RENAMED = 1\n", folder=worktree)
        self.review("patch", "save", "N1")
        self.write("src/app.py", "def run():\n    return 4\n", folder=worktree)
        self.review("patch", "save", "B10")
        self.write("README.md", "# App\n\nUsage.\nMore.\n", folder=worktree)
        self.review("patch", "save", "T1")
        self.write("src/extra file.py", "EXTRA = 3\n", folder=worktree)
        self.review("patch", "save", "B2")
        self.review("worktree", "remove")

        self.write("src/app.py", "def run():\n    return 99\n")
        output = self.review("apply", "all", expect=1)
        self.assertIn("applied: T1 B2 N1", output)
        self.assertIn("failed: B10:", output)
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 99\n")
        self.assertEqual((self.repo / "src/new mod.py").read_text(), "RENAMED = 1\n")
        self.assertEqual((self.repo / "src/extra file.py").read_text(), "EXTRA = 3\n")

    def test_bad_finding_id_is_rejected(self):
        self.init_review()
        for finding_id in ("Z1", "LDXY1", "B", "b1"):
            with self.subTest(finding_id=finding_id):
                error = self.read_review_error("apply", finding_id)

                self.assertEqual(error, f"error: bad finding id {finding_id}; expected an area letter of "
                                        "TABREXPKFUDSVLQCN or a field's two or three letters, and a number\n")

    def test_patches_list_in_area_order_then_field_order(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"fields": ["level design", "economy"]}))
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        for finding_id in ["ZZ1", "EC1", "LD1", "Q1", "L1", "B1", "T2"]:
            self.write(f"src/fix_{finding_id.lower()}.py", "FIXED = True\n", folder=worktree)
            self.review("patch", "save", finding_id)
        self.review("worktree", "remove")

        status = self.review("status")

        self.assertIn("patches: T2, B1, L1, Q1, LD1, EC1, ZZ1; applied: none\n", status)

    def test_apply_takes_field_findings_in_the_order_of_the_fields(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"fields": ["level design", "economy"]}))
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/app.py", "def run():\n    return 10\n", folder=worktree)
        self.review("patch", "save", "EC1")
        self.write("README.md", "# App\n\nUsage.\nMore.\n", folder=worktree)
        self.review("patch", "save", "LD1")
        self.review("worktree", "remove")

        output = self.review("apply", "EC1", "LD1")

        self.assertEqual(output, "applied: LD1 EC1\n")

    CALC_LINES = [f"VALUE_{number} = {number}\n" for number in range(1, 13)]

    def edit_calc_line(self, worktree, index, text):
        edited = list(self.CALC_LINES)
        edited[index] = text
        self.write("src/calc.py", "".join(edited), folder=worktree)

    def save_calc_fixes(self, first_line, second_line):
        """Saves B1 and B2, each replacing one line of a 12-line file in the worktree; B2 is saved by hand when it
        conflicts with B1, as patch save refuses it."""
        self.write("src/calc.py", "".join(self.CALC_LINES))
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.edit_calc_line(worktree, *first_line)
        self.review("patch", "save", "B1")
        self.edit_calc_line(worktree, *second_line)
        if abs(first_line[0] - second_line[0]) <= 1:
            (work / "fixes" / "B2.patch").write_text(self.git(worktree, "diff") + "\n")
            self.git(worktree, "checkout", "--", "src/calc.py")
        else:
            self.review("patch", "save", "B2")
        return list(self.CALC_LINES)

    def test_patch_save_refuses_while_a_part_is_not_marked_and_keeps_the_fix(self):
        self.write("src/calc.py", "".join(self.CALC_LINES))
        work = self.write_one_group_review()
        worktree = self.create_worktree()
        self.edit_calc_line(worktree, 4, "VALUE_5 = 50\n")
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("patch", "save", "B1")

        self.assertIn("patch save comes after group-1; save the findings and mark the parts that were read", error)
        self.assertEqual((worktree / "src/calc.py").read_text().splitlines()[4], "VALUE_5 = 50")

        write_steps(work, ["triage", "baseline", "group-1"])
        self.review("patch", "save", "B1")
        self.assertTrue((work / "fixes" / "B1.patch").is_file())

    def test_patch_save_refuses_a_fix_that_changes_or_touches_lines_of_another_finding(self):
        cases = ((4, "line 5"), (5, "line 6"))
        for index, lines in cases:
            with self.subTest(index=index):
                self.write("src/calc.py", "".join(self.CALC_LINES))
                work, _state = self.init_review()
                worktree = self.create_worktree()
                self.edit_calc_line(worktree, 4, "VALUE_5 = 50\n")
                self.review("patch", "save", "B1")
                self.edit_calc_line(worktree, index, "VALUE = 500\n")

                error = self.read_review_error("patch", "save", "B2")

                self.assertIn(f"not saved: fixes/B2.patch and fixes/B1.patch both change src/calc.py ({lines} of the "
                              "baseline), so they conflict when applied one after the other", error)
                self.assertIn("run patch save B1 (it replaces that patch), and set the solution patch of B2 to "
                              "fixes/B1.patch", error)
                self.assertFalse((work / "fixes" / "B2.patch").exists())
                self.assertEqual((worktree / "src/calc.py").read_text().splitlines()[index], "VALUE = 500")

    def test_patch_save_takes_separate_fixes_of_a_file_with_a_form_feed(self):
        self.write("src/page.py", "ONE = 1\n\f\nTHREE = 3\nFOUR = 4\nFIVE = 5\nSIX = 6\n")
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("src/page.py", "ONE = 1\n\f\nTHREE = 30\nFOUR = 4\nFIVE = 5\nSIX = 6\n", folder=worktree)
        self.review("patch", "save", "B1")
        self.write("src/page.py", "ONE = 1\n\f\nTHREE = 3\nFOUR = 4\nFIVE = 50\nSIX = 6\n", folder=worktree)

        self.review("patch", "save", "B2")

        self.assertEqual(sorted(path.name for path in (work / "fixes").iterdir()), ["B1.patch", "B2.patch"])

    def test_mark_fixes_refuses_patches_saved_by_hand_that_change_the_same_line(self):
        work = self.write_marked_review({"areas": ["correctness"]}, ["triage", "baseline", "group-1", "group-2",
                                                                     "seams"])
        (work / "fixes").mkdir()
        for finding_id, value in (("B1", "50"), ("B2", "500")):
            (work / "fixes" / f"{finding_id}.patch").write_text(
                "diff --git a/src/calc.py b/src/calc.py\n--- a/src/calc.py\n+++ b/src/calc.py\n"
                f"@@ -5 +5 @@\n-VALUE_5 = 5\n+VALUE_5 = {value}\n")

        error = self.read_review_error("mark", "fixes")

        self.assertIn("saved patches conflict when applied one after the other: fixes/B2.patch and fixes/B1.patch "
                      "both change src/calc.py (line 5 of the baseline)", error)
        self.assertNotIn("fixes", load_steps(work))

    def test_patch_save_refuses_a_second_change_of_a_binary_file(self):
        (self.repo / "src/icon.bin").write_bytes(b"\0first")
        work, _state = self.init_review()
        worktree = self.create_worktree()
        (worktree / "src/icon.bin").write_bytes(b"\0second")
        self.review("patch", "save", "B1")
        (worktree / "src/icon.bin").write_bytes(b"\0third")

        error = self.read_review_error("patch", "save", "B2")

        self.assertIn("fixes/B2.patch and fixes/B1.patch both change src/icon.bin (the whole file of the baseline)",
                      error)
        self.assertFalse((work / "fixes" / "B2.patch").exists())

    def test_apply_takes_a_finding_whose_solution_names_another_findings_patch(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.review("patch", "save", "B1")
        findings = [{"id": finding_id, "solutions": [{"patch": "fixes/B1.patch"}]} for finding_id in ("B1", "B2")]
        (work / "review.json").write_text(json.dumps({"sections": {"correctness": {"findings": findings}}}))

        first = self.review("apply", "all")
        second = self.review("apply", "B2")

        self.assertEqual(first.splitlines(), ["applied: B1 B2"])
        self.assertEqual(second.splitlines(), ["applied: none", "already applied: B2"])
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")

    def test_apply_merges_fix_whose_context_earlier_fix_changed(self):
        lines = self.save_calc_fixes((4, "VALUE_5 = 50\n"), (7, "VALUE_8 = 80\n"))

        output = self.review("apply", "all")

        expected = list(lines)
        expected[4], expected[7] = "VALUE_5 = 50\n", "VALUE_8 = 80\n"
        self.assertEqual(output.splitlines()[0], "applied: B1 B2")
        self.assertEqual((self.repo / "src/calc.py").read_text(), "".join(expected))

    def test_apply_reports_conflicting_fix_and_keeps_earlier_fix(self):
        # Fixes of the same line and of the next line both conflict, which is why patch save refuses both.
        for second_index in (4, 5):
            with self.subTest(second_index=second_index):
                lines = self.save_calc_fixes((4, "VALUE_5 = 50\n"), (second_index, "VALUE = 500\n"))
                staged_before = self.capture_user_state()[1]

                output = self.review("apply", "all", expect=1)

                expected = list(lines)
                expected[4] = "VALUE_5 = 50\n"
                self.assertEqual(output.splitlines(), [
                    "applied: B1", "failed: B2: conflicts with an earlier fix; apply by hand",
                ])
                self.assertEqual((self.repo / "src/calc.py").read_text(), "".join(expected))
                self.assertEqual(self.capture_user_state()[1], staged_before)

    def test_apply_rerun_skips_applied_fix(self):
        self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.review("patch", "save", "B1")
        self.review("apply", "all")

        output = self.review("apply", "all")

        self.assertEqual(output.splitlines(), ["applied: none", "already applied: B1"])
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")

    def save_merge_request_fix(self):
        self.git(self.repo, "stash", "--quiet", "--include-untracked")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.init_review("--mr", "7")
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.review("patch", "save", "B1")
        self.review("worktree", "remove")

    def test_apply_in_merge_request_review_refuses_other_checkout(self):
        self.save_merge_request_fix()
        self.git(self.repo, "checkout", "--quiet", "main")

        error = self.read_review_error("apply", "all")

        self.assertIn(f"apply needs the merge request head {self.feature_head[:7]} checked out", error)
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 1\n")

    def test_apply_in_merge_request_review_applies_on_request_head(self):
        self.save_merge_request_fix()
        self.git(self.repo, "checkout", "--quiet", "--detach", self.feature_head)

        output = self.review("apply", "all")

        self.assertIn("applied: B1", output)
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")


class OtherWorkFixTest(OtherWorkScriptTest):
    def run_ok(self, *args, cwd=None):
        result = self.run_review(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stdout}{result.stderr}")
        return result.stdout

    def create_place(self, prefix, cwd=None):
        """Runs worktree create and returns the path of the worktree or copy it prints after the prefix."""
        lines = [line for line in self.run_ok("worktree", "create", cwd=cwd).splitlines() if line.startswith(prefix)]
        self.assertEqual(len(lines), 1, lines)
        return Path(lines[0].removeprefix(prefix).split(" (")[0])

    def make_plain_folder(self):
        folder = self.top / "plain folder"
        self.write(folder, "notes.md", "# Notes\n\nForty units.\n")
        return folder

    def test_git_fix_is_saved_as_patch_and_applied_on_request(self):
        self.init_work()
        worktree = self.create_place("worktree: ")
        (worktree / "data/level 1.json").write_text('{"units": 40}\n')

        saved = self.run_ok("patch", "save", "E1")
        applied = self.run_ok("apply", "E1")

        self.assertIn("E1.patch", saved)
        self.assertEqual((worktree / "data/level 1.json").read_text(), '{"units": 46}\n')
        self.assertEqual(applied, "applied: E1\n")
        self.assertEqual((self.repo / "data/level 1.json").read_text(), '{"units": 40}\n')

    def test_applied_patch_is_not_applied_twice(self):
        self.init_work()
        worktree = self.create_place("worktree: ")
        (worktree / "data/level 1.json").write_text('{"units": 40}\n')
        self.run_ok("patch", "save", "E1")
        self.run_ok("apply", "E1")

        result = self.run_ok("apply", "all")

        self.assertEqual(result, "applied: none\nalready applied: E1\n")

    def test_bad_finding_id_is_refused(self):
        self.init_work()

        result = self.run_review("patch", "save", "e1")

        self.assertEqual(
            (result.returncode, result.stderr),
            (2, "error: bad finding id e1; expected an area letter of TABREXPKFUDSVLQCN or a field's two or three "
                "letters, and a number\n"),
        )

    def test_folder_fix_is_made_in_a_copy_and_applied_on_request(self):
        folder = self.make_plain_folder()
        self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)
        (copy / "notes.md").write_text("# Notes\n\nForty-six units.\n")

        self.run_ok("patch", "save", "C1", cwd=folder)
        applied = self.run_ok("apply", "C1", cwd=folder)

        self.assertEqual((copy / "notes.md").read_text(), "# Notes\n\nForty units.\n")
        self.assertEqual(applied, "applied: C1\n")
        self.assertEqual((folder / "notes.md").read_text(), "# Notes\n\nForty-six units.\n")

    def test_folder_patch_applied_before_is_not_applied_twice(self):
        folder = self.make_plain_folder()
        self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)
        (copy / "notes.md").write_text("# Notes\n\nForty-six units.\n")
        self.run_ok("patch", "save", "C1", cwd=folder)
        self.run_ok("apply", "C1", cwd=folder)

        result = self.run_ok("apply", "all", cwd=folder)

        self.assertEqual(result, "applied: none\nalready applied: C1\n")
        self.assertEqual((folder / "notes.md").read_text(), "# Notes\n\nForty-six units.\n")

    def test_git_only_worktree_options_are_refused_in_a_plain_folder(self):
        folder = self.make_plain_folder()
        work, _state = self.init_work(cwd=folder)
        link_or_base_error = ("error: worktree link and --base need a git repository; outside git, worktree create "
                              "makes a folder copy\n")
        sparse_error = "error: --sparse needs a git repository; outside git the folder copy holds the whole folder\n"
        cases = [("link", ["worktree", "link", "notes.md"], link_or_base_error),
                 ("base", ["worktree", "create", "--base"], link_or_base_error),
                 ("sparse", ["worktree", "create", "--sparse"], sparse_error)]
        for name, args, error in cases:
            with self.subTest(name):
                result = self.run_review(*args, cwd=folder)

                self.assertEqual((result.returncode, result.stderr), (2, error))
                self.assertEqual(json.loads((work / "state.json").read_text())["copy"], None)

    def test_finish_refuses_unsaved_copy_edits(self):
        folder = self.make_plain_folder()
        self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)
        (copy / "notes.md").write_text("changed\n")

        result = self.run_review("finish", cwd=folder)

        self.assertEqual(
            (result.returncode, result.stderr),
            (2, "error: the folder copy has unsaved edits; patch save or worktree reset first\n"),
        )

    def test_finish_archives_the_review_and_removes_its_copies(self):
        folder = self.make_plain_folder()
        work, _state = self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)

        result = self.run_ok("finish", cwd=folder)

        self.assertEqual(result, f"archived: {work.parent / '_done' / work.name} (in-progress)\n")
        self.assertEqual((copy.exists(), copy.with_name(copy.name + "-baseline").exists()), (False, False))


if __name__ == "__main__":
    unittest.main()
