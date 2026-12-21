import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import shell_edits
from script_case import ScriptCase
from test_workflow_facts import make_assistant

KIND_CASES = [
    ("sed -i 's/a/b/' src/app.py", "in-place"),
    ("perl -pi -e 's/a/b/' src/app.py", "in-place"),
    ("echo x > src/app.py", "redirect"),
    ("echo x >> notes.txt", "redirect"),
    ("echo x | tee -a src/out.txt", "tee"),
    ("python3 -c \"open('src/a.py', 'w').write('x')\"", "python"),
    ("ls > /dev/null", None),
    ("make 2>&1 | tail -5", None),
    ("echo 'a > b'", None),
    ("OUT=/tmp/run.txt; echo x > $OUT", None),
    ("git status", None),
]
TARGET_CASES = [
    ("sed -i 's/a/b/' .claude/tasks/feature-x/PLAN.md", "task state"),
    ("echo done >> LOG.md", "task state"),
    ("echo '{}' > .git/hey-review-my-code/review-1/review.json", "task state"),
    ("echo '{}' > .git/hey-review-my-work/review-1/review.json", "task state"),
    ("echo x > ~/.cache/tool/out.txt", "temporary"),
    ("sed -i 's/a/b/' src/app.py", "source"),
]


class ClassifyTest(unittest.TestCase):
    def test_get_kind_names_the_write_form_or_none(self):
        for command, kind in KIND_CASES:
            with self.subTest(command=command):
                self.assertEqual(shell_edits.get_kind(command), kind)

    def test_get_target_class_separates_task_state_temporary_and_source(self):
        for command, target_class in TARGET_CASES:
            with self.subTest(command=command):
                self.assertEqual(shell_edits.get_target_class(command), target_class)


class ShellEditsTest(ScriptCase):
    script = "shell_edits.py"

    def test_counts_source_edits_and_file_tools_before_and_after_cut(self):
        before = "2026-12-02T10:00:00.000Z"
        after = "2026-12-02T13:00:00.000Z"
        self.write_transcript([
            make_assistant([("o1", "Bash", {"command": "sed -i 's/a/b/' src/old.py"})], time="2026-11-30T10:00:00.000Z"),
            make_assistant([("e1", "Edit", {}),
                            ("b1", "Bash", {"command": "sed -i 's/a/b/' src/app.py"}),
                            ("b2", "Bash", {"command": "echo x >> .claude/tasks/feature-x/LOG.md"})], time=before),
            make_assistant([("w1", "Write", {}), ("w2", "Write", {}), ("w3", "Write", {}),
                            ("b3", "Bash", {"command": "echo x > src/b.py"}),
                            ("b4", "Bash", {"command": "echo x | tee src/c.txt"}),
                            ("b5", "Bash", {"command": "git status"})], time=after),
        ])

        output = self.run_script("2026-12-01", "2026-12-02T12:00", "--samples", "1")

        self.assertEqual(output.splitlines(), [
            "before: source shell edits 1 {'in-place': 1, 'redirect': 0, 'tee': 0, 'python': 0}, task state 1, "
            "temporary 0; Edit/Write 1; source shell share 50.0%",
            "    11111111 sed -i 's/a/b/' src/app.py",
            "after: source shell edits 2 {'in-place': 0, 'redirect': 1, 'tee': 1, 'python': 0}, task state 0, "
            "temporary 0; Edit/Write 3; source shell share 40.0%",
            "    11111111 echo x | tee src/c.txt",
        ])


if __name__ == "__main__":
    unittest.main()
