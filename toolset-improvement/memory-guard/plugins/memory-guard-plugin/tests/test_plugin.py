import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SKILL = PLUGIN.parent.parent / "skills" / "memory-guard"


def find_bash():
    if sys.platform != "win32":
        return shutil.which("bash")
    # Claude Code uses the bash of Git; the first one on PATH may be that of WSL.
    shells = [folder / "bin" / "bash.exe" for folder in Path(shutil.which("git") or "").parents]
    return next((str(shell) for shell in shells if shell.exists()), None)


@unittest.skipUnless(find_bash(), "Claude Code starts these commands through bash")
class InstalledPluginTest(unittest.TestCase):
    """Runs the plugin from a folder with a space, laid out as after an install."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.skills = self.home / "claude folder" / "skills"
        self.plugin = self.skills / PLUGIN.name
        ignored = shutil.ignore_patterns("tests", "__pycache__")
        shutil.copytree(PLUGIN, self.plugin, ignore=ignored)
        shutil.copytree(SKILL, self.skills / SKILL.name, ignore=ignored)

    def run_bash(self, command, text=""):
        environment = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home),
                       "CLAUDE_PLUGIN_ROOT": self.plugin.as_posix()}
        environment.pop("CLAUDE_PID", None)
        return subprocess.run([find_bash(), "-c", command], input=text, env=environment, capture_output=True,
                              encoding="utf-8", check=False)

    def run_hook(self, event, **fields):
        hooks = json.loads((self.plugin / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        return self.run_bash(hooks[event][0]["hooks"][0]["command"], json.dumps({"hook_event_name": event, **fields}))

    def test_heavy_runs_a_command_and_returns_its_exit_code(self):
        heavy = (self.plugin / "bin" / "heavy").as_posix()
        result = self.run_bash(f"'{heavy}' 1 bash -c 'echo \"$0\"; exit 7' 'two words'")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (7, "two words\n", ""))

    def test_a_session_starts_with_the_note(self):
        result = self.run_hook("SessionStart", source="startup")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn("heavy --list", json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_the_other_hooks_stay_silent_when_there_is_nothing_to_say(self):
        cases = {"PreToolUse": {"tool_input": {"command": "git status"}}, "Stop": {}}
        for event, fields in cases.items():
            with self.subTest(event=event):
                result = self.run_hook(event, **fields)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_hooks_whose_script_is_gone_block_nothing(self):
        shutil.rmtree(self.skills / SKILL.name)
        for event in ("SessionStart", "PreToolUse", "Stop"):
            with self.subTest(event=event):
                # Claude Code takes only exit code 2 as a refusal, which is also what Python returns for a missing script.
                result = self.run_hook(event)
                self.assertEqual((result.returncode, result.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
