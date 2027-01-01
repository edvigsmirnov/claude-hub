import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from script_case import ScriptCase
from test_workflow_facts import make_assistant, make_picture, make_prompt, make_result

HEADER = ("start | session | project | first | peak | turns | result chars | >20k | pictures | before first edit | "
          "prompt\n")


def make_session(start):
    return [make_prompt("go", time=start), make_assistant(time=start)]


class SessionStatsTest(ScriptCase):
    script = "session_stats.py"

    def test_row_reports_context_turns_results_and_reading_before_first_edit(self):
        self.write_transcript([
            make_prompt("add a retry"),
            make_assistant([("r1", "Read", {"file_path": "src/app.py"})], context=1000),
            make_result("r1", "x" * 98),
            make_assistant([("b1", "Bash", {"command": "make test"})], context=25000),
            make_result("b1", "y" * 20000),
            make_result("b1", [make_picture()]),
            make_assistant([("e1", "Edit", {"file_path": "src/app.py"})], context=3000),
            make_result("e1", "ok"),
        ])

        output = self.run_script("2026-12-01")

        # Result sizes are JSON lengths: 98 + 2 quotes, 20000 + 2 quotes, "[]" without the picture, "ok" + 2 quotes.
        row = "2026-12-02T10:00 | 11111111 | -work-app | 1000 | 25000 | 3 | 20108 | 1 | 1 | 20104 | add a retry\n"
        self.assertEqual(output, HEADER + row)

    def test_keeps_sessions_started_from_since_until_before_until(self):
        self.write_transcript(make_session("2026-12-01T23:59:00.000Z"), session="10000000-0000")
        self.write_transcript(make_session("2026-12-02T00:00:00.000Z"), session="20000000-0000")
        self.write_transcript(make_session("2026-12-03T00:00:00.000Z"), session="30000000-0000")

        output = self.run_script("2026-12-02T00:00", "2026-12-03T00:00")

        sessions = [line.split(" | ")[1] for line in output.splitlines()[1:]]
        self.assertEqual(sessions, ["20000000"])

    def test_leaves_out_session_without_assistant_turns(self):
        self.write_transcript([make_prompt("go")])

        output = self.run_script("2026-12-01")

        self.assertEqual(output, HEADER)


if __name__ == "__main__":
    unittest.main()
