"""Tests for review_tool/listings/comments.py: python3 -m unittest discover -s tests"""
import unittest

from review_case import RepositoryTestCase


class CommentListingTest(RepositoryTestCase):
    def test_comments_in_whole_review_lists_every_comment_unit_with_its_first_text_line(self):
        self.write("src/Dispatch.cs", (
            "class Dispatcher\n{\n    /* Sends units\n       to calls. */\n"
            "    string url = \"http://x\"; // default\n}\n"
        ))
        self.write("tools/calc.py", (
            "LIMIT = 3  # max\nTEXT = \"\"\"not # a comment\"\"\"\n\n\ndef scale():\n    \"\"\"Scale it.\"\"\"\n"
            "    return \"#\"\n\n\ndef shrink():\n    \"\"\"\n    Shrink it.\n    \"\"\"\n"
        ))
        self.init_review("--whole", "--path", "src/Dispatch.cs", "tools/calc.py")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments: 5 units in 2 of 2 files (code 0, task 0, doc 2, inline 3, directive 0, license 0)",
            "  tools/calc.py:6  doc  \"\"\"Scale it.\"\"\"",
            "  tools/calc.py:11-13  doc  Shrink it. (+2 lines)",
            "  src/Dispatch.cs:3-4  inline  /* Sends units (+1 lines)",
            "  src/Dispatch.cs:5  inline  string url = \"http://x\"; // default",
            "  tools/calc.py:1  inline  LIMIT = 3  # max",
        ])

    def test_comments_in_diff_review_lists_comment_units_on_added_lines_only(self):
        self.commit_files({"src/app.py": "# Old note.\ndef run():\n    return 2\n"})
        self.write("src/app.py", "# Old note.\ndef run():\n    # New note.\n    return 3  # three\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments on added lines: 2 units in 1 of 1 files (code 0, task 0, doc 0, inline 2, directive 0, "
            "license 0)",
            "  src/app.py:3  inline  # New note.",
            "  src/app.py:4  inline  return 3  # three",
        ])

    def test_comments_sort_units_by_category_and_count_directives_and_licenses_only(self):
        self.write("src/job.py", (
            "# Copyright 2026 Example Ltd.\nimport os  # noqa: F401\n\n\ndef job(y):\n    \"\"\"Run the job.\"\"\"\n"
            "    # x = compute(y)\n    total = os.sep\n    # TODO(ana): retry\n    total += y\n"
            "    # Keeps the total small.\n    return total\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/job.py")
        header = "comments on added lines: 6 units in 1 of 1 files (code 1, task 1, doc 1, inline 1, directive 1, " \
                 "license 1)"
        listed = [
            "  src/job.py:7  code  # x = compute(y)",
            "  src/job.py:9  task  # TODO(ana): retry",
            "  src/job.py:6  doc  \"\"\"Run the job.\"\"\"",
            "  src/job.py:11  inline  # Keeps the total small.",
        ]
        counted_only = [
            "  src/job.py:2  directive  import os  # noqa: F401",
            "  src/job.py:1  license  # Copyright 2026 Example Ltd.",
        ]
        cases = {"default": ([], listed), "all": (["--all"], listed + counted_only)}
        for case, (options, expected) in cases.items():
            with self.subTest(case=case):
                output = self.review("comments", *options)

                self.assertEqual(output.splitlines(), [header, *expected])

    def test_comments_count_annotation_only_doc_blocks_as_directives(self):
        self.write("src/SlotTest.php", (
            "<?php\nclass SlotTest\n{\n    /**\n     * @dataProvider cases\n     */\n    public function testA() {}\n"
            "\n    /** @return int the count of free slots */\n    public function count() {}\n}\n"
        ))
        self.init_review("--whole", "--path", "src/SlotTest.php")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments: 2 units in 1 of 1 files (code 0, task 0, doc 1, inline 0, directive 1, license 0)",
            "  src/SlotTest.php:9  doc  /** @return int the count of free slots */",
        ])

    def test_comments_nearby_lists_unchanged_units_in_and_above_changed_functions(self):
        self.commit_files({"src/app.py": (
            "# Runs the job.\ndef run(items):\n    # Sum first.\n    total = sum(items)  # type: ignore\n"
            "    return total\n\n\n# Other helper.\ndef other():\n    # Untouched.\n    return 1\n"
        )})
        self.write("src/app.py", (
            "# Runs the job.\ndef run(items):\n    # Sum first.\n    total = sum(items)  # type: ignore\n"
            "    return total + 1\n\n\n# Other helper.\ndef other():\n    # Untouched.\n    return 1\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("comments", "--nearby")

        self.assertEqual(output.splitlines(), [
            "comments near changed functions: 2 units in 1 functions (1 directive or license units not listed)",
            "  src/app.py:1  inline  # Runs the job.",
            "  src/app.py:3  inline  # Sum first.",
        ])

    def test_comments_stale_names_lists_removed_names_and_literals_left_in_comments(self):
        self.commit_files({
            "src/calc.py": (
                "def old_total(items):\n    return sum(items)\n\n\nRETRY = \"retry_limit\"\n"
                "DEFAULT = \"fast_mode\"\nMESSAGE = \"retry later\"\n\n\ndef keep():\n    return 1\n"
            ),
            "src/notes.py": (
                "# old_total sums the list.\n# Reads retry_limit from config.\ndef show():\n"
                "    return keep()  # keep is used\n\n\nmode = \"fast_mode\"  # fast_mode is default\n"
                "# Then retry later.\n"
            ),
        })
        self.write("src/calc.py", "def keep():\n    return 1\n")
        self.init_review("--base", "HEAD", "--path", "src/calc.py")

        output = self.review("comments", "--stale-names")

        self.assertEqual(output.splitlines(), [
            "stale names: 2 of 6 found in comments (5 removed or renamed names, 1 literals)",
            "  old_total  src/notes.py:1  # old_total sums the list.",
            "  \"retry_limit\"  src/notes.py:2  # Reads retry_limit from config.",
        ])

    def test_comments_nearby_and_stale_names_refuse_whole_review(self):
        self.init_review("--whole")
        for option in ("--nearby", "--stale-names"):
            with self.subTest(option=option):
                self.assertIn("a whole review has no changed lines", self.read_review_error("comments", option))

    def list_whole_comment_lines(self, path, text, extra_files=None):
        """Returns the line numbers of the comment units `comments` lists for one file in a whole review."""
        for extra_path, extra_text in (extra_files or {}).items():
            self.write(extra_path, extra_text)
        self.write(path, text)
        work, _state = self.init_review("--whole", "--path", path)
        output = self.review("--work", str(work), "comments", "--all").splitlines()
        self.assertTrue(output and output[0].startswith("comments: "), output)
        prefix = f"  {path}:"
        numbers = []
        for line in output[1:]:
            self.assertTrue(line.startswith(prefix), line)
            first, _dash, last = line.removeprefix(prefix).split()[0].partition("-")
            numbers += range(int(first), int(last or first) + 1)
        return sorted(numbers)

    def test_comments_follow_string_forms_of_each_language(self):
        cases = {
            "csharp verbatim string ending in a backslash": (
                "src/Paths.cs", 'class Paths\n{\n    string root = @"C:\\dir\\"; // real\n    int depth = 1;\n}\n',
                [3],
            ),
            "csharp raw string over three lines": (
                "src/Raw.cs", 'var text = """\n    // not a comment\n    """;\n// real\n', [4],
            ),
            "typescript template literal over lines": (
                "src/template.ts", "const text = `first\n// not a comment\nlast`; // real\nconst next = 1;\n", [3],
            ),
            "typescript template literal with an interpolation": (
                "src/interpolated.ts", "const text = `a ${items.map((item) => `<${item}>`)} b`; // real\n", [1],
            ),
            "typescript regex literal holding a slash and a star": (
                "src/pattern.ts", "const pattern = /\\/*/g;\nconst next = 1;\n// real\n", [3],
            ),
            "typescript division is not a regex literal": (
                "src/ratio.ts", "const ratio = total / count; // real\nconst half = ratio / 2;\n", [1],
            ),
            "php heredoc": (
                "src/query.php", "<?php\n$sql = <<<SQL\nSELECT 1 # not a comment\nSQL;\n# real\n", [5],
            ),
            "php string over lines": (
                "src/multi.php", "<?php\n$sql = \"SELECT a\n  # not a comment\n  FROM t\";\n// real\n", [5],
            ),
            "python f-string holding a hash": (
                "src/fstring.py", "value = f\"{'#'}\"  # real\n", [1],
            ),
            "line holding only a block opening": (
                "src/Block.cs", "/*\n text\n */\nint depth = 1;\n", [1, 2, 3],
            ),
            "css url holding two slashes": (
                "src/site.css", "a { background: url(http://x/y.png); }\n/* real */\n", [2],
            ),
            "nested rust block comment": (
                "src/lib.rs", "/* outer\n/* inner */\nstill outer */\nfn main() {}\n", [1, 2, 3],
            ),
        }
        for case, (path, text, expected) in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.list_whole_comment_lines(path, text), expected)

    def test_php_hash_bracket_is_a_comment_only_below_php_8(self):
        cases = {
            "php 8 attribute": ('{"require": {"php": "^8.1"}}', []),
            "php 7 comment": ('{"require": {"php": "^7.1"}}', [3]),
            "no composer file: attribute": (None, []),
        }
        for case, (composer, expected) in cases.items():
            with self.subTest(case=case):
                extra = {f"{case}/composer.json": composer} if composer else {}
                text = "<?php\nclass Routes {\n    #[Route('/x')]\n    public function show() {}\n}\n"
                self.assertEqual(self.list_whole_comment_lines(f"{case}/src/Routes.php", text, extra), expected)

    def commit_commented_module(self):
        text = "".join(f"# Note {number}.\nVALUE_{number} = {number}\n" for number in range(1, 21))
        self.commit_files({"src/legacy.py": text})
        self.git(self.repo, "mv", "src/legacy.py", "src/modern.py")
        return text

    def test_pure_move_lists_no_comment_lines(self):
        self.commit_commented_module()
        _work, state = self.init_review("--base", "HEAD", "--path", "src")

        output = self.review("comments")

        self.assertEqual([(entry["path"], entry.get("renamed_from"), entry["added"]) for entry in state["files"]],
                         [("src/modern.py", "src/legacy.py", 0)])
        self.assertEqual(output.splitlines(), [
            "comments on added lines: 0 units in 0 of 1 files (code 0, task 0, doc 0, inline 0, directive 0, "
            "license 0)",
        ])

    def test_move_with_one_edit_lists_only_the_edited_comment(self):
        text = self.commit_commented_module()
        self.write("src/modern.py", text.replace("# Note 1.", "# Note one."))
        self.init_review("--base", "HEAD", "--path", "src")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments on added lines: 1 units in 1 of 1 files (code 0, task 0, doc 0, inline 1, directive 0, "
            "license 0)",
            "  src/modern.py:1  inline  # Note one.",
        ])


if __name__ == "__main__":
    unittest.main()
