import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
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
        # Python 3.10 leaves the test name out of the brackets.
        self.assertRegex(self.run_hub("-v").stderr, r"test_passes \(test_sample\.PassingTest(\.test_passes)?\) \.\.\. ok")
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

    def test_skipped_tests_are_counted_in_the_suite_line_and_the_last_line(self):
        self.write_suite("alpha/item/skills/sample/tests",
                         PASSING + "\n    @unittest.skip('a tool is missing')\n    def test_skipped(self):\n        pass\n")

        result = self.run_hub()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("2 tests, ok, 1 skipped", result.stdout.splitlines())
        self.assertRegex(result.stdout.splitlines()[-1], r"^3 tests in \d+ s, 1 skipped$")

    def test_failure_output_names_the_failed_test(self):
        self.write_suite("alpha/item/skills/sample/tests", FAILING)

        result = self.run_hub()

        self.assertIn("FAIL: test_fails (test_sample.FailingTest", result.stderr)
        self.assertIn("AssertionError: planted failure", result.stderr)

    def test_suite_split_over_several_processes_runs_every_test_once(self):
        runs = self.root / "runs"
        runs.mkdir()
        test = ("    def test_{0}(self):\n        with open({1!r} + '/{0}', 'a') as log:\n            log.write('x')\n")
        tests = "\n".join(test.format(number, str(runs)) for number in range(45))
        self.write_suite("alpha/item/skills/sample/tests",
                         f"import unittest\n\n\nclass ManyTest(unittest.TestCase):\n{tests}")

        result = self.run_hub()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({path.name: path.read_text() for path in runs.iterdir()},
                         {str(number): "x" for number in range(45)})
        self.assertIn("45 tests, ok", result.stdout.splitlines())

    def test_jobs_option_runs_that_many_suites_at_once(self):
        folders = {name: self.root / name / "item/skills/sample/tests" for name in ("alpha", "zeta")}
        for name, other in (("alpha", "zeta"), ("zeta", "alpha")):
            self.write_suite(folders[name], f"""import pathlib
import time
import unittest


class MeetingTest(unittest.TestCase):
    def test_meets_the_other_suite(self):
        pathlib.Path("started").touch()
        deadline = time.monotonic() + 20
        while not pathlib.Path({str(folders[other] / "started")!r}).exists():
            self.assertLess(time.monotonic(), deadline, "the other suite did not start")
            time.sleep(0.01)
""")

        result = self.run_hub("--jobs", "2")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_suite_that_does_not_load_or_holds_no_test_fails_the_run(self):
        cases = (("import error", "import no_such_module\n", "No module named 'no_such_module'"),
                 ("no test", "VALUE = 1\n", "no tests found"))
        for name, text, message in cases:
            with self.subTest(case=name):
                self.write_suite("alpha/item/skills/sample/tests", text)

                result = self.run_hub()

                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout.splitlines()[-1], "failed suites: alpha/item/skills/sample/tests")

    def test_suite_whose_tests_have_no_importable_id_passes(self):
        cases = (("file that skips itself", "import unittest\n\nraise unittest.SkipTest('a tool is missing')\n",
                  "1 tests, ok, 1 skipped"),
                 ("tests built while loading",
                  "import unittest\n\n\ndef load_tests(loader, tests, pattern):\n"
                  "    return unittest.TestSuite([unittest.FunctionTestCase(lambda: None) for _ in range(3)])\n",
                  "3 tests, ok"))
        for name, text, suite_line in cases:
            with self.subTest(case=name):
                self.write_suite("alpha/item/skills/sample/tests", text)

                result = self.run_hub()

                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(suite_line, result.stdout.splitlines())

    def test_text_that_a_suite_prints_does_not_change_its_result(self):
        skipping = PASSING.replace("    def test_passes", "    @unittest.skip('a tool is missing')\n    def test_passes")
        cases = (("print without a line end while loading", "print('loading', end='')\n"),
                 ("bytes that are not UTF-8", "import sys\nsys.stdout.buffer.write(b'\\xff')\n"),
                 ("print at the process end", "import atexit\natexit.register(print, 'end')\n"),
                 ("error output at the process end",
                  "import atexit\nimport sys\natexit.register(print, 'end', file=sys.stderr)\n"))
        for name, printing in cases:
            with self.subTest(case=name):
                self.write_suite("alpha/item/skills/sample/tests", printing + skipping)

                result = self.run_hub()

                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("1 tests, ok, 1 skipped", result.stdout.splitlines())

    def test_suite_whose_process_ends_early_fails_the_run(self):
        cases = (("while loading", "import os\nos._exit(0)\n"),
                 ("during a test", PASSING.replace("        pass\n", "        import os; os._exit(0)\n")))
        for name, text in cases:
            with self.subTest(case=name):
                self.write_suite("alpha/item/skills/sample/tests", text)

                result = self.run_hub()

                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.splitlines()[-1], "failed suites: alpha/item/skills/sample/tests")

    def test_folder_argument_limits_the_run_to_the_suites_inside_it(self):
        self.write_suite("alpha/item/skills/sample/tests", PASSING)
        self.write_suite("zeta/item/skills/sample/tests", FAILING)

        result = self.run_hub(str(self.root / "alpha/item"))

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.get_suites(result), ["== alpha/item/skills/sample/tests"])

    @unittest.skipIf(os.name == "nt", "process groups of POSIX systems")
    def test_interrupt_starts_no_waiting_test(self):
        runs = self.root / "runs"
        runs.mkdir()
        test = ("    def test_{0:02}(self):\n        open({1!r} + '/{0}', 'w').close()\n"
                "        if {0} == 0:\n            signal.pause()\n")
        tests = "\n".join(test.format(number, str(runs)) for number in range(45))
        self.write_suite("alpha/item/skills/sample/tests",
                         f"import signal\nimport unittest\n\n\nclass ManyTest(unittest.TestCase):\n{tests}")
        command = [sys.executable, str(self.root / "tools" / "run-tests.py"), "--jobs", "1"]
        # A background job of a shell script ignores SIGINT, and the runner would inherit that and never end.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        runner = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
        self.addCleanup(runner.wait)
        while not (runs / "0").exists() and runner.poll() is None:
            time.sleep(0.01)

        os.killpg(runner.pid, signal.SIGINT)
        runner.wait()

        self.assertEqual([path.name for path in runs.iterdir()], ["0"])

    def test_wrong_arguments_run_no_test(self):
        cases = (("unknown option", ["--fast"], "unrecognized arguments: --fast"),
                 ("zero jobs", ["--jobs", "0"], "--jobs needs at least 1"),
                 ("folder without a suite", [str(self.root / "alpha")], "no test suite in"))
        for name, options, message in cases:
            with self.subTest(case=name):
                result = self.run_hub(*options)

                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.get_suites(result), [])


if __name__ == "__main__":
    unittest.main()
