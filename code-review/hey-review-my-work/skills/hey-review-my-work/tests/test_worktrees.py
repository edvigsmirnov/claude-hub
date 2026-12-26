"""Tests for review_tool/worktrees.py: python3 -m unittest discover -s tests"""
import shutil
import sys
import unittest
from pathlib import Path

from review_case import RepositoryTestCase


class WorktreesTest(RepositoryTestCase):
    def test_since_option_with_tree_gives_base_worktree_that_tree(self):
        recorded_tree = self.review("tree-key").strip()
        self.write("src/app.py", "def run():\n    return 3\n")
        self.init_review("--since", recorded_tree)

        base = self.read_worktree_paths(self.review("worktree", "create", "--base"))["base worktree"]

        self.assertEqual((base / "src/extra file.py").read_text(), "EXTRA = 1\n")
        self.assertEqual((base / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.review("worktree", "remove")

    def test_worktree_matches_working_state(self):
        self.init_review()
        output = self.review("worktree", "create")
        worktree = Path(output.split("worktree: ", 1)[1].strip())
        self.assertEqual(worktree.parent, self.top / "home/.cache/hey-review-my-work/worktrees")
        self.assertEqual((worktree / "src/extra file.py").read_text(), "EXTRA = 1\n")
        self.assertEqual((worktree / "README.md").read_text(), "# App\n\nUsage.\n")
        self.assertTrue((worktree / "src/new mod.py").is_file())
        self.assertFalse((worktree / "src/old name.py").exists())
        self.assertFalse((worktree / "debug.log").exists())
        self.assertIn("(exists)", self.review("worktree", "create"))

        self.write("src/app.py", "broken\n", folder=worktree)
        self.write("probe output.txt", "scratch\n", folder=worktree)
        self.review("worktree", "reset")
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((worktree / "probe output.txt").exists())

        self.review("worktree", "remove")
        self.assertFalse(worktree.exists())
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)

    def read_worktree_paths(self, output):
        paths = {}
        for line in output.splitlines():
            label, path = line.split(": ", 1)
            paths[label] = Path(path.removesuffix(" (exists)"))
        return paths

    def test_base_worktree_holds_base_commit_and_is_removed_with_snapshot(self):
        _work, state = self.init_review()
        paths = self.read_worktree_paths(self.review("worktree", "create", "--base"))
        snapshot, base = paths["worktree"], paths["base worktree"]
        for relative in ("src/app.py", "src/old name.py", "README.md"):
            expected = self.git(self.repo, "show", f"{self.base}:{relative}") + "\n"
            self.assertEqual((base / relative).read_text(), expected)
        self.assertFalse((base / "src/extra file.py").exists())
        self.assertEqual((snapshot / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertEqual(self.git(base, "rev-parse", "HEAD"), state["base"])
        self.assertIn(f"base worktree: {base}", self.review("status"))
        self.assertEqual(self.read_worktree_paths(self.review("worktree", "create", "--base")), paths)

        self.assertEqual(self.review("worktree", "remove").strip(), "worktree removed, base worktree removed")
        self.assertFalse(snapshot.exists())
        self.assertFalse(base.exists())
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)

    def test_base_worktree_added_beside_existing_snapshot_in_merge_request_mode(self):
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.init_review("--mr", "7")
        snapshot = self.read_worktree_paths(self.review("worktree", "create"))["worktree"]
        paths = self.read_worktree_paths(self.review("worktree", "create", "--base"))
        self.assertEqual(paths["worktree"], snapshot)
        self.assertEqual((paths["base worktree"] / "src/app.py").read_text(), "def run():\n    return 1\n")
        self.review("worktree", "remove")
        self.assertFalse(paths["base worktree"].exists())

    def test_base_worktree_refused_for_whole_review_and_other_actions(self):
        self.init_review("--whole")
        self.assertIn("a whole review has no base", self.read_review_error("worktree", "create", "--base"))
        self.assertIn("--base goes with worktree create only", self.read_review_error("worktree", "reset", "--base"))
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)

    def test_linked_helper_stays_out_of_patches_and_survives_reset(self):
        self.write(".gitignore", "*.log\nnode_modules/\n")
        self.write("node_modules/lib/index.js", "module.exports = 1;\n")
        work, _state = self.init_review()
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.review("worktree", "link", "node_modules", "missing", expect=2)
        self.assertIn("left out of patches: node_modules", self.review("worktree", "link", "node_modules"))
        self.assertTrue((worktree / "node_modules").is_symlink())
        self.review("worktree", "link", "../outside", expect=2)

        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        output = self.review("patch", "save", "B1")
        self.assertNotIn("node_modules", output)
        self.assertNotIn("node_modules", (work / "fixes" / "B1.patch").read_text())
        self.assertEqual((worktree / "node_modules/lib/index.js").read_text(), "module.exports = 1;\n")

        self.review("worktree", "remove")
        self.assertEqual((self.repo / "node_modules/lib/index.js").read_text(), "module.exports = 1;\n")

    def test_linked_helpers_reach_the_base_worktree_before_and_after_it_exists(self):
        self.write(".gitignore", "node_modules/\n.venv/\n")
        self.write("node_modules/lib/index.js", "module.exports = 1;\n")
        self.write(".venv/bin/tool", "run\n")
        self.init_review()
        self.review("worktree", "create")
        self.review("worktree", "link", "node_modules")
        base = self.read_worktree_paths(self.review("worktree", "create", "--base"))["base worktree"]
        self.assertTrue((base / "node_modules").is_symlink())
        self.assertIn("also in the base worktree", self.review("worktree", "link", ".venv"))
        self.assertEqual((base / ".venv/bin/tool").read_text(), "run\n")

        self.review("worktree", "remove")
        self.assertEqual((self.repo / "node_modules/lib/index.js").read_text(), "module.exports = 1;\n")
        self.assertEqual((self.repo / ".venv/bin/tool").read_text(), "run\n")

    def list_worktree_files(self, worktree):
        return sorted(path.relative_to(worktree).as_posix() for path in worktree.rglob("*")
                      if path.is_file() and ".git" not in path.relative_to(worktree).parts)

    def test_sparse_worktree_checks_out_the_review_files_and_the_paths_given(self):
        self.init_review("--path", "src/app.py")

        output = self.review("worktree", "create", "--sparse", ".gitignore")

        worktree = Path(output.splitlines()[0].removeprefix("worktree: "))
        self.assertEqual(output.splitlines()[1:], [
            "sparse: 2 paths checked out; worktree create --sparse <path> adds more",
            "git set extensions.worktreeConfig in the repository's .git/config, which keeps the sparse setting to "
            "the worktree; the checkout itself stays whole",
        ])
        self.assertEqual(self.list_worktree_files(worktree), [".gitignore", "src/app.py"])
        self.assertIn("README.md", self.list_worktree_files(self.repo))

    def test_sparse_paths_count_after_and_before_the_option(self):
        self.init_review("--base", self.base, "--path", "src/app.py")
        for arguments in (("--sparse", "README.md", "--base"), ("README.md", "--sparse")):
            with self.subTest(arguments):
                output = self.review("worktree", "create", *arguments)
                worktree = Path(output.splitlines()[0].removeprefix("worktree: "))
                self.assertEqual(self.list_worktree_files(worktree), ["README.md", "src/app.py"])
                self.review("worktree", "remove")

    def test_sparse_without_paths_is_refused_for_other_actions(self):
        self.init_review()
        self.assertIn("--sparse goes with worktree create only",
                      self.read_review_error("worktree", "reset", "--sparse"))

    def test_worktree_create_refuses_paths_without_sparse(self):
        self.init_review()
        self.assertIn("worktree create takes paths only with --sparse",
                      self.read_review_error("worktree", "create", "README.md"))

    def test_sparse_worktree_adds_paths_when_created_again(self):
        self.init_review("--path", "src/app.py")
        worktree = Path(self.review("worktree", "create", "--sparse").splitlines()[0].removeprefix("worktree: "))

        self.review("worktree", "create", "--sparse", "README.md")

        self.assertEqual(self.list_worktree_files(worktree), ["README.md", "src/app.py"])

    def test_sparse_worktree_saves_a_fix_without_the_files_it_left_out(self):
        self.init_review("--path", "src/app.py")
        worktree = Path(self.review("worktree", "create", "--sparse").splitlines()[0].removeprefix("worktree: "))
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.write("src/fix helper.py", "HELP = 1\n", folder=worktree)

        output = self.review("patch", "save", "B1")

        self.assertEqual(output.splitlines()[0].split(": ", 1)[1], "src/app.py, src/fix helper.py")
        self.assertEqual(self.list_worktree_files(worktree), ["src/app.py"])
        self.review("apply", "B1")
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")
        self.assertEqual((self.repo / "src/fix helper.py").read_text(), "HELP = 1\n")
        self.assertEqual((self.repo / "README.md").read_text(), "# App\n\nUsage.\n")

    def test_worktree_create_refuses_sparse_paths_on_a_whole_checkout(self):
        self.init_review("--path", "src/app.py")
        self.create_worktree()

        error = self.read_review_error("worktree", "create", "--sparse", "README.md")

        self.assertIn("checks out the whole repository; run worktree remove, then worktree create --sparse", error)

    def test_worktree_commands_stop_when_worktree_folder_is_missing(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        shutil.rmtree(worktree)
        spec_path = self.write_kill_spec(work, "TERM")
        expected = f"the worktree at {worktree} is missing; run worktree create"
        for arguments in (["patch", "save", "B1"], ["worktree", "reset"], ["mutate", str(spec_path)]):
            with self.subTest(arguments=arguments):
                self.assertIn(expected, self.read_review_error(*arguments))
        self.assertIn(f"worktree: {worktree} (missing)", self.review("status").splitlines())

    def test_worktree_create_recreates_missing_worktree(self):
        self.init_review()
        shutil.rmtree(self.create_worktree())

        output = self.review("worktree", "create")

        worktree = Path(output.split("worktree: ", 1)[1].split(" (", 1)[0].strip())
        self.assertIn("(recreated: was missing)", output)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 2)

    def test_worktree_create_moves_unedited_worktree_to_current_code(self):
        self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 50\n")

        output = self.review("worktree", "create")

        self.assertEqual(output.strip(), f"worktree: {worktree} (updated to the current code)")
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 50\n")

    def test_worktree_create_refuses_to_move_edited_worktree(self):
        self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 50\n")
        self.write("src/app.py", "def run():\n    return 6\n", folder=worktree)

        error = self.read_review_error("worktree", "create")

        self.assertIn("the worktree has unsaved edits and the code changed; patch save or worktree reset first", error)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 6\n")

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux keeps file name bytes that are not UTF-8")
    def test_sparse_worktree_checks_out_file_whose_name_is_not_utf8(self):
        name = self.write_undecodable_name(self.repo)
        self.init_review("--base", "HEAD", "--path", name)

        output = self.review("worktree", "create", "--sparse")

        worktree = Path(output.splitlines()[0].removeprefix("worktree: "))
        self.assertEqual(self.list_worktree_files(worktree), [name])


if __name__ == "__main__":
    unittest.main()
