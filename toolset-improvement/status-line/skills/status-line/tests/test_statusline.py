"""Tests for statusline.sh: a Claude Code session JSON goes in on stdin, one status line comes out."""
import json
import shutil
import subprocess
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "statusline.sh"
MODEL_ID = "claude-opus-5-5"
BRANCH = "feature/1234-player-inventory-sync-after-offline-reconnect"
WEEK_RESET = 4102444800  # 2100-01-01 00:00 UTC, a Friday
GREEN, YELLOW, RED, GREY = "38;5;114", "38;5;221", "38;5;203", "38;5;242"


def display_width(line):
    """Terminal columns of a line without colour codes: wide and full-width characters take two."""
    visible = remove_colours(line)
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in visible)


def remove_colours(line):
    while "\x1b[" in line:
        start = line.index("\x1b[")
        end = line.index("m", start)
        line = line[:start] + line[end + 1:]
    return line


def git(folder, *args):
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(folder), "GIT_AUTHOR_NAME": "Test",
                   "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_NAME": "Test",
                   "GIT_COMMITTER_EMAIL": "test@example.com"}
    result = subprocess.run(["git", "-C", str(folder), *args], env=environment, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return result.stdout.strip()


@unittest.skipUnless(shutil.which("bash") and shutil.which("jq") and shutil.which("git"),
                     "statusline.sh needs bash, jq and git on PATH")
class StatusLineCase(unittest.TestCase):
    """Runs statusline.sh with a temporary home, Claude folder and git repository."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config_dir = self.root / "claude"
        self.config_dir.mkdir()
        self.repository = self.root / "repository"
        self.repository.mkdir()
        git(self.repository, "init", "-q", "-b", BRANCH)
        git(self.repository, "commit", "-q", "--allow-empty", "-m", "first")
        self.write_settings({"modelSettings": {MODEL_ID: {"autoCompactWindow": 500000}}})

    def write_settings(self, settings, folder=None):
        (folder or self.config_dir).joinpath("settings.json").write_text(json.dumps(settings), encoding="utf-8")

    def session(self, tokens=124500, percent=25):
        return {
            "model": {"id": MODEL_ID, "display_name": "Opus 5.5"},
            "effort": {"level": "high"},
            "workspace": {"current_dir": str(self.repository), "project_dir": str(self.repository)},
            "context_window": {"context_window_size": 1000000, "total_input_tokens": tokens,
                               "used_percentage": percent},
            "cost": {"total_duration_ms": 11040000},
            "rate_limits": {"five_hour": {"used_percentage": 35, "resets_at": int(time.time()) + 9040},
                            "seven_day": {"used_percentage": 20, "resets_at": WEEK_RESET}},
        }

    def render(self, session, columns=None, colours=False, **variables):
        """Runs the script and returns its line; COLUMNS is left unset when columns is None."""
        environment = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "CLAUDE_CONFIG_DIR": str(self.config_dir),
                       "STATUSLINE_TIMEZONE": "UTC"}
        if columns is not None:
            environment["COLUMNS"] = str(columns)
        if not colours:
            environment["NO_COLOR"] = "1"
        environment.update(variables)
        result = subprocess.run(["bash", str(SCRIPT)], input=json.dumps(session), env=environment,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.rstrip("\n")


class ModelAndEffortTest(StatusLineCase):
    def test_wide_line_shows_model_and_effort_in_full(self):
        for level in ("low", "medium", "high", "xhigh", "max"):
            with self.subTest(level=level):
                session = self.session()
                session["effort"]["level"] = level
                self.assertIn(f" │ Opus 5.5 / {level} │ ", self.render(session, columns=300))

    def test_narrow_line_shows_short_effort(self):
        for level, short in (("low", "lo"), ("medium", "md"), ("high", "hi"), ("xhigh", "xh"), ("max", "mx")):
            with self.subTest(level=level):
                session = self.session()
                session["effort"]["level"] = level
                self.assertIn(f" │ Opus 5.5 / {short} │ ", self.render(session, columns=140))

    def test_model_without_effort_shows_model_name_only(self):
        session = self.session()
        del session["effort"]
        self.assertIn(" │ Opus 5.5 │ Context:", self.render(session, columns=300))


class ContextWindowTest(StatusLineCase):
    def test_window_from_model_settings(self):
        self.assertIn("Context: 124k / 500k ", self.render(self.session(124500, 25), columns=300))

    def test_window_from_environment_variable(self):
        line = self.render(self.session(100000, 50), columns=300, CLAUDE_CODE_AUTO_COMPACT_WINDOW="200k")
        self.assertIn("Context: 100k / 200k ", line)

    def test_window_without_settings_is_auto_window(self):
        self.write_settings({})
        self.assertIn("Context: 100k / 400k ", self.render(self.session(100000, 25), columns=300))

    def test_project_settings_win_over_user_settings(self):
        project_settings = self.repository / ".claude"
        project_settings.mkdir()
        self.write_settings({"modelSettings": {MODEL_ID: {"autoCompactWindow": 300000}}}, project_settings)
        self.assertIn("Context: 150k / 300k ", self.render(self.session(150000, 50), columns=300))

    def test_window_is_estimated_when_no_candidate_matches(self):
        self.assertIn("Context: 100k / ~530k ", self.render(self.session(100000, 19), columns=300))

    def test_session_start_shows_settings_window(self):
        line = self.render(self.session(0, None), columns=300)
        self.assertIn("Context: 0k / 500k ░░░░░░ 0% │", line)


class ColourTest(StatusLineCase):
    def test_percentage_colour_follows_thresholds(self):
        for percent, colour in ((59, GREEN), (60, YELLOW), (89, YELLOW), (90, RED)):
            with self.subTest(percent=percent):
                line = self.render(self.session(percent * 5000, percent), columns=300, colours=True)
                self.assertIn(f"\x1b[{colour}m{percent}%\x1b[0m", line)

    def test_empty_bar_blocks_are_grey(self):
        line = self.render(self.session(124500, 25), columns=300, colours=True)
        self.assertIn(f"\x1b[{GREEN}m▓▓\x1b[0m\x1b[{GREY}m░░░░\x1b[0m", line)

    def test_bar_fills_nearest_block_and_one_block_for_any_use(self):
        for percent, bar in ((0, "░░░░░░"), (1, "▓░░░░░"), (8, "▓░░░░░"), (9, "▓░░░░░"), (25, "▓▓░░░░"),
                             (69, "▓▓▓▓░░"), (91, "▓▓▓▓▓░"), (92, "▓▓▓▓▓▓"), (100, "▓▓▓▓▓▓")):
            with self.subTest(percent=percent):
                session = self.session()
                session["rate_limits"]["seven_day"]["used_percentage"] = percent
                self.assertIn(f"Week: {bar} {percent}% ", self.render(session, columns=300))

    def test_no_color_prints_no_escape_codes(self):
        self.assertNotIn("\x1b", self.render(self.session(), columns=300))


class WidthTest(StatusLineCase):
    def test_line_fits_four_columns_inside_terminal(self):
        for columns in (80, 100, 120, 160, 200, 300):
            with self.subTest(columns=columns):
                line = self.render(self.session(), columns=columns, colours=True)
                self.assertLessEqual(display_width(line), columns - 4, remove_colours(line))

    def test_wide_terminal_shows_full_labels_and_whole_branch(self):
        line = self.render(self.session(), columns=300)
        self.assertEqual(
            line,
            f"🌿 {BRANCH} │ Opus 5.5 / high │ Context: 124k / 500k ▓▓░░░░ 25% │ 5h: ▓▓░░░░ 35% ↻ 2h 30m │ "
            "Week: ▓░░░░░ 20% ↻ Fri 12:00 AM │ Session: 3h 4m",
        )

    def test_narrower_terminal_uses_short_labels(self):
        line = self.render(self.session(), columns=180)
        self.assertIn("CTX: 124k / 500k", line)
        self.assertIn("WK: ▓░░░░░ 20%", line)

    def test_narrow_terminal_shortens_branch_with_ellipsis(self):
        line = self.render(self.session(), columns=100)
        branch_part = line.split(" │ ")[0]
        self.assertTrue(branch_part.startswith("🌿 feature/") and branch_part.endswith("…"), branch_part)

    def test_without_columns_branch_is_cut_at_thirty_characters(self):
        line = self.render(self.session())
        self.assertEqual(line.split(" │ ")[0], f"🌿 {BRANCH[:29]}…")

    def test_bars_setting_zero_removes_bars(self):
        line = self.render(self.session(), columns=300, STATUSLINE_BARS="0")
        self.assertIn("Context: 124k / 500k 25% │ 5h: 35% ↻ 2h 30m │ Week: 20% ↻ Fri 12:00 AM", line)


class GitTest(StatusLineCase):
    def test_detached_head_shows_short_commit(self):
        git(self.repository, "checkout", "-q", "--detach")
        commit = git(self.repository, "rev-parse", "--short", "HEAD")
        self.assertTrue(self.render(self.session(), columns=300).startswith(f"🌿 @{commit} │ "))

    def test_folder_outside_git_has_no_branch_part(self):
        session = self.session()
        session["workspace"]["current_dir"] = str(self.config_dir)
        self.assertTrue(self.render(session, columns=300).startswith("Opus 5.5 / high │ "))

    def test_untracked_file_marks_branch(self):
        self.repository.joinpath("notes.txt").write_text("draft", encoding="utf-8")
        self.assertTrue(self.render(self.session(), columns=300).startswith(f"🌿 {BRANCH}★ │ "))

    def test_clean_working_tree_has_no_mark(self):
        self.assertTrue(self.render(self.session(), columns=300).startswith(f"🌿 {BRANCH} │ "))


class QuotaTest(StatusLineCase):
    def test_past_reset_shows_zero_usage(self):
        session = self.session()
        session["rate_limits"]["five_hour"]["resets_at"] = int(time.time()) - 60
        self.assertIn(" │ 5h: ░░░░░░ 0% │ ", self.render(session, columns=300))

    def test_weekly_setting_zero_hides_weekly_quota(self):
        line = self.render(self.session(), columns=300, STATUSLINE_SHOW_WEEKLY="0")
        self.assertNotIn("Week:", line)

    def test_missing_rate_limits_hide_both_quotas(self):
        session = self.session()
        del session["rate_limits"]
        line = self.render(session, columns=300)
        self.assertTrue(line.endswith("Context: 124k / 500k ▓▓░░░░ 25% │ Session: 3h 4m"), line)


class InputTest(StatusLineCase):
    def test_empty_object_prints_empty_context(self):
        self.assertEqual(self.render({}), "Context: 0k ░░░░░░ 0%")


if __name__ == "__main__":
    unittest.main()
