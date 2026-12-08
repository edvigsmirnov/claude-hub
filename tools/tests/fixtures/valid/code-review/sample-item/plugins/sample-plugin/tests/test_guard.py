import subprocess
import sys
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parent.parent / "hooks" / "guard.py"


class GuardTest(unittest.TestCase):
    def test_guard_accepts_hook_input(self):
        result = subprocess.run([sys.executable, GUARD], input="{}", capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
