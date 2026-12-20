import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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


class TriageTest(WorkScriptTest):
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

    def mark(self, step):
        return self.run_work("mark", step)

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

    def judged_group(self):
        files = ["docs/design.md", "data/level 1.json"]
        return {"name": "Level 1", "files": files, "judged": {"task": files, "evidence": files}}

    def mark_in_order(self, *steps):
        for step in steps:
            result = self.mark(step)
            self.assertEqual(result.returncode, 0, f"mark {step}: {result.stderr}")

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
