import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "work.py"
sys.path.insert(0, str(SKILL))
# Importing work.py imports every name it takes from review.py, so a rename there fails here.
import work  # noqa: E402
from review import BYTES_PER_TOKEN, SESSION_READ_TOKENS  # noqa: E402

REVIEW_SKILL = work.REVIEW_SKILL_FOLDER


class WorkScriptTest(unittest.TestCase):
    """Runs work.py in a temporary home, against a git repository and a plain folder whose paths hold spaces."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="work test ")
        self.addCleanup(self.temp.cleanup)
        top = Path(self.temp.name)
        self.top = top
        (top / "tmp").mkdir()
        config = top / "gitconfig"
        config.write_text("[init]\n\tdefaultBranch = main\n")
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.pop("CLAUDE_CODE_SESSION_ID", None)
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.env.update(
            GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(top),
            GIT_AUTHOR_NAME="Tester", GIT_AUTHOR_EMAIL="tester@example.com",
            GIT_COMMITTER_NAME="Tester", GIT_COMMITTER_EMAIL="tester@example.com",
            TMPDIR=str(top / "tmp"), HOME=str(top / "home"), USERPROFILE=str(top / "home"),
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.repo = top / "work repo"
        self.git(top, "init", "--quiet", str(self.repo))
        self.write(self.repo, "docs/design.md", "# Design\n\nForty units.\n")
        self.write(self.repo, "data/level 1.json", '{"units": 40}\n')
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "initial")
        self.git(self.repo, "checkout", "--quiet", "-b", "feature")
        self.write(self.repo, "data/level 1.json", '{"units": 46}\n')
        self.git(self.repo, "commit", "--quiet", "-am", "more units")

    def git(self, folder, *args):
        result = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def write(self, folder, relative, content):
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def run_work(self, *args, cwd=None, script=SCRIPT):
        return subprocess.run(
            [sys.executable, str(script), *args], cwd=cwd or self.repo, capture_output=True, text=True, env=self.env,
        )

    def init_work(self, *args, cwd=None):
        result = self.run_work("init", *args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        first_line = result.stdout.splitlines()[0]
        self.assertTrue(first_line.startswith("work dir: "), result.stdout)
        work = Path(first_line.removeprefix("work dir: "))
        return work, json.loads((work / "state.json").read_text())


class ImportTest(WorkScriptTest):
    def copy_skill(self, layout_root, review_folder):
        """Copies work.py to <layout_root>/skills/hey-review-my-work/ and review.py into review_folder, if given."""
        skill = layout_root / "skills" / "hey-review-my-work"
        skill.mkdir(parents=True)
        shutil.copy(SCRIPT, skill / "work.py")
        if review_folder is not None:
            review_folder.mkdir(parents=True)
            shutil.copy(REVIEW_SKILL / "review.py", review_folder / "review.py")
        return skill / "work.py"

    def test_installed_layout_imports_review_from_the_sibling_skill(self):
        claude = self.top / "claude"
        script = self.copy_skill(claude, claude / "skills" / "hey-review-my-code")

        result = self.run_work("init", script=script)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[1], "mode: diff; base: main (" + self.git(
            self.repo, "rev-parse", "--short=7", "main") + "); head: " + self.git(
            self.repo, "rev-parse", "--short=7", "HEAD") + " + working tree")

    def test_missing_review_skill_stops_with_install_hint(self):
        script = self.copy_skill(self.top / "lonely", None)

        result = self.run_work("init", script=script)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr.strip(),
            "error: hey-review-my-work needs hey-review-my-code installed beside it (code-review/hey-review-my-code)",
        )


class InitTest(WorkScriptTest):
    def test_branch_review_lists_files_changed_since_the_base(self):
        work, state = self.init_work()

        self.assertEqual(work.parent, self.repo / ".git" / "hey-review-my-work")
        self.assertEqual((state["mode"], state["base_ref"], state["root"]), ("diff", "main", str(self.repo)))
        self.assertEqual([entry["path"] for entry in state["files"]], ["data/level 1.json"])

    def test_since_head_reviews_only_uncommitted_changes(self):
        self.write(self.repo, "docs/design.md", "# Design\n\nForty-six units.\n")

        _work, state = self.init_work("--since", "HEAD")

        self.assertEqual([entry["path"] for entry in state["files"]], ["docs/design.md"])

    def test_whole_review_lists_every_file(self):
        _work, state = self.init_work("--whole")

        self.assertEqual(state["mode"], "whole")
        self.assertEqual({entry["path"] for entry in state["files"]}, {"docs/design.md", "data/level 1.json"})

    def test_generated_attribute_makes_the_file_generated(self):
        self.write(self.repo, ".gitattributes", "data/*.json linguist-generated\n")

        _work, state = self.init_work("--whole")

        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        self.assertEqual(classes, {".gitattributes": "code", "docs/design.md": "prose", "data/level 1.json": "generated"})

    def test_plain_folder_is_reviewed_whole_in_the_cache_folder(self):
        folder = self.top / "plain folder"
        self.write(folder, "notes.md", "# Notes\n")

        work, state = self.init_work(cwd=folder)

        self.assertEqual(work.parent.parent, self.top / "home" / ".cache" / "hey-review-my-work")
        self.assertEqual((state["mode"], state["root_kind"]), ("whole", "folder"))
        self.assertEqual([entry["path"] for entry in state["files"]], ["notes.md"])

    def test_base_in_plain_folder_is_refused(self):
        folder = self.top / "plain folder"
        self.write(folder, "notes.md", "# Notes\n")

        result = self.run_work("init", "--base", "main", cwd=folder)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), "error: --base and --since need a git repository")

    def test_new_review_archives_the_earlier_one(self):
        first, _state = self.init_work()

        second, _state = self.init_work()

        self.assertEqual(sorted(path.name for path in (first.parent / "_done").iterdir()), [first.name])
        self.assertTrue((second / "state.json").is_file())


DESIGN = "# Design\n\nIntro.\n\n## Waves\n\nForty units.\n\n## Boss\n\nBig.\n"
BOSS_FIELDS = "".join(f'    "f{number}": {number},\n' for number in range(1, 25)) + '    "f25": 25\n'
LEVEL = '{\n  "intro": 1,\n  "boss": {\n' + BOSS_FIELDS + '  },\n  "outro": 2\n}\n'
TABLE = "name,cost\nsword,10\nshield,12\nbow,8\n"


class FileClassTest(WorkScriptTest):
    def setUp(self):
        super().setUp()
        self.bin = self.top / "bin"
        self.bin.mkdir()
        (self.bin / "git").symlink_to(shutil.which("git"))
        self.env["PATH"] = str(self.bin)

    def add_converter(self, name):
        script = self.bin / name
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755)

    def write_bytes(self, relative, content):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def read_classes(self, state):
        return {entry["path"]: entry["class"] for entry in state["files"]}

    def test_whole_review_sorts_files_into_classes(self):
        self.write(self.repo, "tools/build.py", "print(1)\n")
        self.write(self.repo, "package-lock.json", "{}\n")
        self.write_bytes("art/icon.png", b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
        self.write_bytes("art/brush.psd", b"8BPS\0\1\0\0")

        _work, state = self.init_work("--whole")

        self.assertEqual(self.read_classes(state), {
            "docs/design.md": "prose", "data/level 1.json": "data", "tools/build.py": "code",
            "package-lock.json": "generated", "art/icon.png": "image", "art/brush.psd": "binary",
        })

    def test_office_file_without_converter_is_binary_with_install_hint(self):
        self.write_bytes("docs/spec.docx", b"PK\3\4\0\0")

        _work, state = self.init_work("--whole", "--path", "docs/spec.docx")

        self.assertEqual(
            [(entry["class"], entry.get("note")) for entry in state["files"]],
            [("binary", "no converter; install pandoc to read it")],
        )

    def test_office_file_with_converter_is_read_through_it(self):
        self.add_converter("soffice")
        self.write_bytes("data/costs.xlsx", b"PK\3\4\0\0")

        _work, state = self.init_work("--whole", "--path", "data/costs.xlsx")

        self.assertEqual(
            [(entry["class"], entry.get("converter"), entry["tokens"]) for entry in state["files"]],
            [("data", "soffice", None)],
        )

    def test_whole_text_file_size_is_its_bytes_in_tokens(self):
        _work, state = self.init_work("--whole", "--path", "docs/design.md")

        size = len("# Design\n\nForty units.\n")
        self.assertEqual([entry["tokens"] for entry in state["files"]], [-(-size // 4)])


class ReadingUnitTest(WorkScriptTest):
    def setUp(self):
        super().setUp()
        self.write(self.repo, "docs/design.md", DESIGN)
        self.write(self.repo, "data/level 1.json", LEVEL)
        self.write(self.repo, "data/items.csv", TABLE)
        self.git(self.repo, "commit", "--quiet", "-am", "content")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "table")

    def read_units(self, path):
        _work, state = self.init_work("--since", "HEAD")
        units = {entry["path"]: entry.get("units") for entry in state["files"]}
        self.assertIn(path, units, state["files"])
        return units[path]

    def test_changed_prose_line_reads_its_section(self):
        self.write(self.repo, "docs/design.md", DESIGN.replace("Forty units.", "Forty-six units."))

        self.assertEqual(self.read_units("docs/design.md"), [[5, 8]])

    def test_deleted_prose_line_reads_the_section_it_was_in(self):
        self.write(self.repo, "docs/design.md", DESIGN.replace("Big.\n", ""))

        self.assertEqual(self.read_units("docs/design.md"), [[9, 10]])

    def test_comment_in_code_fence_does_not_split_the_section(self):
        guide = "# Install\n\nRun:\n\n```bash\n# fetch the tools\ngit clone x\n```\n\nThen make.\n\n# Usage\nRun it.\n"
        self.write(self.repo, "docs/guide.md", guide)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "guide")
        self.write(self.repo, "docs/guide.md", guide.replace("Then make.", "Then run make."))

        self.assertEqual(self.read_units("docs/guide.md"), [[1, 11]])

    def test_changed_data_line_reads_its_record_and_ten_lines_around(self):
        self.write(self.repo, "data/level 1.json", LEVEL.replace('"f1": 1,', '"f1": 2,'))

        self.assertEqual(self.read_units("data/level 1.json"), [[1, 29]])

    def test_top_level_data_line_reads_ten_lines_around(self):
        self.write(self.repo, "data/level 1.json", LEVEL.replace('"outro": 2', '"outro": 3'))

        self.assertEqual(self.read_units("data/level 1.json"), [[20, 31]])

    def test_changed_table_row_reads_the_header_and_the_row(self):
        self.write(self.repo, "data/items.csv", TABLE.replace("shield,12", "shield,14"))

        self.assertEqual(self.read_units("data/items.csv"), [[1, 1], [3, 3]])

    def test_list_prints_the_files_of_the_newest_review(self):
        self.write(self.repo, "data/items.csv", TABLE.replace("shield,12", "shield,14"))
        work, _state = self.init_work("--since", "HEAD")

        result = self.run_work("list")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "files: 1 (data 1), +1 -1")
        self.assertRegex(result.stdout.splitlines()[2], r"^  data +\+1 -1  ~\d+\.\dk  data/items\.csv  \(lines 1, 3\)$")
        self.assertTrue(work.is_dir())


class TriageBase(WorkScriptTest):
    """A whole review of the test repository with helpers to record its triage and mark steps; no tests."""

    def setUp(self):
        super().setUp()
        self.write(self.repo, "tools/build.py", "print(1)\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "tool")
        self.work, self.state = self.init_work("--whole")

    def write_review(self, **changes):
        review = {
            "task": "Level 1 matches the design",
            "fields": ["level design"],
            "areas": ["task", "evidence"],
            "groups": [{"name": "Level 1", "files": ["docs/design.md", "data/level 1.json"]}],
            "excluded": {"tools/build.py": "reviewed by hey-review-my-code"},
        }
        review.update(changes)
        (self.work / "review.json").write_text(json.dumps(review))

    def mark(self, step, candidates=0, proofs=0):
        counts = ["--candidates", str(candidates), "--proofs", str(proofs)] if step.startswith("group-") else []
        return self.run_work("mark", step, *counts)

    def judged_group(self):
        files = ["docs/design.md", "data/level 1.json"]
        return {"name": "Level 1", "files": files, "judged": {"task": files, "evidence": files}}

    def mark_in_order(self, *steps):
        for step in steps:
            result = self.mark(step)
            self.assertEqual(result.returncode, 0, f"mark {step}: {result.stderr}")


class TriageTest(TriageBase):

    def test_complete_triage_is_marked_with_its_coverage(self):
        self.write_review()

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "files read: 2 of 2 prose, data and image; code for hey-review-my-code: 1; excluded: 1",
            "steps done: triage",
        ])

    def test_file_in_no_group_is_refused(self):
        self.write_review(groups=[{"name": "Design", "files": ["docs/design.md"]}])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "prose, data and image files in no group and not excluded (1):", "  data/level 1.json",
        ])

    def test_code_file_in_a_group_is_refused(self):
        self.write_review(
            groups=[{"name": "Level 1", "files": ["docs/design.md", "data/level 1.json", "tools/build.py"]}],
            excluded={},
        )

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "code files in a group; exclude them as reviewed by hey-review-my-code (1):", "  tools/build.py",
        ])

    def test_missing_goal_fields_and_areas_are_named(self):
        self.write_review(task="", fields=None, areas=[])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines(), [
            "error: the triage record in review.json is not complete:",
            "\"task\": the goal the work is checked against, from the task or the Goal question",
            "\"fields\": the list of fields the work belongs to, such as [\"level design\"]",
            "\"areas\": the ids of the areas that judge every group",
        ])

    def test_two_groups_in_one_session_need_no_sessions_answer(self):
        two_groups = [{"name": "Design", "files": ["docs/design.md"]}, {"name": "Data", "files": ["data/level 1.json"]}]
        self.write_review(groups=two_groups)

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)

    def init_with_notes_over_one_session(self):
        """Adds a document of more than one session's reading and returns the two groups that split the work."""
        notes = "# Notes\n\n" + "word " * (SESSION_READ_TOKENS * BYTES_PER_TOKEN // 5 + 1) + "\n"
        self.write(self.repo, "docs/notes.md", notes)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "notes")
        self.work, self.state = self.init_work("--whole")
        return [{"name": "Notes", "files": ["docs/notes.md"]},
                {"name": "Level 1", "files": ["docs/design.md", "data/level 1.json"]}]

    def test_groups_over_one_session_need_the_sessions_answer(self):
        self.write_review(groups=self.init_with_notes_over_one_session())

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "\"sessions\": \"manual\", the answer to the Sessions question for 2 sessions",
        ])

    def test_groups_over_one_session_with_the_sessions_answer_pass(self):
        self.write_review(groups=self.init_with_notes_over_one_session(), sessions="manual")

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_status_shows_the_session_plan_and_the_next_group_fit(self):
        self.write_review()
        tokens = sum(entry["tokens"] for entry in self.state["files"] if entry["class"] in ("prose", "data"))

        result = self.run_work("status")

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "state: in-progress")
        self.assertEqual(lines[4:], [
            "steps done: none",
            "artifact: none",
            "task: Level 1 matches the design",
            "fields: level design",
            "areas: task, evidence",
            "groups: 0 of 1 done; sessions planned: 1",
            "files read: 2 of 2 prose, data and image; code for hey-review-my-code: 1; excluded: 1",
            f"  group-1 ~{work.format_tokens(tokens)} session 1  Level 1",
            "next: group-1 Level 1 (session 1 of 1)",
            f"next group expected context growth: ~{work.format_tokens(work.estimate_group_context(tokens))} "
            "tokens (provisional, from code reviews); context now: unknown",
        ])

    def test_group_before_triage_is_refused(self):
        self.write_review(groups=[self.judged_group()])

        result = self.mark("group-1")

        self.assertEqual((result.returncode, result.stderr),
                         (2, "error: mark group-1 comes after triage; finish and mark them first\n"))

    def test_group_not_judged_by_every_area_is_refused(self):
        group = self.judged_group()
        group["judged"]["evidence"] = ["docs/design.md"]
        self.write_review(groups=[group])
        self.mark_in_order("triage")

        result = self.mark("group-1")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], ["evidence (1):", "  data/level 1.json"])

    def test_closing_steps_follow_every_group_in_order(self):
        self.write_review(groups=[self.judged_group()])

        self.mark_in_order("triage", "group-1", "seams", "fixes", "report")
        result = self.mark("code")

        self.assertEqual(result.stdout, "steps done: triage, group-1, seams, fixes, report, code\n")

    def test_seams_before_every_group_is_refused(self):
        self.write_review(groups=[self.judged_group()])
        self.mark_in_order("triage")

        result = self.mark("seams")

        self.assertEqual(result.stderr, "error: mark seams comes after group-1; finish and mark them first\n")

    def test_code_hand_off_names_every_missing_closing_step(self):
        self.write_review(groups=[self.judged_group()])
        self.mark_in_order("triage", "group-1", "seams")

        result = self.mark("code")

        self.assertEqual(result.stderr, "error: mark code comes after fixes, report; finish and mark them first\n")

    def test_unknown_step_is_refused(self):
        result = self.mark("tests")

        self.assertEqual(result.stderr,
                         "error: unknown step tests; steps: triage, group-N, seams, fixes, report, code\n")

    def test_recorded_report_page_shows_in_status(self):
        self.write_review()

        recorded = self.run_work("artifact", "a1b2-page", "v3")
        result = self.run_work("status")

        self.assertEqual(recorded.stdout, "artifact: a1b2-page version v3\n")
        self.assertIn("artifact: a1b2-page version v3", result.stdout.splitlines())

    def test_status_without_a_review(self):
        folder = self.top / "empty folder"
        folder.mkdir()

        result = self.run_work("status", cwd=folder)

        self.assertEqual((result.returncode, result.stdout), (0, "state: none\n"))

    def test_status_with_a_damaged_state_names_the_file(self):
        (self.work / "state.json").write_text("{broken")

        result = self.run_work("status")

        expected = (f"error: state.json in {self.work} is damaged (Expecting property name enclosed in double quotes: "
                    "line 1 column 2 (char 1)); restore it or delete the work folder\n")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (2, "", expected))


