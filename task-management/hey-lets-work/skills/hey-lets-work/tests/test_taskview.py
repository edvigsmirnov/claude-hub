import contextlib
import datetime
import importlib.util
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "taskview.py"
spec = importlib.util.spec_from_file_location("taskview", SCRIPT)
taskview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(taskview)

PLAN = """# Sample task

Ticket: none
Autonomy: build: halt-per-step
Commit: on request; Push: no

## Goal

Goal text.

## Verify

- `make test`

## Decide by

- Smallest change.

## Decisions

- 2026-12-01 Decision one.

## Phases

<!-- kind: research | build -->
1. [x] research — first phase
   - 1.1 [x] closed step
2. [-] build — dropped phase
3. [ ] build — current phase — follows: src/app.py:1 — check: tests
   - 3.1 [x] done step — review gate
   - [ ] 3.2 open step — research: 1
     with a second line
4. [ ] review — next phase
5. [ ] review — later phase

## Inbox

- 2026-12-02 First entry
  continues here.
- 2026-12-03 Second entry
"""

NOTES = """# Notes

## Findings

Finding text.

### Detail

Detail text.

## Measurements

```
## not a heading inside a fence
```

- value
"""


READ_REVIEW = f"read {SCRIPT.parent / 'actions' / 'review.md'} before the review\n" \
              "review fixes: ask (apply none before the user names the findings to fix)\n"


def write_task(tasks, slug, plan=PLAN, status="# Status\n\nUpdated: 2026-12-04 10:00\nPhase: 3 of 5\n"):
    folder = tasks / slug
    folder.mkdir(parents=True)
    (folder / "PLAN.md").write_text(plan, encoding="utf-8")
    (folder / "STATUS.md").write_text(status, encoding="utf-8")
    (folder / "NOTES.md").write_text(NOTES, encoding="utf-8")
    (folder / "LOG.md").write_text(
        "# Log\n\n<!-- format -->\n" + "".join(f"2026-12-0{n} | {n} | line {n}\n" for n in range(1, 8)),
        encoding="utf-8",
    )
    return folder


GIT_IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]


def git(directory, *args):
    result = subprocess.run(["git", "-C", str(directory), *GIT_IDENTITY, *args],
                            check=True, capture_output=True, text=True)
    return result.stdout.strip()


def run_main(*args):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            code = taskview.main(list(args))
        except SystemExit as exit_signal:
            code = exit_signal.code
    return code, stdout.getvalue(), stderr.getvalue()


class TaskFolderTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.tasks = self.root / ".claude" / "tasks"
        environment = unittest.mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("CLAUDE_PID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT"):
            os.environ.pop(name, None)
        self.home = self.root / "home"
        os.environ["HOME"] = str(self.home)

    def init_git(self, branch):
        subprocess.run(["git", "init", "-q", "-b", branch, str(self.root)], check=True)


class FindTaskTest(TaskFolderTest):
    def test_branch_folder_wins_over_active(self):
        self.init_git("feature/x-1")
        branch_folder = write_task(self.tasks, "feature-x-1")
        write_task(self.tasks, "other")
        (self.tasks / "ACTIVE").write_text("other\n")
        sub = self.root / "src"
        sub.mkdir()
        self.assertEqual(taskview.resolve_task(sub).folder, branch_folder)

    def test_active_used_without_branch_folder(self):
        self.init_git("dev")
        folder = write_task(self.tasks, "other")
        (self.tasks / "ACTIVE").write_text("other\n")
        self.assertEqual(taskview.resolve_task(self.root).folder, folder)

    def test_active_used_outside_git(self):
        folder = write_task(self.tasks, "plain")
        (self.tasks / "ACTIVE").write_text("plain\n")
        self.assertEqual(taskview.resolve_task(self.root).folder, folder)
        (folder / "notes").mkdir()
        self.assertEqual(taskview.resolve_task(folder / "notes").folder, folder)

    def test_nothing_resolves(self):
        self.assertIsNone(taskview.resolve_task(self.root).folder)
        self.tasks.mkdir(parents=True)
        (self.tasks / "ACTIVE").write_text("missing\n")
        self.assertIsNone(taskview.resolve_task(self.root).folder)


class WorktreeTest(TaskFolderTest):
    """A main checkout on `dev` with one linked worktree on `feature/x`, both under the temporary root."""

    def setUp(self):
        super().setUp()
        self.main = self.root / "main"
        self.linked = self.root / "linked"
        self.tasks = self.main / ".claude" / "tasks"
        git(self.root, "init", "-q", "-b", "dev", str(self.main))
        (self.main / ".gitignore").write_text(".claude/\n")
        git(self.main, "add", ".gitignore")
        git(self.main, "commit", "-q", "-m", "first")
        git(self.main, "worktree", "add", "-q", "-b", "feature/x", str(self.linked))
        self.assertTrue((self.linked / ".git").is_file(), "git worktree add made no linked worktree")


class StoreRootTest(WorktreeTest):
    def test_linked_worktree_resolves_branch_folder_in_main_worktree(self):
        folder = write_task(self.tasks, "feature-x")
        self.assertEqual(taskview.resolve_task(self.linked).folder, folder)

    def test_linked_worktree_ignores_task_folder_in_its_own_checkout(self):
        write_task(self.linked / ".claude" / "tasks", "feature-x")
        self.assertIsNone(taskview.resolve_task(self.linked).folder)

    def test_resume_in_linked_worktree_shows_store_task_and_linked_branch(self):
        write_task(self.tasks, "feature-x")
        sha = git(self.linked, "rev-parse", "--short", "HEAD")
        code, out, _ = run_main("resume", "--dir", str(self.linked))
        self.assertEqual(code, 0)
        self.assertIn(f"Task: {self.tasks / 'feature-x'}\nGit: feature/x @ {sha}, 0 changed files\n", out)

    def read_project_rules_line(self):
        _, out, _ = run_main("resume", "--dir", str(self.linked))
        return [line for line in out.splitlines() if line.startswith("Project rules:")]

    def test_resume_says_that_the_repository_has_no_project_rules(self):
        write_task(self.tasks, "feature-x")

        self.assertEqual(self.read_project_rules_line(), ["Project rules: none (no .claude/workflow.md)"])

    def test_resume_names_the_project_rules_of_the_main_checkout(self):
        write_task(self.tasks, "feature-x")
        rules = self.main / ".claude" / "workflow.md"
        rules.write_text("# Rules\n", encoding="utf-8")

        self.assertEqual(self.read_project_rules_line(), [f"Project rules: read {rules} first"])

    def test_resume_prefers_the_project_rules_of_the_linked_checkout(self):
        write_task(self.tasks, "feature-x")
        (self.linked / ".claude").mkdir()
        own_rules = self.linked / ".claude" / "workflow.md"
        for path in (self.main / ".claude" / "workflow.md", own_rules):
            path.write_text("# Rules\n", encoding="utf-8")

        self.assertEqual(self.read_project_rules_line(), [f"Project rules: read {own_rules} first"])

    def test_check_in_linked_worktree_reads_scope_from_linked_checkout(self):
        write_task(self.tasks, "feature-x")
        (self.linked / "src").mkdir()
        (self.linked / "src" / "app.py").write_text("print(1)\n")
        recorded = run_main("check", "record", "suite", "1 passed", "src", "--dir", str(self.linked))
        self.assertEqual(recorded, (0, "recorded suite: 1 passed; 1 files under src\n", ""))
        (self.linked / "src" / "app.py").write_text("print(2)\n")
        code, out, _ = run_main("check", "list", "--dir", str(self.linked))
        self.assertEqual(code, 0)
        self.assertTrue(out.endswith("scope src; changed: src/app.py\n"), out)

    def test_repositories_without_main_worktree_keep_checkout_root(self):
        bare = self.root / "bare.git"
        git(self.root, "clone", "-q", "--bare", str(self.main), str(bare))
        bare_linked = self.root / "bare-linked"
        git(bare, "worktree", "add", "-q", str(bare_linked), "dev")
        separate = self.root / "separate"
        git(self.root, "init", "-q", "-b", "dev", "--separate-git-dir", str(self.root / "separate.git"), str(separate))
        for checkout in (bare_linked, separate):
            with self.subTest(checkout.name):
                self.assertEqual(taskview.find_store_root(checkout), checkout)


def start_process(test):
    """Start a child process that runs until the test ends, standing in for a Claude Code process."""
    child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
    test.addCleanup(stop_process, child)
    return child


def stop_process(child):
    if child.poll() is None:
        child.stdin.close()
        child.wait(timeout=10)


PIN_TIME = datetime.datetime(2026, 12, 15, 18, 30, tzinfo=datetime.timezone.utc)


class PinTest(TaskFolderTest):
    def write_pin(self, pid, slug="sample", at=PIN_TIME):
        with unittest.mock.patch.object(taskview, "get_utc_now", return_value=at):
            return taskview.take_task(self.tasks, slug, pid, "session-1", self.root, None)

    def test_pin_of_running_process_reads_back(self):
        child = start_process(self)
        pin = self.write_pin(child.pid)
        self.assertEqual(taskview.read_live_pins(self.tasks), {child.pid: {
            "slug": "sample", "pid": child.pid, "start": pin["start"], "session_id": "session-1",
            "checkout": str(self.root), "title_set": None, "time": "2026-12-15T18:30:00",
            "busy": True, "turn_start": "2026-12-15T18:30:00", "turn_end": None, "transcript": None,
        }})

    def test_take_of_same_task_again_keeps_take_time(self):
        child = start_process(self)
        self.write_pin(child.pid)
        pin = self.write_pin(child.pid, "sample", at=PIN_TIME + datetime.timedelta(minutes=5))
        self.assertEqual((pin["time"], pin["turn_start"]), ("2026-12-15T18:30:00", "2026-12-15T18:35:00"))

    def test_take_of_other_task_sets_new_take_time(self):
        child = start_process(self)
        self.write_pin(child.pid)
        pin = self.write_pin(child.pid, "other", at=PIN_TIME + datetime.timedelta(minutes=5))
        self.assertEqual((pin["slug"], pin["time"]), ("other", "2026-12-15T18:35:00"))

    def test_pin_of_ended_process_is_deleted_on_read(self):
        child = start_process(self)
        self.write_pin(child.pid)
        stop_process(child)
        self.assertEqual(taskview.read_live_pins(self.tasks), {})
        self.assertEqual(list((self.tasks / taskview.PINS).iterdir()), [])

    def test_pin_with_other_start_time_counts_as_reused_pid(self):
        child = start_process(self)
        pin = self.write_pin(child.pid)
        path = self.tasks / taskview.PINS / f"{child.pid}.json"
        path.write_text(json.dumps({**pin, "start": "1"}))
        self.assertEqual(taskview.read_live_pins(self.tasks), {})
        self.assertFalse(path.exists())

    def test_unreadable_pin_file_is_deleted_on_read(self):
        child = start_process(self)
        self.write_pin(child.pid)
        broken = self.tasks / taskview.PINS / "1.json"
        broken.write_text("{not json")
        self.assertEqual(list(taskview.read_live_pins(self.tasks)), [child.pid])
        self.assertFalse(broken.exists())

    def test_pin_for_ended_process_is_not_written(self):
        child = start_process(self)
        stop_process(child)
        self.assertIsNone(self.write_pin(child.pid))
        self.assertFalse((self.tasks / taskview.PINS / f"{child.pid}.json").exists())

    def test_liveness_without_proc_uses_ps(self):
        child = start_process(self)
        with unittest.mock.patch.object(taskview, "PROC", self.root / "no-proc"):
            self.write_pin(child.pid)
            self.assertEqual(list(taskview.read_live_pins(self.tasks)), [child.pid])
            stop_process(child)
            self.assertEqual(taskview.read_live_pins(self.tasks), {})


