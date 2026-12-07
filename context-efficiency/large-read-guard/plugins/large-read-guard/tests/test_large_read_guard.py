import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "large-read-guard.py"
BIG = "x" * 25_000
SMALL = "x" * 5_000


def run_hook(payload):
    result = subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, check=True,
    )
    if not result.stdout.strip():
        return None
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


def read_payload(content, **tool_input):
    return {
        "tool_name": "Read",
        "tool_input": {"file_path": "/repo/src/big.py", **tool_input},
        "tool_response": {"type": "text", "file": {"filePath": "/repo/src/big.py", "content": content}},
    }


def bash_payload(command, stdout):
    return {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False},
    }


class LargeReadGuardTest(unittest.TestCase):
    def test_read_without_limit_warns(self):
        note = run_hook(read_payload(BIG))
        self.assertIn("Large read: /repo/src/big.py returned 25k characters", note)

    def test_read_with_limit_is_quiet(self):
        self.assertIsNone(run_hook(read_payload(BIG, offset=1, limit=400)))

    def test_small_read_is_quiet(self):
        self.assertIsNone(run_hook(read_payload(SMALL)))

    def test_shell_reads_warn(self):
        for command in ("cat -n src/a.py", "rtk read src/a.py", "cd /repo && sed -n 1,900p a.py",
                        "head -2000 a.py | tail -50", "rtk proxy cat a.py", "nl a.py"):
            with self.subTest(command=command):
                self.assertIsNotNone(run_hook(bash_payload(command, BIG)))

    def test_other_shell_output_is_quiet(self):
        for command in ("pytest -q", "git diff", "catalog --list", "python3 concat.py", "read -r line",
                        "pytest -q 2>&1; cat ACTIVE", "git log -p | head -3000"):
            with self.subTest(command=command):
                self.assertIsNone(run_hook(bash_payload(command, BIG)))

    def test_small_shell_read_is_quiet(self):
        self.assertIsNone(run_hook(bash_payload("cat a.py", SMALL)))

    def test_other_tools_and_bad_input_are_quiet(self):
        self.assertIsNone(run_hook({"tool_name": "Grep", "tool_input": {}, "tool_response": BIG}))
        result = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
