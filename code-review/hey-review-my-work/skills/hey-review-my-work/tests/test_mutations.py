"""Tests for review_tool/mutations.py: python3 -m unittest discover -s tests"""
import base64
import json
import os
import signal
import sys
import time
import unittest
from pathlib import Path

from review_case import RepositoryTestCase


class MutationsTest(RepositoryTestCase):
    def test_mutate_records_results_and_restores_each_file(self):
        work, _state = self.init_review()
        worktree = Path(self.review("worktree", "create").strip().removeprefix("worktree: "))
        original = (worktree / "src/app.py").read_text()
        check = f'"{sys.executable}" -c "exec(open(\'src/app.py\').read()); raise SystemExit(run() != 2)"'
        sleep = f'"{sys.executable}" -c "exec(open(\'src/app.py\').read()); import time; time.sleep(30 * (run() == 3))"'
        broken = f'"{sys.executable}" -c "raise SystemExit(1)"'
        entry = {"group": "app", "path": "src/app.py", "command": check}
        spec = [
            dict(entry, find="return 2", replace="return 3", note="returns 3"),
            dict(entry, find="def run():", replace="def run():  ", note="adds spaces"),
            dict(entry, find="return 9", replace="return 3", note="missing text"),
            dict(entry, find="r", replace="x", note="repeated text"),
            dict(entry, find="return 2", replace="return 3", note="hangs", command=sleep),
            dict(entry, path="../outside.py", find="x", replace="y", note="outside"),
            dict(entry, find="return 2", replace="return 3", note="fails unmutated", command=broken),
        ]
        spec_path = work / "scratch" / "spec.json"
        spec_path.parent.mkdir()
        spec_path.write_text(json.dumps(spec))

        started = time.monotonic()
        output = self.review("mutate", str(spec_path), "--timeout", "2")
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((worktree / "src/app.py").read_text(), original)
        results = json.loads((work / "mutations.json").read_text())
        self.assertEqual([result["result"] for result in results], [
            "caught", "survived", "Not run: find text occurs 0 times in src/app.py",
            "Not run: find text occurs 3 times in src/app.py", "Not run: timed out after 2 seconds",
            "Not run: mutation ../outside.py: give a path inside the repo, relative to its top folder",
            "Not run: command fails without a mutation (log 7-unmutated.log)",
        ])
        self.assertEqual(results[0], {"group": "app", "change": "src/app.py:2 returns 3", "command": check,
                                      "result": "caught",
                                      "mutation": {"path": "src/app.py", "find": "return 2", "replace": "return 3"}})
        self.assertEqual(results[1]["change"], "src/app.py:1 adds spaces")
        self.assertEqual(results[2]["change"], "src/app.py missing text")
        self.assertIn("caught    src/app.py:2 returns 3  [app; log 1.log]", output)

    def test_mutate_rerun_replaces_result_of_same_mutation_in_place(self):
        work, _state = self.init_review()
        self.create_worktree()
        check = f'"{sys.executable}" -c "exec(open(\'src/app.py\').read()); raise SystemExit(run() != 2)"'
        entry = {"group": "app", "path": "src/app.py", "command": check}
        spec = [
            dict(entry, find="return 2", replace="return 3", note="returns 3"),
            dict(entry, find="def run():", replace="def run():  ", note="adds spaces"),
        ]
        self.review("mutate", str(self.write_mutation_spec(work, spec)))

        self.review("mutate", str(self.write_mutation_spec(work, [dict(spec[0], note="returns 3 again")])))

        results = json.loads((work / "mutations.json").read_text())
        self.assertEqual([(result["change"], result["result"]) for result in results], [
            ("src/app.py:2 returns 3 again", "caught"), ("src/app.py:1 adds spaces", "survived"),
        ])

    @unittest.skipIf(os.name == "nt", "kill and $PPID need a POSIX shell")
    def test_mutate_stopped_by_sigterm_restores_file_and_leaves_no_record(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        spec_path = self.write_kill_spec(work, "TERM")

        self.review("mutate", str(spec_path), expect=-signal.SIGTERM)

        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((work / "mutation-active.json").exists())

    @unittest.skipIf(os.name == "nt", "kill and $PPID need a POSIX shell")
    def test_mutate_killed_leaves_record_that_next_worktree_command_restores(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.review("mutate", str(self.write_kill_spec(work, "KILL")), expect=-9)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 3\n")
        self.assertIn("unfinished mutation: src/app.py", self.review("status").splitlines())

        output = self.review("patch", "save", "B1", expect=2)

        self.assertIn("restored the unfinished mutation of src/app.py", output)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((work / "mutation-active.json").exists())
        self.assertFalse((work / "fixes" / "B1.patch").exists())

    def test_worktree_commands_leave_mutation_of_running_mutate_in_place(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        (worktree / "src/app.py").write_text("def run():\n    return 3\n")
        original = base64.b64encode(b"def run():\n    return 2\n").decode("ascii")
        # This test process stands in for the mutate run that is still testing the mutation.
        record = {"path": "src/app.py", "original": original, "pid": os.getpid()}
        (work / "mutation-active.json").write_text(json.dumps(record))
        expected = f"mutate (process {os.getpid()}) is still testing a mutation of src/app.py; retry when it ends"
        for arguments in (["worktree", "create"], ["worktree", "reset"], ["worktree", "remove"],
                          ["patch", "save", "B1"]):
            with self.subTest(arguments=arguments):
                self.assertIn(expected, self.read_review_error(*arguments))
                self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 3\n")
                self.assertTrue((work / "mutation-active.json").is_file())

    def test_mutate_refuses_bad_spec_and_missing_worktree(self):
        work, _state = self.init_review()
        spec_path = work / "spec.json"
        spec_path.write_text(json.dumps([{"group": "app", "path": "src/app.py"}]))
        self.assertIn("no worktree", self.read_review_error("mutate", str(spec_path)))
        self.review("worktree", "create")
        error = self.read_review_error("mutate", str(spec_path))
        self.assertIn("entry 0: missing text for find, replace, command, note", error)


if __name__ == "__main__":
    unittest.main()
