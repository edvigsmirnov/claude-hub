import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from script_case import REFUSAL, ScriptCase
from test_workflow_facts import make_assistant, make_prompt, make_result


class RewriteRateTest(ScriptCase):
    script = "rewrite_rate.py"

    def test_counts_calls_by_mode_rewrite_and_refusal_with_command_shapes(self):
        self.install_rtk()
        old = "2026-11-30T10:00:00.000Z"
        self.write_transcript([
            make_assistant([("o1", "Bash", {"command": "git push"})], time=old),
            make_result("o1", REFUSAL, time=old),
            dict(make_prompt("commit it"), permissionMode="auto"),
            make_assistant([("c1", "Bash", {"command": "git status"}),
                            ("c2", "Bash", {"command": "git log && git diff"}),
                            ("c3", "Bash", {"command": "ls"}),
                            ("c4", "Bash", {"command": "git add .\ngit commit -m x"})]),
            make_result("c1", REFUSAL),
            make_result("c2", "ok"),
            make_result("c3", "ok"),
            make_result("c4", "ok"),
        ])

        output = self.run_script("2026-12-01")

        self.assertEqual(output.splitlines(), [
            "mode=auto rewritten=False refused=False: 1",
            "mode=auto rewritten=True refused=False: 2",
            "mode=auto rewritten=True refused=True: 1",
            "refused by shape [('simple', 1)]",
            "passed by shape [('compound', 1), ('multiline', 1)]",
        ])

    def test_skips_when_no_hook_runs_rtk(self):
        self.install_rtk(hook_command="python3 guard.py")

        output = self.run_script("2026-12-01")

        self.assertEqual(output, "no rtk hook installed: skipped\n")

    def test_skips_when_rtk_is_not_installed(self):
        self.install_rtk()
        (self.bin / "rtk").unlink()

        output = self.run_script("2026-12-01")

        self.assertEqual(output, "no rtk hook installed: skipped\n")


if __name__ == "__main__":
    unittest.main()
