import unittest
from unittest import mock

from memory_case import MemoryCase
import note_memory


class FindHeavyLimitsTest(unittest.TestCase):
    def test_a_heavy_command_without_a_limit_is_found(self):
        commands = (
            "flutter test", "cd app && npm run build", "FOO=1 timeout 60 pytest -q | tail", "./gradlew assembleDebug",
            "gradlew.bat build", "npx vitest", "vendor/bin/phpunit tests", "go test ./...", "if true; then cargo build; fi",
            "python3 -m unittest", 'progress.py run "Build app" -- flutter build apk', "(dotnet build)",
            '"C:\\Program Files\\Unity\\Hub\\Editor\\6000.1\\Editor\\Unity.exe" -batchmode',
            "/Applications/Unity/Hub/Editor/6000.1/Unity.app/Contents/MacOS/Unity -batchmode",
            "echo heavy; pytest", "yarn test", "uv run --frozen pytest -q", "poetry run python -m pytest",
            "bundle exec rspec", "find . -name 'test_*.py' | xargs -n 5 pytest", "sudo -u builder make -j8",
            "cmake --build build", "ninja -C build", "ctest", "npm run lint", "npx eslint .",
            "node_modules/.bin/tsc -p .", "pytest -k тест",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(note_memory.find_heavy_limits(command), [0])

    def test_the_limit_of_a_command_through_heavy_is_read(self):
        cases = {
            "heavy 2 pytest -q": [2],
            'progress.py run "Tests" -- heavy 5 flutter test': [5],
            "~/.local/bin/heavy 3 npm test": [3],
            "uv run heavy 2 pytest": [2],
            "heavy 4 ./gradlew build && npm test": [4, 0],
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(note_memory.find_heavy_limits(command), expected)

    def test_other_commands_are_not_heavy(self):
        commands = (
            "git status", "echo 'npm test'", 'git commit -m "pytest; cargo build"', "grep -rn pytest .",
            "cat <<'EOF' > notes.md\npytest\nEOF", "# flutter test", "npm install", "ls gradle", "cat gradlew", "",
            "sudo apt-get install make", "uv sync", "cat Makefile", "cmake -S . -B build", "heavy --list",
            "vim eslint.config.js", "xargs grep pytest", "mkdir tsc && cd tsc", "bundle install", "npm run linter-docs",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(note_memory.find_heavy_limits(command), [])


class NoteTest(MemoryCase):
    def setUp(self):
        super().setUp()
        self.start_patch(mock.patch.object(note_memory, "get_system", lambda: self.system))

    def run_note(self, event, **fields):
        """Returns the text for Claude, or None when the hook stays silent."""
        answer = self.run_hook(note_memory, hook_event_name=event, **fields)
        if answer is None:
            return None
        output = answer["hookSpecificOutput"]
        # Any other field, such as a decision, could stop the command.
        self.assertEqual(set(output), {"hookEventName", "additionalContext"})
        self.assertEqual(output["hookEventName"], event)
        return output["additionalContext"]

    def run_command(self, command):
        return self.run_note("PreToolUse", tool_name="Bash", tool_input={"command": command})

    def test_a_session_learns_both_uses_of_the_command(self):
        note = self.run_note("SessionStart", source="startup")
        self.assertIn("`heavy --list`", note)
        self.assertIn("`heavy GB COMMAND`", note)

    def test_a_heavy_command_gets_the_figures_when_memory_is_short(self):
        self.system.available_gb = 3.9
        self.add_session(502, "map-editor")
        self.add_process(601, "Unity", 5.5, claude_pid=502)
        note = self.run_command("npm test")
        self.assertIn("3.9 of 16.0 GB of memory available", note)
        self.assertIn('session "map-editor": Unity 5.5 GB (left open)', note)

    def test_memory_is_short_below_a_quarter_of_it_or_below_the_limit_of_the_command(self):
        cases = [
            ("npm test", 4, False), ("npm test", 3.9, True), ("heavy 2 npm test", 4, False),
            ("heavy 2 npm test", 3.9, True), ("heavy 6 npm test", 6, False), ("heavy 6 npm test", 5.9, True),
        ]
        for command, available_gb, is_short in cases:
            with self.subTest(command=command, available_gb=available_gb):
                self.system.available_gb = available_gb
                self.assertEqual(self.run_command(command) is not None, is_short)

    def test_other_commands_get_no_figures(self):
        self.system.available_gb = 0.1
        self.assertIsNone(self.run_command("git status"))


if __name__ == "__main__":
    unittest.main()
