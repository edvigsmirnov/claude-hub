"""Tests for review_tool/scope.py: python3 -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from review_case import OtherWorkScriptTest, RepositoryTestCase
from review_tool.scope import find_record, list_sections

DESIGN = "# Design\n\nIntro.\n\n## Waves\n\nForty units.\n\n## Boss\n\nBig.\n"
BOSS_FIELDS = "".join(f'    "f{number}": {number},\n' for number in range(1, 25)) + '    "f25": 25\n'
LEVEL = '{\n  "intro": 1,\n  "boss": {\n' + BOSS_FIELDS + '  },\n  "outro": 2\n}\n'
TABLE = "name,cost\nsword,10\nshield,12\nbow,8\n"


class ReviewScopeTest(RepositoryTestCase):
    def test_init_lists_branch_and_working_changes(self):
        before = self.capture_user_state()
        work, state = self.init_review()
        self.assertEqual(self.capture_user_state(), before)
        self.assertEqual(state["mode"], "diff")
        self.assertEqual(state["base"], self.base)
        self.assertEqual(state["base_ref"], "origin/HEAD")
        self.assertTrue(str(work).startswith(str(self.repo / ".git" / "hey-review-my-work")))
        files = {entry["path"]: entry for entry in state["files"]}
        self.assertEqual(set(files), {"src/app.py", "README.md", "src/new mod.py", "src/extra file.py",
                                      "src/old name.py"})
        self.assertEqual((files["src/app.py"]["class"], files["src/app.py"]["lens"]), ("source", "code"))
        self.assertEqual((files["README.md"]["class"], files["README.md"]["lens"]), ("prose", "work"))
        self.assertEqual((files["src/old name.py"]["added"], files["src/old name.py"]["deleted"]), (0, 1))
        self.assertEqual(files["src/extra file.py"]["added"], 1)

    def test_init_sees_same_size_edit_whose_timestamp_equals_the_index_timestamp(self):
        racy_path = self.repo / "src/racy.py"
        recorded_ns = 1_700_000_000 * 10**9
        self.git(self.repo, "config", "core.trustctime", "false")
        self.write("src/racy.py", "VALUE = 4\n")
        os.utime(racy_path, ns=(recorded_ns, recorded_ns))
        self.commit("racy fixture")
        self.write("src/racy.py", "VALUE = 5\n")
        os.utime(racy_path, ns=(recorded_ns, recorded_ns))
        os.utime(self.repo / ".git/index", ns=(recorded_ns, recorded_ns))

        _work, state = self.init_review("--base", "HEAD", "--path", "src/racy.py")

        self.assertEqual([(entry["path"], entry["added"], entry["deleted"]) for entry in state["files"]],
                         [("src/racy.py", 1, 1)])

    def test_default_base_falls_back_without_origin_head(self):
        self.git(self.repo, "remote", "set-head", "origin", "--delete")
        _work, state = self.init_review()
        self.assertEqual((state["base_ref"], state["base"]), ("origin/main", self.base))

    def test_base_option_uses_merge_base(self):
        _work, state = self.init_review("--base", "main")
        self.assertEqual((state["base_ref"], state["base"]), ("main", self.base))

    def test_since_option_with_commit_reviews_from_that_commit_not_the_merge_base(self):
        main_head = self.git(self.repo, "rev-parse", "main")

        _work, state = self.init_review("--since", "main")

        self.assertEqual((state["base_ref"], state["base"]), ("main", main_head))
        files = {entry["path"]: (entry["added"], entry["deleted"]) for entry in state["files"]}
        self.assertEqual(files["main-only.txt"], (0, 1))

    def test_since_option_with_tree_reviews_only_changes_after_that_working_state(self):
        recorded_tree = self.review("tree-key").strip()
        self.write("src/app.py", "def run():\n    return 3\n")
        before = self.capture_user_state()

        _work, state = self.init_review("--since", recorded_tree)

        self.assertEqual(self.capture_user_state(), before)
        self.assertEqual(state["base_ref"], recorded_tree)
        self.assertEqual(self.git(self.repo, "rev-parse", f"{state['base']}^{{tree}}"), recorded_tree)
        self.assertEqual(self.git(self.repo, "rev-parse", f"{state['base']}^"), self.feature_head)
        self.assertEqual([(entry["path"], entry["added"], entry["deleted"]) for entry in state["files"]],
                         [("src/app.py", 1, 1)])

    def test_since_option_with_path_reviews_only_that_path_since_the_tree(self):
        recorded_tree = self.review("tree-key").strip()
        self.write("src/app.py", "def run():\n    return 3\n")
        self.write("src/other.py", "OTHER = 1\n")

        _work, state = self.init_review("--since", recorded_tree, "--path", "src/app.py")

        self.assertEqual((state["mode"], state["base_ref"]), ("diff", recorded_tree))
        self.assertEqual([(entry["path"], entry["added"], entry["deleted"]) for entry in state["files"]],
                         [("src/app.py", 1, 1)])

    def test_since_option_with_unknown_id_stops_without_work_folder(self):
        error = self.read_review_error("init", "--since", "0123456789abcdef0123456789abcdef01234567")

        self.assertIn("unknown commit or tree for --since: 0123456789abcdef0123456789abcdef01234567", error)
        self.assertNotIn("work dir", error)

    def test_since_option_refused_together_with_base(self):
        error = self.read_review_error("init", "--since", "main", "--base", "main")

        self.assertIn("argument --base: not allowed with argument --since", error)

    def test_since_option_refused_outside_git(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)

        error = self.read_review_error("init", "--since", "main", cwd=folder)

        self.assertIn("--base, --since and --mr need a git repository", error)

    def test_merge_request_mode_reviews_pushed_head_only(self):
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        _work, state = self.init_review("--mr", "7")
        self.assertEqual(state["mode"], "mr")
        self.assertEqual(state["head"], self.feature_head)
        self.assertEqual(state["base"], self.base)
        self.assertEqual([entry["path"] for entry in state["files"]], ["src/app.py"])
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.assertFalse((worktree / "src/extra file.py").exists())
        self.review("worktree", "remove")

    def test_whole_mode_lists_tracked_and_untracked_files(self):
        _work, state = self.init_review("--whole")
        paths = {entry["path"] for entry in state["files"]}
        self.assertIn("src/extra file.py", paths)
        self.assertIn("tests/test_app.py", paths)
        self.assertNotIn("debug.log", paths)
        self.assertNotIn("src/old name.py", paths)

    def test_reading_size_counts_whole_files_in_whole_mode(self):
        self.write("src/big.py", "x = 1\n" * 1000)
        self.write("package-lock.json", "{}\n")
        output = self.review("init", "--whole")
        state = json.loads((Path(output.splitlines()[0].removeprefix("work dir: ")) / "state.json").read_text())
        tokens = {entry["path"]: entry["tokens"] for entry in state["files"]}
        self.assertEqual(tokens["src/big.py"], 6000 // 4)
        self.assertIsNone(tokens["package-lock.json"])
        self.assertIn("~1.5k  src/big.py", output)
        self.assertIn("sessions at 80.0k each: 1", output)

    def test_reading_size_takes_whole_changed_function_in_diff_mode(self):
        body = "".join(f"    value_{index} = {index}\n" for index in range(200))
        self.write("src/long.py", f"def first():\n{body}    return 1\n\n\ndef second():\n{body}    return 2\n")
        self.commit("add long")
        self.write("src/long.py", f"def first():\n{body}    return 1\n\n\ndef second():\n{body}    return 10\n")
        _work, state = self.init_review("--path", "src/long.py", "--base", "HEAD")
        tokens = {entry["path"]: entry["tokens"] for entry in state["files"]}
        self.assertGreater(tokens["src/long.py"], len(body) // 4)
        self.assertLess(tokens["src/long.py"], len(body) * 2 // 4)

    def test_reading_size_counts_a_new_document_once(self):
        text = "# Guide\n\n" + "Step one.\n" * 40
        self.write("docs/guide.md", text)

        _work, state = self.init_review("--base", "HEAD", "--path", "docs/guide.md")

        # The reading unit is the whole file without its last newline; the change deletes nothing.
        self.assertEqual([entry["tokens"] for entry in state["files"]], [-(-(len(text) - 1) // 4)])

    def test_reading_size_of_a_changed_line_is_its_section_and_the_deleted_line(self):
        self.write("docs/design.md", "# Design\n\nIntro.\n\n## Waves\n\nForty units.\n\n## Boss\n\nBig.\n")
        self.commit("design")
        self.write("docs/design.md", "# Design\n\nIntro.\n\n## Waves\n\nForty-six units.\n\n## Boss\n\nBig.\n")

        _work, state = self.init_review("--base", "HEAD", "--path", "docs/design.md")

        section = "## Waves\n\nForty-six units.\n"
        deleted = "-Forty units."
        self.assertEqual([(entry["units"], entry["tokens"]) for entry in state["files"]],
                         [([[5, 8]], -(-(len(section) + len(deleted)) // 4))])

    def test_path_outside_git(self):
        folder = self.top / "plain folder"
        self.write("code dir/a.py", "A = 1\nB = 2\n", folder=folder)
        self.write("code dir/node_modules/skip.js", "x\n", folder=folder)
        self.write("code dir/tests/.pytest_cache/CACHEDIR.TAG", "Signature: 8a477f597d28d172789f06886806bc55\n",
                   folder=folder)
        self.write("code dir/tests/.pytest_cache/v/cache/nodeids", "[]\n", folder=folder)
        work, state = self.init_review("--path", "code dir", cwd=folder)
        self.assertEqual(state["root_kind"], "folder")
        self.assertTrue(str(work).startswith(str(self.top / "home" / ".cache" / "hey-review-my-work")))
        self.assertEqual([(entry["path"], entry["added"]) for entry in state["files"]], [("code dir/a.py", 2)])
        self.assertIn("mode: whole", self.review("status", cwd=folder))

    def clone_feature(self, name, *options):
        self.git(self.repo, "push", "--quiet", "origin", "feature")
        clone = self.top / name
        self.git(self.top, "clone", "--quiet", *options, "--branch", "feature", f"file://{self.origin}", str(clone))
        self.git(clone, "remote", "set-head", "origin", "feature")
        return clone

    def test_init_stops_when_no_base_shares_history_in_shallow_clone(self):
        clone = self.clone_feature("shallow", "--depth", "1")
        self.write("src/app.py", "def run():\n    return 5\n", folder=clone)

        error = self.read_review_error("init", cwd=clone)

        self.assertIn("pass --base REF, or --base HEAD for the uncommitted changes only", error)
        self.assertIn("this is a shallow clone: git fetch --unshallow", error)

    def test_init_skips_remote_ref_of_current_feature_branch(self):
        clone = self.clone_feature("wide")

        _work, state = self.init_review(cwd=clone)

        self.assertEqual((state["base_ref"], state["base"]), ("origin/main", self.base))
        self.assertEqual([entry["path"] for entry in state["files"]], ["src/app.py"])

    def test_init_on_mainline_branch_takes_its_remote_ref(self):
        self.git(self.repo, "stash", "--quiet", "--include-untracked")
        self.git(self.repo, "checkout", "--quiet", "main")
        main_head = self.git(self.repo, "rev-parse", "HEAD")
        self.commit_files({"local.py": "LOCAL = 1\n"})

        _work, state = self.init_review()

        self.assertEqual((state["base_ref"], state["base"]), ("origin/HEAD", main_head))
        self.assertEqual([entry["path"] for entry in state["files"]], ["local.py"])

    def test_base_option_without_merge_base_stops(self):
        clone = self.clone_feature("shallow wide", "--depth", "1", "--no-single-branch")

        error = self.read_review_error("init", "--base", "origin/main", cwd=clone)

        self.assertIn("no merge base with origin/main", error)
        self.assertNotIn("work dir", error)

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux keeps file name bytes that are not UTF-8")
    def test_whole_and_folder_reviews_list_file_whose_name_is_not_utf8(self):
        plain = self.top / "plain folder"
        plain.mkdir()
        for folder, option in ((self.repo, "--whole"), (plain, "--path")):
            with self.subTest(review=option):
                name = self.write_undecodable_name(folder)
                arguments = [option] if option == "--whole" else [option, str(folder / name)]

                _work, state = self.init_review(*arguments, cwd=folder)

                self.assertIn((name, 8), [(entry["path"], entry["added"]) for entry in state["files"]])

    def test_path_with_leading_colon_is_a_literal_path(self):
        self.write(":colon.py", "COLON = 1\n")

        _work, state = self.init_review("--base", "main", "--path", ":colon.py")

        self.assertEqual([entry["path"] for entry in state["files"]], [":colon.py"])

    def test_path_of_folder_lists_its_changed_files(self):
        _work, state = self.init_review("--base", "main", "--path", "src")

        self.assertEqual({entry["path"] for entry in state["files"]},
                         {"src/app.py", "src/new mod.py", "src/extra file.py", "src/old name.py"})

    def test_file_name_with_newline_is_printed_quoted_on_one_line(self):
        self.write("new\nline.py", "NEWLINE = 1\n")

        output = self.review("init", "--base", "HEAD", "--path", "new\nline.py")

        self.assertEqual(output.splitlines()[-1], '  source    code  +1 -0  ~0.0k  "new\\nline.py"')

    def test_init_stops_on_unmerged_files(self):
        self.commit("feature work")
        self.git(self.repo, "checkout", "--quiet", "-b", "other", self.base)
        self.write("src/app.py", "def run():\n    return 8\n")
        self.commit("other change")
        self.git(self.repo, "checkout", "--quiet", "feature")
        merge = subprocess.run(["git", "-C", str(self.repo), "merge", "--quiet", "other"], capture_output=True,
                               env=self.env)
        self.assertEqual(merge.returncode, 1, merge.stderr)

        error = self.read_review_error("init")

        self.assertIn("unmerged files: src/app.py; finish the merge or rebase first", error)


class ReadingUnitTest(OtherWorkScriptTest):
    def setUp(self):
        super().setUp()
        self.write(self.repo, "docs/design.md", DESIGN)
        self.write(self.repo, "data/level 1.json", LEVEL)
        self.write(self.repo, "data/items.csv", TABLE)
        self.git(self.repo, "commit", "--quiet", "-am", "content")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "table")

    def read_units(self, path):
        _work, state = self.init_work("--since", "HEAD")
        units = {entry["path"]: entry.get("units") for entry in state["files"]}
        self.assertIn(path, units, state["files"])
        return units[path]

    def test_changed_prose_line_reads_its_section(self):
        self.write(self.repo, "docs/design.md", DESIGN.replace("Forty units.", "Forty-six units."))

        self.assertEqual(self.read_units("docs/design.md"), [[5, 8]])

    def test_deleted_prose_line_reads_the_section_it_was_in(self):
        self.write(self.repo, "docs/design.md", DESIGN.replace("Big.\n", ""))

        self.assertEqual(self.read_units("docs/design.md"), [[9, 10]])

    def test_comment_in_code_fence_does_not_split_the_section(self):
        guide = "# Install\n\nRun:\n\n```bash\n# fetch the tools\ngit clone x\n```\n\nThen make.\n\n# Usage\nRun it.\n"
        self.write(self.repo, "docs/guide.md", guide)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "guide")
        self.write(self.repo, "docs/guide.md", guide.replace("Then make.", "Then run make."))

        self.assertEqual(self.read_units("docs/guide.md"), [[1, 11]])

    def test_changed_data_line_reads_its_record_and_ten_lines_around(self):
        self.write(self.repo, "data/level 1.json", LEVEL.replace('"f1": 1,', '"f1": 2,'))

        self.assertEqual(self.read_units("data/level 1.json"), [[1, 29]])

    def test_changed_line_in_data_file_over_two_megabytes_reads_its_record_in_a_diff_with_or_without_minus_diff(self):
        padding = '  "pad": [\n' + "    0,\n" * 300_000 + "    0\n  ]\n}\n"
        large = LEVEL.replace('  "outro": 2\n}\n', '  "outro": 2,\n') + padding
        self.assertGreater(len(large), 2_000_000)
        self.write(self.repo, ".gitattributes", "data/marked.json -diff\n")
        self.write(self.repo, "data/large.json", large)
        self.write(self.repo, "data/marked.json", large)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "large")
        self.write(self.repo, "data/large.json", large.replace('"f1": 1,', '"f1": 2,'))
        self.write(self.repo, "data/marked.json", large.replace('"f1": 1,', '"f1": 2,'))

        _work, state = self.init_work("--since", "HEAD")

        reading = {entry["path"]: (entry["binary"], entry.get("note"), entry.get("units")) for entry in state["files"]}
        self.assertEqual(reading, {"data/large.json": (False, None, [[1, 29]]),
                                   "data/marked.json": (False, None, [[1, 29]])})

    def test_changed_line_in_test_folder_data_file_reads_its_record_not_the_whole_file(self):
        self.write(self.repo, "tests/fixtures/level.json", LEVEL)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "fixture")
        self.write(self.repo, "tests/fixtures/level.json", LEVEL.replace('"f1": 1,', '"f1": 2,'))

        _work, state = self.init_work("--since", "HEAD")

        files = {entry["path"]: entry for entry in state["files"]}
        fixture = files["tests/fixtures/level.json"]
        self.assertEqual((fixture["class"], fixture["lens"], fixture.get("units")), ("test", "code", [[1, 29]]))

    def test_added_yaml_list_item_at_its_key_indent_reads_the_item_and_ten_lines_around(self):
        entries = "".join(f"  - m_GUID: g{number}\n    m_Address: a{number}\n" for number in range(30))
        group = "MonoBehaviour:\n  m_Name: Shared\n  m_SerializedEntries:\n" + entries
        self.write(self.repo, "data/group.asset", group)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "group")
        added = "  - m_GUID: new\n    m_Address: new\n"
        self.write(self.repo, "data/group.asset", group.replace("  - m_GUID: g15\n", added + "  - m_GUID: g15\n"))

        self.assertEqual(self.read_units("data/group.asset"), [[24, 45]])

    def test_top_level_data_line_reads_ten_lines_around(self):
        self.write(self.repo, "data/level 1.json", LEVEL.replace('"outro": 2', '"outro": 3'))

        self.assertEqual(self.read_units("data/level 1.json"), [[20, 31]])

    def test_changed_table_row_reads_the_header_and_the_row(self):
        self.write(self.repo, "data/items.csv", TABLE.replace("shield,12", "shield,14"))

        self.assertEqual(self.read_units("data/items.csv"), [[1, 1], [3, 3]])

    def test_list_prints_the_files_of_the_newest_review(self):
        self.write(self.repo, "data/items.csv", TABLE.replace("shield,12", "shield,14"))
        work, _state = self.init_work("--since", "HEAD")

        result = self.run_review("list")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "files: 1 (data 1), +1 -1")
        self.assertRegex(result.stdout.splitlines()[2],
                         r"^  data +work  \+1 -1  ~\d+\.\dk  data/items\.csv  \(lines 1, 3\)$")
        self.assertTrue(work.is_dir())


class ReadingUnitLookupTest(unittest.TestCase):
    """Sections and records of one file are found once for all its changed lines, with the same ranges per line."""

    def test_every_line_of_nested_data_reads_its_innermost_record(self):
        lines = ["{", '  "a": {', '    "x": 1,', '    "y": 2', "  },", '  "b": 3', "}"]
        known = {}

        records = [find_record(lines, index, known) for index in range(len(lines))]

        self.assertEqual(records, [(0, 0), (1, 1), (1, 4), (1, 4), (4, 4), (5, 5), (6, 6)])

    def test_every_line_of_markdown_reads_its_section_and_plain_text_its_paragraph(self):
        lines = ["intro", "# One", "a", "", "b", "## Two", "c"]
        cases = [(".md", [(0, 0), (1, 4), (1, 4), (1, 4), (1, 4), (5, 6), (5, 6)]),
                 (".txt", [(0, 2), (0, 2), (0, 2), (0, 6), (4, 6), (4, 6), (4, 6)])]
        for suffix, sections in cases:
            with self.subTest(suffix):
                self.assertEqual(list_sections(lines, suffix), sections)


if __name__ == "__main__":
    unittest.main()
