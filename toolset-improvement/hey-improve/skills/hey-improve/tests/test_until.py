import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from script_case import ScriptCase
from test_workflow_facts import make_assistant, make_picture, make_prompt, make_result


class UntilTest(ScriptCase):
    script = "until.py"

    def test_lists_each_result_size_and_call_until_context_passes_cap(self):
        path = self.write_transcript([
            make_prompt("look around"),
            make_assistant([("b1", "Bash", {"command": "ls -la", "description": "List files"}),
                            ("g1", "Grep", {"pattern": "TODO"})], context=1000),
            make_result("b1", "ok"),
            make_result("g1", "none"),
            make_assistant([("r1", "Read", {"file_path": "/src/app.py"})], context=5000),
            make_result("r1", "content"),
        ])

        output = self.run_script(str(path), "2000")

        self.assertEqual(output, '      4 Bash ls -la\n      6 Grep {"pattern": "TODO"}\nCAP 5000\n')

    def test_a_result_with_pictures_shows_their_number_and_the_size_without_them(self):
        path = self.write_transcript([
            make_assistant([("r1", "Read", {"file_path": "/src/icon.png"})], context=1000),
            make_result("r1", [make_picture(), make_picture()]),
        ])

        output = self.run_script(str(path), "2000")

        self.assertEqual(output, "      2 Read /src/icon.png [pictures: 2]\n")

    def test_lists_user_text_over_3000_characters_and_ignores_partial_line(self):
        long_text = "word " * 700
        message = {"role": "user", "content": [{"type": "text", "text": long_text}, {"type": "text", "text": "z" * 3000}]}
        path = self.write_transcript([{"type": "user", "timestamp": "2026-12-02T10:00:00.000Z", "message": message}],
                                     raw_lines=['{"type": "assistant", "mess'])

        output = self.run_script(str(path), "2000")

        self.assertEqual(output, "   3500 TEXT " + "word " * 16 + "\n")


if __name__ == "__main__":
    unittest.main()
