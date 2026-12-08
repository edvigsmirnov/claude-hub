import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from script_case import REFUSAL, ScriptCase
from test_workflow_facts import make_assistant, make_result


def make_message(message_id, calls, time="2026-12-02T10:00:01.000Z"):
    record = make_assistant(calls, time=time)
    record["message"]["id"] = message_id
    return record


class RefusalBatchTest(ScriptCase):
    script = "refusal_batch.py"

    def test_counts_refusals_by_batch_and_lists_simple_refused_commands(self):
        self.install_rtk()
        old = "2026-11-30T10:00:00.000Z"
        self.write_transcript([
            make_message("m0", [("o1", "Bash", {"command": "git push"})], time=old),
            make_result("o1", REFUSAL, time=old),
            make_message("m1", [("a1", "Bash", {"command": "ls"}), ("a2", "Bash", {"command": "pwd"}),
                                ("a3", "Bash", {"command": "date"})]),
            make_result("a1", "ok"),
            make_result("a2", "ok"),
            make_result("a3", "ok"),
            make_message("m2", [("s1", "Bash", {"command": "git status"})]),
            make_result("s1", REFUSAL),
            make_message("m3", [("s2", "Bash", {"command": "git add . && git commit"})]),
            make_result("s2", REFUSAL),
        ])

        output = self.run_script("2026-12-01")

        self.assertEqual(output, "[(('ran', 'batch'), 3), (('refused', 'single'), 2)]\ngit status\n")

    def test_skips_when_no_hook_runs_rtk(self):
        self.install_rtk(hook_command="python3 guard.py")

        output = self.run_script("2026-12-01")

        self.assertEqual(output, "no rtk hook installed: skipped\n")


if __name__ == "__main__":
    unittest.main()
