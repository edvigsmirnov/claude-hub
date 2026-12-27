"""Tests for review_tool/lifecycle.py: python3 -m unittest discover -s tests"""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from review_case import (
    GITIGNORE_CONFIRMED, SCRIPT, TRIAGE_PARTS, OtherWorkScriptTest, RepositoryTestCase, load_steps)
from review_tool.scope import BYTES_PER_TOKEN, SESSION_READ_TOKENS, format_tokens


class LifecycleTest(RepositoryTestCase):
    def write_estimate_folder(self, source_lines, docs_lines):
        """Writes a plain folder whose files are 8 bytes a line, so 2 tokens a line."""
        folder = self.top / "plain folder"
        self.write("a.py", "AB = 12\n" * source_lines, folder=folder)
        self.write("notes.md", "word 12\n" * docs_lines, folder=folder)
        return folder

    def test_estimate_of_small_folder_gives_one_session_that_fits(self):
        folder = self.write_estimate_folder(source_lines=500, docs_lines=50)

        output = self.review("estimate", cwd=folder)

        self.assertEqual(output.splitlines(), [
            "estimate: base none, whole files; files 2 (prose 1, source 1), +550 -0",
            "estimate: reading ~1.1k tokens, code ~1.0k, other work ~0.1k; sessions 1 (~80.0k tokens each, the "
            "triage's packing)",
            "estimate: one group of this size grows the context ~136.6k tokens (from code reviews); start ~53.0k; "
            "fits one session of ~350.0k: yes",
        ])

    def test_estimate_over_one_packing_gives_two_sessions_and_no_fit_under_small_budget(self):
        folder = self.write_estimate_folder(source_lines=45_000, docs_lines=0)
        self.env["CONTEXT_GUARD_FIRST_WARNING"] = "200000"

        lines = self.review("estimate", cwd=folder).splitlines()

        self.assertEqual(lines[1], "estimate: reading ~90.0k tokens, code ~90.0k, other work ~0.0k; sessions 2 "
                                   "(~80.0k tokens each, the triage's packing)")
        self.assertEqual(lines[2], "estimate: one group of this size grows the context ~182.8k tokens (from code "
                                   "reviews); start ~53.0k; fits one session of ~200.0k: no")

    def test_estimate_of_documents_only_packs_them_into_a_session_with_the_work_model(self):
        folder = self.write_estimate_folder(source_lines=0, docs_lines=50)
        (folder / "a.py").unlink()

        lines = self.review("estimate", cwd=folder).splitlines()

        self.assertEqual(lines[1:], [
            "estimate: reading ~0.1k tokens, code ~0.0k, other work ~0.1k; sessions 1 (~80.0k tokens each, the "
            "triage's packing)",
            "estimate: one group of this size grows the context ~43.3k tokens (provisional, from 5 runs); "
            "start ~53.0k; fits one session of ~350.0k: yes",
        ])

    def test_estimate_of_nothing_to_read_gives_no_sessions(self):
        folder = self.top / "plain folder"
        self.write("package-lock.json", "{}\n", folder=folder)

        lines = self.review("estimate", cwd=folder).splitlines()

        self.assertEqual(lines[1], "estimate: reading ~0.0k tokens, code ~0.0k, other work ~0.0k; sessions 0 "
                                   "(~80.0k tokens each, the triage's packing)")

    def test_estimate_since_tree_sizes_later_changes_and_writes_no_work_folder(self):
        recorded_tree = self.review("tree-key").strip()
        self.write("src/app.py", "def run():\n    return 3\n")

        lines = self.review("estimate", "--since", recorded_tree).splitlines()

        self.assertRegex(lines[0], rf"^estimate: base {recorded_tree} \([0-9a-f]{{7}}\); files 1 \(source 1\), \+1 -1$")
        self.assertFalse((self.repo / ".git" / "hey-review-my-work").exists())

    def write_earlier_review(self, findings, *init_args):
        """Inits a review and records these findings in its review.json; returns its work folder."""
        work, _state = self.init_review(*init_args)
        (work / "review.json").write_text(json.dumps({"sections": {"correctness": {"findings": findings}}}))
        return work

    def write_one_group_triage(self, earlier_answer=None):
        work, _state = self.init_review("--whole")
        review = {**TRIAGE_PARTS,
                  "groups": [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py"]}],
                  "excluded": {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code",
                               "README.md": "title only"},
                  "classMoves": [GITIGNORE_CONFIRMED]}
        if earlier_answer is not None:
            review["earlier"] = earlier_answer
        (work / "review.json").write_text(json.dumps(review))
        return work

    EARLIER_FINDINGS = [
        {"id": "B1", "severity": "must-fix", "location": "src/app.py:2", "title": "Wrong result"},
        {"id": "B2", "severity": "should-fix", "location": "src/app.py:1", "title": "Fixed one", "status": "applied"},
    ]

    def test_init_names_earlier_review_with_open_findings_of_shared_files(self):
        earlier = self.write_earlier_review(self.EARLIER_FINDINGS, "--whole")

        work, state = self.init_review("--whole", "--path", "src/app.py")

        archived = earlier.parent / "_done" / earlier.name
        expected = {"path": str(archived), "state": "in-progress", "open": 1, "shared": 1}
        self.assertEqual(state["earlier"], expected)
        self.assertIn(f"earlier review: {archived}; in-progress, 1 open findings, 1 of 1 files shared\n",
                      self.review("status"))

    def test_init_names_no_earlier_review_without_open_findings_or_shared_files(self):
        applied = [{**self.EARLIER_FINDINGS[1]}]
        cases = {
            "no open findings": (applied, ["--whole"]),
            "no shared file": (self.EARLIER_FINDINGS, ["--whole", "--path", "README.md"]),
        }
        for name, (findings, earlier_args) in cases.items():
            with self.subTest(name):
                self.write_earlier_review(findings, *earlier_args)

                _work, state = self.init_review("--whole", "--path", "src/app.py")

                self.assertNotIn("earlier", state)
                self.assertNotIn("earlier review:", self.review("status"))

    def test_init_names_no_earlier_review_of_the_earlier_work_skill(self):
        earlier = self.write_earlier_review(self.EARLIER_FINDINGS, "--whole")
        earlier_state = json.loads((earlier / "state.json").read_text())
        for entry in earlier_state["files"]:
            del entry["lens"]
        (earlier / "state.json").write_text(json.dumps(earlier_state))

        _work, state = self.init_review("--whole", "--path", "src/app.py")

        self.assertNotIn("earlier", state)

    def test_earlier_lists_open_findings_of_earlier_review(self):
        earlier = self.write_earlier_review(self.EARLIER_FINDINGS, "--whole")
        self.init_review("--whole", "--path", "src/app.py")

        output = self.review("earlier")

        self.assertEqual(output.splitlines(), [
            f"earlier review: {earlier.parent / '_done' / earlier.name}; in-progress, 1 open findings, "
            "1 of 1 files shared",
            "  B1  must-fix  src/app.py:2  Wrong result",
        ])

    def test_earlier_refuses_when_init_named_no_earlier_review(self):
        self.init_review()

        error = self.read_review_error("earlier")

        self.assertIn("init found no earlier review of this code with open findings", error)

    def test_mark_triage_refuses_without_valid_earlier_answer_when_init_named_earlier_review(self):
        for answer in (None, "maybe"):
            with self.subTest(answer=answer):
                self.write_earlier_review(self.EARLIER_FINDINGS, "--whole")
                work = self.write_one_group_triage(answer)

                error = self.read_review_error("mark", "triage")

                self.assertIn("\"earlier\": \"fresh\" or \"recheck\", the answer to the Earlier review question; init "
                              "found an earlier review of this code with open findings", error)
                self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_accepts_earlier_answer_and_status_shows_it(self):
        for answer in ("fresh", "recheck"):
            with self.subTest(answer=answer):
                self.write_earlier_review(self.EARLIER_FINDINGS, "--whole")
                work = self.write_one_group_triage(answer)

                self.review("mark", "triage")

                self.assertIn("triage", load_steps(work))
                self.assertIn(f"files shared; answer: {answer}\n", self.review("status"))

    def test_init_archives_earlier_review_without_worktree_and_scratch(self):
        earlier, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("scratch/probe.py", "print(1)\n", folder=earlier)
        (earlier / "review.json").write_text('{"sections": {}}\n')

        output = self.review("init")

        archived = earlier.parent / "_done" / earlier.name
        self.assertIn(f"archived the earlier review {earlier.name} (in-progress)", output)
        self.assertFalse(earlier.exists())
        self.assertFalse(worktree.exists())
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)
        self.assertEqual(sorted(path.name for path in archived.iterdir()), ["review.json", "state.json"])
        self.assertIsNone(json.loads((archived / "state.json").read_text())["worktree"])

    def test_status_finds_new_review_after_init_archived_earlier_one(self):
        earlier, _state = self.init_review()
        current, _state = self.init_review()

        output = self.review("status")

        self.assertIn(f"work dir: {current}\n", output)
        self.assertIn(f"work dir: {earlier.parent / '_done' / earlier.name}\n",
                      self.review("--work", str(earlier.parent / "_done" / earlier.name), "status"))

    def test_init_keeps_earlier_review_open_when_its_worktree_has_unsaved_edits(self):
        earlier, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 6\n", folder=worktree)

        output = self.review("init")

        self.assertIn(f"kept the earlier review {earlier.name}, its worktree has unsaved edits: "
                      f"review.py --work {earlier} worktree remove", output)
        self.assertTrue((earlier / "state.json").is_file())
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 6\n")

    def test_init_leaves_review_of_other_existing_checkout_open(self):
        other = self.top / "other checkout"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")
        other_review, _state = self.init_review(cwd=other)

        output = self.review("init")

        self.assertNotIn("archived", output)
        self.assertTrue((other_review / "state.json").is_file())

    def test_init_archives_review_of_deleted_checkout(self):
        other = self.top / "other checkout"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")
        other_review, _state = self.init_review(cwd=other)
        self.git(self.repo, "worktree", "remove", "--force", str(other))

        output = self.review("init")

        self.assertIn(f"archived the earlier review {other_review.name} (in-progress)", output)
        self.assertTrue((other_review.parent / "_done" / other_review.name / "state.json").is_file())

    def test_the_command_init_names_removes_the_edited_worktree_of_a_deleted_checkout(self):
        other = self.top / "other checkout"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")
        other_review, _state = self.init_review(cwd=other)
        worktree = Path(self.review("worktree", "create", cwd=other).split("worktree: ", 1)[1].strip())
        self.write("src/app.py", "def run():\n    return 6\n", folder=worktree)
        self.git(self.repo, "worktree", "remove", "--force", str(other))
        self.assertIn(f"review.py --work {other_review} worktree remove\n", self.review("init"))

        output = self.review("--work", str(other_review), "worktree", "remove")

        self.assertEqual(output, "worktree removed\n")
        self.assertFalse(worktree.exists())

    def test_init_archives_earlier_review_under_free_name_when_archive_holds_its_name(self):
        earlier, _state = self.init_review()
        (earlier.parent / "_done" / earlier.name).mkdir(parents=True)

        self.review("init")

        self.assertTrue((earlier.parent / "_done" / f"{earlier.name}-2" / "state.json").is_file())

    def test_finish_archives_review_without_worktree_and_scratch(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("scratch/probe.py", "print(1)\n", folder=work)
        (work / "review.json").write_text('{"sections": {}}\n')

        output = self.review("finish")

        archived = work.parent / "_done" / work.name
        self.assertEqual(output, f"archived: {archived} (in-progress)\n")
        self.assertEqual(self.review("status"), "state: none\n")
        self.assertFalse(worktree.exists())
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)
        self.assertEqual(sorted(path.name for path in archived.iterdir()), ["review.json", "state.json"])

    def test_finish_refuses_while_worktree_has_unsaved_edits(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 6\n", folder=worktree)

        error = self.read_review_error("finish")

        self.assertIn("the worktree has unsaved edits; patch save or worktree reset first", error)
        self.assertIn(f"work dir: {work}\n", self.review("status"))
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 6\n")

    def test_finish_refuses_archived_review(self):
        earlier, _state = self.init_review()
        self.init_review()
        archived = earlier.parent / "_done" / earlier.name

        error = self.read_review_error("--work", str(archived), "finish")

        self.assertIn(f"{archived} is already archived", error)
        self.assertTrue((archived / "state.json").is_file())

    def test_finish_without_review_names_init(self):
        error = self.read_review_error("finish")

        self.assertIn("no review work folder here; run init first", error)

    def test_finish_archives_review_of_deleted_checkout_from_another_checkout(self):
        other = self.top / "other checkout"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")
        other_review, _state = self.init_review(cwd=other)
        worktree = Path(self.review("worktree", "create", cwd=other).split("worktree: ", 1)[1].strip())
        self.git(self.repo, "worktree", "remove", "--force", str(other))

        output = self.review("--work", str(other_review), "finish")

        archived = other_review.parent / "_done" / other_review.name
        self.assertEqual(output, f"archived: {archived} (in-progress)\n")
        self.assertFalse(worktree.exists())
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)

    def test_status_removes_snapshot_index_copies_older_than_one_hour(self):
        self.init_review()
        two_hours_ago = int(time.time()) - 2 * 3600
        git_dir = self.repo / ".git"
        old_copy = git_dir / f"review-index-{two_hours_ago}-old"
        recent_copy = git_dir / f"review-index-{int(time.time())}-recent"
        unnamed_old_copy = git_dir / "review-index-unnamed"
        for copy in (old_copy, recent_copy, unnamed_old_copy):
            copy.write_bytes(b"index")
        # A copy keeps the timestamp of the index it copies, so its age comes from its name.
        os.utime(recent_copy, (two_hours_ago, two_hours_ago))
        os.utime(unnamed_old_copy, (two_hours_ago, two_hours_ago))

        self.review("status")

        self.assertEqual(sorted(path.name for path in git_dir.glob("review-index-*")), [recent_copy.name])

    def test_review_of_linked_checkout_survives_its_removal(self):
        linked = self.add_linked_checkout()
        work, _state = self.init_review("--base", "main", cwd=linked)

        self.git(self.repo, "worktree", "remove", "--force", str(linked))

        self.assertTrue((work / "state.json").is_file())
        self.assertEqual(json.loads((work / "state.json").read_text())["root"], str(linked))