class SessionTaskTest(TaskFolderTest):
    """Branch `feature/x` with folders for the branch, ACTIVE, a pinned task and a requested task, and a running
    process that stands in for this Claude Code session."""

    def setUp(self):
        super().setUp()
        self.init_git("feature/x")
        self.branch_folder = write_task(self.tasks, "feature-x")
        self.active_folder = write_task(self.tasks, "active-task")
        (self.tasks / "ACTIVE").write_text("active-task\n")
        self.pinned_folder = write_task(self.tasks, "pinned")
        self.requested_folder = write_task(self.tasks, "requested")
        self.session = start_process(self)
        self.now = PIN_TIME
        clock = unittest.mock.patch.object(taskview, "get_utc_now", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def pin(self, process, slug, **changes):
        """Pin `process` to `slug` as a take at the current test time does, then apply `changes` to the pin."""
        pin = taskview.take_task(self.tasks, slug, process.pid, "session-1", self.root, None)
        self.assertIsNotNone(pin, f"process {process.pid} does not run")
        return taskview.write_pin(self.tasks, {**pin, **changes}) if changes else pin

    def advance(self, **delta):
        self.now += datetime.timedelta(**delta)

    def act_as(self, process):
        os.environ["CLAUDE_PID"] = str(process.pid)


class ProgressTest(SessionTaskTest):
    def read_progress(self):
        code, out, _ = run_main("progress", "--dir", str(self.root))
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_session_gets_the_phases_and_the_steps_of_the_current_one(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)

        progress = self.read_progress()

        self.assertEqual(progress["slug"], "pinned")
        self.assertEqual(progress["phases"], [
            {"id": "1", "name": "First phase", "state": "done"},
            {"id": "2", "name": "Dropped phase", "state": "dropped"},
            {"id": "3", "name": "Current phase", "state": "now"},
            {"id": "4", "name": "Next phase", "state": "ahead"},
            {"id": "5", "name": "Later phase", "state": "ahead"},
        ])
        self.assertEqual(progress["steps"], [
            {"id": "3.1", "name": "Done step", "state": "done"},
            {"id": "3.2", "name": "Open step", "state": "now"},
        ])
        self.assertEqual(progress["files"][0], str(self.pinned_folder / "PLAN.md"))

    def test_names_that_wrap_in_the_plan_are_read_whole(self):
        (self.pinned_folder / "PLAN.md").write_text(
            "# Plan\n\n## Phases\n\n"
            "1. [ ] build — orders of the\n   whole shop: tables first\n"
            "   - [ ] 1.1 form for\n     new orders. Check: tests\n"
            "   - [ ] 1.2 mail\n"
            "2. [ ] review — all\n")
        self.pin(self.session, "pinned")
        self.act_as(self.session)

        progress = self.read_progress()

        self.assertEqual([phase["name"] for phase in progress["phases"]], ["Orders of the whole shop", "All"])
        self.assertEqual([step["name"] for step in progress["steps"]], ["Form for new orders", "Mail"])

    def test_session_that_took_no_task_gets_null_although_branch_and_active_name_one(self):
        self.act_as(self.session)
        self.assertIsNone(self.read_progress())

    def test_plan_without_phases_gives_null(self):
        (self.pinned_folder / "PLAN.md").write_text("# Plan\n\n## Goal\n\nText.\n")
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        self.assertIsNone(self.read_progress())

    def test_waiting_for_approval_ends_when_the_plan_changes_after_the_save(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        status = self.pinned_folder / "STATUS.md"
        status.write_text("# Status\n\nState: awaiting-approval\n")
        saved = time.time() + 60
        os.utime(status, (saved, saved))
        self.assertIs(self.read_progress()["isWaitingForApproval"], True)

        os.utime(self.pinned_folder / "PLAN.md", (saved + 1, saved + 1))
        self.assertIs(self.read_progress()["isWaitingForApproval"], False)

    def test_panel_name_is_cut_after_120_characters(self):
        for length, expected in ((120, "`" * 120), (121, "`" * 117 + "...")):
            with self.subTest(length=length):
                self.assertEqual(taskview.get_panel_name("`" * length), expected)

    def test_panel_name_ends_before_remarks(self):
        cases = {
            " Update check on a real release (`notes/1.md`).": "Update check on a real release",
            " build — base: extension, layout": "Base",
            " Observer rules; closed 2026-01-15 with 17.5": "Observer rules",
            " research (depth: deep), what players do": "Research",
            " Rate states. research: 19.2": "Rate states",
            " 1.0.0: prerequisites done": "1.0.0",
            " `taskview.py` reads the plan": "`taskview.py` reads the plan",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(taskview.get_panel_name(text), expected)


class ResolveTest(SessionTaskTest):
    def test_requested_slug_wins_over_pin_branch_and_active(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        resolution = taskview.resolve_task(self.root, "requested")
        self.assertEqual(resolution, (self.requested_folder, "argument", []))

    def test_requested_slug_without_task_folder_resolves_to_no_task(self):
        (self.tasks / taskview.PINS).mkdir()
        for slug in ("missing", "../tasks", ".pins", "", "feature-x/notes"):
            with self.subTest(slug):
                self.assertEqual(taskview.resolve_task(self.root, slug), (None, None, []))

    def test_pin_of_this_process_wins_over_branch_and_active(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        self.assertEqual(taskview.resolve_task(self.root), (self.pinned_folder, "pin", []))

    def test_pin_naming_missing_task_falls_through_to_branch(self):
        self.pin(self.session, "deleted-task")
        self.act_as(self.session)
        self.assertEqual(taskview.resolve_task(self.root), (self.branch_folder, "branch", []))

    def test_branch_folder_wins_over_active_and_active_comes_last(self):
        self.assertEqual(taskview.resolve_task(self.root), (self.branch_folder, "branch", []))
        git(self.root, "checkout", "-q", "-b", "dev")
        self.assertEqual(taskview.resolve_task(self.root), (self.active_folder, "active", []))

    def test_pin_of_other_process_on_same_task_is_listed_as_holder(self):
        other = start_process(self)
        other_pin = self.pin(other, "feature-x")
        self.act_as(self.session)
        self.assertEqual(taskview.resolve_task(self.root), (self.branch_folder, "branch", [other_pin]))

    def test_without_claude_pid_pins_are_skipped_and_listed_as_holders(self):
        session_pin = self.pin(self.session, "feature-x")
        self.assertEqual(taskview.resolve_task(self.root), (self.branch_folder, "branch", [session_pin]))

    def test_other_session_waiting_for_prompt_is_no_holder(self):
        other = start_process(self)
        self.pin(other, "feature-x", busy=False, turn_end="2026-12-15T18:30:00")
        self.act_as(self.session)
        self.assertEqual(taskview.resolve_task(self.root), (self.branch_folder, "branch", []))

    def test_pin_without_busy_mark_is_no_holder(self):
        other = start_process(self)
        taskview.write_pin(self.tasks, {"slug": "feature-x", "pid": other.pid, "session_id": "session-1",
                                        "checkout": str(self.root), "title_set": None, "time": "2026-12-15T18:30"})
        self.act_as(self.session)
        self.assertEqual(taskview.resolve_task(self.root), (self.branch_folder, "branch", []))

    def test_busy_pin_without_activity_holds_until_idle_limit(self):
        other = start_process(self)
        other_pin = self.pin(other, "feature-x")
        self.act_as(self.session)
        cases = ((datetime.timedelta(minutes=14, seconds=59), [other_pin]), (datetime.timedelta(minutes=15), []))
        for elapsed, expected_holders in cases:
            with self.subTest(elapsed):
                self.now = PIN_TIME + elapsed
                self.assertEqual(taskview.resolve_task(self.root).holders, expected_holders)

    def test_transcript_written_during_turn_keeps_busy_pin_holding(self):
        transcript = self.root / "transcript.jsonl"
        transcript.write_text("{}\n")
        written = (PIN_TIME + datetime.timedelta(minutes=10)).timestamp()
        os.utime(transcript, (written, written))
        other = start_process(self)
        other_pin = self.pin(other, "feature-x", transcript=str(transcript))
        self.act_as(self.session)
        self.now = PIN_TIME + datetime.timedelta(minutes=20)
        self.assertEqual(taskview.resolve_task(self.root).holders, [other_pin])

    def test_resume_with_task_argument_prints_that_task(self):
        code, out, _ = run_main("resume", "--dir", str(self.root), "--task", "requested")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(f"Task: {self.requested_folder}\nGit: "), out)

    def test_resume_in_desktop_app_asks_to_name_session_after_task(self):
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "claude-desktop"
        _, out, _ = run_main("resume", "--dir", str(self.root), "--task", "requested")
        self.assertEqual(out.splitlines()[2], (
            "Session name: do this first. Run mcp__ccd_session_mgmt__get_session with `self`; when its label marks"
            " the title as auto-generated and the title is not `requested`, run"
            " mcp__ccd_session_mgmt__set_session_title with `self` and `requested`."))

    def test_resume_in_desktop_app_names_title_it_asked_for_before(self):
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "claude-desktop"
        os.environ["CLAUDE_CODE_SESSION_ID"] = "session-1"
        run_main("resume", "--dir", str(self.root), "--task", "requested")
        _, out, _ = run_main("resume", "--dir", str(self.root), "--task", "pinned")
        self.assertEqual(out.splitlines()[2], (
            "Session name: do this first. Run mcp__ccd_session_mgmt__get_session with `self`; when its label marks"
            " the title as auto-generated, or the title is `requested`, which this rule set, and the title is not"
            " `pinned`, run mcp__ccd_session_mgmt__set_session_title with `self` and `pinned`."))

    def test_title_records_older_than_their_keeping_time_are_deleted_at_the_next_record(self):
        taskview.record_title("old", "old-task")
        taskview.record_title("recent", "recent-task")
        titles = self.home / ".cache" / "hey-lets-work" / "titles"
        for name, days in (("old", 31), ("recent", 29)):
            moment = (PIN_TIME - datetime.timedelta(days=days)).timestamp()
            os.utime(titles / f"{name}.json", (moment, moment))

        taskview.record_title("new", "new-task")

        self.assertEqual([taskview.read_recorded_title(session) for session in ("old", "recent", "new")],
                         [None, "recent-task", "new-task"])

    def test_resume_outside_desktop_app_prints_no_session_name_line(self):
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        _, out, _ = run_main("resume", "--dir", str(self.root), "--task", "requested")
        self.assertEqual([line for line in out.splitlines() if line.startswith("Session name:")], [])

    def test_resume_with_unknown_task_argument_exits_with_message(self):
        code, out, _ = run_main("resume", "--dir", str(self.root), "--task", "missing")
        self.assertEqual((code, out), (f"No task `missing` under {self.tasks}", ""))

    def test_resume_pins_session_to_resolved_task_as_busy_with_its_transcript(self):
        claude_dir = self.root / "claude-config"
        transcript = claude_dir / "projects" / "-project" / "session-5.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("{}\n")
        os.environ.update(CLAUDE_CONFIG_DIR=str(claude_dir), CLAUDE_CODE_SESSION_ID="session-5")
        self.act_as(self.session)
        run_main("resume", "--dir", str(self.root))
        pin = taskview.read_live_pins(self.tasks)[self.session.pid]
        self.assertEqual((pin["slug"], pin["busy"], pin["session_id"], pin["transcript"]),
                         ("feature-x", True, "session-5", str(transcript)))
        self.assertEqual(taskview.resolve_task(self.root).source, "pin")

    def test_resume_without_claude_pid_writes_no_pin(self):
        code, _, _ = run_main("resume", "--dir", str(self.root))
        self.assertEqual((code, taskview.read_live_pins(self.tasks)), (0, {}))

    def test_resume_of_held_task_prints_holder_line(self):
        other = start_process(self)
        self.pin(other, "feature-x")
        self.act_as(self.session)
        _, out, _ = run_main("resume", "--dir", str(self.root))
        self.assertTrue(out.startswith(
            f"Task: {self.branch_folder}\n"
            f"Held by: pid {other.pid}, session session-1, checkout {self.root}, since 2026-12-15T18:30 UTC\n"
        ), out)


STATUS_BLOCK = "Status from .claude/tasks/{0}/STATUS.md:\n# Status\n\nUpdated: 2026-12-04 10:00\nPhase: 3 of 5\n"


class SwitchTest(SessionTaskTest):
    def switch(self, slug):
        return run_main("switch", "--dir", str(self.root), slug)

    def test_switch_pins_session_and_later_commands_resolve_that_task(self):
        self.act_as(self.session)
        code, out, _ = self.switch("requested")
        self.assertEqual((code, out), (0, f"Session pid {self.session.pid} now works on `requested`.\n"
                                          "Active task `requested`. " + STATUS_BLOCK.format("requested")))
        _, status, _ = run_main("status", "--dir", str(self.root))
        self.assertEqual(status, "Active task `requested`. " + STATUS_BLOCK.format("requested"))

    def test_switch_to_held_task_prints_holder_line(self):
        other = start_process(self)
        self.pin(other, "requested")
        self.act_as(self.session)
        _, out, _ = self.switch("requested")
        self.assertEqual(out.splitlines()[1],
                         f"Held by: pid {other.pid}, session session-1, checkout {self.root}, since 2026-12-15T18:30 UTC")

    def test_switch_keeps_title_set_of_earlier_pin(self):
        self.pin(self.session, "pinned", title_set="pinned")
        self.act_as(self.session)
        self.switch("requested")
        pin = taskview.read_live_pins(self.tasks)[self.session.pid]
        self.assertEqual((pin["slug"], pin["title_set"]), ("requested", "pinned"))

    def test_switch_records_session_id_and_checkout(self):
        os.environ["CLAUDE_CODE_SESSION_ID"] = "session-2"
        self.act_as(self.session)
        (self.root / "src").mkdir()
        run_main("switch", "--dir", str(self.root / "src"), "requested")
        pin = taskview.read_live_pins(self.tasks)[self.session.pid]
        self.assertEqual((pin["session_id"], pin["checkout"]), ("session-2", str(self.root)))

    def test_switch_without_claude_pid_exits_and_writes_no_pin(self):
        code, out, _ = self.switch("requested")
        self.assertEqual((code, out), ("switch needs CLAUDE_PID: run it through the Bash tool of a Claude Code session", ""))
        self.assertEqual(taskview.read_live_pins(self.tasks), {})

    def test_switch_to_unknown_task_exits_and_writes_no_pin(self):
        self.act_as(self.session)
        code, _, _ = self.switch("missing")
        self.assertEqual(code, f"No task `missing` under {self.tasks}")
        self.assertEqual(taskview.read_live_pins(self.tasks), {})

    def test_switch_with_ended_claude_pid_exits(self):
        ended = start_process(self)
        stop_process(ended)
        self.act_as(ended)
        code, _, _ = self.switch("requested")
        self.assertEqual(code, f"CLAUDE_PID {ended.pid} names no running process")


class PickTest(SessionTaskTest):
    def save_at(self, folder, minutes_ago):
        saved = time.time() - minutes_ago * 60
        os.utime(folder / "STATUS.md", (saved, saved))

    def test_pick_lists_four_newest_open_tasks_with_holders(self):
        closed = write_task(self.tasks, "closed", plan=PLAN.replace("[ ]", "[x]"))
        for minutes_ago, folder in enumerate([closed, self.requested_folder, self.pinned_folder,
                                              self.branch_folder, self.active_folder]):
            self.save_at(folder, minutes_ago)
        older = write_task(self.tasks, "older")
        self.save_at(older, 60)
        other = start_process(self)
        self.pin(other, "pinned")
        self.pin(self.session, "feature-x")
        self.act_as(self.session)
        code, out, _ = run_main("list", "--pick", "--dir", str(self.root))
        self.assertEqual((code, out), (0,
            "- requested | phase 3 of 5 | free\n"
            f"- pinned | phase 3 of 5 | held by pid {other.pid}\n"
            "- feature-x | phase 3 of 5 | this session\n"
            "- active-task | phase 3 of 5 | free\n"))

    def test_pick_names_other_holder_before_this_session(self):
        other = start_process(self)
        self.pin(other, "pinned")
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        _, out, _ = run_main("list", "--pick", "--dir", str(self.root))
        self.assertIn(f"- pinned | phase 3 of 5 | held by pid {other.pid}\n", out)

    def test_pick_names_this_session_before_other_session_waiting_for_prompt(self):
        other = start_process(self)
        self.pin(other, "pinned", busy=False, turn_end="2026-12-15T18:40:00")
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        _, out, _ = run_main("list", "--pick", "--dir", str(self.root))
        self.assertIn("- pinned | phase 3 of 5 | this session\n", out)

    def test_pick_names_other_session_waiting_for_prompt_as_idle_since_its_turn_end(self):
        other = start_process(self)
        self.pin(other, "pinned", busy=False, turn_end="2026-12-15T18:40:00")
        self.act_as(self.session)
        _, out, _ = run_main("list", "--pick", "--dir", str(self.root))
        self.assertIn(f"- pinned | phase 3 of 5 | idle: pid {other.pid} since 2026-12-15T18:40\n", out)

    def test_pick_without_tasks_says_so(self):
        empty = self.root / "empty"
        empty.mkdir()
        code, out, _ = run_main("list", "--pick", "--root", str(empty))
        self.assertEqual((code, out), (0, "no open tasks\n"))


class HookTest(SessionTaskTest):
    def run_hook(self, event, **fields):
        hook_input = {"session_id": "session-9", "cwd": str(self.root), **fields}
        with unittest.mock.patch.object(sys, "stdin", io.StringIO(json.dumps(hook_input))):
            code, out, err = run_main("hook", event)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)["hookSpecificOutput"] if out else None

    def own_pin(self):
        return taskview.read_live_pins(self.tasks).get(self.session.pid)

    def test_start_of_unpinned_session_injects_status_without_pin_or_title(self):
        self.act_as(self.session)
        for source in ("startup", "resume"):
            with self.subTest(source):
                output = self.run_hook("session-start", source=source)
                self.assertEqual(output, {
                    "hookEventName": "SessionStart",
                    "additionalContext": "Active task `feature-x`. " + STATUS_BLOCK.format("feature-x").rstrip("\n"),
                })
                self.assertIsNone(self.own_pin())

    def test_resume_of_pinned_session_keeps_name_user_chose(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        output = self.run_hook("session-start", source="resume", session_title="my review")
        self.assertNotIn("sessionTitle", output)
        self.assertEqual((self.own_pin()["title_set"], self.own_pin()["session_id"]), (None, "session-9"))

    def test_resume_of_pinned_session_named_after_task_records_title(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        output = self.run_hook("session-start", source="resume", session_title="pinned")
        self.assertEqual(output["sessionTitle"], "pinned")
        self.assertEqual(self.own_pin()["title_set"], "pinned")

    def test_clear_neither_pins_nor_sets_title(self):
        self.act_as(self.session)
        output = self.run_hook("session-start", source="clear", session_title="feature-x")
        self.assertEqual(output, {"hookEventName": "SessionStart",
                                  "additionalContext": "Active task `feature-x`. " + STATUS_BLOCK.format("feature-x").rstrip("\n")})
        self.assertIsNone(self.own_pin())

    def test_clear_after_switch_resolves_pinned_task(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        output = self.run_hook("session-start", source="clear")
        self.assertTrue(output["additionalContext"].startswith("Active task `pinned`."))

    def test_context_names_holder_and_other_checkout_first(self):
        other = start_process(self)
        self.pin(other, "feature-x")
        worktree = self.root.parent / "elsewhere"
        status = "# Status\n\nUpdated: 2026-12-04 10:00\nWorktree: " + str(worktree) + " (on feature/x)\n"
        (self.branch_folder / "STATUS.md").write_text(status)
        self.act_as(self.session)
        output = self.run_hook("session-start", source="clear")
        self.assertEqual(output["additionalContext"].splitlines()[:3], [
            f"Held by: pid {other.pid}, session session-1, checkout {self.root}, since 2026-12-15T18:30 UTC",
            f"Checkout: this session runs in {self.root}; task `feature-x` works in {worktree}. Edit files there.",
            "Active task `feature-x`. Status from .claude/tasks/feature-x/STATUS.md:",
        ])

    def test_context_has_no_checkout_line_when_session_runs_in_task_worktree(self):
        status = "# Status\n\nWorktree: " + str(self.root) + "\n"
        (self.branch_folder / "STATUS.md").write_text(status)
        output = self.run_hook("session-start", source="clear")
        self.assertNotIn("Checkout:", output["additionalContext"])

    def test_session_start_without_task_prints_nothing(self):
        git(self.root, "checkout", "-q", "-b", "dev")
        (self.tasks / "ACTIVE").unlink()
        self.assertIsNone(self.run_hook("session-start", source="startup"))

    def test_prompt_after_switch_sets_title_once(self):
        self.pin(self.session, "pinned", title_set="feature-x")
        self.act_as(self.session)
        output = self.run_hook("prompt", session_title="feature-x")
        self.assertEqual(output, {"hookEventName": "UserPromptSubmit", "sessionTitle": "pinned"})
        self.assertEqual(self.own_pin()["title_set"], "pinned")
        self.assertIsNone(self.run_hook("prompt", session_title="pinned"))

    def pin_in_other_repository(self, slug):
        """Pin this session to task `slug` in a new repository of its own; return that repository's root."""
        other_root = Path(tempfile.mkdtemp(dir=self.root.parent)).resolve()
        self.addCleanup(shutil.rmtree, other_root, ignore_errors=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(other_root)], check=True)
        other_tasks = other_root / ".claude" / "tasks"
        write_task(other_tasks, slug)
        other_pin = taskview.take_task(other_tasks, slug, self.session.pid, "session-1", other_root, None)
        self.assertIsNotNone(other_pin, "the stand-in process does not run")
        return other_root

    def test_prompt_after_pickup_in_another_repository_renames_title_hook_set_there(self):
        other_root = self.pin_in_other_repository("other-task")
        self.act_as(self.session)
        self.assertEqual(self.run_hook("prompt", cwd=str(other_root))["sessionTitle"], "other-task")
        self.pin(self.session, "pinned")

        output = self.run_hook("prompt", session_title="other-task")

        self.assertEqual(output, {"hookEventName": "UserPromptSubmit", "sessionTitle": "pinned"})

    def test_prompt_after_clear_records_name_under_new_session_id(self):
        self.pin(self.session, "pinned", title_set="pinned")
        self.act_as(self.session)
        self.assertIsNone(self.run_hook("prompt", session_id="session-10", session_title="pinned"))
        other_root = self.pin_in_other_repository("other-task")

        output = self.run_hook("prompt", session_id="session-10", session_title="pinned", cwd=str(other_root))

        self.assertEqual(output, {"hookEventName": "UserPromptSubmit", "sessionTitle": "other-task"})

    def test_resume_of_pinned_session_renames_title_hook_set_in_another_repository(self):
        other_root = self.pin_in_other_repository("other-task")
        self.act_as(self.session)
        self.run_hook("prompt", cwd=str(other_root))
        self.pin(self.session, "pinned")

        output = self.run_hook("session-start", source="resume", session_title="other-task")

        self.assertEqual(output["sessionTitle"], "pinned")

    def test_prompt_in_new_process_resuming_session_named_after_task_renames_it(self):
        earlier = start_process(self)
        self.pin(earlier, "feature-x")
        self.act_as(earlier)
        self.assertEqual(self.run_hook("prompt")["sessionTitle"], "feature-x")
        stop_process(earlier)
        self.pin(self.session, "pinned")
        self.act_as(self.session)

        output = self.run_hook("prompt", session_title="feature-x")

        self.assertEqual(output, {"hookEventName": "UserPromptSubmit", "sessionTitle": "pinned"})

    def test_prompt_after_switch_keeps_name_user_chose(self):
        self.pin(self.session, "pinned", title_set="feature-x")
        self.act_as(self.session)
        self.assertIsNone(self.run_hook("prompt", session_title="my review"))
        self.assertEqual(self.own_pin()["title_set"], "feature-x")

    def test_stop_marks_own_pin_idle_at_turn_end(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        self.advance(minutes=3)
        self.assertIsNone(self.run_hook("stop"))
        pin = self.own_pin()
        self.assertEqual((pin["busy"], pin["turn_end"]), (False, "2026-12-15T18:33:00"))

    def test_stop_keeps_own_pin_busy_while_it_asks_claude_about_a_running_command(self):
        self.pin(self.session, "pinned")
        self.act_as(self.session)
        marker = taskview.get_handoff_path("session-1")
        marker.parent.mkdir(parents=True)
        marker.write_text('{"task": "", "stop": null, "kept": []}\n', encoding="utf-8")
        hook_input = {"session_id": "session-1", "hook_event_name": "Stop", "cwd": str(self.root),
                      "background_tasks": [{"id": "b1", "status": "running"}]}
        with unittest.mock.patch.object(sys, "stdin", io.StringIO(json.dumps(hook_input))):
            code, out, _ = run_main("hook", "stop")

        self.assertEqual((code, json.loads(out)["decision"], self.own_pin()["busy"]), (0, "block", True))

    def test_stop_of_unpinned_session_writes_no_pin(self):
        self.act_as(self.session)
        self.assertIsNone(self.run_hook("stop"))
        self.assertEqual(taskview.read_live_pins(self.tasks), {})

    def test_prompt_marks_own_pin_busy_with_hook_session_and_transcript(self):
        self.pin(self.session, "pinned", title_set="pinned", busy=False, turn_end="2026-12-15T18:30:00")
        self.act_as(self.session)
        self.advance(minutes=4)
        self.assertIsNone(self.run_hook("prompt", session_title="pinned", transcript_path="/t/session-9.jsonl"))
        pin = self.own_pin()
        self.assertEqual((pin["busy"], pin["turn_start"], pin["session_id"], pin["transcript"]),
                         (True, "2026-12-15T18:34:00", "session-9", "/t/session-9.jsonl"))

    def test_prompt_names_session_that_took_task_after_last_turn_once(self):
        self.pin(self.session, "pinned", title_set="pinned", busy=False, turn_end="2026-12-15T18:30:00")
        self.advance(minutes=2)
        other = start_process(self)
        self.pin(other, "pinned")
        self.act_as(self.session)
        self.advance(minutes=1)
        output = self.run_hook("prompt", session_title="pinned")
        self.assertEqual(output, {"hookEventName": "UserPromptSubmit", "additionalContext":
            f"Taken over: pid {other.pid} took task `pinned` at 2026-12-15T18:32 UTC, after this session's last turn."
            " Run `taskview.py resume --status` before editing."})
        self.run_hook("stop")
        self.assertIsNone(self.run_hook("prompt", session_title="pinned"))

    def test_prompt_is_silent_when_other_session_took_task_before_last_turn_ended(self):
        other = start_process(self)
        self.pin(other, "pinned")
        self.pin(self.session, "pinned", title_set="pinned", busy=False, turn_end="2026-12-15T18:31:00")
        self.act_as(self.session)
        self.assertIsNone(self.run_hook("prompt", session_title="pinned"))

    def test_prompt_without_pin_or_claude_pid_prints_nothing(self):
        self.assertIsNone(self.run_hook("prompt"))
        self.act_as(self.session)
        self.assertIsNone(self.run_hook("prompt"))

    def test_hook_with_unreadable_input_uses_process_directory(self):
        with unittest.mock.patch.object(sys, "stdin", io.StringIO("not json")), \
                unittest.mock.patch.object(os, "getcwd", return_value=str(self.root)):
            code, out, _ = run_main("hook", "session-start")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["hookSpecificOutput"]["additionalContext"].startswith("Active task `feature-x`."))


AUTO_PLAN = PLAN.replace("Push: no\n", "Push: no\nSessions: auto\n")
MAX_ONE_REFUSAL = "no handoff: 1 automatic sessions in a row; the next row starts when the user continues the task"


class HandoffTest(TaskFolderTest):
    """Task `sample` with `Sessions: auto`, saved, in the Claude Code session `session-1`."""

    def setUp(self):
        super().setUp()
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude")
        os.environ["CLAUDE_CODE_SESSION_ID"] = "session-1"
        self.folder = write_task(self.tasks, "sample", plan=AUTO_PLAN, status="# Status\n\nState: halted\n")
        (self.tasks / "ACTIVE").write_text("sample\n")
        self.save()

    def save(self, status=None):
        """Make STATUS.md newer than every other task file, as a save does, optionally with new content."""
        if status is not None:
            (self.folder / "STATUS.md").write_text(status, encoding="utf-8")
        now = time.time()
        for path in self.folder.rglob("*"):
            os.utime(path, (now - 60, now - 60))
        os.utime(self.folder / "STATUS.md", (now, now))

    def add_log_entry(self):
        with (self.folder / "LOG.md").open("a", encoding="utf-8") as log:
            log.write("2026-12-18 | 3.2 | 5 min | step | pass | uncommitted\n")
        self.save()

    def set_plan(self, plan):
        (self.folder / "PLAN.md").write_text(plan, encoding="utf-8")
        self.save()

    def handoff(self, *extra):
        """Run `handoff`; return its exit code, or its message when it exits with one, and its output."""
        code, out, err = run_main("handoff", "--dir", str(self.root), *extra)
        self.assertEqual(err, "")
        return code, out

    def stop(self, *statuses, tasks=None, event="Stop"):
        """Run the hook of this event with background tasks of these statuses, or with the given task records; return
        the question it asks Claude, or None."""
        if tasks is None:
            tasks = [{"id": f"b{n}", "status": status} for n, status in enumerate(statuses)]
        hook_input = {"session_id": "session-1", "hook_event_name": event, "cwd": str(self.root),
                      "background_tasks": tasks}
        with unittest.mock.patch.object(sys, "stdin", io.StringIO(json.dumps(hook_input))):
            code, out, err = run_main("hook", "stop")
        self.assertEqual((code, err), (0, ""))
        if not out:
            return None
        answer = json.loads(out)
        self.assertEqual(answer["decision"], "block")
        return answer["reason"]

    def take(self, reason="answer", *extra):
        code, out, err = run_main("handoff", "take", "--session", "session-1", "--reason", reason, *extra)
        self.assertEqual((code, err), (0, ""))
        return out

    def hand_over(self):
        """One automatic session change: handoff, a Stop hook without background runs, and the plugin's take."""
        self.assertEqual(self.handoff()[0], 0)
        self.stop()
        self.assertEqual(self.take(), "handoff: go\n")

    def test_handoff_refuses_outside_a_claude_code_session(self):
        del os.environ["CLAUDE_CODE_SESSION_ID"]
        self.assertEqual(self.handoff(),
                         ("handoff runs only inside a Claude Code session (no CLAUDE_CODE_SESSION_ID)", ""))

    def test_handoff_refuses_and_leaves_no_marker(self):
        cases = {
            "manual": (lambda: self.set_plan(AUTO_PLAN.replace("Sessions: auto", "Sessions: manual")),
                       "automatic sessions are off: the PLAN.md header has no `Sessions: auto`"),
            "no header line": (lambda: self.set_plan(PLAN),
                               "automatic sessions are off: the PLAN.md header has no `Sessions: auto`"),
            "all done": (lambda: self.set_plan(AUTO_PLAN.replace("[ ]", "[x]")), "all phases are closed"),
            "awaiting approval": (lambda: self.save("# Status\n\nState: awaiting-approval\n"),
                                  "the task waits for the user's approval"),
            "unsaved": (lambda: os.utime(self.folder / "PLAN.md", (time.time() + 60,) * 2),
                        "the task files are behind the work; save first"),
        }
        for name, (arrange, reason) in cases.items():
            with self.subTest(name):
                self.set_plan(AUTO_PLAN)
                self.save("# Status\n\nState: halted\n")
                arrange()
                self.assertEqual(self.handoff(), (f"no handoff: {reason}", ""))
                self.assertEqual(self.take(), "handoff: none\n")

    def test_handoff_goes_after_a_stop_hook_without_background_runs(self):
        self.assertEqual(self.handoff(), (0, "handoff: set; when this turn ends, the plugin clears the context and"
                                             " runs /hey-lets-work continue\n"))
        self.stop("completed", "failed", "killed", "stopped")
        self.assertEqual(self.take(), "handoff: go\n")
        self.assertEqual(self.take(), "handoff: none\n")

    def test_handoff_goes_while_only_monitors_run(self):
        self.assertEqual(self.handoff()[0], 0)
        self.stop(tasks=[{"id": "m1", "type": "monitor", "status": "running",
                          "description": "live updates for artifact (auto-armed on publish)"}])

        self.assertEqual(self.take(), "handoff: go\n")

    def test_handoff_needs_a_log_entry_after_an_automatic_session_started(self):
        self.hand_over()
        self.save()
        self.assertEqual(self.handoff(), ("no handoff: no LOG.md line since the last automatic session started;"
                                          " auto mode stops without progress", ""))
        self.add_log_entry()
        self.assertEqual(self.handoff()[0], 0)

    def test_handoff_refuses_after_max_automatic_sessions_in_a_row(self):
        self.set_plan(AUTO_PLAN.replace("Sessions: auto", "Sessions: auto, max 1"))
        self.hand_over()
        self.add_log_entry()
        self.assertEqual(self.handoff(), (MAX_ONE_REFUSAL, ""))

    def test_handoff_after_a_refusal_starts_a_new_row(self):
        self.set_plan(AUTO_PLAN.replace("Sessions: auto", "Sessions: auto, max 1"))
        self.hand_over()
        self.add_log_entry()
        self.assertEqual(self.handoff()[0], MAX_ONE_REFUSAL)
        self.assertEqual(self.handoff()[0], 0)

    def test_handoff_without_a_limit_goes_on_after_many_sessions_in_a_row(self):
        self.hand_over()
        path = self.folder / "sessions.json"
        path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "sessions": 500}), encoding="utf-8")
        self.add_log_entry()
        self.assertEqual(self.handoff()[0], 0)

    def test_handoff_after_a_dropped_handoff_starts_a_new_row(self):
        self.set_plan(AUTO_PLAN.replace("Sessions: auto", "Sessions: auto, max 1"))
        self.hand_over()
        self.add_log_entry()
        self.set_plan(AUTO_PLAN.replace("Sessions: auto", "Sessions: auto, max 2"))
        self.assertEqual(self.handoff()[0], 0)
        self.stop()
        self.assertEqual(self.take("aborted"), "handoff: dropped (the turn ended: aborted)\n")
        self.set_plan(AUTO_PLAN.replace("Sessions: auto", "Sessions: auto, max 1"))
        self.assertEqual(self.handoff()[0], 0)

    def test_handoff_holds_while_a_background_run_goes_and_keeps_the_marker(self):
        self.handoff()
        self.stop("completed", "running")
        self.assertEqual(self.take(), "handoff: held (waits for: b1)\n")
        self.assertEqual(self.take(), "handoff: dropped (no Stop hook record for the turn)\n")

    def test_handoff_holds_only_for_running_tasks_that_are_not_kept(self):
        cases = {
            "all kept": (("--keep", "b0", "b1"), "handoff: go\n"),
            "one kept": (("--keep", "b0"), "handoff: held (waits for: b1)\n"),
            "none kept": ((), "handoff: held (waits for: b0; b1)\n"),
        }
        for name, (arguments, expected) in cases.items():
            with self.subTest(name):
                self.add_log_entry()
                self.assertEqual(self.handoff(*arguments)[0], 0)
                self.stop("running", "running")

                self.assertEqual(self.take(), expected)

    def test_stop_hook_asks_claude_about_each_running_command_with_its_id_and_command(self):
        self.handoff("--keep", "b3")
        question = self.stop(tasks=[
            {"id": "b1", "type": "shell", "status": "running", "description": "Search the assets",
             "command": "cd /work;\ncat $(git ls-files)"},
            {"id": "b2", "type": "shell", "status": "running", "command": "sleep 900"},
            {"id": "b3", "type": "shell", "status": "running", "command": "make build"},
            {"id": "b4", "type": "shell", "status": "completed", "command": "make lint"},
        ])

        self.assertEqual([line for line in question.splitlines() if line.startswith("- b")],
                         ["- b1: Search the assets | cd /work; cat $(git ls-files)", "- b2: sleep 900 | sleep 900"])

    def test_held_handoff_names_the_commands_it_waits_for(self):
        self.handoff()
        self.stop(tasks=[{"id": "b1", "status": "running", "description": "Search the assets", "command": "grep x"},
                         {"id": "b2", "status": "running", "command": "x" * 81}])

        self.assertEqual(self.take(), f"handoff: held (waits for: Search the assets; {'x' * 77}...)\n")

    def test_stop_hook_asks_only_once_about_a_command_also_after_another_handoff(self):
        self.handoff()
        self.assertIsNotNone(self.stop("running"))
        self.assertIsNone(self.stop("running"))
        self.handoff()
        self.assertIsNone(self.stop("running"))

        question = self.stop("running", "running")

        self.assertEqual([line for line in question.splitlines() if line.startswith("- b")], ["- b1: b1"])

    def test_handoff_goes_when_the_command_was_stopped_or_kept_after_the_question(self):
        cases = {"stopped": ((), ("killed",)), "kept": (("--keep", "b0"), ("running",))}
        for name, (arguments, statuses) in cases.items():
            with self.subTest(name):
                self.add_log_entry()
                self.handoff()
                self.stop("running")
                if arguments:
                    self.handoff(*arguments)
                self.stop(*statuses)

                self.assertEqual(self.take(), "handoff: go\n")

    def test_stop_hook_asks_nothing_after_a_failed_turn(self):
        self.handoff()

        self.assertIsNone(self.stop("running", event="StopFailure"))

    def test_held_handoff_goes_after_the_next_stop_without_background_runs(self):
        self.handoff()
        self.stop("pending")
        self.take()
        self.stop("completed")
        self.assertEqual(self.take(), "handoff: go\n")

    def test_handoff_take_drops_the_marker_when_the_turn_gave_no_answer(self):
        cases = {
            "aborted": (("aborted",), "handoff: dropped (the turn ended: aborted)\n"),
            "error": (("error",), "handoff: dropped (the turn ended: error)\n"),
            "empty answer": (("answer", "--empty-answer"), "handoff: dropped (the turn ended without an answer)\n"),
        }
        for name, (arguments, expected) in cases.items():
            with self.subTest(name):
                self.handoff()
                self.stop()
                self.assertEqual(self.take(*arguments), expected)
                self.assertEqual(self.take(), "handoff: none\n")

    def test_handoff_take_drops_the_marker_without_a_stop_hook_record(self):
        self.handoff()
        self.assertEqual(self.take(), "handoff: dropped (no Stop hook record for the turn)\n")
        self.assertEqual(self.take(), "handoff: none\n")

    def set_stop_age(self, seconds):
        """Date the marker's Stop hook record this many seconds back."""
        path = self.home / ".cache" / "hey-lets-work" / "handoff" / "session-1.json"
        marker = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsInstance(marker["stop"], dict)
        moment = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=seconds)
        marker["stop"]["time"] = f"{moment:%Y-%m-%dT%H:%M:%S}"
        path.write_text(json.dumps(marker), encoding="utf-8")

    def test_handoff_take_after_a_plugin_reload_goes_only_right_after_the_turn_end(self):
        cases = {
            "right after": (0, "handoff: go\n"),
            "within the limit": (50, "handoff: go\n"),
            "past the limit": (70, "handoff: dropped (the turn ended too long before the plugin loaded)\n"),
        }
        for name, (age, expected) in cases.items():
            with self.subTest(name):
                self.add_log_entry()
                self.assertEqual(self.handoff()[0], 0)
                self.stop()
                self.set_stop_age(age)
                self.assertEqual(self.take("reload"), expected)
                self.assertEqual(self.take(), "handoff: none\n")

    def test_handoff_take_after_a_plugin_reload_drops_the_marker_without_a_stop_hook_record(self):
        self.handoff()
        self.assertEqual(self.take("reload"), "handoff: dropped (no Stop hook record for the turn)\n")
        self.assertEqual(self.take(), "handoff: none\n")

    def test_plugin_reload_goes_again_for_a_taken_marker_and_counts_one_session(self):
        self.hand_over()
        self.assertEqual(self.take("reload"), "handoff: go\n")
        row = json.loads((self.folder / "sessions.json").read_text(encoding="utf-8"))
        self.assertEqual(row["sessions"], 1)

    def test_plugin_loaded_long_after_a_taken_marker_does_not_go(self):
        self.hand_over()
        self.set_stop_age(70)
        self.assertEqual(self.take("reload"), "handoff: none\n")

    def test_plugin_reload_goes_when_the_replaced_version_takes_the_marker_during_the_check(self):
        self.assertEqual(self.handoff()[0], 0)
        self.stop()
        get_handoff_refusal = taskview.get_handoff_refusal

        def refuse_after_other_take(*args):
            with unittest.mock.patch.object(taskview, "get_handoff_refusal", get_handoff_refusal):
                self.assertEqual(self.take(), "handoff: go\n")
            return get_handoff_refusal(*args)

        with unittest.mock.patch.object(taskview, "get_handoff_refusal", refuse_after_other_take):
            self.assertEqual(self.take("reload"), "handoff: go\n")
        row = json.loads((self.folder / "sessions.json").read_text(encoding="utf-8"))
        self.assertEqual(row["sessions"], 1)

    def test_plugin_reload_after_a_later_turn_does_not_go_for_a_used_marker(self):
        self.hand_over()
        self.stop()
        self.assertEqual(self.take("reload"), "handoff: none\n")

    def test_plugin_reload_after_a_failed_turn_drops_the_marker(self):
        self.handoff()
        self.stop(event="StopFailure")
        self.assertEqual(self.take("reload"), "handoff: dropped (the turn ended: error)\n")
        self.assertEqual(self.take(), "handoff: none\n")

    def test_handoff_deletes_only_markers_older_than_30_days(self):
        markers = self.home / ".cache" / "hey-lets-work" / "handoff"
        markers.mkdir(parents=True)
        for name, days in (("old", 31), ("recent", 29)):
            (markers / f"{name}.json").write_text("{}\n", encoding="utf-8")
            age = time.time() - days * 24 * 3600
            os.utime(markers / f"{name}.json", (age, age))
        self.assertEqual(self.handoff()[0], 0)
        self.assertEqual({path.name for path in markers.iterdir()}, {"recent.json", "session-1.json"})

    def test_held_handoff_outlasts_a_plugin_reload_and_goes_at_the_next_turn_end(self):
        self.handoff()
        self.stop("running")
        self.assertEqual(self.take(), "handoff: held (waits for: b0)\n")
        self.assertEqual(self.take("reload"), "handoff: none\n")
        self.stop("completed")
        self.assertEqual(self.take(), "handoff: go\n")

    def test_handoff_take_drops_the_marker_when_sessions_turned_manual_after_handoff(self):
        self.handoff()
        self.stop()
        self.set_plan(AUTO_PLAN.replace("Sessions: auto", "Sessions: manual"))
        self.assertEqual(self.take(), "handoff: dropped (automatic sessions are off: the PLAN.md header has no"
                                      " `Sessions: auto`)\n")

    def test_handoff_take_drops_the_marker_when_the_task_folder_is_gone(self):
        self.handoff()
        self.stop()
        shutil.rmtree(self.folder)
        self.assertEqual(self.take(), f"handoff: dropped (no task folder {self.folder})\n")

    def test_handoff_take_needs_session_and_reason(self):
        for arguments in (("--session", "session-1"), ("--reason", "answer")):
            with self.subTest(arguments):
                code, _, err = run_main("handoff", "take", *arguments)
                self.assertEqual(code, 2)
                self.assertIn("handoff take needs --session and --reason", err)

    def test_stop_hook_without_marker_or_with_bad_input_writes_nothing(self):
        handoff_folder = self.home / ".cache" / "hey-lets-work" / "handoff"
        for text in ('{"session_id": "session-1", "background_tasks": []}', '{"session_id": "../x"}', "not json"):
            with self.subTest(text):
                with unittest.mock.patch.object(sys, "stdin", io.StringIO(text)):
                    self.assertEqual(run_main("hook", "stop"), (0, "", ""))
                self.assertFalse(handoff_folder.exists(), f"hook created {handoff_folder}")


class SessionsHeaderTest(TaskFolderTest):
    def test_sessions_header_sets_the_automatic_session_limit(self):
        cases = {
            "Sessions: auto\n": math.inf,
            "Sessions: auto, max 3 in a row\n": 3,
            "Sessions: manual\n": None,
            "": None,
        }
        for line, expected in cases.items():
            with self.subTest(line):
                folder = self.tasks / "sample"
                shutil.rmtree(folder, ignore_errors=True)
                write_task(self.tasks, "sample", plan=PLAN.replace("Push: no\n", "Push: no\n" + line))
                self.assertEqual(taskview.read_automatic_sessions_max(folder), expected)

    def test_sessions_line_below_the_header_does_not_count(self):
        folder = write_task(self.tasks, "sample", plan=PLAN.replace("Goal text.\n", "Goal text.\nSessions: auto\n"))
        self.assertIsNone(taskview.read_automatic_sessions_max(folder))


class PhaseTest(unittest.TestCase):
    def test_current_phase_skips_ticked_and_dropped(self):
        lines = PLAN.splitlines()
        _, sections = taskview.split_plan(lines)
        start, end = sections["Phases"]
        phases = taskview.parse_phases(lines[start + 1:end])
        self.assertEqual([phase_id for phase_id, _, _ in phases], ["1", "2", "3", "4", "5"])
        current = taskview.find_current_phase(phases)
        self.assertEqual(phases[current][0], "3")
        self.assertEqual(len(phases[current][2]), 4)

    def test_phase_ids_with_letters(self):
        phases = taskview.parse_phases(["2. [x] one", "2b. [ ] two", "   - 2b.1 [ ] step"])
        self.assertEqual([phase_id for phase_id, _, _ in phases], ["2", "2b"])
        self.assertEqual(phases[1][2], ["2b. [ ] two", "   - 2b.1 [ ] step"])

    def test_all_closed(self):
        phases = taskview.parse_phases(["1. [x] one", "2. [X] two", "3. [-] three"])
        self.assertIsNone(taskview.find_current_phase(phases))

    def test_steps_with_mark_before_or_after_id(self):
        phases = taskview.parse_phases(["3. [ ] build", "   - 3.1 [x] done", "   - [ ] 3.2 open", "   - 3.5 m wide"])
        self.assertEqual(taskview.parse_steps(phases[0][2]), [("3.1", "x"), ("3.2", " ")])


class PositionTest(unittest.TestCase):
    def test_total_is_last_phase_number_when_closed_entries_carry_letters(self):
        phases = taskview.parse_phases(["1. [x] one", "1b. [x] extra", "2. [ ] two", "   - 2.1 [x] a", "3. [ ] three"])
        self.assertEqual(taskview.describe_position(phases, 2), "Position: phase 2 of 3: two")

    def test_total_is_entry_count_when_last_id_has_letter(self):
        phases = taskview.parse_phases(["1. [ ] one", "   - 1.1 [ ] a", "1b. [ ] extra"])
        self.assertEqual(taskview.describe_position(phases, 0), "Position: phase 1 of 2: one; next step 1.1, a (1 of 1)")

    def test_next_step_is_named_by_its_text_before_the_first_dash_or_colon_without_kind(self):
        cases = [
            ("   - 1.1 [ ] build — readers at setup — follows: a.py:1 — check: tests", "1.1, readers at setup"),
            ("   - 1.1 [ ] build — install: copy the skill — check: diff", "1.1, install"),
            ("   - [ ] 1.1 research (depth: code) — cause of the hang", "1.1, cause of the hang"),
            ("   - 1.1 [ ] research: 14, 15 — Leak stains: floor stains around drips", "1.1, Leak stains"),
            ("   - [ ] 1.1 [research (depth: code)] play smoke on 6.7", "1.1, play smoke on 6.7"),
            ("   - [ ] 1.1 (moved 2026-12-08, user) Install per project", "1.1, Install per project"),
            ("   - 1.1 [ ] review: real triage on a repository", "1.1, real triage on a repository"),
            ("   - 1.1 [ ] research (depth: practice) — static app landing pages:", "1.1, static app landing pages"),
            ("   - 1.1 [ ] the step text is longer than forty characters in all", "1.1, the step text is longer than forty ch..."),
            ("   - 1.1 [ ]", "1.1"),
        ]
        for step_line, expected_label in cases:
            with self.subTest(step_line=step_line):
                phases = taskview.parse_phases(["1. [ ] build — one", step_line])
                self.assertEqual(taskview.describe_position(phases, 0),
                                 f"Position: phase 1 of 1: build — one; next step {expected_label} (1 of 1)")


class NumberingTest(unittest.TestCase):
    def test_plain_numbering_has_no_warning(self):
        phases = taskview.parse_phases(["1. [x] one", "   - 1.1 [x] a", "2. [ ] two", "   - 2.1 [ ] b", "3. [-] three"])
        self.assertEqual(taskview.find_numbering_problems(phases), [])

    def test_open_letter_and_third_level_ids_are_named(self):
        phases = taskview.parse_phases([
            "7. [ ] build",
            "   - [x] 7.12a.1b closed",
            "   - 7.12e [ ] letter step",
            "     - [ ] 7.12e.1 third level",
            "   - 7.13 [ ] plain step",
            "8b. [ ] lettered phase",
        ])
        self.assertEqual(taskview.find_numbering_problems(phases), [
            "! Numbering: open entries 8b, 7.12e, 7.12e.1 break the phase `<n>` and step `<n>.<m>` format;"
            " renumber them at the next phase planning.",
        ])

    def test_phase_number_jump(self):
        phases = taskview.parse_phases(["8. [x] eight", "9. [x] nine", "13. [ ] thirteen"])
        self.assertEqual(taskview.find_numbering_problems(phases), ["! Numbering: phase numbers jump from 9 to 13."])

    def test_long_id_list_is_cut(self):
        lines = ["1. [ ] build"] + [f"   - 1.{n}a [ ] step" for n in range(1, 11)]
        problems = taskview.find_numbering_problems(taskview.parse_phases(lines))
        self.assertEqual(len(problems), 1)
        self.assertIn("1.8a and 2 more break", problems[0])


def make_phase_lines(phase_mark, step_count):
    """Return the plan lines of phase 1 with the given mark and step_count steps, the first one dropped."""
    steps = [f"   - 1.{n} [{'-' if n == 1 else 'x'}] step" for n in range(1, step_count + 1)]
    return [f"1. [{phase_mark}] build — one"] + steps


class PhaseSizeTest(unittest.TestCase):
    def test_open_phase_at_the_cap_has_no_warning(self):
        phases = taskview.parse_phases(make_phase_lines(" ", 12))
        self.assertEqual(taskview.find_size_problems(phases), [])

    def test_open_phase_over_the_cap_is_named_with_its_count(self):
        phases = taskview.parse_phases(make_phase_lines(" ", 13))
        self.assertEqual(taskview.find_size_problems(phases), [
            "! Phase: phase 1 has 13 steps, over the cap of 12; move a group of steps with its own goal into a new"
            " phase (actions/plan.md § Numbering).",
        ])

    def test_closed_phase_over_the_cap_has_no_warning(self):
        phases = taskview.parse_phases(make_phase_lines("x", 13))
        self.assertEqual(taskview.find_size_problems(phases), [])


class HeadingTest(unittest.TestCase):
    def test_section_ends_at_same_or_higher_level(self):
        lines = NOTES.splitlines()
        headings = {title: (level, start, end) for level, title, start, end in taskview.find_headings(lines)}
        level, start, end = headings["Findings"]
        self.assertEqual(lines[end], "## Measurements")
        level, start, end = headings["Detail"]
        self.assertEqual(lines[end], "## Measurements")
        level, start, end = headings["Notes"]
        self.assertEqual(end, len(lines))

    def test_fenced_hash_lines_are_not_headings(self):
        titles = [title for _, title, _, _ in taskview.find_headings(NOTES.splitlines())]
        self.assertNotIn("not a heading inside a fence", titles)


class ResumeTest(TaskFolderTest):
    def resume(self, *extra):
        (self.tasks / "ACTIVE").write_text("sample\n")
        return run_main("resume", "--dir", str(self.root), *extra)

    def test_names_the_open_items_for_the_user(self):
        folder = write_task(self.tasks, "sample")
        self.assertNotIn("For the user:", self.resume()[1])
        (folder / "notes").mkdir()
        (folder / "notes" / "for-user.md").write_text("# For the user\n\n- first\n  continued\n- second\n")

        _, out, _ = self.resume()

        self.assertIn("\nFor the user: 2 open item(s) in notes/for-user.md; show them at the next halt"
                      " (SKILL.md § For the user).\n", out)

    def test_prints_header_current_phase_and_index(self):
        folder = write_task(self.tasks, "sample")
        (folder / "notes").mkdir()
        (folder / "notes" / "3.2.md").write_text("# Step 3.2\n\ntext\n")
        (folder / "notes" / "3.md").write_text("# Phase 3\n")
        (folder / "notes" / "1.1.md").write_text("# Step 1.1\n")
        code, out, _ = self.resume()
        self.assertEqual(code, 0)
        self.assertIn("Git: not a git repo", out)
        self.assertIn("Autonomy: build: halt-per-step", out)
        self.assertIn("- `make test`", out)
        self.assertIn("- 2026-12-01 Decision one.", out)
        self.assertNotIn("Goal text.", out)
        self.assertIn("Not printed (PLAN.md lines): Goal 7-10", out)
        self.assertIn("1. [x] research — first phase", out)
        self.assertNotIn("1.1 [x] closed step", out)
        self.assertIn("     with a second line", out)
        self.assertIn("4. [ ] review — next phase", out)
        self.assertNotIn("later phase", out)
        self.assertIn("... 1 more phases", out)
        self.assertIn("## Inbox: 2 entries", out)
        self.assertIn("- 2026-12-02 First entry continues here.", out)
        self.assertNotIn("line 2", out)
        self.assertIn("line 7", out)
        self.assertLess(out.index("notes/3.md"), out.index("notes/3.2.md"))
        self.assertIn("notes/: 1 files of other phases", out)
        self.assertIn("Findings", out)
        self.assertNotIn("Detail", out)
        self.assertNotIn("# STATUS.md", out)
        self.assertNotIn("! Decisions", out)
        self.assertIn("Position: phase 3 of 5: build — current phase — follows: src/app.py:1 — check: tests; next step"
                      " 3.2, open step (2 of 2)", out)
        self.assertNotIn("! Numbering", out)

    def test_prints_approach_line_of_header(self):
        approach = "Approach: per-step; review: in full-review (one review after the rework)"
        write_task(self.tasks, "sample", plan=PLAN.replace("Autonomy:", approach + "\nAutonomy:", 1))
        code, out, _ = self.resume()
        self.assertEqual(code, 0)
        self.assertIn(approach + "\nAutonomy: build: halt-per-step", out)

    def test_status_flag_and_missing_files(self):
        folder = write_task(self.tasks, "sample")
        (folder / "LOG.md").unlink()
        (folder / "NOTES.md").unlink()
        code, out, _ = self.resume("--status")
        self.assertEqual(code, 0)
        self.assertIn("# STATUS.md", out)
        self.assertIn("Phase: 3 of 5", out)

    def test_decisions_warning(self):
        decisions = "".join(f"- 2026-12-01 Decision {n} {'x' * 100}\n" for n in range(70))
        write_task(self.tasks, "sample", plan=PLAN.replace("- 2026-12-01 Decision one.\n", decisions))
        _, out, _ = self.resume()
        self.assertIn("! Decisions are", out)

    def test_decision_heads_over_limit(self):
        decisions = "".join(
            f"- 2026-12-01 Decision {n} {'x' * 150}\n  continuation {n} {'y' * 100}\n" for n in range(12)
        )
        write_task(self.tasks, "sample", plan=PLAN.replace("- 2026-12-01 Decision one.\n", decisions))
        _, out, _ = self.resume()
        self.assertIn("## Decisions: 12 entries, ", out)
        self.assertIn("full text: taskview.py section PLAN.md Decisions", out)
        heads = [line for line in out.splitlines() if line.startswith("- 2026-12-01 Decision")]
        self.assertEqual(len(heads), 12)
        self.assertTrue(all(len(line) == 2 + taskview.DECISION_HEAD_WIDTH for line in heads))
        self.assertTrue(heads[0].endswith("..."))
        self.assertNotIn("continuation", out)
        self.assertNotIn("! Decisions are", out)

    def test_decisions_in_full_under_limit(self):
        decisions = "- 2026-12-01 Decision one.\n  Its second line.\n"
        write_task(self.tasks, "sample", plan=PLAN.replace("- 2026-12-01 Decision one.\n", decisions))
        _, out, _ = self.resume()
        self.assertIn("## Decisions\n\n- 2026-12-01 Decision one.\n  Its second line.", out)
        self.assertNotIn("first lines only", out)

    def test_inbox_entries_in_full(self):
        entry = "- 2026-12-03 Second entry " + "z" * 300 + "\n"
        write_task(self.tasks, "sample", plan=PLAN.replace("- 2026-12-03 Second entry\n", entry))
        _, out, _ = self.resume()
        self.assertIn(entry.strip(), out)

    def test_inbox_with_entries_warns_to_place_them(self):
        write_task(self.tasks, "sample")
        _, out, _ = self.resume()
        self.assertIn("## Inbox: 2 entries", out)
        self.assertIn("! Inbox not empty: place each item before the next step (SKILL.md § Inbox).", out)

    def test_empty_inbox_has_no_warning(self):
        empty_inbox = PLAN.split("## Inbox")[0] + "## Inbox\n"
        write_task(self.tasks, "sample", plan=empty_inbox)
        _, out, _ = self.resume()
        self.assertIn("## Inbox: 0 entries", out)
        self.assertNotIn("! Inbox", out)

    def test_git_line(self):
        self.init_git("feature/x")
        write_task(self.tasks, "feature-x")
        code, out, _ = run_main("resume", "--dir", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("Git: feature/x @ no commits, 1 changed files", out)

    def test_no_task_exits_with_message(self):
        code, _, _ = run_main("resume", "--dir", str(self.root))
        self.assertIn("No task", str(code))


class SectionTest(TaskFolderTest):
    def setUp(self):
        super().setUp()
        write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("sample\n")

    def test_prints_matching_section_without_nested_repeat(self):
        code, out, _ = run_main("section", "--dir", str(self.root), "NOTES.md", "findings")
        self.assertEqual(code, 0)
        self.assertIn("== NOTES.md:3-10", out)
        self.assertIn("Detail text.", out)
        self.assertNotIn("Measurements", out)
        _, out, _ = run_main("section", "--dir", str(self.root), "NOTES.md", "e")
        self.assertEqual(out.count("== NOTES.md:"), 1)

    def test_outline(self):
        _, out, _ = run_main("section", "--dir", str(self.root), "NOTES.md", "--outline")
        self.assertEqual(len(out.splitlines()), 4)
        self.assertIn("### Detail", out)

    def test_no_match_lists_headings(self):
        code, out, err = run_main("section", "--dir", str(self.root), "NOTES.md", "nothing")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("## Measurements", err)


class StatusTest(TaskFolderTest):
    def test_status_block(self):
        write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("sample\n")
        _, out, _ = run_main("status", "--dir", str(self.root))
        self.assertTrue(out.startswith("Active task `sample`. Status from .claude/tasks/sample/STATUS.md:\n# Status"))

    def test_status_empty_without_task(self):
        code, out, _ = run_main("status", "--dir", str(self.root))
        self.assertEqual((code, out), (0, ""))


class StateTest(TaskFolderTest):
    def write_sample(self, plan=PLAN, status="# Status\n"):
        folder = write_task(self.tasks, "sample", plan=plan, status=status)
        (self.tasks / "ACTIVE").write_text("sample\n")
        return folder

    def set_times(self, folder, status_time, other_time):
        for path in folder.rglob("*"):
            os.utime(path, (other_time, other_time))
        os.utime(folder / "STATUS.md", (status_time, status_time))

    def state(self):
        code, out, _ = run_main("state", "--dir", str(self.root))
        self.assertEqual(code, 0)
        return out.splitlines()

    def test_no_task(self):
        self.assertEqual(self.state(), ["state: none", "stale: no"])

    def test_saved_states(self):
        folder = self.write_sample()
        cases = {
            "State: halted\n": "halted",
            "State: awaiting-approval\n": "awaiting-approval",
            "State: mid-step (check failed)\n": "mid-step",
            "State: unknown\n": "halted",
            "Phase: 3 of 5\n": "halted",
        }
        for line, expected in cases.items():
            with self.subTest(line):
                (folder / "STATUS.md").write_text("# Status\n\n" + line, encoding="utf-8")
                self.assertEqual(self.state()[0], f"state: {expected}")

    def test_all_done_with_dropped_phase(self):
        self.write_sample(plan=PLAN.replace("[ ]", "[x]"), status="State: mid-step\n")
        self.assertEqual(self.state()[0], "state: all-done")

    def test_fresh_status(self):
        folder = self.write_sample()
        (folder / "notes").mkdir()
        (folder / "notes" / "3.1.md").write_text("# Step\n")
        now = time.time()
        self.set_times(folder, now, now - 60)
        self.assertEqual(self.state()[1], "stale: no")

    def test_task_file_newer(self):
        folder = self.write_sample()
        now = time.time()
        self.set_times(folder, now - 60, now - 120)
        os.utime(folder / "PLAN.md", (now, now))
        self.assertEqual(self.state()[1], "stale: yes")
        (folder / "notes").mkdir()
        (folder / "notes" / "3.1.md").write_text("# Step\n")
        os.utime(folder / "PLAN.md", (now - 120, now - 120))
        self.assertEqual(self.state()[1], "stale: yes")

    def test_missing_status_is_stale(self):
        folder = self.write_sample()
        (folder / "STATUS.md").unlink()
        self.assertEqual(self.state(), ["state: halted", "stale: yes"])

    def test_repository_change_newer(self):
        self.init_git("dev")
        folder = self.write_sample()
        source = self.root / "src" / "main.py"
        source.parent.mkdir()
        source.write_text("print()\n")
        now = time.time()
        self.set_times(folder, now - 60, now - 120)
        os.utime(source, (now - 120, now - 120))
        scratch = folder / "scratch" / "capture.txt"
        scratch.parent.mkdir()
        scratch.write_text("x\n")
        self.assertEqual(self.state()[1], "stale: no")
        os.utime(source, (now, now))
        self.assertEqual(self.state()[1], "stale: yes")

    def test_head_commit_newer(self):
        self.init_git("dev")
        (self.root / ".gitignore").write_text(".claude/\n")
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
        subprocess.run(["git", "-C", str(self.root), *identity, "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.root), *identity, "commit", "-q", "-m", "first"], check=True)
        folder = self.write_sample()
        now = time.time()
        self.set_times(folder, now - 3600, now - 7200)
        self.assertEqual(self.state()[1], "stale: yes")
        self.set_times(folder, now + 60, now - 7200)
        self.assertEqual(self.state()[1], "stale: no")

    def use_transcript(self, records):
        claude_dir = self.root / "claude"
        path = claude_dir / "projects" / "-other-checkout" / "session-1.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
        os.environ["CLAUDE_CONFIG_DIR"] = str(claude_dir)
        os.environ["CLAUDE_CODE_SESSION_ID"] = "session-1"

    def tool_call(self, epoch, tool, command=""):
        record = reply(datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).isoformat(), tool, "t1")
        record["message"]["content"][0]["input"] = {"command": command} if command else {}
        return record

    def write_changed_repository_file(self, epoch):
        self.init_git("dev")
        source = self.root / "src" / "main.py"
        source.parent.mkdir()
        source.write_text("print()\n")
        os.utime(source, (epoch, epoch))

    def test_other_session_repository_change_is_not_stale_with_transcript(self):
        folder = self.write_sample()
        saved = time.time() - 600
        self.set_times(folder, saved, saved - 60)
        self.write_changed_repository_file(saved + 300)
        self.use_transcript([self.tool_call(saved - 30, "Edit"), self.tool_call(saved + 60, "Read")])
        self.assertEqual(self.state()[1], "stale: no")

    def test_session_edit_after_status_is_stale(self):
        folder = self.write_sample()
        saved = time.time() - 600
        for tool in ("Edit", "Write", "NotebookEdit", "Bash", "Agent", "Task"):
            with self.subTest(tool):
                self.set_times(folder, saved, saved - 60)
                self.use_transcript([self.tool_call(saved + 60, tool, "git status" if tool == "Bash" else "")])
                self.assertEqual(self.state()[1], "stale: yes")

    def test_taskview_bash_call_after_status_is_not_stale(self):
        folder = self.write_sample()
        saved = time.time() - 600
        self.set_times(folder, saved, saved - 60)
        command = "python3 ~/.claude/skills/hey-lets-work/taskview.py state"
        self.use_transcript([self.tool_call(saved + 60, "Bash", command)])
        self.assertEqual(self.state()[1], "stale: no")

    def test_task_file_newer_than_status_is_stale_with_transcript(self):
        folder = self.write_sample()
        saved = time.time() - 600
        self.set_times(folder, saved, saved - 60)
        os.utime(folder / "PLAN.md", (saved + 60, saved + 60))
        self.use_transcript([self.tool_call(saved - 30, "Edit")])
        self.assertEqual(self.state()[1], "stale: yes")

    def test_changed_paths_of_renames(self):
        porcelain = " M a.py\0R  new.py\0old.py\0?? dir/b c.py\0"
        self.assertEqual(taskview.parse_changed_paths(porcelain), ["a.py", "new.py", "dir/b c.py"])


class ListTest(TaskFolderTest):
    def flags_by_task(self, out):
        flags = {}
        current = None
        for line in out.splitlines():
            if line.startswith("- "):
                current = line[2:].split(" ")[0]
                flags[current] = []
            elif line.startswith("  ! "):
                flags[current].append(line[4:])
        return flags

    def test_flags(self):
        write_task(self.tasks, "fresh")
        closed_plan = PLAN.replace("[ ]", "[x]")
        write_task(self.tasks, "finished", plan=closed_plan)
        stale = write_task(self.tasks, "stale", status="# Status\n")
        nine_days_before_today = datetime.datetime(2026, 11, 27, 12, 0).timestamp()
        os.utime(stale / "STATUS.md", (nine_days_before_today, nine_days_before_today))
        big = write_task(self.tasks, "big", plan=PLAN + "x" * 31 * 1024)
        (big / "notes").mkdir()
        (big / "notes" / "3.1.md").write_text("y" * 61 * 1024)
        (big / "NOTES.md").write_text("z" * 61_500)
        (self.tasks / "_done").mkdir()
        (self.tasks / "ACTIVE").write_text("gone\n")
        out = "\n".join(taskview.build_list(self.root, datetime.date(2026, 12, 6)))
        flags = self.flags_by_task(out)
        self.assertIn("! ACTIVE names missing folder `gone`", out)
        self.assertNotIn("_done", flags)
        self.assertEqual(flags["fresh"], [])
        self.assertEqual(flags["finished"], ["all phases ticked, task not closed"])
        self.assertEqual(flags["stale"], ["STATUS.md 9 days old"])
        self.assertEqual(flags["big"], [
            "PLAN.md 32 KB, over 30 KB",
            "NOTES.md 61 KB, over 60 KB",
            "notes/3.1.md 61 KB, over 60 KB",
        ])

    def test_files_at_size_limit_are_not_flagged(self):
        plan = PLAN + "x" * (30 * 1024 - len(PLAN.encode("utf-8")))
        edge = write_task(self.tasks, "edge", plan=plan)
        (edge / "NOTES.md").write_text("z" * 60 * 1024)
        out = "\n".join(taskview.build_list(self.root, datetime.date(2026, 12, 4)))
        self.assertEqual(self.flags_by_task(out)["edge"], [])

    def test_updated_line_ages_status(self):
        write_task(self.tasks, "sample", status="Updated: 2026-11-20 09:00\n")
        out = "\n".join(taskview.build_list(self.root, datetime.date(2026, 12, 4)))
        self.assertIn("STATUS.md 14 days old", out)

    def test_empty_active(self):
        write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("")
        out = "\n".join(taskview.build_list(self.root, datetime.date(2026, 12, 4)))
        self.assertIn("! ACTIVE is empty", out)


class WorktreeListTest(WorktreeTest):
    def setUp(self):
        super().setUp()
        clock = unittest.mock.patch.object(taskview, "get_utc_now", return_value=PIN_TIME)
        clock.start()
        self.addCleanup(clock.stop)

    def list_lines(self):
        store_root = taskview.find_store_root(self.linked)
        return taskview.build_list(store_root, datetime.date(2026, 12, 5))

    def test_list_names_holder_and_worktree_per_task(self):
        write_task(self.tasks, "feature-x")
        write_task(self.tasks, "pinned")
        write_task(self.tasks, "plain")
        other = start_process(self)
        elsewhere = self.root / "elsewhere"
        taskview.take_task(self.tasks, "pinned", other.pid, "session-1", elsewhere, None)
        self.assertEqual(self.list_lines(), [
            f"Tasks in {self.tasks}",
            f"- feature-x | free | worktree {self.linked} | updated 2026-12-04 10:00 | phase 3 of 5",
            f"- pinned | held by pid {other.pid} | worktree {elsewhere} | updated 2026-12-04 10:00 | phase 3 of 5",
            "- plain | free | worktree - | updated 2026-12-04 10:00 | phase 3 of 5",
        ])

    def test_list_names_worktree_status_records_over_pin_and_branch(self):
        folder = write_task(self.tasks, "feature-x")
        status = (folder / "STATUS.md").read_text().replace("Phase:", f"Worktree: {self.main}\nPhase:")
        (folder / "STATUS.md").write_text(status)
        session = start_process(self)
        taskview.take_task(self.tasks, "feature-x", session.pid, "session-1", self.root / "elsewhere", None)
        self.assertEqual(self.list_lines()[1],
                         f"- feature-x | held by pid {session.pid} | worktree {self.main} | updated 2026-12-04 10:00 | phase 3 of 5")

    def test_list_prints_move_hint_for_task_in_linked_worktree(self):
        write_task(self.tasks, "plain")
        stray = write_task(self.linked / ".claude" / "tasks", "feature-x")
        self.assertEqual(self.list_lines()[-1], f"! move: mv {stray} {self.tasks / 'feature-x'}")
        self.assertTrue(stray.is_dir())

    def test_list_names_task_in_both_store_and_linked_worktree_as_duplicate(self):
        kept = write_task(self.tasks, "feature-x")
        stray = write_task(self.linked / ".claude" / "tasks", "feature-x")
        self.assertEqual(self.list_lines()[-1], f"! duplicate: {stray} and {kept} both hold `feature-x`; keep one")

    def test_list_in_worktree_of_bare_repository_prints_no_hint_for_its_own_tasks(self):
        bare = self.root / "bare.git"
        git(self.root, "clone", "-q", "--bare", str(self.main), str(bare))
        checkout = self.root / "bare-linked"
        git(bare, "worktree", "add", "-q", str(checkout), "dev")
        tasks = checkout / ".claude" / "tasks"
        write_task(tasks, "plain")
        self.assertEqual(taskview.build_list(taskview.find_store_root(checkout), datetime.date(2026, 12, 5)), [
            f"Tasks in {tasks}",
            "- plain | free | worktree - | updated 2026-12-04 10:00 | phase 3 of 5",
        ])

    def test_list_without_store_folder_still_prints_move_hint(self):
        stray = write_task(self.linked / ".claude" / "tasks", "feature-x")
        self.assertEqual(self.list_lines(), [
            f"No task folder: {self.tasks}",
            f"! move: mv {stray} {self.tasks / 'feature-x'}",
        ])


class SplitTest(TaskFolderTest):
    def setUp(self):
        super().setUp()
        self.folder = write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("sample\n")
        self.lines = NOTES.rstrip("\n").split("\n")

    def run_split(self, ranges, *options):
        map_path = self.root / "map.json"
        map_path.write_text(json.dumps(ranges), encoding="utf-8")
        return run_main("split", "--dir", str(self.root), str(map_path), *options)

    def read_folder(self):
        return {
            str(path.relative_to(self.folder)): path.read_text(encoding="utf-8")
            for path in sorted(self.folder.rglob("*")) if path.is_file()
        }

    def test_plan_only_writes_nothing(self):
        before = self.read_folder()
        code, out, _ = self.run_split([[1, 2, "NOTES.md"], [3, 10, "notes/1.md"], [11, len(self.lines), "NOTES.md"]])
        self.assertEqual(code, 0)
        self.assertIn("notes/1.md", out)
        self.assertIn("Plan only", out)
        self.assertEqual(self.read_folder(), before)

    def test_write_loses_no_line(self):
        last = len(self.lines)
        code, out, _ = self.run_split(
            [[1, 2, "NOTES.md"], [3, 10, "notes/1.md"], [11, last, "NOTES.md"]], "--write"
        )
        self.assertEqual(code, 0, out)
        notes = (self.folder / "NOTES.md").read_text(encoding="utf-8").split("\n")[:-1]
        step = (self.folder / "notes" / "1.md").read_text(encoding="utf-8").split("\n")[:-1]
        self.assertEqual(notes, self.lines[0:2] + self.lines[10:last])
        self.assertEqual(step, self.lines[2:10])
        self.assertEqual(sorted(notes + step), sorted(self.lines))
        self.assertEqual((self.folder / "scratch" / "NOTES.md.orig").read_text(encoding="utf-8"), NOTES)

    def test_source_without_range_is_removed(self):
        (self.folder / "notes").mkdir()
        (self.folder / "notes" / "1.md").write_text("a\nb\nc\n", encoding="utf-8")
        code, out, _ = self.run_split(
            [[1, 1, "notes/1.1.md"], [2, 3, "notes/1.2.md"]], "--source", "notes/1.md", "--write"
        )
        self.assertEqual(code, 0, out)
        self.assertFalse((self.folder / "notes" / "1.md").exists())
        self.assertEqual((self.folder / "notes" / "1.2.md").read_text(encoding="utf-8"), "b\nc\n")
        self.assertTrue((self.folder / "scratch" / "notes-1.md.orig").is_file())

    def test_refuses_bad_maps_and_writes_nothing(self):
        last = len(self.lines)
        (self.folder / "notes").mkdir()
        (self.folder / "notes" / "2.md").write_text("kept\n", encoding="utf-8")
        before = self.read_folder()
        cases = {
            "lines not covered exactly once: [3]": [[1, 2, "NOTES.md"], [4, last, "NOTES.md"]],
            "lines not covered exactly once: [2]": [[1, 2, "NOTES.md"], [2, last, "NOTES.md"]],
            "outside lines": [[1, last + 1, "NOTES.md"]],
            "target is not": [[1, 2, "../escape.md"], [3, last, "NOTES.md"]],
            "Targets exist": [[1, 2, "notes/2.md"], [3, last, "NOTES.md"]],
        }
        for message, ranges in cases.items():
            with self.subTest(message):
                code, _, _ = self.run_split(ranges, "--write")
                self.assertIn(message, str(code))
                self.assertEqual(self.read_folder(), before)


def prompt(stamp, text="do it"):
    return {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": text}}


def reply(stamp, tool=None, tool_id=None, sidechain=False):
    part = {"type": "tool_use", "id": tool_id, "name": tool, "input": {}} if tool else {"type": "text", "text": "ok"}
    return {"type": "assistant", "timestamp": stamp, "isSidechain": sidechain,
            "message": {"role": "assistant", "content": [part]}}


def tool_result(stamp, tool_id):
    return {"type": "user", "timestamp": stamp,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": "done"}]}}


def attachment(stamp):
    return {"type": "attachment", "timestamp": stamp, "attachment": {"type": "deferred_tools_record"}}


TWO_TURNS = [
    prompt("2026-12-09T10:00:00Z"),
    reply("2026-12-09T10:01:00Z", "Bash", "t1"),
    attachment("2026-12-09T10:02:00Z"),
    tool_result("2026-12-09T10:03:00Z", "t1"),
    reply("2026-12-09T10:04:00Z"),
    attachment("2026-12-09T10:20:00Z"),
    prompt("2026-12-09T10:30:00Z"),
    reply("2026-12-09T10:32:00Z"),
]


class MinutesTest(TaskFolderTest):
    def write_transcript(self, records, path=None):
        path = path or self.root / "session.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [record if isinstance(record, str) else json.dumps(record) for record in records]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def run_minutes(self, *args):
        return run_main("minutes", "--dir", str(self.root), *args)

    def test_counts_claude_work_and_skips_user_pauses(self):
        transcript = self.write_transcript(TWO_TURNS)
        code, out, _ = self.run_minutes("--transcript", str(transcript), "--since", "2026-12-09T09:00:00Z")
        self.assertEqual(code, 0)
        self.assertEqual(out, "6 min (Claude working time since 2026-12-09 09:00 UTC)\n")

    def test_counts_only_work_after_since(self):
        transcript = self.write_transcript(TWO_TURNS)
        _, out, _ = self.run_minutes("--transcript", str(transcript), "--since", "2026-12-09T10:02:00Z")
        self.assertEqual(out, "4 min (Claude working time since 2026-12-09 10:02 UTC)\n")

    def test_partial_minute_rounds_up(self):
        transcript = self.write_transcript([prompt("2026-12-09T10:00:00Z"), reply("2026-12-09T10:01:01Z")])
        _, out, _ = self.run_minutes("--transcript", str(transcript), "--since", "2026-12-09T09:00:00Z")
        self.assertEqual(out, "2 min (Claude working time since 2026-12-09 09:00 UTC)\n")

    def test_wait_for_answer_to_question_is_not_counted(self):
        transcript = self.write_transcript([
            prompt("2026-12-09T10:00:00Z"),
            reply("2026-12-09T10:01:00Z", "AskUserQuestion", "q1"),
            tool_result("2026-12-09T10:20:00Z", "q1"),
            reply("2026-12-09T10:21:00Z"),
        ])
        _, out, _ = self.run_minutes("--transcript", str(transcript), "--since", "2026-12-09T09:00:00Z")
        self.assertEqual(out, "2 min (Claude working time since 2026-12-09 09:00 UTC)\n")

    def test_subagent_records_and_broken_lines_are_skipped(self):
        transcript = self.write_transcript([
            prompt("2026-12-09T10:00:00Z"),
            reply("2026-12-09T10:01:00Z"),
            "not json",
            reply("2026-12-09T10:50:00Z", sidechain=True),
            prompt("2026-12-09T11:00:00Z"),
            reply("2026-12-09T11:01:00Z"),
        ])
        _, out, _ = self.run_minutes("--transcript", str(transcript), "--since", "2026-12-09T09:00:00Z")
        self.assertEqual(out, "2 min (Claude working time since 2026-12-09 09:00 UTC)\n")

    def test_since_defaults_to_log_change_time(self):
        self.init_git("feature/x-1")
        folder = write_task(self.tasks, "feature-x-1")
        saved = datetime.datetime(2026, 12, 9, 10, 2, tzinfo=datetime.timezone.utc).timestamp()
        os.utime(folder / "LOG.md", (saved, saved))
        transcript = self.write_transcript(TWO_TURNS)
        _, out, _ = self.run_minutes("--transcript", str(transcript))
        self.assertEqual(out, "4 min (Claude working time since 2026-12-09 10:02 UTC)\n")

    def test_finds_transcript_from_session_id(self):
        claude_dir = self.root / "claude"
        self.write_transcript(TWO_TURNS, claude_dir / "projects" / "-repository" / "session-1.jsonl")
        environment = {"CLAUDE_CONFIG_DIR": str(claude_dir), "CLAUDE_CODE_SESSION_ID": "session-1"}
        with unittest.mock.patch.dict(os.environ, environment):
            _, out, _ = self.run_minutes("--since", "2026-12-09T09:00:00Z")
        self.assertEqual(out, "6 min (Claude working time since 2026-12-09 09:00 UTC)\n")

    def test_missing_transcript_prints_unknown(self):
        environment = {"CLAUDE_CONFIG_DIR": str(self.root / "claude"), "CLAUDE_CODE_SESSION_ID": "session-1"}
        with unittest.mock.patch.dict(os.environ, environment):
            code, out, _ = self.run_minutes("--since", "2026-12-09T09:00:00Z")
        self.assertEqual(code, 0)
        self.assertEqual(out, "? min (no transcript found for this session)\n")


class GrowthTest(TaskFolderTest):
    def run_growth(self, log, plan=PLAN):
        folder = write_task(self.tasks, "sample", plan)
        (folder / "LOG.md").write_text(log, encoding="utf-8")
        return run_main("growth", "--dir", str(self.root), "--task", "sample")

    def test_prints_estimate_line_logged_minutes_and_open_and_dropped_phases(self):
        plan = PLAN.replace("Ticket: none\n", "Ticket: none\nFirst estimate: ~60 min in 4 phases (2026-12-01)\n")
        log = ("# Log\n\n<!-- date | step | <minutes> min | what -->\n"
               "2026-12-01 | 1.1 | 12 min | read the code | done | uncommitted\n"
               "2026-12-02 | 3.1 | 30 min | took 99 min of builds | pass | uncommitted\n")
        code, out, _ = self.run_growth(log, plan)
        self.assertEqual(code, 0)
        self.assertEqual(out, "first estimate: ~60 min in 4 phases (2026-12-01)\n"
                              "spent: 42 min in 2 log entries\n"
                              "phases: 4, 3 open (1 dropped)\n")

    def test_entries_without_minutes_are_counted_apart(self):
        log = ("2026-12-01 | setup | ? min | task set up | approved | no code\n"
               "2026-12-02 | 1.1 | 5 min | read the code | done | uncommitted\n"
               "2026-12-03 | note without a time\n")
        _, out, _ = self.run_growth(log)
        self.assertEqual(out.splitlines()[1], "spent: 5 min in 3 log entries, 2 without a time")

    def test_plan_without_estimate_line_says_so(self):
        _, out, _ = self.run_growth("")
        self.assertEqual(out.splitlines()[:2], ["first estimate: none in PLAN.md", "spent: 0 min in 0 log entries"])


CHECK_TIME = datetime.datetime(2026, 12, 10, 9, 7, tzinfo=datetime.timezone.utc)


class CheckTest(TaskFolderTest):
    def setUp(self):
        super().setUp()
        self.folder = write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("sample\n")
        self.write_file("src/app.py", "print(1)\n")
        self.write_file("src/util.py", "VALUE = 1\n")
        self.write_file("README.md", "# Readme\n")

    def write_file(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def init_repository(self):
        self.init_git("dev")
        git = ["git", "-C", str(self.root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
        subprocess.run([*git, "add", "src", "README.md"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "first"], check=True)
        head = subprocess.run([*git, "rev-parse", "--short", "HEAD"], check=True, capture_output=True, text=True)
        self.assertRegex(head.stdout, r"^[0-9a-f]{7,}\n$", "git rev-parse gave no short commit id")
        return head.stdout.strip()

    def run_check(self, *args):
        with unittest.mock.patch.object(taskview, "get_utc_now", return_value=CHECK_TIME):
            return run_main("check", *args, "--dir", str(self.root))

    def test_record_then_list_with_unchanged_scope_reports_unchanged(self):
        head = self.init_repository()
        recorded = self.run_check("record", "Linux suite", "12 passed", "src")
        self.assertEqual(recorded, (0, "recorded Linux suite: 12 passed; 2 files under src\n", ""))
        listed = self.run_check("list")
        self.assertEqual(listed, (0, f"Linux suite: 12 passed at 2026-12-10T09:07 UTC on {head}, scope src; unchanged\n", ""))

    def test_list_after_change_inside_scope_names_file(self):
        head = self.init_repository()
        self.run_check("record", "Linux suite", "12 passed", "src")
        self.write_file("src/util.py", "VALUE = 2\n")
        _, out, _ = self.run_check("list")
        self.assertEqual(out, f"Linux suite: 12 passed at 2026-12-10T09:07 UTC on {head}, scope src; changed: src/util.py\n")

    def test_list_after_change_outside_scope_reports_unchanged(self):
        head = self.init_repository()
        self.run_check("record", "Linux suite", "12 passed", "src")
        self.write_file("README.md", "# Readme, rewritten\n")
        _, out, _ = self.run_check("list", "Linux suite")
        self.assertEqual(out, f"Linux suite: 12 passed at 2026-12-10T09:07 UTC on {head}, scope src; unchanged\n")

    def test_list_labels_added_and_removed_files(self):
        head = self.init_repository()
        self.run_check("record", "Linux suite", "12 passed", "src")
        self.write_file("src/new.py", "NEW = 1\n")
        (self.root / "src" / "app.py").unlink()
        _, out, _ = self.run_check("list")
        self.assertEqual(out, f"Linux suite: 12 passed at 2026-12-10T09:07 UTC on {head}, scope src;"
                              " changed: src/app.py (removed), src/new.py (added)\n")

    def test_list_ignores_ignored_files_and_task_folder(self):
        head = self.init_repository()
        self.write_file(".gitignore", "build/\n")
        self.run_check("record", "Everything", "passed", ".")
        self.write_file("build/out.txt", "artefact\n")
        (self.folder / "NOTES.md").write_text("# Notes\n\nNew finding.\n", encoding="utf-8")
        _, out, _ = self.run_check("list")
        self.assertEqual(out, f"Everything: passed at 2026-12-10T09:07 UTC on {head}, scope .; unchanged\n")

    def test_list_shows_newest_run_of_check_only(self):
        head = self.init_repository()
        self.run_check("record", "Linux suite", "3 failed", "src")
        self.write_file("src/util.py", "VALUE = 2\n")
        self.run_check("record", "Linux suite", "12 passed", "src")
        _, out, _ = self.run_check("list")
        self.assertEqual(out, f"Linux suite: 12 passed at 2026-12-10T09:07 UTC on {head}, scope src; unchanged\n")

    def test_record_and_list_work_outside_git(self):
        self.run_check("record", "Screens", "4 shots", "src/app.py")
        self.write_file("src/app.py", "print(2)\n")
        _, out, _ = self.run_check("list")
        self.assertEqual(out, "Screens: 4 shots at 2026-12-10T09:07 UTC on no commit, scope src/app.py; changed: src/app.py\n")

    def test_list_cuts_long_change_list(self):
        head = self.init_repository()
        self.run_check("record", "Linux suite", "12 passed", "src")
        for number in range(10):
            self.write_file(f"src/extra_{number}.py", "\n")
        _, out, _ = self.run_check("list")
        shown = ", ".join(f"src/extra_{number}.py (added)" for number in range(8))
        self.assertEqual(out, f"Linux suite: 12 passed at 2026-12-10T09:07 UTC on {head}, scope src;"
                              f" changed: {shown} and 2 more\n")

    def test_record_with_missing_scope_path_fails_with_message(self):
        result = self.run_check("record", "Linux suite", "12 passed", "missing")
        self.assertEqual(result, ("Scope path not found: missing", "", ""))
        self.assertFalse((self.folder / taskview.CHECKS_FILE).exists())

    def test_record_with_scope_without_files_fails_with_message(self):
        (self.root / "empty").mkdir()
        result = self.run_check("record", "Linux suite", "12 passed", "empty")
        self.assertEqual(result, ("No files under the scope: empty", "", ""))

    def test_list_without_records_says_so(self):
        _, out, _ = self.run_check("list")
        self.assertEqual(out, f"no recorded checks in {self.folder / taskview.CHECKS_FILE}\n")

    def test_list_of_unknown_check_names_recorded_ones(self):
        self.run_check("record", "Linux suite", "12 passed", "src")
        _, out, _ = self.run_check("list", "Windows suite")
        self.assertEqual(out, "no recorded run of Windows suite; recorded: Linux suite\n")

    def test_list_with_broken_ledger_line_fails_with_line_number(self):
        (self.folder / taskview.CHECKS_FILE).write_text('{"check": "x"}\n', encoding="utf-8")
        result = self.run_check("list")
        self.assertEqual(result, (f"{taskview.CHECKS_FILE}:1 lacks time, result, head, scope, files", "", ""))


class PhaseRecordTest(TaskFolderTest):
    """Phase 3 of the sample plan is an open build phase with steps 3.1 and 3.2."""

    def setUp(self):
        super().setUp()
        self.folder = write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("sample\n")
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("print(1)\n", encoding="utf-8")

    def init_repository(self):
        self.init_git("dev")
        (self.root / ".gitignore").write_text(".claude/tasks/\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "first")
        return git(self.root, "rev-parse", "HEAD")

    def run_phase(self, *args):
        with unittest.mock.patch.object(taskview, "get_utc_now", return_value=CHECK_TIME):
            return run_main("phase", *args, "--dir", str(self.root))

    def test_start_records_working_tree_with_untracked_file_and_keeps_index(self):
        head = self.init_repository()
        (self.root / "src" / "new.py").write_text("NEW = 1\n", encoding="utf-8")

        code, out, _ = self.run_phase("start", "3")

        tree = git(self.root, "rev-parse", "refs/hey-lets-work/sample/phase-3-start")
        self.assertEqual((code, out), (0, f"recorded phase 3 start: build, 2 planned steps, commit {head[:7]}, "
                                          f"tree {tree[:7]}\n"))
        self.assertEqual(git(self.root, "ls-tree", "-r", "--name-only", tree).splitlines(),
                         [".gitignore", "src/app.py", "src/new.py"])
        self.assertEqual(git(self.root, "status", "--porcelain"), "?? src/new.py")

    def test_resume_prints_start_of_current_phase(self):
        head = self.init_repository()
        self.run_phase("start", "3")
        tree = git(self.root, "rev-parse", "HEAD^{tree}")

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertIn(f"\nPhase start: {head[:7]} (tree {tree[:7]}) at 2026-12-10T09:07 UTC\n", out)

    def test_resume_names_the_planning_file_for_a_current_phase_without_steps(self):
        self.init_repository()
        plan = (self.folder / "PLAN.md").read_text(encoding="utf-8")
        (self.folder / "PLAN.md").write_text(plan.replace("3. [ ] build", "3. [x] build"), encoding="utf-8")

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertIn(f"\n! Plan: phase 4 has no steps; read {SCRIPT.parent / 'actions' / 'plan.md'} and apply its"
                      " planning gate.\n", out)

    def test_resume_names_no_planning_file_for_a_current_phase_with_steps(self):
        self.init_repository()

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertNotIn("! Plan:", out)

    def test_resume_reads_the_approach_from_the_plan_header_only(self):
        plan = PLAN.replace("Goal text.\n", "Goal text, with an example header:\n\nApproach: per-step\n")
        (self.folder / "PLAN.md").write_text(plan, encoding="utf-8")

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertNotIn("! Rules:", out)

    def test_resume_names_the_rule_file_the_next_step_needs(self):
        research = SCRIPT.parent / "actions" / "research.md"
        review = SCRIPT.parent / "actions" / "review.md"
        per_step = ("Ticket: none\n", "Ticket: none\nApproach: per-step\n")
        cases = [
            ("research phase", [("3. [ ] build", "3. [ ] research")], research),
            ("design phase", [("3. [ ] build", "3. [ ] design")], research),
            ("review phase", [("3. [ ] build", "3. [ ] review")], review),
            ("research step in a build phase", [("3.2 open step", "3.2 research (depth: code) — open step")], research),
            ("build step under per-step", [per_step], research),
        ]
        for name, replacements, rule_file in cases:
            with self.subTest(name):
                plan = PLAN
                for old, new in replacements:
                    plan = plan.replace(old, new)
                (self.folder / "PLAN.md").write_text(plan, encoding="utf-8")

                _, out, _ = run_main("resume", "--dir", str(self.root))

                self.assertIn(f"\n! Rules: read {rule_file} before the next step.\n", out)

    def test_resume_names_no_rule_file_for_a_plain_build_step(self):
        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertIn("next step 3.2", out)
        self.assertNotIn("! Rules:", out)

    def test_resume_names_no_rule_file_for_a_build_step_that_starts_with_its_research(self):
        for reference in ("1, 2", "notes/3.1.md § Research"):
            with self.subTest(reference):
                plan = PLAN.replace("3.2 open step", f"3.2 research: {reference} — open step")
                (self.folder / "PLAN.md").write_text(plan, encoding="utf-8")

                _, out, _ = run_main("resume", "--dir", str(self.root))

                self.assertIn("next step 3.2, open step", out)
                self.assertNotIn("! Rules:", out)

    def test_resume_asks_to_record_start_of_current_build_phase_without_one(self):
        self.init_repository()

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertIn("\n! Phase: phase 3 has no start record, so its review gate has no base; run taskview.py phase"
                      " start 3 (with --at <commit> when its work began earlier).\n", out)

    def test_resume_does_not_ask_for_start_of_non_build_phase(self):
        self.init_repository()
        plan = self.folder / "PLAN.md"
        plan.write_text(plan.read_text().replace("3. [ ] build — current phase", "3. [ ] design — current phase"))

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertNotIn("! Phase:", out)

    def test_close_counts_steps_added_since_start(self):
        self.init_repository()
        self.run_phase("start", "3")
        plan = self.folder / "PLAN.md"
        plan.write_text(plan.read_text().replace("     with a second line\n",
                                                 "     with a second line\n   - 3.3 [ ] added step\n"))
        head = git(self.root, "rev-parse", "HEAD")
        tree = git(self.root, "rev-parse", "HEAD^{tree}")

        code, out, _ = self.run_phase("close", "3")

        self.assertEqual((code, out), (0, f"recorded phase 3 close: 3 steps, 2 planned, commit {head[:7]}, "
                                          f"tree {tree[:7]}\n"))

    def test_close_without_start_says_so(self):
        self.init_repository()

        _, out, _ = self.run_phase("close", "3")

        self.assertIn("recorded phase 3 close: 2 steps, no start recorded, ", out)

    def move_steps_out_of_plan(self):
        plan = self.folder / "PLAN.md"
        lines = plan.read_text().splitlines()
        first = lines.index("3. [ ] build — current phase — follows: src/app.py:1 — check: tests") + 1
        last = next(index for index in range(first, len(lines)) if lines[index].startswith("4. "))
        plan.write_text("\n".join(lines[:first] + lines[last:]) + "\n")

    def read_close_steps(self):
        records = [json.loads(line) for line in (self.folder / taskview.PHASES_FILE).read_text().splitlines()]
        return [record["steps"] for record in records if record["event"] == "close"]

    def test_close_after_steps_left_the_plan_is_refused_and_records_nothing(self):
        self.init_repository()
        self.run_phase("start", "3")
        self.move_steps_out_of_plan()

        code, _, _ = self.run_phase("close", "3")

        self.assertEqual(code, "Phase 3 has no steps in PLAN.md but 2 were planned: close a phase before its steps move"
                               " to the notes, or give their final count with --steps")
        self.assertEqual(self.read_close_steps(), [])

    def test_close_with_steps_option_records_that_count(self):
        self.init_repository()
        self.run_phase("start", "3")
        self.move_steps_out_of_plan()

        code, out, _ = self.run_phase("close", "3", "--steps", "4")

        self.assertEqual(code, 0)
        self.assertIn("recorded phase 3 close: 4 steps, 2 planned, ", out)
        self.assertEqual(self.read_close_steps(), [4])

    def test_close_with_steps_option_below_one_is_refused_and_records_nothing(self):
        self.init_repository()
        self.run_phase("start", "3")
        for count in ("0", "-1"):
            with self.subTest(count):
                code, _, err = self.run_phase("close", "3", "--steps", count)

                self.assertEqual(code, 2)
                self.assertIn("phase close --steps needs a count of at least 1", err)
                self.assertEqual(self.read_close_steps(), [])

    def test_start_at_earlier_commit_records_that_commit_and_its_tree(self):
        first = self.init_repository()
        (self.root / "src" / "app.py").write_text("print(2)\n", encoding="utf-8")
        git(self.root, "commit", "-q", "-am", "second")
        first_tree = git(self.root, "rev-parse", f"{first}^{{tree}}")

        _, out, _ = self.run_phase("start", "3", "--at", first)

        self.assertEqual(out, f"recorded phase 3 start: build, 2 planned steps, commit {first[:7]}, "
                              f"tree {first_tree[:7]}\n")
        self.assertEqual(git(self.root, "rev-parse", "refs/hey-lets-work/sample/phase-3-start"), first_tree)

    def test_start_at_commit_names_untracked_files_that_count_as_phase_changes(self):
        head = self.init_repository()
        (self.root / "src" / "probe.py").write_text("PROBE = 1\n", encoding="utf-8")
        (self.root / "notes.txt").write_text("note\n", encoding="utf-8")

        _, out, _ = self.run_phase("start", "3", "--at", "HEAD")

        self.assertEqual(out.splitlines()[1:], ["2 untracked files count as changes of this phase: the tree of HEAD"
                                                " holds no untracked files; leave out those older than the phase at"
                                                " its review gate"])
        self.assertEqual(git(self.root, "rev-parse", "refs/hey-lets-work/sample/phase-3-start"),
                         git(self.root, "rev-parse", f"{head}^{{tree}}"))

    def test_start_at_unknown_id_fails_and_records_nothing(self):
        self.init_repository()

        result = self.run_phase("start", "3", "--at", "nope")

        self.assertEqual(result, ("Unknown commit or tree: nope", "", ""))
        self.assertFalse((self.folder / taskview.PHASES_FILE).exists())

    def test_dir_and_task_work_before_and_after_the_command(self):
        write_task(self.tasks, "other", plan=PLAN.replace("   - [ ] 3.2 open step", "   - [x] 3.2 open step"))
        cases = [
            ("before", ("--dir", str(self.root), "--task", "other", "phase", "start", "3")),
            ("after", ("phase", "start", "3", "--dir", str(self.root), "--task", "other")),
            ("split", ("--dir", str(self.root), "phase", "start", "3", "--task", "other")),
        ]
        for name, arguments in cases:
            with self.subTest(name):
                ledger = self.tasks / "other" / taskview.PHASES_FILE
                ledger.unlink(missing_ok=True)

                code, _, err = run_main(*arguments)

                self.assertEqual((code, err), (0, ""))
                self.assertEqual(len(ledger.read_text().splitlines()), 1)

    def test_unknown_phase_fails_with_plan_phases(self):
        result = self.run_phase("start", "9")

        self.assertEqual(result, (f"No phase 9 in {self.folder / 'PLAN.md'}; phases: 1, 2, 3, 4, 5", "", ""))

    def test_start_outside_git_records_steps_without_snapshot(self):
        code, out, _ = self.run_phase("start", "3")

        self.assertEqual((code, out), (0, "recorded phase 3 start: build, 2 planned steps, no git snapshot\n"))
        _, resumed, _ = run_main("resume", "--dir", str(self.root))
        self.assertNotIn("Phase start:", resumed)


WARNING_PLAN = PLAN.replace("""3. [ ] build — current phase — follows: src/app.py:1 — check: tests
   - 3.1 [x] done step — review gate
   - [ ] 3.2 open step — research: 1
     with a second line
""", """3. [ ] build — current phase — check: tests
   - 3.1 [x] closed step without tag
   - 3.2 [ ] open step without tag
   - 3.3 [ ] open step tagged on its second line
     — follows: src/app.py:4
   - 3.4 [ ] open step — research: 1
""")


class BuildWarningTest(TaskFolderTest):
    """Phase 3 of WARNING_PLAN is an open build phase without a tag; phase 2 is a dropped build phase."""

    def state(self, plan):
        write_task(self.tasks, "sample", plan=plan)
        (self.tasks / "ACTIVE").write_text("sample\n")
        return run_main("state", "--dir", str(self.root))[1].splitlines()

    def test_state_names_untagged_open_build_phase_and_steps_only(self):
        self.assertIn("! Build: 3, 3.2 name neither follows: nor research:; add the pattern or a research step first"
                      " (actions/plan.md § Pattern or research).", self.state(WARNING_PLAN))

    def test_state_has_no_build_warning_when_every_open_entry_is_tagged(self):
        lines = self.state(PLAN)

        self.assertEqual([line for line in lines if line.startswith("! ")], [])


OVER_CAP_PLAN = PLAN.replace("""   - 3.1 [x] done step — review gate
   - [ ] 3.2 open step — research: 1
     with a second line
""", "".join(f"   - 3.{n} [ ] step {n} — follows: src/app.py:1\n" for n in range(1, 14)))
OVER_CAP_WARNING = ("! Phase: phase 3 has 13 steps, over the cap of 12; move a group of steps with its own goal into a"
                    " new phase (actions/plan.md § Numbering).")


class PhaseSizeWarningTest(TaskFolderTest):
    """Phase 3 of OVER_CAP_PLAN is the open phase, with 13 steps."""

    def setUp(self):
        super().setUp()
        write_task(self.tasks, "sample", plan=OVER_CAP_PLAN)
        (self.tasks / "ACTIVE").write_text("sample\n")

    def test_state_warns_about_open_phase_over_the_cap(self):
        lines = run_main("state", "--dir", str(self.root))[1].splitlines()

        self.assertIn(OVER_CAP_WARNING, lines)

    def test_resume_warns_about_open_phase_over_the_cap(self):
        lines = run_main("resume", "--dir", str(self.root))[1].splitlines()

        self.assertIn(OVER_CAP_WARNING, lines)


class ClosedGateWarningTest(TaskFolderTest):
    """Phase 1 of CLOSED_PLAN is a closed build phase."""

    CLOSED_PLAN = PLAN.replace("1. [x] research — first phase", "1. [x] build — first phase — follows: a.py:1")

    def setUp(self):
        super().setUp()
        self.folder = write_task(self.tasks, "sample", plan=self.CLOSED_PLAN)
        (self.tasks / "ACTIVE").write_text("sample\n")
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("print(1)\n", encoding="utf-8")

    def gate_warnings(self):
        lines = run_main("state", "--dir", str(self.root))[1].splitlines()
        return [line for line in lines if line.startswith("! Gate:")]

    def test_closed_build_phase_with_start_and_no_gate_is_named(self):
        run_main("phase", "start", "1", "--dir", str(self.root))

        self.assertEqual(self.gate_warnings(), ["! Gate: phase 1 closed without a review gate; run it and record it"
                                                " with taskview.py gate record."])

    def test_closed_build_phase_with_gate_record_is_quiet(self):
        run_main("phase", "start", "1", "--dir", str(self.root))
        run_main("gate", "record", "clean", "src", "--phase", "1", "--dir", str(self.root))

        self.assertEqual(self.gate_warnings(), [])

    def test_closed_build_phase_without_start_record_is_quiet(self):
        self.assertEqual(self.gate_warnings(), [])

    def test_plan_without_review_is_quiet(self):
        plan = self.folder / "PLAN.md"
        plan.write_text(plan.read_text().replace("Ticket: none\n", "Ticket: none\nApproach: standard; review: none (spike)\n"))
        run_main("phase", "start", "1", "--dir", str(self.root))

        self.assertEqual(self.gate_warnings(), [])


HUB_REVIEW_SCRIPT = SCRIPT.parents[4] / "code-review" / "hey-review-my-work" / "skills" / "hey-review-my-work" / "review.py"


class GateTest(TaskFolderTest):
    """Runs the hub's review.py from a scratch Claude config folder; phase 3 is the sample plan's open build phase."""

    def setUp(self):
        super().setUp()
        if not HUB_REVIEW_SCRIPT.is_file():
            self.skipTest("hey-review-my-work is not beside this skill, as it is in the hub repository")
        self.folder = write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("sample\n")
        self.claude_dir = self.root / "claude config"
        script = self.claude_dir / "skills" / "hey-review-my-work" / "review.py"
        script.parent.mkdir(parents=True)
        shutil.copy2(HUB_REVIEW_SCRIPT, script)
        shutil.copytree(HUB_REVIEW_SCRIPT.with_name("review_tool"), script.with_name("review_tool"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.claude_dir)
        os.environ.pop("CONTEXT_GUARD_FIRST_WARNING", None)
        self.init_git("dev")
        self.write_file(".gitignore", ".claude/tasks/\nclaude config/\nhome/\n")
        self.write_file("src/app.py", "print(1)\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "first")

    def write_file(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_view(self, *args):
        with unittest.mock.patch.object(taskview, "get_utc_now", return_value=CHECK_TIME):
            return run_main(*args, "--dir", str(self.root))

    def start_phase(self):
        self.run_view("phase", "start", "3")
        return git(self.root, "rev-parse", "HEAD^{tree}")

    def close_open_steps(self):
        plan = self.folder / "PLAN.md"
        plan.write_text(plan.read_text().replace("   - [ ] 3.2 open step", "   - [x] 3.2 open step"))

    def write_code_tokens(self, name, tokens):
        """Writes a new source file of 8-byte lines, 2 tokens a line, so its diff reads about this many tokens."""
        self.write_file(name, "AB = 12\n" * (tokens // 2))

    def test_open_step_keeps_the_gate_not_due_whatever_the_change_size(self):
        cases = [("small change", 400), ("change over one review session", 90_000)]
        self.start_phase()
        for name, tokens in cases:
            with self.subTest(name):
                self.write_code_tokens("src/large.py", tokens)

                self.assertEqual(self.run_view("gate"),
                                 (0, "gate: not due (open steps: 3.2; the review runs after the last step)\n", ""))

    def write_steps(self, *lines):
        plan = self.folder / "PLAN.md"
        old = "   - 3.1 [x] done step — review gate\n   - [ ] 3.2 open step — research: 1\n     with a second line\n"
        text = plan.read_text()
        self.assertIn(old, text)
        plan.write_text(text.replace(old, "".join(f"   - {line}\n" for line in lines)))

    def test_gate_is_due_in_the_step_that_names_the_review_once_it_is_next(self):
        cases = [
            ("closing step", ["3.1 [x] form", "3.2 [ ] Phase check and review — tests, then the review gate"], "due in step 3.2"),
            ("own step after the closing step", ["3.1 [x] phase check", "3.2 [ ] review — whole phase"], "due in step 3.2"),
            ("own step before the closing step", ["3.1 [ ] Review — review gate", "3.2 [ ] play test"], "due in step 3.1"),
            ("work ahead of the review", ["3.1 [ ] form", "3.2 [ ] Review — review gate"],
             "not due (open steps: 3.1, 3.2; the review runs in step 3.2)"),
            ("work that mentions a review gate ahead of it",
             ["3.1 [ ] Fix the review gate message — follows: src/app.py:1", "3.2 [ ] Gate review of the phase"],
             "not due (open steps: 3.1, 3.2; the review runs in step 3.2)"),
            ("closing step that lists it", ["3.1 [x] form", "3.2 [ ] Phase check — README; review\n     gate — run"],
             "due in step 3.2"),
        ]
        for name, steps, expected in cases:
            with self.subTest(name):
                self.setUp()
                self.write_steps(*steps)
                self.start_phase()
                self.write_file("src/app.py", "print(2)\n")

                self.assertIn(f"gate: {expected}", self.run_view("gate")[1])

    def test_build_phase_whose_steps_leave_the_review_out_is_named(self):
        warning = "! Review: no step of phase 3 names its review"
        without = ["3.1 [x] form", "3.2 [ ] code review tool — research: 1", "3.3 [-] Review — review gate"]
        cases = [
            ("no step names it", without, "", True),
            ("a step names it", ["3.1 [x] form", "3.2 [ ] Review — review gate"], "", False),
            ("a closed step names it", ["3.1 [x] Review — review gate", "3.2 [ ] play test — research: 1"], "", False),
            ("the approach drops it", without, "Approach: standard; review: none (spike)\n", False),
        ]
        for name, steps, approach, is_named in cases:
            with self.subTest(name):
                self.setUp()
                self.write_steps(*steps)
                plan = self.folder / "PLAN.md"
                plan.write_text(plan.read_text().replace("Ticket: none\n", f"Ticket: none\n{approach}"))

                outputs = [self.run_view(*command)[1] for command in (("phase", "start", "3"), ("resume",), ("state",))]

                self.assertEqual([warning in out for out in outputs], [is_named] * 3)

    def test_phase_that_needs_no_review_step_gets_no_review_warning(self):
        cases = [
            ("closed", "4. [x] build — next phase\n   - 4.1 [x] form\n"),
            ("not a build phase", "4. [ ] research — next phase\n   - 4.1 [ ] sources\n"),
            ("not planned yet", "4. [ ] build — next phase — follows: src/app.py:1\n"),
        ]
        plan = self.folder / "PLAN.md"
        text = plan.read_text()
        old = "4. [ ] review — next phase\n"
        self.assertIn(old, text)
        for name, phase in cases:
            with self.subTest(name):
                plan.write_text(text.replace(old, phase))

                self.assertNotIn("! Review:", self.run_view("state")[1])

    def test_review_step_needs_no_pattern_and_names_the_review_rules(self):
        self.write_steps("3.1 [x] form", "3.2 [ ] Review — review gate")

        out = self.run_view("resume")[1]

        self.assertNotIn("! Build:", out)
        self.assertIn(f"! Rules: read {SCRIPT.parent / 'actions' / 'review.md'} before the next step.", out)

    def test_step_added_after_the_gate_moves_the_next_gate_behind_it(self):
        self.start_phase()
        self.write_file("src/app.py", "print(2)\n")
        self.close_open_steps()
        self.run_view("gate", "record", "clean", "src")
        gate_tree = taskview.write_working_tree(self.root)
        plan = self.folder / "PLAN.md"
        plan.write_text(plan.read_text().replace("   - [x] 3.2 open step", "   - [ ] 3.3 added step\n   - [x] 3.2 open step"))
        self.write_file("src/app.py", "print(3)\n")

        while_open = self.run_view("gate")[1]
        plan.write_text(plan.read_text().replace("- [ ] 3.3", "- [x] 3.3"))
        after_last_step = self.run_view("gate")[1]

        self.assertEqual(while_open, "gate: not due (open steps: 3.3; the review runs after the last step)\n")
        self.assertEqual(after_last_step, f"gate: due at phase end (1 review session since {gate_tree[:7]})\n" + READ_REVIEW)

    def test_change_over_one_review_session_names_the_sessions_at_phase_end(self):
        base = self.start_phase()
        self.write_code_tokens("src/large.py", 90_000)
        self.close_open_steps()

        self.assertEqual(self.run_view("gate"),
                         (0, f"gate: due at phase end (2 review sessions since {base[:7]}: code ~101.3k tokens)\n"
                          + READ_REVIEW, ""))

    def test_one_estimate_packs_code_and_documents_into_the_same_sessions(self):
        cases = [
            ("small document", {"README.md": 400},
             "due at phase end (1 review session since {base}: other work ~0.4k tokens)\n" + READ_REVIEW),
            ("code and document", {"src/app.py": 70_000, "README.md": 400},
             "due at phase end (1 review session since {base}: code ~78.8k, other work ~0.4k tokens)\n" + READ_REVIEW),
            ("nothing changed", {}, "not due (no code or other work since {base})\n"),
        ]
        base = self.start_phase()
        self.close_open_steps()
        for name, files, verdict in cases:
            with self.subTest(name):
                git(self.root, "reset", "-q", "--hard")
                git(self.root, "clean", "-q", "-fd", "--", "README.md", "docs", "src")
                for path, tokens in files.items():
                    self.write_code_tokens(path, tokens)

                self.assertEqual(self.run_view("gate"), (0, f"gate: {verdict.format(base=base[:7])}", ""))

    def test_line_changed_in_a_large_document_counts_the_whole_document(self):
        self.write_code_tokens("docs/large.md", 90_000)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "large document")
        base = self.start_phase()
        self.write_file("docs/large.md", "CD = 34\n" + "AB = 12\n" * 44_999)
        self.close_open_steps()

        self.assertEqual(self.run_view("gate"),
                         (0, f"gate: due at phase end (2 review sessions since {base[:7]}: other work ~90.0k tokens)\n"
                          + READ_REVIEW, ""))

    def test_failed_estimate_keeps_the_gate_due_and_names_the_skill(self):
        script = self.claude_dir / "skills" / "hey-review-my-work" / "review.py"
        script.write_text("import sys\nsys.exit('error: unknown command estimate')\n")
        self.start_phase()
        self.write_code_tokens("src/app.py", 200_000)
        self.close_open_steps()

        self.assertEqual(self.run_view("gate"), (0, "gate: due at phase end (hey-review-my-work estimate failed: "
                                                    "error: unknown command estimate)\n" + READ_REVIEW, ""))

    def test_closed_steps_make_gate_due_at_phase_end(self):
        base = self.start_phase()
        self.write_file("src/app.py", "print(2)\n")
        self.close_open_steps()

        self.assertEqual(self.run_view("gate"), (0, f"gate: due at phase end (1 review session since {base[:7]})\n"
                                                 + READ_REVIEW, ""))

    def test_phase_end_with_nothing_changed_since_the_recorded_gate_is_not_due(self):
        self.start_phase()
        self.write_file("src/app.py", "print(2)\n")
        self.run_view("gate", "record", "clean", "src")
        gate_tree = taskview.write_working_tree(self.root)
        self.close_open_steps()

        self.assertEqual(self.run_view("gate"),
                         (0, f"gate: not due (no code or other work since {gate_tree[:7]})\n", ""))

    def test_record_makes_the_gate_tree_the_next_base(self):
        self.start_phase()
        self.write_code_tokens("src/large.py", 90_000)
        gate_tree = taskview.write_working_tree(self.root)

        code, out, _ = self.run_view("gate", "record", "2 findings fixed", "src")
        self.write_file("src/app.py", "print(2)\n")
        self.close_open_steps()

        self.assertEqual((code, out), (0, "recorded review gate 3: 2 findings fixed; 2 files under src\n"
                                          f"gate tree {gate_tree[:7]}, kept as refs/hey-lets-work/sample/gate-3-1\n"))
        self.assertEqual(git(self.root, "rev-parse", "refs/hey-lets-work/sample/gate-3-1"), gate_tree)
        self.assertEqual(self.run_view("gate")[1],
                         f"gate: due at phase end (1 review session since {gate_tree[:7]})\n" + READ_REVIEW)

    def test_second_record_gets_the_next_ref_number(self):
        self.start_phase()
        self.run_view("gate", "record", "clean", "src")
        self.write_file("src/app.py", "print(2)\n")

        _, out, _ = self.run_view("gate", "record", "clean", "src")

        self.assertIn("kept as refs/hey-lets-work/sample/gate-3-2\n", out)

    def test_missing_review_script_keeps_the_gate_due_at_phase_end(self):
        self.start_phase()
        shutil.rmtree(self.claude_dir)
        self.close_open_steps()

        self.assertEqual(self.run_view("gate"),
                         (0, "gate: due at phase end (hey-review-my-work is not installed)\n" + READ_REVIEW, ""))

    def test_phase_end_without_start_record_is_due_and_asks_for_the_start(self):
        self.close_open_steps()

        self.assertEqual(self.run_view("gate"), (0, "gate: due at phase end (no start or gate recorded for phase 3; "
                                                    "run taskview.py phase start 3)\n" + READ_REVIEW, ""))

    def test_due_gate_names_who_decides_on_the_fixes(self):
        self.start_phase()
        self.write_file("src/app.py", "print(2)\n")
        self.close_open_steps()
        plan = self.folder / "PLAN.md"
        text = plan.read_text()
        cases = {
            "Review fixes: auto\n": "review fixes: auto (apply the saved patches; only an open question waits for the user)",
            "Review fixes: ask\n": "review fixes: ask (apply none before the user names the findings to fix)",
        }
        for line, expected in cases.items():
            with self.subTest(line):
                plan.write_text(text.replace("Push: no\n", "Push: no\n" + line))
                self.assertEqual(self.run_view("gate")[1].splitlines()[-1], expected)

    def test_open_phase_without_steps_is_not_due(self):
        plan = self.folder / "PLAN.md"
        plan.write_text(plan.read_text().replace("4. [ ] review", "4. [ ] build"))

        self.assertEqual(self.run_view("gate", "--phase", "4"), (0, "gate: not due (phase 4 has no steps yet)\n", ""))

    def test_non_build_phase_has_no_gate(self):
        self.assertEqual(self.run_view("gate", "--phase", "4"),
                         (0, "gate: none (phase 4 is review; gates run in build phases)\n", ""))

    def test_approach_without_review_has_no_gate(self):
        plan = self.folder / "PLAN.md"
        plan.write_text(plan.read_text().replace("Ticket: none\n", "Ticket: none\nApproach: standard; review: none (spike)\n"))

        self.assertEqual(self.run_view("gate"), (0, "gate: none (Approach says review: none (spike))\n", ""))

    def test_resume_warns_at_phase_end_whatever_the_change_size(self):
        base = self.start_phase()
        self.write_file("src/app.py", "print(2)\n")
        self.close_open_steps()

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertIn(f"\n! Gate: phase 3 due at phase end (1 review session since {base[:7]}); run the review gate at"
                      f" this step end, by {SCRIPT.parent / 'actions' / 'review.md'}.\n", out)

    def test_resume_stays_quiet_about_a_large_change_while_a_step_is_open(self):
        self.start_phase()
        self.write_code_tokens("src/large.py", 90_000)

        _, out, _ = run_main("resume", "--dir", str(self.root))

        self.assertNotIn("! Gate:", out)

    def test_record_without_scope_is_refused(self):
        code, _, err = self.run_view("gate", "record", "clean")

        self.assertEqual(code, 2)
        self.assertIn("gate record needs a verdict and at least one scope path", err)


class StepCloseTest(TaskFolderTest):
    """Phase 3 of the sample plan is open, with step 3.1 ticked and step 3.2 open."""

    def setUp(self):
        super().setUp()
        self.folder = write_task(self.tasks, "sample")
        (self.tasks / "ACTIVE").write_text("sample\n")
        self.plan_path = self.folder / "PLAN.md"
        self.log_path = self.folder / "LOG.md"
        self.today = CHECK_TIME.astimezone().date()

    def close_step(self, *args):
        with unittest.mock.patch.object(taskview, "get_utc_now", return_value=CHECK_TIME):
            return run_main("step", "close", *args, "--dir", str(self.root))

    def read_last_entry(self):
        return self.log_path.read_text(encoding="utf-8").splitlines()[-1]

    def test_ticks_the_step_and_logs_it(self):
        log = self.log_path.read_text(encoding="utf-8")

        code, out, _ = self.close_step("3.2", "open step built", "4 tests pass", "--commit", "abc1234")

        entry = f"{self.today} | 3.2 | ? min | open step built | 4 tests pass | abc1234"
        self.assertEqual((code, out.splitlines()[0]), (0, f"closed step 3.2, logged: {entry}"))
        self.assertEqual(self.plan_path.read_text(encoding="utf-8"), PLAN.replace("- [ ] 3.2", "- [x] 3.2"))
        self.assertEqual(self.log_path.read_text(encoding="utf-8"), f"{log}{entry}\n")

    def test_ticks_a_mark_that_stands_after_the_id_and_names_the_next_step(self):
        plan = PLAN.replace("- 3.1 [x] done step", "- 3.1 [ ] first step")
        self.plan_path.write_text(plan, encoding="utf-8")

        _, out, _ = self.close_step("3.1", "first step built", "pass")

        self.assertEqual(self.plan_path.read_text(encoding="utf-8"), plan.replace("- 3.1 [ ]", "- 3.1 [x]"))
        self.assertIn("next step 3.2, open step (2 of 2)", out)

    def test_logs_the_working_time_of_the_session(self):
        transcript = self.root / "claude" / "projects" / "-repository" / "session-1.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("\n".join(json.dumps(record) for record in TWO_TURNS) + "\n", encoding="utf-8")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.root / "claude")
        os.environ["CLAUDE_CODE_SESSION_ID"] = "session-1"
        os.utime(self.log_path, (0, 0))

        self.close_step("3.2", "built", "pass")

        self.assertEqual(self.read_last_entry(), f"{self.today} | 3.2 | 6 min | built | pass | uncommitted")

    def test_writes_a_line_break_in_a_field_as_a_space(self):
        self.close_step("3.2", "built\nin two parts", "pass")

        self.assertEqual(self.read_last_entry(),
                         f"{self.today} | 3.2 | ? min | built in two parts | pass | uncommitted")

    def test_starts_a_missing_log(self):
        self.log_path.unlink()

        self.close_step("3.2", "built", "pass")

        self.assertEqual(self.log_path.read_text(encoding="utf-8"),
                         f"{self.today} | 3.2 | ? min | built | pass | uncommitted\n")

    def test_starts_a_new_line_after_a_log_without_a_last_line_end(self):
        self.log_path.write_text("# Log\nearlier line", encoding="utf-8")

        self.close_step("3.2", "built", "pass")

        self.assertEqual(self.log_path.read_text(encoding="utf-8").splitlines(),
                         ["# Log", "earlier line", f"{self.today} | 3.2 | ? min | built | pass | uncommitted"])

    def test_leaves_the_step_open_when_the_log_cannot_be_written(self):
        self.log_path.unlink()
        self.log_path.mkdir()

        with self.assertRaises(OSError):
            self.close_step("3.2", "built", "pass")

        self.assertEqual(self.plan_path.read_text(encoding="utf-8"), PLAN)

    def test_refuses_and_changes_nothing(self):
        plan = PLAN.replace("3.1 [x]", "3.1 [-]")
        self.plan_path.write_text(plan, encoding="utf-8")
        log = self.log_path.read_text(encoding="utf-8")
        size_without_what = len(f"{self.today} | 3.2 | ? min |  | pass | uncommitted")
        cases = [
            ("closed step", "1.1", "built", "Step 1.1 is already closed in PLAN.md; nothing was changed"),
            ("dropped step", "3.1", "built", "Step 3.1 is already closed in PLAN.md; nothing was changed"),
            ("unknown step", "3.9", "built", "No step 3.9 in PLAN.md; open steps: 3.2"),
            ("line one character too long", "3.2", "x" * (161 - size_without_what),
             "The LOG.md line has 161 characters, 1 over the limit; shorten what was done or the result; nothing was"
             " changed"),
        ]
        for name, step_id, what, message in cases:
            with self.subTest(name):
                code, out, _ = self.close_step(step_id, what, "pass")

                self.assertEqual((code, out), (message, ""))
                self.assertEqual(self.plan_path.read_text(encoding="utf-8"), plan)
                self.assertEqual(self.log_path.read_text(encoding="utf-8"), log)

    def test_accepts_a_line_of_exactly_the_limit(self):
        size_without_what = len(f"{self.today} | 3.2 | ? min |  | pass | uncommitted")

        code, _, _ = self.close_step("3.2", "x" * (160 - size_without_what), "pass")

        self.assertEqual((code, len(self.read_last_entry())), (0, 160))


class UntickedStepTest(TaskFolderTest):
    """Steps 3.1 and 3.2 are open in PLAN.md; the cases differ in what LOG.md and STATUS.md say about them."""

    OPEN_PLAN = PLAN.replace("3.1 [x]", "3.1 [ ]")
    LOG_TIME = 1_000_000

    def read_warnings(self, command, log_ids, state="mid-step", plan=OPEN_PLAN, status_time=LOG_TIME + 1,
                      next_step="Commit."):
        status = f"# Status\n\nState: {state}\n\n## Next step\n\n{next_step}\n\n## Blocked by\n\n- Nothing since 3.1.\n"
        folder = write_task(self.tasks, "sample", plan=plan, status=status)
        (self.tasks / "ACTIVE").write_text("sample\n")
        log_path = folder / "LOG.md"
        log_path.write_text("".join(f"2026-12-01 | {ids} | 2 min | work | pass | abc1234\n" for ids in log_ids),
                            encoding="utf-8")
        os.utime(log_path, (self.LOG_TIME, self.LOG_TIME))
        os.utime(folder / "STATUS.md", (status_time, status_time))
        code, out, _ = run_main(command, "--dir", str(self.root))
        shutil.rmtree(folder)
        self.assertEqual(code, 0)
        return [line for line in out.splitlines() if line.startswith("! Steps:")]

    def build_warning(self, step_ids):
        return [f"! Steps: done in LOG.md but open in PLAN.md: {step_ids}; tick each one whose check passed."]

    def test_every_command_warns_about_a_logged_step_before_a_logged_later_one(self):
        for command in ("gate", "state", "resume"):
            with self.subTest(command):
                self.assertEqual(self.read_warnings(command, ["3.1", "3.2"]), self.build_warning("3.1"))

    def test_warns_about_steps_that_the_plan_or_the_save_shows_as_done(self):
        cases = [
            ("a later step is ticked",
             {"log_ids": ["3.1"], "plan": self.OPEN_PLAN.replace("- [ ] 3.2", "- [x] 3.2")}, "3.1"),
            ("the save after the line is halted", {"log_ids": ["3.1"], "state": "halted"}, "3.1"),
            ("one line names two steps", {"log_ids": ["3.1-3.2"], "state": "halted"}, "3.1, 3.2"),
            ("the next step only reads the notes of the logged one",
             {"log_ids": ["3.1"], "state": "halted", "next_step": "3.2: read notes/3.1.md § Result."}, "3.1"),
            ("a save older than the line names the step as the next one",
             {"log_ids": ["3.1", "3.2"], "next_step": "3.1.", "status_time": self.LOG_TIME - 1}, "3.1"),
            ("an id has a letter", {"log_ids": ["3.1b"], "state": "halted", "plan": self.OPEN_PLAN.replace("3.1", "3.1b")},
             "3.1b"),
        ]
        for name, inputs, step_ids in cases:
            with self.subTest(name):
                self.assertEqual(self.read_warnings("state", **inputs), self.build_warning(step_ids))

    def test_keeps_quiet_when_the_logged_step_is_ticked_or_may_still_be_in_work(self):
        cases = [
            ("the step was saved in the middle", {"log_ids": ["3.1"]}),
            ("the save is older than the line",
             {"log_ids": ["3.1"], "state": "halted", "status_time": self.LOG_TIME - 1}),
            ("the save waits for an approval", {"log_ids": ["3.1"], "state": "awaiting-approval"}),
            ("the line names the phase only", {"log_ids": ["3"], "state": "halted"}),
            ("the logged step is ticked", {"log_ids": ["3.1"], "state": "halted", "plan": PLAN}),
            ("the line is about planning the next step",
             {"log_ids": ["3.1"], "state": "halted", "next_step": "3.1, research: list the topics."}),
            ("a later step was closed before the next step",
             {"log_ids": ["3.1", "3.2"], "next_step": "Run the lint, then 3.1: the import."}),
            ("the lines name steps with a letter after the same number", {"log_ids": ["3.1a", "3.1b", "3.2"], "plan":
             self.OPEN_PLAN.replace("- 3.1 [ ] done step", "- 3.1 [ ] group\n   - 3.1a [x] one\n   - 3.1b [x] two")}),
        ]
        for name, inputs in cases:
            with self.subTest(name):
                self.assertEqual(self.read_warnings("state", **inputs), [])


if __name__ == "__main__":
    unittest.main()