class GroupRecordTest(TriageBase):
    """mark group-N records what the work model is fitted from (session, position, context growth, sizes)."""

    def setUp(self):
        super().setUp()
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        design, level = ["docs/design.md"], ["data/level 1.json"]
        self.write_review(groups=[
            {"name": "Design", "files": design, "judged": {"task": design, "evidence": design}},
            {"name": "Level 1", "files": level, "judged": {"task": level, "evidence": level}},
        ])

    def enter_session(self, session_id, context_tokens):
        """Points CLAUDE_CODE_SESSION_ID at a transcript whose last main-loop entry holds context_tokens."""
        claude_dir = self.top / "claude config"
        transcript = claude_dir / "projects" / "-work-repo" / f"{session_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        usage = {"input_tokens": 1_000, "cache_read_input_tokens": context_tokens - 1_000}
        transcript.write_text(json.dumps({"type": "assistant", "message": {"usage": usage}}) + "\n")
        self.env["CLAUDE_CONFIG_DIR"] = str(claude_dir)
        self.env["CLAUDE_CODE_SESSION_ID"] = session_id

    def read_group_records(self):
        return json.loads((self.work / "state.json").read_text())["groups"]

    def file_tokens(self, path):
        return next(entry["tokens"] for entry in self.state["files"] if entry["path"] == path)

    def test_groups_of_one_session_record_position_and_growth_from_the_previous_mark(self):
        self.enter_session("session-a", 40_000)
        self.run_work("status")
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage")
        self.enter_session("session-a", 120_000)
        first = self.mark("group-1", candidates=3, proofs=2)
        self.enter_session("session-a", 170_000)
        second = self.mark("group-2", candidates=1, proofs=1)

        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stderr + second.stderr)
        records = self.read_group_records()
        skill_version = hashlib.sha256((SKILL / "SKILL.md").read_bytes()).hexdigest()[:12]
        self.assertEqual(records["group-1"], {
            "session": "session-a", "position": 1, "context_before": 50_000, "context_after": 120_000,
            "work_tokens": {"prose": self.file_tokens("docs/design.md")}, "criteria_tokens": 0,
            "candidates": 3, "proofs": 2, "skill_version": skill_version, "host": "cli",
        })
        self.assertEqual({key: records["group-2"][key] for key in ("position", "context_before", "context_after")},
                         {"position": 2, "context_before": 120_000, "context_after": 170_000})

    def test_first_group_of_a_new_session_grows_from_its_first_status(self):
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage", "group-1")
        self.enter_session("session-b", 30_000)
        self.run_work("status")
        self.enter_session("session-b", 90_000)

        self.mark_in_order("group-2")

        record = self.read_group_records()["group-2"]
        self.assertEqual({key: record[key] for key in ("session", "position", "context_before", "context_after")},
                         {"session": "session-b", "position": 1, "context_before": 30_000, "context_after": 90_000})

    def test_group_marked_again_keeps_the_record_of_its_first_mark(self):
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage")
        self.enter_session("session-a", 120_000)
        self.mark_in_order("group-1")
        self.enter_session("session-a", 125_000)

        self.mark_in_order("group-1")

        record = self.read_group_records()["group-1"]
        self.assertEqual({key: record[key] for key in ("position", "context_before", "context_after")},
                         {"position": 1, "context_before": 50_000, "context_after": 120_000})

    def test_group_outside_a_session_records_sizes_without_context(self):
        self.mark_in_order("triage")

        self.mark_in_order("group-2")

        record = self.read_group_records()["group-2"]
        self.assertEqual({key: record[key] for key in ("session", "position", "context_before", "context_after",
                                                       "work_tokens")},
                         {"session": None, "position": None, "context_before": None, "context_after": None,
                          "work_tokens": {"data": self.file_tokens("data/level 1.json")}})

    def test_field_criteria_size_is_recorded(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        review = json.loads((self.work / "review.json").read_text())
        review["areas"].append("field-level-design")
        review["criteriaFiles"] = {"level design": LEVEL_DESIGN_PATH}
        for group in review["groups"]:
            group["judged"]["field-level-design"] = group["files"]
        (self.work / "review.json").write_text(json.dumps(review))
        self.mark_in_order("triage")

        self.mark_in_order("group-1")

        self.assertEqual(self.read_group_records()["group-1"]["criteria_tokens"],
                         -(-len(LEVEL_DESIGN_CRITERIA.encode()) // BYTES_PER_TOKEN))

    def test_group_mark_without_counts_is_refused(self):
        self.mark_in_order("triage")

        result = self.run_work("mark", "group-1")

        self.assertEqual((result.returncode, result.stderr), (2, "error: mark group-1 needs --candidates C --proofs "
                                                                 "P: the candidates noted in the group and the proofs "
                                                                 "run for them\n"))


APPROVED_HEADER = "Approved: 2026-12-20\n"
LEVEL_DESIGN_CRITERIA = (
    "# Review criteria: level design\n\n"
    "Field: level design\n"
    "Built: 2026-12-20\n"
    + APPROVED_HEADER
    + "Topics from: Unity, \"Level design basics\", <https://unity.com/blog/level-design-basics>\n"
    "Decisions applied: none\n"
    "Sources: 4 opened, the last 3 added no criterion\n\n"
    "## 1. Landmarks orient the player\n\n"
    "- Check: each area has a landmark visible from its entries.\n"
    "- Sources: Unity, <https://unity.com/blog/level-design-basics>\n"
    "  § Landmarks.\n"
    "- Proof: quote of the level's layout data.\n"
    "- Added: 2026-12-20\n"
)
LEVEL_DESIGN_PATH = ".claude/review-criteria/level-design.md"


class ReadingUnitLookupTest(unittest.TestCase):
    """Sections and records of one file are found once for all its changed lines, with the same ranges per line."""

    def test_every_line_of_nested_data_reads_its_innermost_record(self):
        lines = ["{", '  "a": {', '    "x": 1,', '    "y": 2', "  },", '  "b": 3', "}"]
        known = {}

        records = [work.find_record(lines, index, known) for index in range(len(lines))]

        self.assertEqual(records, [(0, 0), (1, 1), (1, 4), (1, 4), (4, 4), (5, 5), (6, 6)])

    def test_every_line_of_markdown_reads_its_section_and_plain_text_its_paragraph(self):
        lines = ["intro", "# One", "a", "", "b", "## Two", "c"]
        cases = [(".md", [(0, 0), (1, 4), (1, 4), (1, 4), (1, 4), (5, 6), (5, 6)]),
                 (".txt", [(0, 2), (0, 2), (0, 2), (0, 6), (4, 6), (4, 6), (4, 6)])]
        for suffix, sections in cases:
            with self.subTest(suffix):
                self.assertEqual(work.list_sections(lines, suffix), sections)


class WorkModelTest(unittest.TestCase):
    """The next group's growth: the work model's median for its place in the session, else the code model."""

    def test_without_recorded_groups_the_code_model_stands_in(self):
        with mock.patch.dict(work.WORK_GROUP_GROWTH_TOKENS, {"first": None, "later": None}):
            result = work.estimate_work_group_context(9_500, 1)

        self.assertEqual(result, (work.estimate_group_context(9_500), "provisional, from code reviews"))

    def test_recorded_medians_apply_by_place_in_the_session(self):
        cases = [(1, 1, 60_000, "provisional, from 1 run"), (2, 3, 25_000, "provisional, from 3 runs"),
                 (5, 3, 25_000, "provisional, from 3 runs")]
        for position, runs, growth, label in cases:
            with self.subTest(position=position, runs=runs), \
                    mock.patch.dict(work.WORK_GROUP_GROWTH_TOKENS, {"first": 60_000, "later": 25_000}), \
                    mock.patch.object(work, "WORK_MODEL_RUNS", runs):
                self.assertEqual(work.estimate_work_group_context(9_500, position), (growth, label))

    def test_next_group_position_counts_the_groups_marked_in_this_session(self):
        state = {"contexts": [
            {"session": "a", "step": "triage", "context": 1}, {"session": "a", "step": "group-1", "context": 2},
            {"session": "b", "step": "status", "context": 3}, {"session": "b", "step": "group-2", "context": 4},
            {"session": "b", "step": "group-3", "context": 5},
        ]}
        cases = [("a", 2), ("b", 3), ("c", 1), (None, 1)]
        for session, position in cases:
            environment = {"CLAUDE_CODE_SESSION_ID": session} if session else {}
            with self.subTest(session=session), mock.patch.dict(os.environ, environment, clear=True):
                self.assertEqual(work.get_next_group_position(state), position)


class CriteriaFileTest(unittest.TestCase):
    def test_valid_file_gives_header_and_criteria_with_wrapped_lines_joined(self):
        header, criteria, problems = work.check_criteria(LEVEL_DESIGN_CRITERIA)

        self.assertEqual(problems, [])
        self.assertEqual((header["Field"], header["Approved"]), ("level design", "2026-12-20"))
        self.assertEqual(criteria, [{"number": 1, "name": "Landmarks orient the player", "entries": {
            "Check": "each area has a landmark visible from its entries.",
            "Sources": "Unity, <https://unity.com/blog/level-design-basics> § Landmarks.",
            "Proof": "quote of the level's layout data.",
            "Added": "2026-12-20",
        }}])

    def test_draft_needs_no_approval_date(self):
        draft = LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, "")

        self.assertEqual(work.check_criteria(draft, is_draft=True)[2], [])

    def test_broken_files_name_their_problem(self):
        second = "\n## 1. Paths lead somewhere\n\n- Check: x\n- Sources: y\n- Proof: z\n- Added: 2026-12-21\n"
        cases = [
            ("not approved", LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""), "header Approved: missing"),
            ("bad date", LEVEL_DESIGN_CRITERIA.replace("Built: 2026-12-20", "Built: today"),
             "header Built: today is not a date like 2026-12-20"),
            ("no criteria", LEVEL_DESIGN_CRITERIA.split("## 1.")[0],
             "no criteria: each is a heading like '## 1. <name>'"),
            ("entry missing", LEVEL_DESIGN_CRITERIA.replace("- Proof: quote of the level's layout data.\n", ""),
             "criterion 1: '- Proof:' missing"),
            ("number reused", LEVEL_DESIGN_CRITERIA + second,
             "criterion 1: numbers must rise in the order the criteria were added"),
            ("unknown entry", LEVEL_DESIGN_CRITERIA + "- Severity: high\n", "criterion 1: unknown entries Severity"),
            ("understood value", LEVEL_DESIGN_CRITERIA + "- Understood: partly\n",
             "criterion 1: Understood may only say 'named only'"),
        ]
        for name, text, problem in cases:
            with self.subTest(name):
                self.assertEqual(work.check_criteria(text)[2], [problem])

    def test_saved_path_follows_the_field_area_id(self):
        self.assertEqual(work.get_criteria_path("Level Design"), LEVEL_DESIGN_PATH)


class FieldCriteriaTriageTest(TriageBase):
    def write_field_review(self, **changes):
        review = {"areas": ["task", "evidence", "field-level-design"],
                  "criteriaFiles": {"level design": LEVEL_DESIGN_PATH}}
        review.update(changes)
        self.write_review(**review)

    def test_field_area_with_approved_criteria_is_marked(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        self.write_field_review()

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "steps done: triage")

    def test_field_area_without_approved_criteria_is_refused(self):
        cases = [
            ("no file named", {"criteriaFiles": {}}, None,
             f"\"criteriaFiles\": \"level design\": must be {LEVEL_DESIGN_PATH}, the approved criteria the area "
             "applies"),
            ("file not saved", {}, None,
             f"\"criteriaFiles\": \"level design\": {LEVEL_DESIGN_PATH} does not exist; save the approved criteria "
             "there first"),
            ("not approved", {}, LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""),
             f"\"criteriaFiles\": \"level design\": {LEVEL_DESIGN_PATH}: header Approved: missing"),
            ("another field", {}, LEVEL_DESIGN_CRITERIA.replace("Field: level design", "Field: economy"),
             f"\"criteriaFiles\": \"level design\": {LEVEL_DESIGN_PATH} is for the field 'economy'"),
            ("area of no field", {"fields": []}, None, "\"areas\": field-level-design names no field of \"fields\""),
        ]
        for name, changes, text, problem in cases:
            with self.subTest(name):
                saved = self.repo / LEVEL_DESIGN_PATH
                saved.unlink(missing_ok=True)
                if text is not None:
                    self.write(self.repo, LEVEL_DESIGN_PATH, text)
                self.write_field_review(**changes)

                result = self.mark("triage")

                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr.splitlines(),
                                 ["error: the triage record in review.json is not complete:", problem])


