"""Tests for review_tool/lifecycle.py: python3 -m unittest discover -s tests"""
import json
import os
import time
import unittest
from pathlib import Path

from review_case import GITIGNORE_CONFIRMED, TRIAGE_PARTS, OtherWorkScriptTest, RepositoryTestCase, load_steps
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


if __name__ == "__main__":
    unittest.main()
