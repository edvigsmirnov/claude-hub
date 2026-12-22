import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "run-tests.py"
PASSING = "import unittest\n\n\nclass PassingTest(unittest.TestCase):\n    def test_passes(self):\n        pass\n"
FAILING = ("import unittest\n\n\nclass FailingTest(unittest.TestCase):\n    def test_fails(self):\n"
           "        self.fail('planted failure')\n")


class RunTestsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "tools").mkdir()
        shutil.copy(SCRIPT, self.root / "tools" / "run-tests.py")
        self.write_suite("tools/tests", PASSING)

    def write_suite(self, folder, text):
        path = self.root / folder / "test_sample.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_hub(self, *options):
        return subprocess.run([sys.executable, str(self.root / "tools" / "run-tests.py"), *options],
                              capture_output=True, text=True)

    def get_suites(self, result):
        return [line for line in result.stdout.splitlines() if line.startswith("== ")]

    def test_runs_tools_suite_first_then_item_suites_in_name_order(self):
        self.write_suite("zeta/item/skills/sample/tests", PASSING)
        self.write_suite("alpha/item/plugins/sample/tests", PASSING)

        result = self.run_hub()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.get_suites(result),
                         ["== tools/tests", "== alpha/item/plugins/sample/tests", "== zeta/item/skills/sample/tests"])

    def test_verbose_option_prints_a_line_per_test(self):
        self.assertIn("test_passes (test_sample.PassingTest.test_passes) ... ok", self.run_hub("-v").stderr)
        self.assertNotIn("test_passes", self.run_hub().stderr)

    def test_skips_hidden_editor_and_tools_subfolders(self):
        for folder in (".claude/tasks/feature-x/tests", ".idea/tests", ".vscode/tests", "tools/helpers/tests"):
            self.write_suite(folder, FAILING)

        result = self.run_hub()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.get_suites(result), ["== tools/tests"])

    def test_skips_tests_folder_without_python_tests(self):
        folder = self.root / "alpha/item/plugins/sample/tests"
        folder.mkdir(parents=True)
        (folder / "row.test.tsx").write_text("test('row', () => {})\n", encoding="utf-8")

        result = self.run_hub()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.get_suites(result), ["== tools/tests"])

    def test_failing_suite_fails_run_after_every_suite_ran(self):
        self.write_suite("alpha/item/skills/sample/tests", FAILING)
        self.write_suite("zeta/item/skills/sample/tests", PASSING)

        result = self.run_hub()

        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.get_suites(result),
                         ["== tools/tests", "== alpha/item/skills/sample/tests", "== zeta/item/skills/sample/tests"])
        self.assertEqual(result.stdout.splitlines()[-1], "failed suites: alpha/item/skills/sample/tests")


if __name__ == "__main__":
    unittest.main()
