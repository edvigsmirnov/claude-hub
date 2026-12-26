"""Tests for review_tool/listings/warnings.py: python3 -m unittest discover -s tests"""
import json
import unittest

from review_case import RepositoryTestCase


class NewWarningsTest(RepositoryTestCase):
    def write_warning_file(self, name, form, entries):
        """Writes (path, line, column, rule, message) entries outside the repository as SARIF or as text lines.

        form "sarif" gives paths relative to a base id, "sarif-absolute" file:// URIs, "colon" lines
        path:line:col: rule message, "parenthesis" lines path(line,col): warning rule: message.
        """
        warning_path = self.top / name
        if form.startswith("sarif"):
            results = []
            for path, line, column, rule, message in entries:
                location = {"uri": (self.repo / path).as_uri()} if form == "sarif-absolute" else {
                    "uri": path, "uriBaseId": "SRC"}
                region = {"startLine": line, "startColumn": column}
                results.append({"ruleId": rule, "message": {"text": message}, "locations": [
                    {"physicalLocation": {"artifactLocation": location, "region": region}}]})
            run = {"originalUriBaseIds": {"SRC": {"uri": self.repo.as_uri() + "/"}}, "results": results}
            warning_path.write_text(json.dumps({"version": "2.1.0", "runs": [run]}))
        elif form == "colon":
            warning_path.write_text("".join(f"{p}:{l}:{c}: {r} {m}\n" for p, l, c, r, m in entries))
        else:
            warning_path.write_text("".join(f"{p}({l},{c}): warning {r}: {m}\n" for p, l, c, r, m in entries))
        return warning_path

    # Per form: the message prefix the listing keeps and the header label of entries it cannot read.
    WARNING_FORMS = {
        "sarif": ("", "unplaced results"), "sarif-absolute": ("", "unplaced results"),
        "colon": ("", "unread lines"), "parenthesis": ("warning: ", "unread lines"),
    }

    def review_moved_line(self):
        """Reviews src/calc.py, where line 2 is added, line 3 moved from base line 9 and line 7 unchanged."""
        self.commit_files({"src/calc.py": (
            "import os\n\n\ndef total(items):\n    unused = 1\n    return sum(items)\n\n\nvalue = compute(1)\n"
        )})
        self.write("src/calc.py", (
            "import os\nimport sys\nvalue = compute(1)\n\n\ndef total(items):\n    unused = 1\n    return sum(items)\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/calc.py")

    def write_moved_line_warnings(self, form):
        """Returns (head file, base file) for review_moved_line: head warns on lines 2, 3 and 7, base on line 9."""
        head = self.write_warning_file(f"head-{form}.txt", form, [
            ("src/calc.py", 2, 1, "F401", "'sys' imported but unused"),
            ("src/calc.py", 3, 9, "F821", "undefined name 'compute'"),
            ("src/calc.py", 7, 5, "F841", "local variable 'unused' is assigned to but never used"),
        ])
        base = self.write_warning_file(f"base-{form}.txt", form, [
            ("src/calc.py", 9, 9, "F821", "undefined name 'compute'"),
        ])
        return head, base

    def test_new_warnings_on_added_lines_lists_entries_base_lacks_after_line_moves(self):
        self.review_moved_line()
        for form, (prefix, unread_label) in self.WARNING_FORMS.items():
            with self.subTest(form=form):
                head, base = self.write_moved_line_warnings(form)

                output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "added")

                self.assertEqual(output.splitlines(), [
                    f"new warnings: 1 of 3 head entries (1 outside the filter, 1 also in base, 0 {unread_label})",
                    f"  src/calc.py:2:1  F401  {prefix}'sys' imported but unused",
                ])

    def test_new_warnings_in_changed_files_lists_entries_on_unchanged_lines_too(self):
        self.review_moved_line()
        for form, (prefix, unread_label) in self.WARNING_FORMS.items():
            with self.subTest(form=form):
                head, base = self.write_moved_line_warnings(form)

                output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "file")

                self.assertEqual(output.splitlines(), [
                    f"new warnings: 2 of 3 head entries (0 outside the filter, 1 also in base, 0 {unread_label})",
                    f"  src/calc.py:2:1  F401  {prefix}'sys' imported but unused",
                    f"  src/calc.py:7:5  F841  {prefix}local variable 'unused' is assigned to but never used",
                ])

    def test_new_warnings_matches_base_entry_by_line_text_and_message_without_numbers(self):
        self.review_moved_line()
        head = self.write_warning_file("head.txt", "colon", [("src/calc.py", 7, 5, "E501", "line too long (82 > 79)")])
        cases = {
            "same line text at another number": ((5, "line too long (82 > 79)"), "0 of 1", "1 also in base"),
            "other line text": ((6, "line too long (82 > 79)"), "1 of 1", "0 also in base"),
            "message differs in numbers only": ((5, "line too long (91 > 88)"), "0 of 1", "1 also in base"),
        }
        for name, ((base_line, base_message), listed, in_base) in cases.items():
            with self.subTest(name):
                base_entry = ("src/calc.py", base_line, 5, "E501", base_message)
                base = self.write_warning_file("base.txt", "colon", [base_entry])

                output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "file")

                self.assertEqual(
                    output.splitlines()[0],
                    f"new warnings: {listed} head entries (0 outside the filter, {in_base}, 0 unread lines)",
                )

    def test_new_warnings_matches_base_entry_under_old_path_of_renamed_file(self):
        self.commit_files({"src/legacy.py": "def total(items):\n    unused = 1\n    return sum(items)\n"})
        self.git(self.repo, "mv", "src/legacy.py", "src/modern.py")
        self.init_review("--base", "HEAD", "--path", "src")
        message = "local variable 'unused' is assigned to but never used"
        head = self.write_warning_file("head.txt", "colon", [("src/modern.py", 2, 5, "F841", message)])
        base = self.write_warning_file("base.txt", "colon", [("src/legacy.py", 2, 5, "F841", message)])

        output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "file")

        self.assertEqual(output.splitlines(), [
            "new warnings: 0 of 1 head entries (0 outside the filter, 1 also in base, 0 unread lines)",
        ])

    def test_new_warnings_counts_lines_it_cannot_read(self):
        self.review_moved_line()
        head, _base = self.write_moved_line_warnings("colon")
        head.write_text(head.read_text() + "Found 3 errors.\n\nsrc/calc.py has no line number\n")

        output = self.review("new-warnings", "--head", str(head))

        self.assertEqual(output.splitlines()[0],
                         "new warnings: 2 of 3 head entries (1 outside the filter, 0 also in base, 2 unread lines)")

    def test_new_warnings_in_whole_review_lists_head_entries_of_reviewed_files(self):
        self.write("tools/calc.py", "import sys\n")
        self.init_review("--whole", "--path", "tools")
        head = self.write_warning_file("head.txt", "colon", [
            ("tools/calc.py", 1, 1, "F401", "'sys' imported but unused"),
            ("/elsewhere/other.py", 1, 1, "F401", "'os' imported but unused"),
        ])

        output = self.review("new-warnings", "--head", str(head))

        self.assertEqual(output.splitlines(), [
            "new warnings: 1 of 2 head entries (1 outside the filter, 0 also in base, 0 unread lines)",
            "  tools/calc.py:1:1  F401  'sys' imported but unused",
        ])

    def test_new_warnings_rejects_unreadable_input(self):
        cases = {
            "missing file": (None, "cannot read warning file"),
            "broken JSON": ('{"runs": [', "is not valid JSON"),
            "SARIF without runs": ('{"version": "2.1.0"}', "is not SARIF: it has no runs list"),
        }
        self.init_review()
        for name, (content, reason) in cases.items():
            with self.subTest(name):
                warning_path = self.top / f"{name}.json"
                if content is not None:
                    warning_path.write_text(content)

                error = self.read_review_error("new-warnings", "--head", str(warning_path))

                self.assertIn(reason, error)

    def test_new_warnings_in_whole_review_refuses_base_and_filter(self):
        head = self.top / "head.txt"
        head.write_text("")
        self.init_review("--whole")
        cases = {
            "filter": (["--filter", "file"], "a whole review has no changed lines"),
            "base": (["--base", str(head)], "a whole review has no base"),
        }
        for name, (options, reason) in cases.items():
            with self.subTest(name):
                self.assertIn(reason, self.read_review_error("new-warnings", "--head", str(head), *options))


if __name__ == "__main__":
    unittest.main()
