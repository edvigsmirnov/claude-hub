import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from script_case import ScriptCase
from test_workflow_facts import make_assistant, make_prompt


class FirstUsageTest(ScriptCase):
    script = "first_usage.py"

    def test_row_shows_start_first_context_assistant_count_and_first_real_prompt(self):
        command = dict(make_prompt("<command-name>/clear</command-name>", time="2026-12-02T09:59:00.000Z"), isMeta=True)
        records = [command, make_prompt("fix the\nlogin form"), make_assistant(context=1200),
                   make_assistant(context=3400, time="2026-12-02T10:01:00.000Z")]
        path = self.write_transcript(records, raw_lines=['{"type": "assistant", "mess'])

        output = self.run_script(str(path.parent))

        self.assertEqual(output, "2026-12-02T09:59:00.000Z | 11111111 | 1200 | 2 | fix the login form\n")

    def test_prompt_is_cut_at_70_characters(self):
        path = self.write_transcript([make_prompt("a" * 70 + "b"), make_assistant()])

        output = self.run_script(str(path.parent))

        self.assertEqual(output.split(" | ")[-1], "a" * 70 + "\n")

    def test_lists_last_40_sessions_by_start(self):
        for index in reversed(range(41)):
            time = f"2026-12-02T10:{index:02d}:00.000Z"
            path = self.write_transcript([make_prompt("go", time=time), make_assistant(time=time)],
                                         session=f"{index:08d}-0000-0000-0000-000000000000")

        output = self.run_script(str(path.parent))

        sessions = [line.split(" | ")[1] for line in output.splitlines()]
        self.assertEqual(sessions, [f"{index:08d}" for index in range(1, 41)])


if __name__ == "__main__":
    unittest.main()
