import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "context-guard.py"


class ContextGuardTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.session_number = 0

    def write_transcript(self, tokens):
        path = self.folder / f"transcript-{tokens}.jsonl"
        entries = [
            {"type": "user", "message": {"content": "start"}},
            {"type": "assistant", "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": tokens - 10}}},
        ]
        path.write_text("\n".join(json.dumps(entry) for entry in entries) + "\n", encoding="utf-8")
        return path

    def run_hook(self, tokens, session_id=None, **settings):
        if session_id is None:
            self.session_number += 1
            session_id = f"session-{self.session_number}"
        payload = {"session_id": session_id, "transcript_path": str(self.write_transcript(tokens))}
        environment = {name: value for name, value in os.environ.items() if not name.startswith("CONTEXT_GUARD_")}
        environment.update(settings, TMPDIR=str(self.folder))
        return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), env=environment,
                              capture_output=True, text=True)

    def get_note(self, tokens, session_id=None, **settings):
        result = self.run_hook(tokens, session_id, **settings)
        self.assertEqual(result.returncode, 0, result.stderr)
        if not result.stdout.strip():
            return None
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_default_threshold(self):
        self.assertIsNone(self.get_note(240_000))
        self.assertEqual(self.get_note(260_000),
                         "Context guard: context is about 260k tokens. Finish the current edit and save the work "
                         "state before the context grows further. If a check, script, server or other run you "
                         "started is still going, first ask the user through AskUserQuestion, once per run, "
                         "whether it finishes in this session or stops now; until the answer, do not stop it, "
                         "save or clear the context, and when it is to finish, save after its result.")

    def test_note_repeats_only_at_next_step(self):
        self.assertIsNotNone(self.get_note(260_000, "same"))
        self.assertIsNone(self.get_note(290_000, "same"))
        self.assertIsNotNone(self.get_note(310_000, "same"))

    def test_note_returns_after_context_drops_below_threshold(self):
        self.assertIsNotNone(self.get_note(310_000, "compacted"))
        self.assertIsNone(self.get_note(120_000, "compacted"))
        self.assertIsNotNone(self.get_note(260_000, "compacted"))

    def test_threshold_settings(self):
        self.assertIsNone(self.get_note(260_000, CONTEXT_GUARD_FIRST_WARNING="300000"))
        self.assertIsNotNone(self.get_note(110_000, "low", CONTEXT_GUARD_FIRST_WARNING="100000",
                                           CONTEXT_GUARD_WARNING_STEP="10000"))
        self.assertIsNotNone(self.get_note(120_000, "low", CONTEXT_GUARD_FIRST_WARNING="100000",
                                           CONTEXT_GUARD_WARNING_STEP="10000"))

    def test_bad_setting_fails_with_message(self):
        for value in ("250k", "0"):
            with self.subTest(value=value):
                result = self.run_hook(260_000, CONTEXT_GUARD_WARNING_STEP=value)
                self.assertEqual(result.returncode, 1)
                self.assertIn("must be a positive whole number", result.stderr)


if __name__ == "__main__":
    unittest.main()
