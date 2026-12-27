import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "heavy-guard.py"


class GuardCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def turn_on(self, jobs_gb=8):
        settings = self.home / ".config" / "memory-guard" / "settings.json"
        command = self.home / ".local" / "bin" / "heavy"
        for path, text in ((settings, json.dumps({"jobs_gb": jobs_gb})), (command, "")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def run_hook(self, event, **fields):
        """Returns hookSpecificOutput, or None when the hook stays silent."""
        environment = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home)}
        result = subprocess.run(
            [sys.executable, "-I", str(HOOK)], encoding="utf-8", env=environment, capture_output=True, check=True,
            input=json.dumps({"hook_event_name": event, **fields}, ensure_ascii=False),
        )
        return json.loads(result.stdout)["hookSpecificOutput"] if result.stdout else None

    def run_command(self, command):
        return self.run_hook("PreToolUse", tool_name="Bash", tool_input={"command": command})


class RefusalTest(GuardCase):
    def setUp(self):
        super().setUp()
        self.turn_on()

    def test_heavy_commands_are_refused(self):
        commands = (
            "flutter test", "cd app && npm run build", "FOO=1 timeout 60 pytest -q | tail", "./gradlew assembleDebug",
            "gradlew.bat build", "npx vitest", "vendor/bin/phpunit tests", "go test ./...", "if true; then cargo build; fi",
            "python3 -m unittest", 'progress.py run "Build app" -- flutter build apk', "(dotnet build)",
            '"C:\\Program Files\\Unity\\Hub\\Editor\\6000.1\\Editor\\Unity.exe" -batchmode',
            "/Applications/Unity/Hub/Editor/6000.1/Unity.app/Contents/MacOS/Unity -batchmode",
            "echo heavy; pytest", "yarn test", "uv run --frozen pytest -q", "poetry run python -m pytest",
            "bundle exec rspec", "find . -name 'test_*.py' | xargs -n 5 pytest", "sudo -u builder make -j8",
            "cmake --build build", "ninja -C build", "ctest", "npm run lint", "npx eslint .",
            "node_modules/.bin/tsc -p .",
        )
        for command in commands:
            with self.subTest(command=command):
                output = self.run_command(command)
                self.assertIsNotNone(output)
                self.assertEqual(output["permissionDecision"], "deny")
                self.assertIn("heavy GB COMMAND", output["permissionDecisionReason"])

    def test_a_heavy_command_in_another_alphabet_is_refused(self):
        self.assertIn("Refused: pytest -k тест", self.run_command("pytest -k тест")["permissionDecisionReason"])

    def test_other_commands_and_heavy_ones_through_heavy_run(self):
        commands = (
            "heavy 2 pytest -q", "heavy --wait 1800 --limit 8 6 unity open", "heavy --no-limit 8 ./gradlew build",
            'progress.py run "Tests" -- heavy 5 flutter test', "~/.local/bin/heavy 3 npm test",
            "git status", "echo 'npm test'", 'git commit -m "pytest; cargo build"', "grep -rn pytest .",
            "cat <<'EOF' > notes.md\npytest\nEOF", "# flutter test", "npm install", "ls gradle", "cat gradlew", "",
            "sudo apt-get install make", "uv sync", "uv run heavy 2 pytest", "cat Makefile", "cmake -S . -B build",
            "vim eslint.config.js", "xargs grep pytest", "mkdir tsc && cd tsc", "bundle install", "npm run linter-docs",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.run_command(command))

    def test_the_refusal_names_the_command_and_no_more_memory_than_jobs_may_use(self):
        self.turn_on(jobs_gb=4)
        reason = self.run_command("cd app && flutter test --coverage")["permissionDecisionReason"]
        self.assertIn("Refused: flutter test --coverage", reason)
        self.assertIn("Unity Editor 4,", reason)
        self.assertIn("small test or linter 2.", reason)


class SessionNoteTest(GuardCase):
    def test_a_session_learns_the_command_and_the_shared_limit(self):
        self.turn_on(jobs_gb=19)
        output = self.run_hook("SessionStart", source="startup")
        self.assertEqual(output["hookEventName"], "SessionStart")
        self.assertIn("`heavy GB COMMAND`", output["additionalContext"])
        self.assertIn("together get 19 GB", output["additionalContext"])


def find_bash():
    if sys.platform != "win32":
        return shutil.which("bash")
    # Claude Code uses the bash of Git; the first one on PATH may be that of WSL.
    shells = [folder / "bin" / "bash.exe" for folder in Path(shutil.which("git") or "").parents]
    return next((str(shell) for shell in shells if shell.exists()), None)


@unittest.skipUnless(find_bash(), "Claude Code starts these hooks through bash")
class RemovedItemTest(unittest.TestCase):
    def test_hooks_whose_script_is_gone_block_nothing(self):
        # Claude Code takes only exit code 2 as a refusal, which is also what Python returns for a missing script.
        events = json.loads((HOOK.parent / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        with tempfile.TemporaryDirectory() as folder:
            environment = {**os.environ, "CLAUDE_PLUGIN_ROOT": folder}
            for event in ("PreToolUse", "Stop"):
                with self.subTest(event=event):
                    command = events[event][0]["hooks"][0]["command"]
                    result = subprocess.run([find_bash(), "-c", command], input="{}", env=environment,
                                            capture_output=True, text=True, check=False)
                    self.assertEqual((result.returncode, result.stdout), (1, ""))


class OffTest(GuardCase):
    def assert_silent(self):
        self.assertIsNone(self.run_command("flutter test"))
        self.assertIsNone(self.run_hook("SessionStart", source="startup"))

    def test_nothing_happens_before_the_limits_are_on(self):
        self.assert_silent()

    def test_nothing_is_refused_when_the_heavy_command_is_missing(self):
        self.turn_on()
        (self.home / ".local" / "bin" / "heavy").unlink()
        self.assert_silent()

    def test_nothing_is_refused_with_settings_that_heavy_cannot_read(self):
        self.turn_on()
        for text in ("{", "[]", "{}", '{"jobs_gb": "8"}'):
            with self.subTest(text=text):
                (self.home / ".config" / "memory-guard" / "settings.json").write_text(text, encoding="utf-8")
                self.assert_silent()


if __name__ == "__main__":
    unittest.main()
