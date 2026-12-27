import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent / "hooks" / "hooks.json"


@unittest.skipUnless(shutil.which("bash"), "Claude Code starts these hooks through bash")
class RemovedItemTest(unittest.TestCase):
    def test_hooks_whose_script_is_gone_block_nothing(self):
        # Claude Code takes only exit code 2 as a refusal, which is also what Python returns for a missing script.
        events = json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]
        with tempfile.TemporaryDirectory() as folder:
            environment = {**os.environ, "CLAUDE_PLUGIN_ROOT": folder}
            for event in ("UserPromptSubmit", "Stop"):
                with self.subTest(event=event):
                    command = events[event][0]["hooks"][0]["command"]
                    result = subprocess.run(["bash", "-c", command], input="{}", env=environment, capture_output=True,
                                            text=True, check=False)
                    self.assertEqual((result.returncode, result.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
