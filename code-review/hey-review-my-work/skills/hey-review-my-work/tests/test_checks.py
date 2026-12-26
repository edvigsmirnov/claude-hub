"""Tests for review_tool/checks.py: python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import time
import unittest

from review_case import SCRIPT, RepositoryTestCase, write_steps


class ChecksTest(RepositoryTestCase):
    def test_tree_key_follows_working_state(self):
        before = self.capture_user_state()
        first = self.review("tree-key").strip()
        self.assertEqual(self.review("tree-key").strip(), first)
        self.write("debug.log", "still ignored\n")
        self.assertEqual(self.review("tree-key").strip(), first)
        self.write("src/extra file.py", "EXTRA = 2\n")
        self.assertNotEqual(self.review("tree-key").strip(), first)
        self.assertEqual(self.capture_user_state()[1], before[1])

    def test_status_and_check_reuse(self):
        work, _state = self.init_review()
        write_steps(work, ["triage"])
        self.review("mark", "baseline")
        self.review("artifact", "slug-1", "v1")
        self.review("check", "record", "make test", "3 passed")
        review = {"sections": {
            "correctness": {"findings": [{"id": "B1", "severity": "blocker"},
                                  {"id": "B2", "severity": "nit", "status": "fixed"}]},
        }}
        (work / "review.json").write_text(json.dumps(review))
        status = self.review("status")
        self.assertIn("steps done: triage, baseline", status)
        self.assertIn("findings: 2 (fixed 1, open 1; blocker 1, nit 1)", status)
        self.assertIn("artifact: slug-1 version v1", status)
        self.assertIn("code since init: unchanged", status)
        self.assertIn("make test  ->  3 passed", self.review("check", "list"))

        self.write("src/extra file.py", "EXTRA = 5\n")
        self.assertIn("no recorded checks", self.review("check", "list"))
        self.assertIn("code since init: changed", self.review("status"))

    def test_check_list_reuses_result_recorded_by_archived_review(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.init_review()

        output = self.review("check", "list")

        self.assertIn("pytest  ->  3 passed", output)

    def test_check_record_from_log_refuses_older_log(self):
        self.init_review()
        log = self.top / "round log.txt"
        log.write_text("build ok\n")
        now = time.time()
        os.utime(log, (now + 60, now + 60))
        self.review("check", "record", "npm run build", "ok", "--log", str(log))
        self.assertIn(f"npm run build  ->  ok  (from {log.resolve()})", self.review("check", "list"))

        os.utime(self.repo / "src/extra file.py", (now + 120, now + 120))
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "check", "record", "npm test", "ok", "--log", str(log)],
            cwd=self.repo, capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("1 file(s) changed after the log: src/extra file.py", result.stderr)

    def test_check_list_keeps_results_after_docs_images_and_task_edits(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.write("README.md", "# App\n\nRewritten usage.\n")
        self.write("docs/images/shot.png", "not really a picture\n")
        self.write(".claude/tasks/sample/NOTES.md", "# Notes\n")
        self.assertIn("pytest  ->  3 passed", self.review("check", "list"))

    def test_check_list_drops_results_after_source_edit(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.assertEqual(self.review("check", "list"), "no recorded checks for the current code\n")

    def test_check_list_drops_results_after_document_edit_in_a_test_fixture_folder(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.write("tests/fixtures/expected.md", "# Expected output\n")
        self.assertEqual(self.review("check", "list"), "no recorded checks for the current code\n")

    def test_check_list_matches_record_without_check_key_by_whole_tree(self):
        work, _state = self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        state = json.loads((work / "state.json").read_text())
        self.assertEqual(len(state["checks"]), 1, "check record wrote no check")
        del state["checks"][0]["check_key"]
        (work / "state.json").write_text(json.dumps(state))
        self.assertIn("pytest  ->  3 passed", self.review("check", "list"))
        self.write("README.md", "# App\n\nRewritten usage.\n")
        self.assertEqual(self.review("check", "list"), "no recorded checks for the current code\n")

    def test_check_record_from_log_accepts_newer_docs(self):
        self.init_review()
        log = self.top / "round log.txt"
        log.write_text("build ok\n")
        now = time.time()
        os.utime(log, (now + 60, now + 60))
        os.utime(self.repo / "README.md", (now + 120, now + 120))
        self.review("check", "record", "npm run build", "ok", "--log", str(log))
        self.assertIn(f"npm run build  ->  ok  (from {log.resolve()})", self.review("check", "list"))

    def test_folder_review_keeps_checks_after_docs_edit(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)
        self.write("notes.md", "# Notes\n", folder=folder)
        self.init_review(cwd=folder)
        self.review("check", "record", "pytest", "1 passed", cwd=folder)
        self.write("notes.md", "# Notes, longer\n", folder=folder)
        self.assertIn("pytest  ->  1 passed", self.review("check", "list", cwd=folder))

    def test_saved_criteria_do_not_count_as_a_change_since_init(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)
        for name, cwd in (("git", None), ("folder", folder)):
            with self.subTest(name):
                self.init_review(cwd=cwd)
                self.write(".claude/review-criteria/economy.md", "Field: economy\n", folder=cwd)

                status = self.review("status", cwd=cwd)

                self.assertIn("code since init: unchanged", status)

    def test_folder_review_keys_checks_by_content(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)
        self.init_review(cwd=folder)
        self.review("check", "record", "pytest", "1 passed", cwd=folder)
        self.assertIn("pytest  ->  1 passed", self.review("check", "list", cwd=folder))
        self.assertIn("code since init: unchanged", self.review("status", cwd=folder))

        self.write("a.py", "A = 2\n", folder=folder)
        self.assertIn("no recorded checks", self.review("check", "list", cwd=folder))
        self.assertIn("code since init: changed", self.review("status", cwd=folder))

    def test_checks_are_shared_between_checkouts_with_the_same_content(self):
        linked = self.add_linked_checkout()
        main_work, _state = self.init_review("--base", "main")
        self.review("check", "record", "make test", "3 passed")
        self.init_review("--base", "main", cwd=linked)

        output = self.review("check", "list", cwd=linked)

        self.assertIn("make test  ->  3 passed", output)
        self.assertIn(f"work dir: {main_work}", self.review("status"))

    def test_parallel_check_records_are_all_kept(self):
        self.init_review()
        processes = [
            subprocess.Popen([sys.executable, str(SCRIPT), "check", "record", f"check {number}", "pass"],
                             cwd=self.repo, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for number in range(20)
        ]
        results = [(process.wait(timeout=60), process.communicate()[1]) for process in processes]

        self.assertEqual(results, [(0, "")] * 20)
        listed = self.review("check", "list").splitlines()
        self.assertEqual(sorted(line.split("  ")[1] for line in listed), sorted(f"check {n}" for n in range(20)))


if __name__ == "__main__":
    unittest.main()