class OtherWorkEstimateTest(OtherWorkScriptTest):
    def test_sessions_pack_code_and_other_work_together(self):
        # Five eighths and a quarter of a session: one session together, where counting each kind apart gives two.
        code = "x = 1\n" * (SESSION_READ_TOKENS * BYTES_PER_TOKEN * 5 // 8 // 6)
        notes = "# Notes\n\n" + "word " * (SESSION_READ_TOKENS * BYTES_PER_TOKEN // 4 // 5) + "\n"
        self.write(self.repo, "tools/build.py", code)
        self.write(self.repo, "docs/notes.md", notes)
        code_tokens = -(-len(code.encode()) // BYTES_PER_TOKEN)
        notes_tokens = -(-len(notes.encode()) // BYTES_PER_TOKEN)

        result = self.run_review("estimate", "--whole", "--path", "tools/build.py", "docs/notes.md")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[1], (
            f"estimate: reading ~{format_tokens(code_tokens + notes_tokens)} tokens, code "
            f"~{format_tokens(code_tokens)}, other work ~{format_tokens(notes_tokens)}; sessions 1 "
            f"(~{format_tokens(SESSION_READ_TOKENS)} tokens each, the triage's packing)"))


class FixReviewTest(RepositoryTestCase):
    """The review of the fixes that an earlier review applied."""

    def init_review_with_fix(self, *init_args, returned=6):
        """Applies the saved fix B1 of a review to the user's files; returns the review's work folder."""
        work, _state = self.init_review(*init_args)
        worktree = self.create_worktree()
        self.write("src/app.py", f"def run():\n    return {returned}\n", folder=worktree)
        self.review("patch", "save", "B1")
        self.review("worktree", "remove")
        self.assertIn("applied: B1\n", self.review("apply", "B1"))
        return work

    def write_finding(self, work, status):
        review = {"sections": {"correctness": {"findings": [{"id": "B1", "status": status}]}}}
        (work / "review.json").write_text(json.dumps(review))

    def init_folder_review_with_copy(self):
        folder = self.top / "documents"
        folder.mkdir()
        self.write("plan.md", "# Text\n", folder=folder)
        self.review("init", cwd=folder)
        return folder, Path(self.review("worktree", "create", cwd=folder).split("copy: ", 1)[1].strip())

    def mark_reported(self, work):
        state = json.loads((work / "state.json").read_text())
        state["steps"].append("report")
        (work / "state.json").write_text(json.dumps(state))

    def test_init_fixes_reviews_only_what_changed_since_the_review_began(self):
        reviewed = self.init_review_with_fix()
        self.write("src/by_hand.py", "LIMIT = 3\n")
        self.write(".claude/review-criteria/levels.md", "# Levels\n")

        _work, state = self.init_review("--fixes")

        self.assertEqual({entry["path"]: (entry["added"], entry["deleted"]) for entry in state["files"]},
                         {"src/app.py": (1, 1), "src/by_hand.py": (1, 0)})
        self.assertIn(f"reviews the applied fixes of: {reviewed.parent / '_done' / reviewed.name}\n",
                      self.review("status"))

    def test_finish_refuses_applied_fixes_without_a_review(self):
        work = self.init_review_with_fix()

        error = self.read_review_error("finish")

        self.assertIn("the applied fixes are not reviewed yet: init --fixes starts their review", error)
        self.assertTrue((work / "state.json").is_file())
        self.assertIn("applied fixes: not reviewed yet;", self.review("status"))

    def test_finish_refuses_a_fix_made_by_hand_without_a_review(self):
        work, _state = self.init_review()
        self.write_finding(work, "fixed")

        self.assertIn("the applied fixes are not reviewed yet", self.read_review_error("finish"))

    def test_finish_with_open_findings_only_needs_no_review_of_fixes(self):
        work, _state = self.init_review()
        self.write_finding(work, "open")

        self.assertIn("archived: ", self.review("finish"))

    def test_finish_keeps_the_reason_for_unreviewed_fixes(self):
        work = self.init_review_with_fix()

        self.review("finish", "--unreviewed", "The user reads the one line")

        state = json.loads((work.parent / "_done" / work.name / "state.json").read_text())
        self.assertEqual(state["fixes_unreviewed"], "The user reads the one line")

    def test_the_fixes_of_a_review_of_fixes_need_no_further_review(self):
        self.init_review_with_fix()
        work = self.init_review_with_fix("--fixes", returned=7)
        self.mark_reported(work)

        self.assertIn("its own fixes need no further review", self.read_review_error("init", "--fixes"))
        self.assertIn(f"archived: {work.parent / '_done' / work.name}", self.review("finish"))

    def test_init_fixes_refuses_a_review_without_applied_fixes(self):
        work, _state = self.init_review()
        self.write_finding(work, "open")

        self.assertIn(f"no applied fixes in {work}", self.read_review_error("init", "--fixes"))

    def test_another_review_names_the_archived_one_whose_fixes_were_not_reviewed(self):
        reviewed = self.init_review_with_fix()

        output = self.review("init")

        archived = reviewed.parent / "_done" / reviewed.name
        self.assertIn(f"its applied fixes were not reviewed: review.py --work {archived} init --fixes\n", output)
        self.assertIn(f"reviews the applied fixes of: {archived}\n",
                      self.review("--work", str(archived), "init", "--fixes"))

    def close_review_with_fix(self, returned, created):
        """Applies a fix in a review that began at the given time and closes it as another review does, without a
        review of the fix; returns its archived folder."""
        work = self.init_review_with_fix(returned=returned)
        state = json.loads((work / "state.json").read_text())
        state["created"] = created
        (work / "state.json").write_text(json.dumps(state))
        gap = "its applied fixes were not reviewed: review.py --work "
        output = self.review("init", "--base", "HEAD")
        self.assertIn(gap, output)
        self.review("finish")
        return Path(output.split(gap, 1)[1].split(" init --fixes", 1)[0])

    def run_init_fixes(self):
        """Starts the review of applied fixes; returns the finished process, whose stderr names what it leaves out."""
        result = subprocess.run([sys.executable, str(SCRIPT), "init", "--fixes"], cwd=self.repo, capture_output=True,
                                text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def finish_fix_review(self, reviewed, *init_args):
        output = self.review("--work", str(reviewed), "init", "--fixes", *init_args)
        work = Path(output.splitlines()[0].removeprefix("work dir: "))
        self.mark_reported(work)
        self.review("finish")

    def test_init_fixes_reviews_the_fixes_of_the_only_closed_review(self):
        closed = self.close_review_with_fix(6, "2026-12-20T10:00:00")

        output = self.review("init", "--fixes")

        self.assertIn(f"reviews the applied fixes of: {closed}\n", output)

    def test_init_fixes_lists_several_closed_reviews_newest_first(self):
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        newer = self.close_review_with_fix(7, "2026-12-21T11:30:00")

        error = self.read_review_error("init", "--fixes")

        self.assertEqual(error.splitlines()[1:], [
            f"closed review of 2026-12-21 11:30, applied fixes 1: review.py --work {newer} init --fixes",
            f"closed review of 2026-12-20 10:00, applied fixes 1: review.py --work {older} init --fixes",
        ])
        self.assertEqual([path.name for path in older.parent.parent.glob("2*")], [])

    def test_init_fixes_takes_the_only_closed_review_whose_fixes_can_be_told_apart(self):
        self.close_review_with_fix(6, "2026-12-20T10:00:00")
        self.git(self.repo, "prune", "--expire=now")
        newer = self.close_review_with_fix(7, "2026-12-21T11:30:00")

        result = self.run_init_fixes()

        self.assertIn(f"reviews the applied fixes of: {newer}\n", result.stdout)
        self.assertIn("closed review of 2026-12-20 10:00, applied fixes 1, and init --fixes cannot do it: "
                      "git has removed", result.stderr)

    def test_init_fixes_does_not_name_a_later_review_that_the_only_one_it_can_take_covers(self):
        self.commit("the work under review")
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        self.close_review_with_fix(7, "2026-12-21T11:30:00")
        self.git(self.repo, "prune", "--expire=now")

        result = self.run_init_fixes()

        self.assertIn(f"reviews the applied fixes of: {older}\n", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_init_fixes_gives_the_reasons_when_no_closed_review_has_fixes_that_can_be_told_apart(self):
        self.close_review_with_fix(6, "2026-12-20T10:00:00")
        self.close_review_with_fix(7, "2026-12-21T11:30:00")
        self.git(self.repo, "prune", "--expire=now")

        lead, *lines = self.read_review_error("init", "--fixes").splitlines()

        self.assertEqual(
            lead, "error: no closed review here has applied fixes that can be told apart from other changes:")
        self.assertEqual([line.split(", and init --fixes cannot do it: git has removed")[0] for line in lines],
                         ["closed review of 2026-12-21 11:30, applied fixes 1",
                          "closed review of 2026-12-20 10:00, applied fixes 1"])

    def test_init_fixes_outside_git_asks_for_the_paths_with_the_choice(self):
        folder = self.top / "documents"
        folder.mkdir()
        self.write("plan.md", "# Text\n", folder=folder)
        for _review in range(2):
            self.write_finding(self.init_review(cwd=folder)[0], "fixed")
        self.review("init", cwd=folder)
        self.review("finish", cwd=folder)

        error = self.read_review_error("init", "--fixes", cwd=folder)

        self.assertIn("ask the user which review's applied fixes to review, "
                      "and add --path with the files they changed:", error)

    def test_init_fixes_without_an_open_or_closed_review_with_fixes_says_so(self):
        self.init_review()
        self.review("finish")

        self.assertIn("no closed review here has applied fixes that still need a review",
                      self.read_review_error("init", "--fixes"))

    def test_a_review_of_the_older_fixes_covers_those_of_the_later_review(self):
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        self.close_review_with_fix(7, "2026-12-21T11:30:00")
        self.finish_fix_review(older)

        self.assertIn("no closed review here has applied fixes", self.read_review_error("init", "--fixes"))

    def test_a_stored_review_of_fixes_without_covered_reviews_covers_the_review_it_names(self):
        self.init_review_with_fix()
        work, state = self.init_review("--fixes")
        del state["covered_reviews"]
        (work / "state.json").write_text(json.dumps(state))
        self.mark_reported(work)
        self.review("finish")

        self.assertIn("no closed review here has applied fixes", self.read_review_error("init", "--fixes"))

    def test_a_review_of_the_later_fixes_leaves_those_of_the_older_review(self):
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        newer = self.close_review_with_fix(7, "2026-12-21T11:30:00")
        self.finish_fix_review(newer)

        self.assertIn(f"reviews the applied fixes of: {older}\n", self.review("init", "--fixes"))

    def test_a_review_of_some_paths_leaves_the_fixes_of_the_later_review(self):
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        newer = self.close_review_with_fix(7, "2026-12-21T11:30:00")
        self.finish_fix_review(older, "--path", "src/app.py")

        self.assertIn(f"reviews the applied fixes of: {newer}\n", self.review("init", "--fixes"))

    def test_init_fixes_skips_a_closed_review_whose_fixes_were_left_unreviewed_for_a_reason(self):
        self.init_review_with_fix()
        self.review("finish", "--unreviewed", "The user reads the one line")

        self.assertIn("no closed review here has applied fixes", self.read_review_error("init", "--fixes"))

    def test_init_fixes_skips_fixes_whose_review_was_ended_for_a_reason(self):
        self.init_review_with_fix()
        self.init_review("--fixes")
        self.review("finish", "--unreviewed", "The user reads the one line")

        self.assertIn("no closed review here has applied fixes", self.read_review_error("init", "--fixes"))

    def test_init_fixes_finds_fixes_whose_review_another_review_ended(self):
        reviewed = self.init_review_with_fix()
        self.init_review("--fixes")
        self.review("init", "--base", "HEAD")
        self.review("finish")

        self.assertIn(f"reviews the applied fixes of: {reviewed.parent / '_done' / reviewed.name}\n",
                      self.review("init", "--fixes"))

    def test_init_fixes_names_the_held_review_beside_the_only_closed_one(self):
        closed = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        holder_env, _process = self.start_session("session-a")
        held, _state = self.init_review(env=holder_env)
        own_env, _process = self.start_session("session-b")

        error = self.read_review_error("init", "--fixes", env=own_env)

        self.assertIn(f"review.py --work {closed} init --fixes\nheld: {held} by session session-a", error)

    def test_init_fixes_outside_git_reviews_the_paths_it_gets(self):
        folder = self.top / "documents"
        folder.mkdir()
        for name in ("plan.md", "other.md"):
            self.write(name, "# Text\n", folder=folder)
        self.write_finding(self.init_review(cwd=folder)[0], "fixed")

        error = self.read_review_error("init", "--fixes", cwd=folder)
        _work, state = self.init_review("--fixes", "--path", "plan.md", cwd=folder)

        self.assertIn("outside git, init --fixes needs --path with the files the fixes changed", error)
        self.assertEqual([entry["path"] for entry in state["files"]], ["plan.md"])

    def test_finish_refuses_a_review_of_fixes_without_its_report(self):
        self.init_review_with_fix()
        work, _state = self.init_review("--fixes")

        self.assertIn("this review of applied fixes has no report yet", self.read_review_error("finish"))
        self.assertTrue((work / "state.json").is_file())

        self.assertIn("archived: ", self.review("finish", "--unreviewed", "The user reads the one line"))

    def test_finish_archives_a_review_of_fixes_with_its_report(self):
        self.init_review_with_fix()
        work, _state = self.init_review("--fixes")
        self.mark_reported(work)

        self.assertEqual(self.review("finish"), f"archived: {work.parent / '_done' / work.name} (fixed)\n")

    def test_another_review_names_the_review_of_fixes_it_left_unfinished(self):
        reviewed = self.init_review_with_fix()
        self.init_review("--fixes")

        output = self.review("init")

        archived = reviewed.parent / "_done" / reviewed.name
        command = f"review.py --work {archived} init --fixes"
        self.assertIn(f"its review of applied fixes was not finished: {command}\n", output)

    def test_the_review_of_fixes_starts_again_with_the_command_its_refusal_names(self):
        reviewed = self.init_review_with_fix()
        self.init_review("--fixes")
        archived = reviewed.parent / "_done" / reviewed.name

        error = self.read_review_error("init", "--fixes")
        output = self.review("--work", str(archived), "init", "--fixes")

        self.assertIn(f"To start it again: review.py --work {archived} init --fixes\n", error)
        self.assertIn(f"reviews the applied fixes of: {archived}\n", output)
        self.assertNotIn("was not finished", output)

    def test_init_fixes_does_not_name_the_review_it_covers_as_unreviewed(self):
        self.init_review_with_fix()

        self.assertNotIn("were not reviewed", self.review("init", "--fixes"))

    def test_init_fixes_of_an_older_review_does_not_name_the_open_later_one_as_unreviewed(self):
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        self.init_review_with_fix(returned=7)

        self.assertNotIn("were not reviewed", self.review("--work", str(older), "init", "--fixes"))

    def test_init_fixes_of_an_older_review_does_not_name_the_unfinished_review_of_later_fixes(self):
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        newer = self.close_review_with_fix(7, "2026-12-21T11:30:00")
        self.review("--work", str(newer), "init", "--fixes")

        self.assertNotIn("was not finished", self.review("--work", str(older), "init", "--fixes"))

    def test_init_fixes_reviews_its_own_fixes_while_another_session_holds_a_later_review(self):
        own_env, _process = self.start_session("session-a")
        reviewed, _state = self.init_review(env=own_env)
        self.write_finding(reviewed, "fixed")
        other_env, _process = self.start_session("session-b")
        held, _state = self.init_review(env=other_env)

        output = self.review("init", "--fixes", env=own_env)

        self.assertIn(f"held: {held} by session session-b", output)
        self.assertIn(f"reviews the applied fixes of: {reviewed.parent / '_done' / reviewed.name}\n", output)

    def test_init_fixes_names_the_later_fixes_of_a_deleted_checkout(self):
        older = self.close_review_with_fix(6, "2026-12-20T10:00:00")
        other = self.top / "other checkout"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")
        later, _state = self.init_review(cwd=other)
        self.write_finding(later, "fixed")
        self.git(self.repo, "worktree", "remove", "--force", str(other))

        output = self.review("--work", str(older), "init", "--fixes")

        self.assertIn(f"is a review of {other}, which no longer exists\n", output)

    def test_init_fixes_names_the_way_to_go_on_with_a_review_of_fixes_without_its_report(self):
        self.init_review_with_fix()
        work, _state = self.init_review("--fixes")

        unfinished = self.read_review_error("init", "--fixes")
        self.mark_reported(work)
        reported = self.read_review_error("init", "--fixes")

        self.assertIn("has no report yet: go on with it from the step that status names. To start it again: ",
                      unfinished)
        self.assertIn("its own fixes need no further review. To start it again: ", reported)

    def test_init_says_why_the_fixes_of_a_deleted_checkout_cannot_be_reviewed(self):
        other = self.top / "other checkout"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")
        reviewed, _state = self.init_review(cwd=other)
        self.write_finding(reviewed, "fixed")
        self.git(self.repo, "worktree", "remove", "--force", str(other))

        output = self.review("init")

        archived = reviewed.parent / "_done" / reviewed.name
        self.assertIn("its applied fixes were not reviewed, and init --fixes cannot do it: "
                      f"{archived} is a review of {other}, which no longer exists\n", output)

    def test_init_says_why_the_fixes_cannot_be_reviewed_when_git_removed_the_state_before_them(self):
        self.init_review_with_fix()
        self.git(self.repo, "prune", "--expire=now")

        output = self.review("init")

        self.assertIn("its applied fixes were not reviewed, and init --fixes cannot do it: git has removed", output)

    def test_init_says_why_an_unfinished_review_of_fixes_cannot_start_again(self):
        reviewed = self.init_review_with_fix()
        self.init_review("--fixes")
        archived = reviewed.parent / "_done" / reviewed.name
        shutil.rmtree(archived)

        output = self.review("init")

        self.assertIn("its review of applied fixes was not finished, and init --fixes cannot do it: "
                      f"no state.json in {archived}\n", output)

    @unittest.skipIf(sys.platform == "win32", "symlinks need Developer Mode on Windows")
    def test_init_fixes_finds_the_review_a_path_through_a_link_names(self):
        reviewed = self.init_review_with_fix()
        link = self.top / "link"
        link.symlink_to(reviewed.parent, target_is_directory=True)

        output = self.review("--work", str(link / reviewed.name), "init", "--fixes")

        self.assertIn(f"reviews the applied fixes of: {reviewed.parent / '_done' / reviewed.name}\n", output)
        self.assertNotIn("were not reviewed", output)

    def test_init_fixes_finds_the_review_a_relative_path_names(self):
        reviewed = self.init_review_with_fix()

        output = self.review("--work", os.path.relpath(reviewed, self.repo), "init", "--fixes")

        self.assertIn(f"reviews the applied fixes of: {reviewed.parent / '_done' / reviewed.name}\n", output)
        self.assertNotIn("were not reviewed", output)

    def test_init_fixes_refuses_while_the_worktree_has_unsaved_edits(self):
        reviewed = self.init_review_with_fix()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 8\n", folder=worktree)

        error = self.read_review_error("init", "--fixes")

        self.assertIn("the worktree has unsaved edits; patch save or worktree reset first", error)
        self.assertEqual([path.name for path in reviewed.parent.glob("2*")], [reviewed.name])

    def test_init_fixes_refuses_a_review_another_session_holds(self):
        reviewed = self.init_review_with_fix()
        holder_env, _process = self.start_session("session-a")
        self.review("status", env=holder_env)

        error = self.read_review_error("--work", str(reviewed), "init", "--fixes")

        self.assertIn("held by session session-a", error)

    def test_init_fixes_takes_an_archived_review_whose_session_still_runs(self):
        reviewed = self.init_review_with_fix()
        holder_env, _process = self.start_session("session-a")
        self.review("status", env=holder_env)
        self.review("init", env=holder_env)
        archived = reviewed.parent / "_done" / reviewed.name

        output = self.review("--work", str(archived), "init", "--fixes")

        self.assertIn(f"reviews the applied fixes of: {archived}\n", output)

    def test_init_fixes_refuses_a_review_of_another_folder(self):
        reviewed = self.init_review_with_fix()
        other = self.top / "other checkout"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")

        error = self.read_review_error("--work", str(reviewed), "init", "--fixes", cwd=other)

        self.assertIn(f"{reviewed} is a review of {self.repo}; run init --fixes there", error)

    def test_init_fixes_refuses_a_review_begun_before_the_first_commit(self):
        repository = self.top / "no commits"
        repository.mkdir()
        self.git(repository, "init", "--quiet")
        self.write("app.py", "LIMIT = 1\n", folder=repository)
        self.write_finding(self.init_review(cwd=repository)[0], "fixed")

        error = self.read_review_error("init", "--fixes", cwd=repository)

        self.assertIn("the review began before the first commit, so its fixes cannot be told apart", error)

    def test_init_fixes_names_the_way_out_when_git_removed_the_state_before_the_fixes(self):
        self.init_review_with_fix()
        self.git(self.repo, "prune", "--expire=now")

        error = self.read_review_error("init", "--fixes")

        self.assertIn("so they cannot be told apart; review them with the other changes: init --base REF", error)

    def test_init_removes_the_folder_copies_of_the_review_it_archives(self):
        folder, copy = self.init_folder_review_with_copy()

        self.review("init", cwd=folder)

        self.assertEqual((copy.exists(), copy.with_name(f"{copy.name}-baseline").exists()), (False, False))

    def test_init_keeps_a_review_open_whose_folder_copy_has_unsaved_edits(self):
        folder, copy = self.init_folder_review_with_copy()
        self.write("plan.md", "# Changed\n", folder=copy)

        output = self.review("init", cwd=folder)

        self.assertIn("its folder copy has unsaved edits: ", output)
        self.assertEqual((copy / "plan.md").read_text(), "# Changed\n")


if __name__ == "__main__":
    unittest.main()