class CriteriaCommandTest(WorkScriptTest):
    def test_list_names_each_saved_file_with_its_state(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        self.write(self.repo, ".claude/review-criteria/economy.md", "Field: economy\n")

        result = self.run_work("criteria")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            ".claude/review-criteria/economy.md: economy, not approved, 0 criteria; 6 problems, shown by: criteria "
            ".claude/review-criteria/economy.md",
            f"{LEVEL_DESIGN_PATH}: level design, approved 2026-12-20, 1 criterion",
        ])

    def test_list_names_one_problem_in_the_singular(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""))

        result = self.run_work("criteria")

        self.assertEqual((result.returncode, result.stdout), (0, f"{LEVEL_DESIGN_PATH}: level design, not approved, "
                                                                 f"1 criterion; 1 problem, shown by: criteria "
                                                                 f"{LEVEL_DESIGN_PATH}\n"))

    def test_list_without_saved_files_says_so(self):
        result = self.run_work("criteria")

        self.assertEqual((result.returncode, result.stdout), (0, "no saved criteria in .claude/review-criteria/\n"))

    def test_draft_check_passes_without_approval_and_a_saved_check_refuses_it(self):
        draft = self.top / "draft.md"
        draft.write_text(LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""))

        as_draft = self.run_work("criteria", str(draft), "--draft")
        as_saved = self.run_work("criteria", str(draft))

        self.assertEqual((as_draft.returncode, as_draft.stdout),
                         (0, "criteria ok: level design, not approved, 1 criterion\n"))
        self.assertEqual((as_saved.returncode, as_saved.stderr),
                         (2, f"error: {draft} is not valid criteria:\nheader Approved: missing\n"))


