"""Tests for review_tool/listings/copies.py: python3 -m unittest discover -s tests"""
import json
import unittest

from review_case import RepositoryTestCase


class CopyListingTest(RepositoryTestCase):
    SHIP_ORDER = (
        "def ship_order(order, carrier):\n"
        "    weight = sum(item.weight for item in order.items)\n"
        "    if weight > carrier.limit:\n"
        "        raise ValueError(\"too heavy\")\n"
        "    label = carrier.make_label(order.address, weight)\n"
        "    order.mark_shipped(label)\n"
        "    return label\n"
    )

    def test_copies_lists_added_block_equal_to_existing_code_after_whitespace_and_comments(self):
        self.commit_files({
            "src/orders.py": self.SHIP_ORDER,
            "src/Other.cs": "class Other { void Pick(int kind) { Run(kind);\n"
                            "        break;\n    }\n\n    {\n        break;\n    }\n}\n}\n",
        })
        self.write("src/returns.py", (
            "def handle_return(order, carrier):\n"
            "    # Same steps as shipping.\n"
            "    weight = sum( item.weight for item in order.items )\n"
            "    if weight > carrier.limit:\n"
            "        raise ValueError(\"too heavy\")  # guard\n"
            "    label = carrier.make_label(order.address, weight)\n"
            "    order.mark_shipped(label)\n"
            "    return label\n"
        ))
        self.write("src/Switch.cs", "class Switcher { void Choose(int mode) { Stop(mode);\n"
                                    "        break;\n    }\n\n    {\n        break;\n    }\n}\n}\n")
        self.init_review("--base", "HEAD", "--path", "src/returns.py", "src/Switch.cs")

        output = self.review("copies")

        self.assertEqual(output.splitlines(), [
            "copies: 1 of 2 blocks have copies (5+ equal code lines)",
            "  src/returns.py:3-8  copy at src/orders.py:2-7 (6 lines)",
        ])

    def test_copies_leave_out_equal_import_and_namespace_lines(self):
        cases = {
            "csharp": ("src/{}.cs", "using System;\nusing System.Linq;\nusing UnityEngine;\nusing UnityEngine.UI;\n\n"
                       "namespace Game.Ui\n{\n", "    public class {0}\n    {{\n        int {0}Count;\n"
                       "        string {0}Name;\n        float {0}Size;\n    }}\n}}\n"),
            "python": ("src/{}.py", "import os\nimport sys\nfrom collections import OrderedDict\n"
                       "from pathlib import Path, PurePath\nimport json, logging\n\n",
                       "{0}_count = 0\n{0}_name = ''\n{0}_size = 1\n{0}_kind = 2\n{0}_mode = 3\n"),
        }
        for name, (path_form, header, body_form) in cases.items():
            with self.subTest(name):
                self.commit_files({path_form.format("first"): header + body_form.format("first")})
                self.write(path_form.format("second"), header + body_form.format("second"))
                work, _state = self.init_review("--base", "HEAD", "--path", path_form.format("second"))

                output = self.review("--work", str(work), "copies")

                self.assertEqual(output.splitlines(), ["copies: 0 of 1 blocks have copies (5+ equal code lines)"])

    def test_copies_compare_string_contents_unless_renamed(self):
        def make_checks(prefixes):
            lines = "".join(f'        type_id.startswith("{prefix}") or\n' for prefix in prefixes)
            return f"def is_depot(type_id):\n    return (\n{lines}        False\n    )\n"
        self.commit_files({"src/depots.py": make_checks(["B_CAR_A", "B_CAR_B", "B_CAR_C", "B_CAR_D", "B_CAR_E"])})
        self.write("src/more_depots.py", make_checks(["B_TRUCK_A", "B_TRUCK_B", "B_TRUCK_C", "B_TRUCK_D", "B_TRUCK_E"]))
        self.init_review("--base", "HEAD", "--path", "src/more_depots.py")
        cases = {
            "exact": ([], ["copies: 0 of 1 blocks have copies (5+ equal code lines)"]),
            "renamed": (["--renamed"], [
                "copies: 1 of 1 blocks have copies (5+ equal code lines)",
                "  src/more_depots.py:1-9  copy at src/depots.py:1-9 (9 lines)",
            ]),
        }
        for name, (options, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.review("copies", *options).splitlines(), expected)

    def test_copies_with_renamed_option_also_lists_copies_with_renamed_identifiers(self):
        self.commit_files({"src/orders.py": self.SHIP_ORDER})
        self.write("src/returns.py", self.SHIP_ORDER.replace("ship_order", "handle_return")
                   .replace("weight", "mass").replace("label", "tag"))
        self.init_review("--base", "HEAD", "--path", "src/returns.py")
        cases = {
            "exact": ([], ["copies: 0 of 1 blocks have copies (5+ equal code lines)"]),
            "renamed": (["--renamed"], [
                "copies: 1 of 1 blocks have copies (5+ equal code lines)",
                "  src/returns.py:1-7  copy at src/orders.py:1-7 (7 lines)",
            ]),
        }
        for name, (options, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.review("copies", *options).splitlines(), expected)

    def test_copies_leaves_out_files_over_2_mb(self):
        self.commit_files({"src/large.py": self.SHIP_ORDER + "X = 1\n" * 360_000})
        self.write("src/returns.py", self.SHIP_ORDER.replace("ship_order", "handle_return"))
        self.init_review("--base", "HEAD", "--path", "src/returns.py")

        output = self.review("copies")

        self.assertEqual(output.splitlines(), [
            "copies: 0 of 1 blocks have copies (5+ equal code lines)",
            "not searched: files over 2 MB (1)",
        ])

    def test_copies_in_whole_review_compares_each_group_file_whole(self):
        self.commit_files({"src/orders.py": self.SHIP_ORDER, "src/returns.py": self.SHIP_ORDER.replace(
            "ship_order", "handle_return")})
        work, _state = self.init_review("--whole", "--path", "src")
        groups = [{"name": "returns", "files": ["src/returns.py"]}, {"name": "rest", "files": ["src/orders.py"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))

        output = self.review("copies", "--group", "1")

        self.assertEqual(output.splitlines(), [
            "copies: 1 of 1 blocks have copies (5+ equal code lines)",
            "  src/returns.py:2-7  copy at src/orders.py:2-7 (6 lines)",
        ])

    def test_copies_in_whole_folder_review_reads_files_from_disk(self):
        folder = self.top / "plain folder"
        self.write("orders.py", self.SHIP_ORDER, folder=folder)
        self.write("returns.py", self.SHIP_ORDER.replace("ship_order", "handle_return"), folder=folder)
        work, _state = self.init_review(cwd=folder)
        groups = [{"name": "returns", "files": ["returns.py"]}, {"name": "rest", "files": ["orders.py"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))

        output = self.review("copies", "--group", "1", cwd=folder)

        self.assertEqual(output.splitlines(), [
            "copies: 1 of 1 blocks have copies (5+ equal code lines)",
            "  returns.py:2-7  copy at orders.py:2-7 (6 lines)",
        ])

    def test_copies_in_whole_review_refuses_without_group(self):
        self.init_review("--whole")
        self.assertIn("a whole review compares group files: give --group N", self.read_review_error("copies"))


if __name__ == "__main__":
    unittest.main()
