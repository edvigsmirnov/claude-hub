import contextlib
import datetime
import importlib.util
import io
import json
import os
import subprocess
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
3. [ ] build — current phase — check: tests
   - 3.1 [x] done step
   - [ ] 3.2 open step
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
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.tasks = self.root / ".claude" / "tasks"

    def tearDown(self):
        self.temporary.cleanup()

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
        self.assertEqual(taskview.find_task(sub), branch_folder)

    def test_active_used_without_branch_folder(self):
        self.init_git("dev")
        folder = write_task(self.tasks, "other")
        (self.tasks / "ACTIVE").write_text("other\n")
        self.assertEqual(taskview.find_task(self.root), folder)

    def test_active_used_outside_git(self):
        folder = write_task(self.tasks, "plain")
        (self.tasks / "ACTIVE").write_text("plain\n")
        self.assertEqual(taskview.find_task(self.root), folder)
        (folder / "notes").mkdir()
        self.assertEqual(taskview.find_task(folder / "notes"), folder)

    def test_nothing_resolves(self):
        self.assertIsNone(taskview.find_task(self.root))
        self.tasks.mkdir(parents=True)
        (self.tasks / "ACTIVE").write_text("missing\n")
        self.assertIsNone(taskview.find_task(self.root))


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
        self.assertEqual(taskview.describe_position(phases, 0), "Position: phase 1 of 2: one; next step 1.1 (1 of 1)")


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
        self.assertIn("Position: phase 3 of 5: build — current phase — check: tests; next step 3.2 (2 of 2)", out)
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


if __name__ == "__main__":
    unittest.main()