class EstimateTest(WorkScriptTest):
    def test_sessions_count_prose_and_data_but_not_code(self):
        code = "x = 1\n" * (SESSION_READ_TOKENS * BYTES_PER_TOKEN // 6 + 1)
        notes = "# Notes\n\nForty units.\n"
        self.write(self.repo, "tools/build.py", code)
        self.write(self.repo, "docs/notes.md", notes)
        notes_tokens = -(-len(notes.encode()) // BYTES_PER_TOKEN)

        result = self.run_work("estimate", "--since", "HEAD")

        self.assertEqual(result.returncode, 0, result.stderr)
        _reading, _, sizes = result.stdout.splitlines()[1].partition(" tokens, ")
        self.assertEqual(sizes, f"work ~{work.format_tokens(notes_tokens)}; sessions 1 "
                                f"({work.format_tokens(SESSION_READ_TOKENS)} tokens of prose, data and images each, "
                                "the triage's packing)")


class FixTest(WorkScriptTest):
    def run_ok(self, *args, cwd=None):
        result = self.run_work(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stdout}{result.stderr}")
        return result.stdout

    def create_place(self, prefix, cwd=None):
        """Runs worktree create and returns the path of the worktree or copy it prints after the prefix."""
        lines = [line for line in self.run_ok("worktree", "create", cwd=cwd).splitlines() if line.startswith(prefix)]
        self.assertEqual(len(lines), 1, lines)
        return Path(lines[0].removeprefix(prefix).split(" (")[0])

    def make_plain_folder(self):
        folder = self.top / "plain folder"
        self.write(folder, "notes.md", "# Notes\n\nForty units.\n")
        return folder

    def test_git_fix_is_saved_as_patch_and_applied_on_request(self):
        self.init_work()
        worktree = self.create_place("worktree: ")
        (worktree / "data/level 1.json").write_text('{"units": 40}\n')

        saved = self.run_ok("patch", "save", "E1")
        applied = self.run_ok("apply", "E1")

        self.assertIn("E1.patch", saved)
        self.assertEqual((worktree / "data/level 1.json").read_text(), '{"units": 46}\n')
        self.assertEqual(applied, "applied: E1\n")
        self.assertEqual((self.repo / "data/level 1.json").read_text(), '{"units": 40}\n')

    def test_applied_patch_is_not_applied_twice(self):
        self.init_work()
        worktree = self.create_place("worktree: ")
        (worktree / "data/level 1.json").write_text('{"units": 40}\n')
        self.run_ok("patch", "save", "E1")
        self.run_ok("apply", "E1")

        result = self.run_ok("apply", "all")

        self.assertEqual(result, "applied: none\nalready applied: E1\n")

    def test_bad_finding_id_is_refused(self):
        self.init_work()

        result = self.run_work("patch", "save", "e1")

        self.assertEqual(
            (result.returncode, result.stderr),
            (2, "error: bad finding id e1; expected area letters and a number, such as C1 or LD2\n"),
        )

    def test_folder_fix_is_made_in_a_copy_and_applied_on_request(self):
        folder = self.make_plain_folder()
        self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)
        (copy / "notes.md").write_text("# Notes\n\nForty-six units.\n")

        self.run_ok("patch", "save", "C1", cwd=folder)
        applied = self.run_ok("apply", "C1", cwd=folder)

        self.assertEqual((copy / "notes.md").read_text(), "# Notes\n\nForty units.\n")
        self.assertEqual(applied, "applied: C1\n")
        self.assertEqual((folder / "notes.md").read_text(), "# Notes\n\nForty-six units.\n")

    def test_finish_refuses_unsaved_copy_edits(self):
        folder = self.make_plain_folder()
        self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)
        (copy / "notes.md").write_text("changed\n")

        result = self.run_work("finish", cwd=folder)

        self.assertEqual(
            (result.returncode, result.stderr),
            (2, "error: the folder copy has unsaved edits; patch save or worktree reset first\n"),
        )

    def test_finish_archives_the_review_and_removes_its_copies(self):
        folder = self.make_plain_folder()
        work, _state = self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)

        result = self.run_ok("finish", cwd=folder)

        self.assertEqual(result, f"archived: {work.parent / '_done' / work.name} (in-progress)\n")
        self.assertEqual((copy.exists(), copy.with_name(copy.name + "-baseline").exists()), (False, False))


if __name__ == "__main__":
    unittest.main()
