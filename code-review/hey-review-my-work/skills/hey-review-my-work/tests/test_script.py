"""Tests for how review.py starts and what must not change its output: python3 -m unittest discover -s tests"""
import subprocess
import sys
import unittest
from pathlib import Path

from review_case import SCRIPT, RepositoryTestCase


class ScriptEntryTest(RepositoryTestCase):
    def test_script_runs_in_isolated_mode(self):
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "--help"], cwd=self.repo, capture_output=True,
                                text=True, check=False)

        self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_user_output_settings_change_no_listing_or_patch(self):
        self.commit_files({
            "src/calc.py": "def compute_total(items):\n    return sum(items)\n",
            "src/report.py": "KEPT_NAME = 1\n",
        })
        changed = "import report\n\n\ndef sum_items(items):\n    return sum(items) + report.KEPT_NAME\n"
        fixed = "import report\n\n\ndef sum_items(items):\n    return sum(items)\n"
        self.write("src/calc.py", changed)
        settings = [
            ("color.ui", "always"), ("color.diff", "always"), ("color.grep", "always"),
            ("grep.lineNumber", "true"), ("grep.column", "true"),
            ("diff.external", "false"), ("diff.noprefix", "true"),
        ]
        for key, value in settings:
            with self.subTest(setting=f"{key}={value}"):
                self.git(self.repo, "config", key, value)
                try:
                    _work, state = self.init_review("--base", "HEAD")
                    self.assertEqual([entry["path"] for entry in state["files"]], ["src/calc.py"])
                    self.assertEqual(self.review("new-names").splitlines(), [
                        "new names: 2 declared on added lines, 1 new words",
                        "  sum_items  function  new word  uses 0  src/calc.py:4",
                        "  items  parameter  word in base (1 files)  src/calc.py:4",
                        "renamed: 1 names, 0 files",
                        "  compute_total -> sum_items  (1 lines)  src/calc.py:4",
                    ])
                    self.assertEqual(self.review("removed-names").splitlines(), [
                        "removed names: 1 of 2 declared on deleted lines",
                        "  compute_total  function  src/calc.py:1  renamed to sum_items",
                    ])
                    self.assertEqual(self.review("structure").splitlines()[0],
                                     "new links: 1 (1 inside one folder, not listed), in 0 folder edges")
                    worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
                    self.write("src/calc.py", fixed, folder=worktree)
                    self.review("patch", "save", "B1")
                    self.review("worktree", "remove")
                    self.assertIn("applied: B1", self.review("apply", "B1"))
                    self.assertEqual((self.repo / "src/calc.py").read_text(), fixed)
                finally:
                    self.git(self.repo, "config", "--unset", key)
                    self.write("src/calc.py", changed)

    def test_inherited_git_dir_of_other_repository_is_ignored(self):
        other = self.top / "other"
        self.git(self.top, "init", "--quiet", str(other))
        self.write("other.py", "OTHER = 1\n", folder=other)
        self.git(other, "add", "-A")
        self.git(other, "commit", "--quiet", "-m", "other")
        self.env["GIT_DIR"] = str(other / ".git")

        work, state = self.init_review()

        self.assertEqual({entry["path"] for entry in state["files"]},
                         {"src/app.py", "README.md", "src/new mod.py", "src/extra file.py", "src/old name.py"})
        self.assertTrue(str(work).startswith(str(self.repo / ".git" / "hey-review-my-work")))

    def test_damaged_state_file_stops_commands_with_message(self):
        work, _state = self.init_review()
        (work / "state.json").write_text('{"version": 1, "root": ')

        error = self.read_review_error("status")

        self.assertIn(f"state.json in {work} is damaged", error)
        self.assertNotIn("Traceback", error)


if __name__ == "__main__":
    unittest.main()
