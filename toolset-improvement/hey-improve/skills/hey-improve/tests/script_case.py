import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
SESSION = "11111111-2222-3333-4444-555555555555"
REFUSAL = "Hook PreToolUse:Bash changed this call's input; auto mode gave no verdict"
FAKE_RTK = """#!/bin/sh
case "$3" in
    git*) echo "rtk $3" ;;
    *) echo "No rewrite" ;;
esac
"""


class ScriptCase(unittest.TestCase):
    """Runs one script of `scripts/` as a command, with a temporary home, Claude folder and PATH."""
    script = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.home = root / "home"
        self.claude_dir = root / "claude"
        self.projects = self.claude_dir / "projects"
        self.bin = root / "bin"
        for path in (self.home, self.projects, self.bin):
            path.mkdir(parents=True)
        self.home_prefix = re.sub(r"[^A-Za-z0-9]", "-", str(self.home))

    def write_transcript(self, records, project="-work-app", session=SESSION, raw_lines=()):
        path = self.projects / (self.home_prefix + project) / f"{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(record) for record in records] + list(raw_lines)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def install_rtk(self, hook_command="rtk hook claude"):
        rtk = self.bin / "rtk"
        rtk.write_text(FAKE_RTK, encoding="utf-8")
        rtk.chmod(0o755)
        hooks = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": hook_command}]}]}
        (self.claude_dir / "settings.json").write_text(json.dumps({"hooks": hooks}), encoding="utf-8")

    def run_script(self, *arguments):
        environment = dict(os.environ, HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.claude_dir), PATH=str(self.bin))
        result = subprocess.run([sys.executable, str(SCRIPTS / self.script), *arguments],
                                capture_output=True, text=True, env=environment)
        self.assertEqual(result.returncode, 0, f"{self.script} failed:\n{result.stderr}")
        return result.stdout
