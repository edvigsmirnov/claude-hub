"""Tests for review_tool/source_tests.py: python3 -m unittest discover -s tests"""
import json
import unittest

from review_case import RepositoryTestCase


class TestMapTest(RepositoryTestCase):
    def group_all_source_files(self, work, state):
        files = [entry["path"] for entry in state["files"] if entry["class"] == "source"]
        (work / "review.json").write_text(json.dumps({"groups": [{"name": "all", "files": files}]}))

    def read_test_map(self, work):
        test_map = json.loads((work / "state.json").read_text())["test_map"]
        return {entry["path"]: entry for entry in test_map["files"]}

    def test_test_map_links_sources_by_import_file_name_and_test_name(self):
        self.write("src/cart.py", "TOTAL = 0\n")
        self.write("tests/test_cart.py", "def test_total_starts_at_zero():\n    pass\n")
        self.write("scripts/build-site.sh", "echo build\n")
        self.write("tests/test_build.py", 'SCRIPT = ROOT / "build-site.sh"\n')
        self.write("src/until.py", "LIMIT = 3\n")
        self.write("tests/test_app.py", "from app import run  # noqa\n# run until the queue is empty\n")
        self.write("tests/fixtures/sample.py", "import until\n")
        self.write("tests/test_generated.py", "import until\n")
        self.write(".gitattributes", "tests/test_generated.py linguist-generated\n")
        self.write("src/page.html", "<p>page</p>\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        output = self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/app.py"]["tests"], [{"path": "tests/test_app.py", "signals": ["import", "name"]}])
        self.assertEqual(entries["src/cart.py"]["tests"], [{"path": "tests/test_cart.py", "signals": ["name"]}])
        self.assertEqual(entries["scripts/build-site.sh"]["tests"], [{"path": "tests/test_build.py", "signals": ["path"]}])
        self.assertEqual(entries["src/until.py"]["tests"], [])
        statuses = {path: entry["status"] for path, entry in entries.items()}
        self.assertEqual(statuses["src/app.py"], "referenced")
        self.assertEqual(statuses["src/until.py"], "unreferenced")
        self.assertEqual(statuses["src/page.html"], "no-test-kind")
        self.assertNotIn(".gitignore", entries)
        self.assertIn("  unreferenced src/until.py\n", output)
        self.assertIn("  referenced   src/app.py  <- tests/test_app.py (import+name)\n", output)

    def test_test_map_reads_test_files_the_triage_moves_to_the_test_class(self):
        self.write("src/cart.py", "TOTAL = 0\n")
        self.write("checks/cart_check.py", "import cart\n")
        work, _state = self.init_review("--whole")
        moves = [{"glob": "checks/**", "class": "test", "reason": "the project's tests"}]
        (work / "review.json").write_text(json.dumps({"groups": [{"name": "cart", "files": ["src/cart.py"]}],
                                                      "classMoves": moves}))

        self.review("test-map")

        self.assertEqual(self.read_test_map(work)["src/cart.py"]["tests"],
                         [{"path": "checks/cart_check.py", "signals": ["import"]}])

    def test_test_map_leaves_out_source_files_the_change_deletes(self):
        work, state = self.init_review()
        self.group_all_source_files(work, state)

        self.review("test-map")

        self.assertEqual(sorted(self.read_test_map(work)), ["src/app.py", "src/extra file.py", "src/new mod.py"])

    def test_test_map_compares_names_by_one_key_and_links_sources_via_linked_sources(self):
        self.write("application/controllers/achievement_controller.php", "<?php\n")
        self.write("tests/AchievementControllerTest.php", "<?php\n")
        self.write("src/cart.py", "from prices import PRICE\n")
        self.write("src/prices.py", "PRICE = 2\n")
        self.write("tests/test_cart.py", "from cart import total\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        output = self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["application/controllers/achievement_controller.php"]["tests"],
                         [{"path": "tests/AchievementControllerTest.php", "signals": ["name"]}])
        self.assertEqual(entries["src/cart.py"]["tests"],
                         [{"path": "tests/test_cart.py", "signals": ["import", "name"]}])
        self.assertEqual(entries["src/prices.py"]["tests"],
                         [{"path": "tests/test_cart.py", "signals": ["via src/cart.py"]}])
        self.assertIn("  referenced   src/prices.py  <- tests/test_cart.py (via src/cart.py)\n", output)

    def test_test_map_adds_via_links_to_source_that_has_its_own_tests(self):
        self.write("src/cart.py", "from prices import PRICE\n")
        self.write("src/prices.py", "PRICE = 2\n")
        self.write("tests/test_cart.py", "from cart import total\n")
        self.write("tests/test_prices.py", "from prices import PRICE\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/prices.py"]["tests"], [
            {"path": "tests/test_prices.py", "signals": ["import", "name"]},
            {"path": "tests/test_cart.py", "signals": ["via src/cart.py"]},
        ])

    def test_test_map_links_nothing_through_a_stem_of_more_than_three_files(self):
        for folder in ("a", "b", "c", "d"):
            self.write(f"{folder}/utils.py", "VALUE = 1\n")
        self.write("src/cart.py", "import utils\n")
        self.write("tests/test_cart.py", "import cart\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual([entries[f"{folder}/utils.py"]["tests"] for folder in "abcd"], [[], [], [], []])

    def test_test_map_links_many_sources_and_tests_each_by_its_own_signals(self):
        count = 200
        for number in range(count):
            self.write(f"src/unit{number}.py", f"VALUE = {number}\n")
            self.write(f"checks/test_case{number}.py", f"import unit{number}\nDATA = 'unit{(number + 1) % count}.py'\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/unit0.py"]["tests"], [
            {"path": "checks/test_case0.py", "signals": ["import"]},
            {"path": "checks/test_case199.py", "signals": ["path"]},
        ])
        self.assertEqual(entries["src/unit57.py"]["tests"], [
            {"path": "checks/test_case56.py", "signals": ["path"]},
            {"path": "checks/test_case57.py", "signals": ["import"]},
        ])
        linked = [len(entries[f"src/unit{number}.py"]["tests"]) for number in range(count)]
        self.assertEqual(linked, [2] * count)

    def test_test_map_reads_lcov_and_cobertura_coverage(self):
        self.write("src/until.py", "LIMIT = 3\n")
        lcov = self.top / "lcov.info"
        lcov.write_text(f"SF:{self.repo / 'src/until.py'}\nDA:1,2\nend_of_record\n"
                        "SF:src/new mod.py\nDA:1,0\nend_of_record\n")
        cobertura = self.top / "coverage.xml"
        cobertura.write_text(
            f'<?xml version="1.0"?>\n<coverage><sources><source>{self.repo / "src"}</source></sources><packages>'
            '<package><classes><class filename="extra file.py"><lines><line number="1" hits="0"/></lines></class>'
            "</classes></package></packages></coverage>\n"
        )
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map", "--coverage", str(lcov), str(cobertura))

        entries = self.read_test_map(work)
        self.assertEqual((entries["src/until.py"]["covered"], entries["src/until.py"]["status"]), (True, "referenced"))
        self.assertEqual((entries["src/new mod.py"]["covered"], entries["src/new mod.py"]["status"]),
                         (False, "unreferenced"))
        self.assertEqual(entries["src/extra file.py"]["covered"], False)
        self.assertIsNone(entries["src/app.py"]["covered"])

    def test_test_map_in_merge_request_mode_reads_tests_of_the_pushed_head(self):
        self.write("tests/test_local.py", "import app\n")
        self.write("tests/test_app.py", "def test_nothing():\n    pass\n")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        work, state = self.init_review("--mr", "7")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/app.py"]["tests"], [{"path": "tests/test_app.py", "signals": ["import", "name"]}])

    def test_test_map_refuses_without_groups_or_bad_coverage(self):
        work, state = self.init_review("--whole")
        self.assertIn("record the reading groups in review.json", self.read_review_error("test-map"))
        self.group_all_source_files(work, state)
        broken = self.top / "coverage.xml"
        broken.write_text("<coverage><unclosed></coverage>")
        self.assertIn("is not valid Cobertura XML", self.read_review_error("test-map", "--coverage", str(broken)))


if __name__ == "__main__":
    unittest.main()
