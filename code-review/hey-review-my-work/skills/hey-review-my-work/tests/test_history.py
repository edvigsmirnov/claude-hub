"""Tests for review_tool/listings/history.py: python3 -m unittest discover -s tests"""
import json
import re
import subprocess
import unittest

from review_case import RepositoryTestCase, write_steps


class HistoryListingTest(RepositoryTestCase):
    def commit_together(self, paths, times, extra_paths=()):
        for _number in range(times):
            self.revision = getattr(self, "revision", 0) + 1
            for path in [*paths, *extra_paths]:
                self.write(path, f"REVISION = {self.revision}\n")
            self.commit(f"revision {self.revision}")

    def build_co_change_history(self):
        self.commit_together(["src/a.py", "src/b.py"], 5)
        self.commit_together(["src/a.py", "src/c.py"], 2)
        self.commit_together(["src/a.py"], 2)
        self.commit_together(["src/a.py", "src/d.py"], 5)
        self.commit_together(["src/d.py"], 30)
        self.commit_together(["src/a.py", "src/e.py"], 2)
        self.commit_together(["src/a.py"], 2)
        self.commit_together(["src/a.py", "src/e.py"], 1, extra_paths=[f"bulk/f{number}.txt" for number in range(30)])

    def commit_filler(self, count):
        """Adds count commits that each change only filler.txt, through one git fast-import run."""
        branch = self.git(self.repo, "symbolic-ref", "HEAD")
        head = self.git(self.repo, "rev-parse", "HEAD")
        stream = []
        for number in range(count):
            content = f"FILLER = {number}\n"
            parent = f"from {head}\n" if number == 0 else ""
            stream.append(
                f"commit {branch}\ncommitter Test <test@example.com> now\ndata 6\nfiller\n{parent}"
                f"M 100644 inline filler.txt\ndata {len(content)}\n{content}\n"
            )
        result = subprocess.run(
            ["git", "-C", str(self.repo), "fast-import", "--quiet", "--date-format=now"], input="".join(stream),
            capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.git(self.repo, "reset", "--quiet", "--hard")

    def test_co_change_threshold_is_three_shared_commits_in_history_under_200_commits(self):
        self.commit_together(["src/a.py", "src/b.py"], 3)
        self.commit_together(["src/a.py"], 3)
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 1 for 1 of 1 files; 8 of 8 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
            "  src/a.py -> src/b.py  shared 3, degree 67 %  untouched",
        ])

    def test_co_change_threshold_is_five_shared_commits_from_200_commits_on(self):
        self.commit_together(["src/a.py", "src/b.py"], 3)
        self.commit_together(["src/a.py"], 3)
        self.commit_filler(250)
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 0 for 0 of 1 files; 258 of 258 commits since 2 years ago used; shared 5 or more",
        ])

    def test_co_change_lists_partners_above_thresholds_with_touched_mark(self):
        self.build_co_change_history()
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 1 for 1 of 1 files; 50 of 51 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
            "  src/a.py -> src/b.py  shared 5, degree 43 %  untouched",
        ])

        self.write("src/b.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 2 for 2 of 2 files; 50 of 51 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
            "  src/a.py -> src/b.py  shared 5, degree 43 %  touched",
            "  src/b.py -> src/a.py  shared 5, degree 43 %  touched",
        ])

    def test_co_change_leaves_out_partners_deleted_before_the_base(self):
        self.build_co_change_history()
        self.git(self.repo, "rm", "--quiet", "src/b.py")
        self.commit("drop b")
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 0 for 0 of 1 files; 51 of 52 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
        ])

    def test_co_change_in_merge_request_mode_marks_pushed_changes_only(self):
        self.build_co_change_history()
        self.git(self.repo, "push", "--quiet", "--force", "origin", "feature:main")
        self.write("src/a.py", "CHANGED = 1\n")
        self.git(self.repo, "commit", "--quiet", "-m", "change a", "--", "src/a.py")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("src/b.py", "CHANGED = 1\n")
        self.init_review("--mr", "7")

        self.assertEqual(self.review("co-change").splitlines()[1:], [
            "  src/a.py -> src/b.py  shared 5, degree 43 %  untouched",
        ])

    def test_co_change_in_whole_review_lists_partners_without_mark(self):
        self.build_co_change_history()
        self.init_review("--whole")

        output = self.review("co-change").splitlines()

        self.assertIn("  src/a.py -> src/b.py  shared 5, degree 43 %", output)
        self.assertIn("  src/b.py -> src/a.py  shared 5, degree 43 %", output)
        self.assertEqual(len(output), 3)

    def finish_read_review(self, *arguments, created="2026-01-01T00:00:00"):
        """Finishes a review started at the created time whose one group was read; returns its archive folder."""
        work, state = self.init_review(*arguments)
        groups = [{"name": "all", "files": [entry["path"] for entry in state["files"]]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))
        write_steps(work, ["triage", "baseline", "group-1"])
        state_path = work / "state.json"
        state_path.write_text(json.dumps({**json.loads(state_path.read_text()), "created": created}))
        self.review("finish")
        archive = work.parent / "_done" / work.name
        self.assertTrue(archive.is_dir(), "finish archived no review")
        return archive

    def test_later_fixes_lists_commits_after_the_review_that_covered_the_file(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: return the right number")
        self.write("src/later.py", "LATER = 1\n")
        self.commit("fix a crash in the new file")
        self.write("src/app.py", "def run():\n    return 4\n")
        self.write("tests/test_app.py", "from app import run  # noqa\n")
        self.commit("feat: return more")
        self.init_review("--whole")

        output = re.sub(r"[0-9a-f]{7}  \d{4}-\d\d-\d\d", "ID", self.review("later-fixes"))

        self.assertEqual(output.splitlines(), [
            "later fixes: 1 fixes and 1 other commits changed files after the review that covered them "
            "(6 of 7 files covered)",
            "fixes:",
            "  ID  fix: return the right number  src/app.py",
            "other commits:",
            "  ID  feat: return more  src/app.py (+1 more)",
        ])

    def test_later_fixes_counts_from_the_newest_review_of_each_file(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: the first miss")
        self.finish_read_review("--whole", "--path", "src/app.py", created="2026-01-02T00:00:00")
        self.write("src/app.py", "def run():\n    return 4\n")
        self.commit("fix: the second miss")
        self.init_review("--whole")

        output = self.review("later-fixes")

        self.assertIn("fix: the second miss", output)
        self.assertNotIn("fix: the first miss", output)

    def test_later_fixes_without_an_archived_review_says_not_checked(self):
        self.init_review("--whole")

        self.assertEqual(self.review("later-fixes"),
                         "later fixes: not checked, no archived review covered these files\n")

    def test_later_fixes_names_files_whose_review_commit_is_gone(self):
        self.commit("start")
        state_path = self.finish_read_review("--whole") / "state.json"
        state = json.loads(state_path.read_text())
        state_path.write_text(json.dumps({**state, "head": "0123456789" * 4}))
        self.init_review("--whole")

        self.assertEqual(self.review("later-fixes").splitlines()[1:], [
            "not checked: 6 files, whose review started from a commit this repository no longer has",
        ])

    def test_later_fixes_skips_a_review_that_read_no_file(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: return the right number")
        self.init_review("--whole")
        self.init_review("--whole")

        self.assertIn("  fix: return the right number  src/app.py", self.review("later-fixes"))

    def test_later_fixes_follows_a_file_renamed_after_the_fix(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: return the right number")
        for old, new in (("src/app.py", "src/main.py"), ("src/main.py", "src/start.py")):
            self.git(self.repo, "mv", old, new)
            self.commit(f"misc: move {old}")
        self.init_review("--whole")

        self.assertIn("  fix: return the right number  src/start.py", self.review("later-fixes"))

    def test_later_fixes_leaves_out_reviewed_commits_a_rebase_copied(self):
        self.commit("start")
        self.git(self.repo, "checkout", "--quiet", "-b", "reviewed")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: the reviewed change")
        self.finish_read_review("--whole")
        self.git(self.repo, "checkout", "--quiet", "-b", "moved", "HEAD~1")
        self.write("src/other.py", "OTHER = 1\n")
        self.commit("feat: other")
        self.git(self.repo, "cherry-pick", "reviewed")
        self.write("src/app.py", "def run():\n    return 4\n")
        self.commit("fix: the later change")
        self.init_review("--whole")

        output = self.review("later-fixes")

        self.assertIn("fix: the later change", output)
        self.assertNotIn("fix: the reviewed change", output)


if __name__ == "__main__":
    unittest.main()
