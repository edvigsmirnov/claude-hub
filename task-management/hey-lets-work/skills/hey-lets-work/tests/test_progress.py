import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "progress.py"
# progress.py imports its neighbour taskview.py.
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("progress", SCRIPT)
progress = importlib.util.module_from_spec(spec)
spec.loader.exec_module(progress)

# Prints its lines, then waits until its own progress file shows `expected` fields; exits 0 when it does, 9 after 10 s.
WAIT_FOR_FIELDS = """
import glob, json, sys, time
lines, expected = json.loads(sys.argv[1]), json.loads(sys.argv[2])
print("\\n".join(lines))
deadline = time.monotonic() + 10
while time.monotonic() < deadline:
    for path in glob.glob(sys.argv[3] + "/*.json"):
        fields = json.load(open(path))
        if all(fields.get(name) == value for name, value in expected.items()):
            sys.exit(0)
    time.sleep(0.02)
print("last fields", fields)
sys.exit(9)
"""


def read_lines(run, lines):
    for line in lines:
        run.read_line(line)
    return run.fields


class RunProgressTest(unittest.TestCase):
    def test_count_comes_from_output_line_without_patterns(self):
        for line, expected in (
            ("item 3 of 40", (3, 40)),
            ("[3/40] compiling", (3, 40)),
            ("40 of 40", (40, 40)),
            ("9 of 3 lives", (None, None)),
            ("src/3/40/file.py", (None, None)),
            ("no numbers", (None, None)),
        ):
            with self.subTest(line=line):
                fields = read_lines(progress.RunProgress("t"), [line])
                self.assertEqual((fields.get("done"), fields["total"]), expected)

    def test_planned_count_without_countable_output_has_no_finished_count(self):
        fields = read_lines(progress.RunProgress("t", unit="files", total=12), ["loading", "Inspecting A.cs"])
        self.assertEqual((fields.get("done"), fields["total"]), (None, 12))

    def test_done_pattern_counts_from_zero(self):
        fields = read_lines(progress.RunProgress("t", total=3, done=re.compile("^ok")), ["loading"])
        self.assertEqual((fields["done"], fields["total"]), (0, 3))

    def test_time_of_the_count_moves_only_when_the_count_does(self):
        for options, lines in (({"done": re.compile("^ok")}, ["ok", "text", "ok"]), ({}, ["1/9", "1/9", "2/9"])):
            with self.subTest(lines=lines), unittest.mock.patch.object(progress.time, "time", side_effect=[100, 110, 120]):
                run = progress.RunProgress("t", **options)
                times = [read_lines(run, [line])["doneAt"] for line in lines]
                self.assertEqual(times, [110, 110, 120])

    def test_done_lines_are_counted_and_failed_ones_named(self):
        run = progress.RunProgress(
            "t", total=3, done=re.compile(r"^(\S+) \.\.\. (?:ok|FAIL)"), failed=re.compile(r"\.\.\. FAIL")
        )
        fields = read_lines(run, ["test_a ... ok", "noise 1 of 9", "test_b ... FAIL"])
        self.assertEqual((fields["done"], fields["total"], fields["failed"]), (2, 3, ["test_b"]))

    def test_now_line_sets_current_item(self):
        run = progress.RunProgress("t", now=re.compile(r"^== (\S+)"))
        self.assertEqual(read_lines(run, ["== first", "text", "== second"])["now"], "second")

    def test_next_item_finishes_the_one_before_with_its_result(self):
        run = progress.RunProgress(
            "t", items=["a", "b", "c"], now=re.compile(r"^== (\S+)"), failed=re.compile(r"^FAILED")
        )
        fields = read_lines(run, ["== a", "== b", "FAILED (failures=1)", "== c"])
        self.assertEqual([item.get("result") for item in fields["items"]], ["ok", "failed", None])
        self.assertEqual(fields["now"], "c")

    def test_count_inside_items_keeps_both(self):
        run = progress.RunProgress(
            "t", total=9, items=["a", "b"], now=re.compile(r"^== (\S+)"),
            done=re.compile(r"^(\S+) \.\.\. (?:ok|FAIL)$"), failed=re.compile(r"\.\.\. FAIL$"),
        )
        fields = read_lines(run, ["== a", "test_1 ... ok", "test_2 ... FAIL", "== b", "test_3 ... ok"])
        self.assertEqual((fields["done"], fields["total"], fields["failed"]), (3, 9, ["test_2"]))
        self.assertEqual([item.get("result") for item in fields["items"]], ["failed", None])

    def test_finished_item_keeps_the_seconds_it_ran(self):
        with unittest.mock.patch.object(progress.time, "time", side_effect=[100, 110, 115.5]):
            run = progress.RunProgress("t", items=["a", "b"], now=re.compile(r"^== (\S+)"))
            fields = read_lines(run, ["== a", "== b"])
        self.assertEqual(fields["items"], [{"name": "a", "result": "ok", "seconds": 5.5}, {"name": "b"}])

    def test_now_line_with_unknown_item_changes_nothing(self):
        run = progress.RunProgress("t", items=["a", "b"], now=re.compile(r"^== (\S+)"))
        fields = read_lines(run, ["== a", "== other"])
        self.assertEqual((fields["now"], fields["items"]), ("a", [{"name": "a"}, {"name": "b"}]))


class RunCommandTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.folder = self.home / ".cache" / "hey-lets-work" / "progress"
        self.environment = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_PID": "4242"}

    def run_script(self, *arguments):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "run", *arguments], env=self.environment, capture_output=True, text=True, timeout=30
        )

    def run_and_wait_for(self, options, lines, expected):
        waiter = [sys.executable, "-c", WAIT_FOR_FIELDS, json.dumps(lines), json.dumps(expected), str(self.folder)]
        result = self.run_script("title", *options, "--", *waiter)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_file_shows_the_run_while_it_runs(self):
        self.run_and_wait_for(
            ["--unit", "files"], ["2 of 5"],
            {"title": "title", "unit": "files", "claudePid": "4242", "done": 2, "total": 5, "failed": []},
        )

    def test_carriage_return_ends_a_line(self):
        self.run_and_wait_for([], ["1 of 5\r2 of 5\r"], {"done": 2, "total": 5})

    def test_output_without_line_end_counts_as_progress(self):
        code = (
            "import glob, json, sys, time\n"
            "read = lambda: json.load(open(glob.glob(sys.argv[1] + '/*.json')[0]))['updatedAt']\n"
            "before, deadline = read(), time.monotonic() + 10\n"
            "print('.', end='', flush=True)\n"
            "while read() == before and time.monotonic() < deadline: time.sleep(0.02)\n"
            "sys.exit(0 if read() > before else 9)\n"
        )
        self.assertEqual(self.run_script("t", "--", sys.executable, "-c", code, str(self.folder)).returncode, 0)

    def test_file_is_deleted_at_the_end(self):
        self.assertEqual(self.run_script("t", "--", sys.executable, "-c", "print(1)").returncode, 0)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_output_and_exit_code_pass_through(self):
        code = "import sys; print('out', flush=True); print('err', file=sys.stderr); sys.exit(3)"
        result = self.run_script("t", "--", sys.executable, "-c", code)
        self.assertEqual((result.returncode, result.stdout), (3, "out\nerr\n"))

    def test_missing_command_exits_127_and_names_it(self):
        result = self.run_script("t", "--", "no-such-command-here")
        self.assertEqual(result.returncode, 127)
        self.assertIn("cannot run no-such-command-here", result.stderr)

    def test_wrong_arguments_are_refused(self):
        for arguments, message in (
            (["t"], "no command"),
            (["t", "--"], "no command"),
            (["t", "--done", "(", "--", "true"], "not a regular expression"),
            (["t", "--items", "a,b", "--", "true"], "--items needs --now"),
            (["t", "--items", "a", "--now", "a", "--total", "3", "--", "true"], "--total with --items needs --done"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_script(*arguments)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)

    @unittest.skipIf(os.name == "nt", "signals of POSIX systems")
    def test_terminated_run_ends_its_command_and_deletes_the_file(self):
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), "run", "t", "--", sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)"],
            env=self.environment, stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline(), "up\n")
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(timeout=10), 128 + signal.SIGTERM)
        self.assertEqual(list(self.folder.iterdir()), [])

    @unittest.skipIf(os.name == "nt", "signals of POSIX systems")
    def test_run_ends_with_its_command_when_a_background_process_keeps_the_output_open(self):
        code = (
            "import subprocess, sys\n"
            "left = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'])\n"
            "print(left.pid)\n"
            "sys.exit(3)\n"
        )
        result = self.run_script("t", "--", sys.executable, "-c", code)
        self.assertEqual(result.returncode, 3)
        # Raises ProcessLookupError when the run waited for the background process.
        os.kill(int(result.stdout), signal.SIGKILL)

    @unittest.skipIf(os.name == "nt", "signals of POSIX systems")
    def test_interrupted_run_passes_the_last_output_on(self):
        # sigwait also takes a signal that came before it; a sleep would miss one that arrives just before it starts.
        code = (
            "import signal, sys\n"
            "signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})\n"
            "print('up', flush=True)\n"
            "signal.sigwait({signal.SIGINT})\n"
            "print('x' * 200000)\n"
            "sys.exit(7)\n"
        )
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), "run", "t", "--", sys.executable, "-c", code],
            env=self.environment, stdout=subprocess.PIPE, text=True, start_new_session=True,
        )
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline(), "up\n")
        os.killpg(process.pid, signal.SIGINT)
        output, _ = process.communicate(timeout=10)
        self.assertEqual((process.returncode, len(output)), (7, 200001))

    def test_command_runs_when_the_progress_folder_cannot_be_made(self):
        (self.home / ".cache").mkdir()
        (self.home / ".cache" / "hey-lets-work").write_text("a file in place of the folder")
        result = self.run_script("t", "--", sys.executable, "-c", "import sys; print('out'); sys.exit(3)")
        self.assertEqual((result.returncode, result.stdout), (3, "out\n"))
        self.assertIn("the progress may not be shown", result.stderr)

    def test_files_older_than_a_day_are_deleted_by_the_next_run(self):
        self.folder.mkdir(parents=True)
        old, recent = self.folder / "run-1.json", self.folder / "run-2.json"
        for path, age in ((old, 25 * 3600), (recent, 23 * 3600)):
            path.write_text("{}")
            os.utime(path, (time.time() - age,) * 2)
        self.run_script("t", "--", sys.executable, "-c", "pass")
        self.assertEqual(list(self.folder.iterdir()), [recent])


if __name__ == "__main__":
    unittest.main()
