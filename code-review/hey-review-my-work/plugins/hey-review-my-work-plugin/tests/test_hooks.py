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
    def test_a_hook_whose_script_is_gone_blocks_nothing(self):
        # Claude Code takes only exit code 2 as a refusal, which is also what Python returns for a missing script.
        command = json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]["Stop"][0]["hooks"][0]["command"]
        with tempfile.TemporaryDirectory() as folder:
            environment = {**os.environ, "CLAUDE_PLUGIN_ROOT": folder}
            result = subprocess.run(["bash", "-c", command], input="{}", env=environment, capture_output=True,
                                    text=True, check=False)
        self.assertEqual((result.returncode, result.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
