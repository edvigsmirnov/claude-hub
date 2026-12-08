import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "review.py"


def load_steps(work):
    return json.loads((work / "state.json").read_text())["steps"]


class ReviewScriptTest(unittest.TestCase):
    """Runs review.py against a temporary repo whose path holds spaces."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review test ")
        self.addCleanup(self.temp.cleanup)
        top = Path(self.temp.name)
        (top / "tmp").mkdir()
        config = top / "gitconfig"
        config.write_text("[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n")
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(top),
            GIT_AUTHOR_NAME="Tester", GIT_AUTHOR_EMAIL="tester@example.com",
            GIT_COMMITTER_NAME="Tester", GIT_COMMITTER_EMAIL="tester@example.com",
            TMPDIR=str(top / "tmp"), TEMP=str(top / "tmp"), TMP=str(top / "tmp"),
            HOME=str(top / "home"), USERPROFILE=str(top / "home"), PYTHONDONTWRITEBYTECODE="1",
        )
        self.top = top
        self.origin = top / "origin.git"
        self.git(top, "init", "--quiet", "--bare", str(self.origin))
        self.repo = top / "user repo"
        self.git(top, "clone", "--quiet", str(self.origin), str(self.repo))

        self.write("src/app.py", "def run():\n    return 1\n")
        self.write("src/old name.py", "OLD = True\n")
        self.write("tests/test_app.py", "from app import run\n")
        self.write("README.md", "# App\n")
        self.write(".gitignore", "*.log\n")
        self.commit("initial")
        self.git(self.repo, "push", "--quiet", "origin", "main")
        self.git(self.repo, "remote", "set-head", "origin", "main")
        self.base = self.git(self.repo, "rev-parse", "HEAD")

        self.git(self.repo, "checkout", "--quiet", "-b", "feature")
        self.write("src/app.py", "def run():\n    return 2\n")
        self.commit("change run")
        self.feature_head = self.git(self.repo, "rev-parse", "HEAD")

        self.git(self.repo, "checkout", "--quiet", "main")
        self.write("main-only.txt", "later work on main\n")
        self.commit("main moves on")
        self.git(self.repo, "push", "--quiet", "origin", "main")
        self.git(self.repo, "checkout", "--quiet", "feature")

        self.write("README.md", "# App\n\nUsage.\n")
        self.write("src/new mod.py", "NEW = 1\n")
        self.git(self.repo, "add", "src/new mod.py")
        self.write("src/extra file.py", "EXTRA = 1\n")
        (self.repo / "src/old name.py").unlink()
        self.write("debug.log", "ignored\n")

    def git(self, folder, *args):
        result = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def write(self, relative, content, folder=None):
        path = (folder or self.repo) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def commit(self, message):
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", message)

    def review(self, *args, cwd=None, expect=0):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo, capture_output=True, text=True,
            env=self.env,
        )
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)
        return result.stdout

    def read_review_error(self, *args):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        return result.stderr

    def init_review(self, *args, cwd=None):
        output = self.review("init", *args, cwd=cwd)
        work = Path(output.splitlines()[0].removeprefix("work dir: "))
        return work, json.loads((work / "state.json").read_text())

    def capture_user_state(self):
        return (
            self.git(self.repo, "status", "--porcelain", "--untracked-files=all"),
            self.git(self.repo, "diff", "--cached", "--name-status"),
        )

    def test_init_lists_branch_and_working_changes(self):
        before = self.capture_user_state()
        work, state = self.init_review()
        self.assertEqual(self.capture_user_state(), before)
        self.assertEqual(state["mode"], "diff")
        self.assertEqual(state["base"], self.base)
        self.assertEqual(state["base_ref"], "origin/HEAD")
        self.assertTrue(str(work).startswith(str(self.repo / ".git" / "hey-review-my-code")))
        files = {entry["path"]: entry for entry in state["files"]}
        self.assertEqual(set(files), {"src/app.py", "README.md", "src/new mod.py", "src/extra file.py",
                                      "src/old name.py"})
        self.assertEqual(files["src/app.py"]["class"], "source")
        self.assertEqual(files["README.md"]["class"], "docs")
        self.assertEqual((files["src/old name.py"]["added"], files["src/old name.py"]["deleted"]), (0, 1))
        self.assertEqual(files["src/extra file.py"]["added"], 1)

    def test_default_base_falls_back_without_origin_head(self):
        self.git(self.repo, "remote", "set-head", "origin", "--delete")
        _work, state = self.init_review()
        self.assertEqual((state["base_ref"], state["base"]), ("origin/main", self.base))

    def test_base_option_uses_merge_base(self):
        _work, state = self.init_review("--base", "main")
        self.assertEqual((state["base_ref"], state["base"]), ("main", self.base))

    def test_file_classes(self):
        self.write("tests/helpers.py", "X = 1\n")
        self.write("web/button.spec.ts", "it()\n")
        self.write("Assets/PlayerTests.cs", "class PlayerTests {}\n")
        self.write("package-lock.json", "{}\n")
        self.write("Assets/Player.cs.meta", "guid: 1\n")
        self.write("config/settings.yaml", "a: 1\n")
        self.write("icon.png", "\0binary")
        self.write("src/latest.py", "X = 1\n")
        _work, state = self.init_review()
        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        self.assertEqual(classes["tests/helpers.py"], "test")
        self.assertEqual(classes["web/button.spec.ts"], "test")
        self.assertEqual(classes["Assets/PlayerTests.cs"], "test")
        self.assertEqual(classes["package-lock.json"], "generated")
        self.assertEqual(classes["Assets/Player.cs.meta"], "generated")
        self.assertEqual(classes["config/settings.yaml"], "data")
        self.assertEqual(classes["icon.png"], "data")
        self.assertEqual(classes["src/latest.py"], "source")

    def test_tree_key_follows_working_state(self):
        before = self.capture_user_state()
        first = self.review("tree-key").strip()
        self.assertEqual(self.review("tree-key").strip(), first)
        self.write("debug.log", "still ignored\n")
        self.assertEqual(self.review("tree-key").strip(), first)
        self.write("src/extra file.py", "EXTRA = 2\n")
        self.assertNotEqual(self.review("tree-key").strip(), first)
        self.assertEqual(self.capture_user_state()[1], before[1])

    def test_worktree_matches_working_state(self):
        self.init_review()
        output = self.review("worktree", "create")
        worktree = Path(output.split("worktree: ", 1)[1].strip())
        self.assertTrue(str(worktree).startswith(str(self.top / "tmp")))
        self.assertEqual((worktree / "src/extra file.py").read_text(), "EXTRA = 1\n")
        self.assertEqual((worktree / "README.md").read_text(), "# App\n\nUsage.\n")
        self.assertTrue((worktree / "src/new mod.py").is_file())
        self.assertFalse((worktree / "src/old name.py").exists())
        self.assertFalse((worktree / "debug.log").exists())
        self.assertIn("(exists)", self.review("worktree", "create"))

        self.write("src/app.py", "broken\n", folder=worktree)
        self.write("probe output.txt", "scratch\n", folder=worktree)
        self.review("worktree", "reset")
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((worktree / "probe output.txt").exists())

        self.review("worktree", "remove")
        self.assertFalse(worktree.exists())
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)

    def test_linked_helper_stays_out_of_patches_and_survives_reset(self):
        self.write(".gitignore", "*.log\nnode_modules/\n")
        self.write("node_modules/lib/index.js", "module.exports = 1;\n")
        work, _state = self.init_review()
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.review("worktree", "link", "node_modules", "missing", expect=2)
        self.assertIn("left out of patches: node_modules", self.review("worktree", "link", "node_modules"))
        self.assertTrue((worktree / "node_modules").is_symlink())
        self.review("worktree", "link", "../outside", expect=2)

        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        output = self.review("patch", "save", "B1")
        self.assertNotIn("node_modules", output)
        self.assertNotIn("node_modules", (work / "fixes" / "B1.patch").read_text())
        self.assertEqual((worktree / "node_modules/lib/index.js").read_text(), "module.exports = 1;\n")

        self.review("worktree", "remove")
        self.assertEqual((self.repo / "node_modules/lib/index.js").read_text(), "module.exports = 1;\n")

    def test_patch_save_resets_worktree_and_apply_changes_user_tree(self):
        work, _state = self.init_review()
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.write("src/fix helper.py", "HELP = 1\n", folder=worktree)
        output = self.review("patch", "save", "B1")
        self.assertIn("src/app.py", output)
        self.assertIn("src/fix helper.py", output)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((worktree / "src/fix helper.py").exists())

        staged_before = self.capture_user_state()[1]
        self.assertIn("applied: B1", self.review("apply", "B1"))
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")
        self.assertEqual((self.repo / "src/fix helper.py").read_text(), "HELP = 1\n")
        self.assertEqual((self.repo / "README.md").read_text(), "# App\n\nUsage.\n")
        self.assertEqual(self.capture_user_state()[1], staged_before)
        self.assertEqual(json.loads((work / "state.json").read_text())["applied"], ["B1"])
        self.review("worktree", "remove")

    def test_apply_keeps_finding_order_and_reports_failures(self):
        self.init_review()
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/new mod.py", "RENAMED = 1\n", folder=worktree)
        self.review("patch", "save", "N1")
        self.write("src/app.py", "def run():\n    return 4\n", folder=worktree)
        self.review("patch", "save", "B10")
        self.write("README.md", "# App\n\nUsage.\nMore.\n", folder=worktree)
        self.review("patch", "save", "T1")
        self.write("src/extra file.py", "EXTRA = 3\n", folder=worktree)
        self.review("patch", "save", "B2")
        self.review("worktree", "remove")

        self.write("src/app.py", "def run():\n    return 99\n")
        output = self.review("apply", "all", expect=1)
        self.assertIn("applied: T1 B2 N1", output)
        self.assertIn("failed: B10:", output)
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 99\n")
        self.assertEqual((self.repo / "src/new mod.py").read_text(), "RENAMED = 1\n")
        self.assertEqual((self.repo / "src/extra file.py").read_text(), "EXTRA = 3\n")

    def test_bad_finding_id_is_rejected(self):
        self.init_review()
        result = subprocess.run([sys.executable, str(SCRIPT), "apply", "Z1"], cwd=self.repo, capture_output=True,
                                text=True, env=self.env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("bad finding id Z1", result.stderr)

    def test_merge_request_mode_reviews_pushed_head_only(self):
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        _work, state = self.init_review("--mr", "7")
        self.assertEqual(state["mode"], "mr")
        self.assertEqual(state["head"], self.feature_head)
        self.assertEqual(state["base"], self.base)
        self.assertEqual([entry["path"] for entry in state["files"]], ["src/app.py"])
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.assertFalse((worktree / "src/extra file.py").exists())
        self.review("worktree", "remove")

    def test_whole_mode_lists_tracked_and_untracked_files(self):
        _work, state = self.init_review("--whole")
        paths = {entry["path"] for entry in state["files"]}
        self.assertIn("src/extra file.py", paths)
        self.assertIn("tests/test_app.py", paths)
        self.assertNotIn("debug.log", paths)
        self.assertNotIn("src/old name.py", paths)

    def test_reading_size_counts_whole_files_in_whole_mode(self):
        self.write("src/big.py", "x = 1\n" * 1000)
        self.write("config/settings.yaml", "a: 1\n")
        output = self.review("init", "--whole")
        state = json.loads((Path(output.splitlines()[0].removeprefix("work dir: ")) / "state.json").read_text())
        tokens = {entry["path"]: entry["tokens"] for entry in state["files"]}
        self.assertEqual(tokens["src/big.py"], 6000 // 4)
        self.assertIsNone(tokens["config/settings.yaml"])
        self.assertIn("~1.5k  src/big.py", output)
        self.assertIn("sessions at 80.0k each: 1", output)

    def test_reading_size_takes_whole_changed_function_in_diff_mode(self):
        body = "".join(f"    value_{index} = {index}\n" for index in range(200))
        self.write("src/long.py", f"def first():\n{body}    return 1\n\n\ndef second():\n{body}    return 2\n")
        self.commit("add long")
        self.write("src/long.py", f"def first():\n{body}    return 1\n\n\ndef second():\n{body}    return 10\n")
        _work, state = self.init_review("--path", "src/long.py", "--base", "HEAD")
        tokens = {entry["path"]: entry["tokens"] for entry in state["files"]}
        self.assertGreater(tokens["src/long.py"], len(body) // 4)
        self.assertLess(tokens["src/long.py"], len(body) * 2 // 4)

    def test_status_plans_sessions_from_groups(self):
        work, state = self.init_review("--whole")
        files = state["files"]
        for entry, tokens in zip(files, [50_000, 40_000, 30_000, 70_000]):
            entry["tokens"] = tokens
        (work / "state.json").write_text(json.dumps(state))
        groups = [{"name": f"part {entry['path']}", "files": [entry["path"]]} for entry in files[:4]]
        (work / "review.json").write_text(json.dumps({"groups": groups}))
        self.review("mark", "group-1")
        status = self.review("status")
        self.assertIn("groups: 1 of 4 done; sessions planned: 3", status)
        self.assertIn("group-1 ~50.0k session 1 done", status)
        self.assertIn("group-3 ~30.0k session 2  ", status)
        self.assertIn(f"next: group-2 part {files[1]['path']} (session 2 of 3)", status)

    def test_status_gives_oversized_first_group_session_one(self):
        work, state = self.init_review("--whole")
        files = state["files"][:2]
        for entry, tokens in zip(files, [90_000, 10_000]):
            entry["tokens"] = tokens
        (work / "state.json").write_text(json.dumps(state))
        groups = [{"name": f"part {entry['path']}", "files": [entry["path"]]} for entry in files]
        (work / "review.json").write_text(json.dumps({"groups": groups}))
        status = self.review("status")
        self.assertIn("sessions planned: 2", status)
        self.assertIn("group-1 ~90.0k session 1  ", status)

    def test_mark_triage_refuses_until_groups_cover_source_and_test_files(self):
        work, state = self.init_review("--whole")
        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        self.assertEqual(classes["tests/test_app.py"], "test")
        self.assertEqual(classes["README.md"], "docs")
        self.assertIn("record the triage in review.json", self.read_review_error("mark", "triage"))

        review_path = work / "review.json"
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "src/missing.py"]}]
        excluded = {"src/extra file.py": " ", "src/new mod.py": "generated stub"}
        review_path.write_text(json.dumps({"groups": groups, "excluded": excluded}))
        error = self.read_review_error("mark", "triage")
        self.assertIn("both in a group and excluded (1):\n  src/new mod.py", error)
        self.assertIn("source and test files in no group and not excluded (2):\n  .gitignore\n  tests/test_app.py",
                      error)
        self.assertIn("excluded without a reason (1):\n  src/extra file.py", error)
        self.assertIn("not under review (1):\n  src/missing.py", error)
        self.assertNotIn("README.md", error)
        self.assertNotIn("triage", load_steps(work))

        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        review_path.write_text(json.dumps({"groups": groups, "excluded": excluded}))
        output = self.review("mark", "triage")
        self.assertIn("files read: 3 of 5 source and test; excluded: 2", output)
        self.assertIn("triage", load_steps(work))
        self.assertIn("files read: 3 of 5 source and test; excluded: 2", self.review("status"))

    def test_path_outside_git(self):
        folder = self.top / "plain folder"
        self.write("code dir/a.py", "A = 1\nB = 2\n", folder=folder)
        self.write("code dir/node_modules/skip.js", "x\n", folder=folder)
        self.write("code dir/tests/.pytest_cache/CACHEDIR.TAG", "Signature: 8a477f597d28d172789f06886806bc55\n",
                   folder=folder)
        self.write("code dir/tests/.pytest_cache/v/cache/nodeids", "[]\n", folder=folder)
        work, state = self.init_review("--path", "code dir", cwd=folder)
        self.assertEqual(state["root_kind"], "folder")
        self.assertTrue(str(work).startswith(str(self.top / "home" / ".cache" / "hey-review-my-code")))
        self.assertEqual([(entry["path"], entry["added"]) for entry in state["files"]], [("code dir/a.py", 2)])
        self.assertIn("mode: whole", self.review("status", cwd=folder))

    def test_status_and_check_reuse(self):
        work, _state = self.init_review()
        self.review("mark", "baseline")
        self.review("artifact", "slug-1", "v1")
        self.review("check", "record", "make test", "3 passed")
        review = {"sections": {
            "bugs": {"findings": [{"id": "B1", "severity": "blocker"},
                                  {"id": "B2", "severity": "nit", "status": "fixed"}]},
        }}
        (work / "review.json").write_text(json.dumps(review))
        status = self.review("status")
        self.assertIn("steps done: baseline", status)
        self.assertIn("findings: 2 (fixed 1, open 1; blocker 1, nit 1)", status)
        self.assertIn("artifact: slug-1 version v1", status)
        self.assertIn("code since init: unchanged", status)
        self.assertIn("make test  ->  3 passed", self.review("check", "list"))

        self.write("src/extra file.py", "EXTRA = 5\n")
        self.assertIn("no recorded checks", self.review("check", "list"))
        self.assertIn("code since init: changed", self.review("status"))

    def test_status_first_line_names_review_state(self):
        self.assertEqual(self.review("status"), "state: none\n")
        work, _state = self.init_review()
        self.assertTrue(self.review("status").startswith("state: in-progress\n"))
        finding = {"id": "B1", "severity": "blocker"}
        (work / "review.json").write_text(json.dumps({"sections": {"bugs": {"findings": [finding]}}}))
        self.review("mark", "report")
        self.assertTrue(self.review("status").startswith("state: findings-open\n"))
        finding["status"] = "fixed"
        (work / "review.json").write_text(json.dumps({"sections": {"bugs": {"findings": [finding]}}}))
        self.assertTrue(self.review("status").startswith("state: fixed\n"))

    def test_mutate_records_results_and_restores_each_file(self):
        work, _state = self.init_review()
        worktree = Path(self.review("worktree", "create").strip().removeprefix("worktree: "))
        original = (worktree / "src/app.py").read_text()
        check = f'"{sys.executable}" -c "exec(open(\'src/app.py\').read()); raise SystemExit(run() != 2)"'
        sleep = f'"{sys.executable}" -c "exec(open(\'src/app.py\').read()); import time; time.sleep(30 * (run() == 3))"'
        broken = f'"{sys.executable}" -c "raise SystemExit(1)"'
        entry = {"group": "app", "path": "src/app.py", "command": check}
        spec = [
            dict(entry, find="return 2", replace="return 3", note="returns 3"),
            dict(entry, find="def run():", replace="def run():  ", note="adds spaces"),
            dict(entry, find="return 9", replace="return 3", note="missing text"),
            dict(entry, find="r", replace="x", note="repeated text"),
            dict(entry, find="return 2", replace="return 3", note="hangs", command=sleep),
            dict(entry, path="../outside.py", find="x", replace="y", note="outside"),
            dict(entry, find="return 2", replace="return 3", note="fails unmutated", command=broken),
        ]
        spec_path = work / "scratch" / "spec.json"
        spec_path.parent.mkdir()
        spec_path.write_text(json.dumps(spec))

        started = time.monotonic()
        output = self.review("mutate", str(spec_path), "--timeout", "2")
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((worktree / "src/app.py").read_text(), original)
        results = json.loads((work / "mutations.json").read_text())
        self.assertEqual([result["result"] for result in results], [
            "caught", "survived", "Not run: find text occurs 0 times in src/app.py",
            "Not run: find text occurs 3 times in src/app.py", "Not run: timed out after 2 seconds",
            "Not run: mutation ../outside.py: give a path inside the repo, relative to its top folder",
            "Not run: command fails without a mutation (log 7-unmutated.log)",
        ])
        self.assertEqual(results[0], {"group": "app", "change": "src/app.py:2 returns 3", "command": check,
                                      "result": "caught"})
        self.assertEqual(results[1]["change"], "src/app.py:1 adds spaces")
        self.assertEqual(results[2]["change"], "src/app.py missing text")
        self.assertIn("caught    src/app.py:2 returns 3  [app; log 1.log]", output)

        spec_path.write_text(json.dumps(spec[:1]))
        self.review("mutate", str(spec_path))
        self.assertEqual(len(json.loads((work / "mutations.json").read_text())), 8)

    def test_mutate_refuses_bad_spec_and_missing_worktree(self):
        work, _state = self.init_review()
        spec_path = work / "spec.json"
        spec_path.write_text(json.dumps([{"group": "app", "path": "src/app.py"}]))
        self.assertIn("no worktree", self.read_review_error("mutate", str(spec_path)))
        self.review("worktree", "create")
        error = self.read_review_error("mutate", str(spec_path))
        self.assertIn("entry 0: missing text for find, replace, command, note", error)

    def test_check_record_from_log_refuses_older_log(self):
        self.init_review()
        log = self.top / "round log.txt"
        log.write_text("build ok\n")
        now = time.time()
        os.utime(log, (now + 60, now + 60))
        self.review("check", "record", "npm run build", "ok", "--log", str(log))
        self.assertIn(f"npm run build  ->  ok  (from {log.resolve()})", self.review("check", "list"))

        os.utime(self.repo / "src/extra file.py", (now + 120, now + 120))
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "check", "record", "npm test", "ok", "--log", str(log)],
            cwd=self.repo, capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("1 file(s) changed after the log: src/extra file.py", result.stderr)

    def test_folder_review_keys_checks_by_content(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)
        self.init_review(cwd=folder)
        self.review("check", "record", "pytest", "1 passed", cwd=folder)
        self.assertIn("pytest  ->  1 passed", self.review("check", "list", cwd=folder))
        self.assertIn("code since init: unchanged", self.review("status", cwd=folder))

        self.write("a.py", "A = 2\n", folder=folder)
        self.assertIn("no recorded checks", self.review("check", "list", cwd=folder))
        self.assertIn("code since init: changed", self.review("status", cwd=folder))

    def group_all_source_files(self, work, state):
        files = [entry["path"] for entry in state["files"] if entry["class"] == "source"]
        (work / "review.json").write_text(json.dumps({"groups": [{"name": "all", "files": files}]}))

    def read_test_map(self, work):
        test_map = json.loads((work / "state.json").read_text())["test_map"]
        return {entry["path"]: entry for entry in test_map["files"]}

    def test_test_map_links_sources_by_import_file_name_and_test_name(self):
        self.write("src/cart.py", "TOTAL = 0\n")
        self.write("tests/test_cart.py", "def test_total_starts_at_zero():\n    pass\n")
        self.write("scripts/build-site.sh", "echo build\n")
        self.write("tests/test_build.py", 'SCRIPT = ROOT / "build-site.sh"\n')
        self.write("src/until.py", "LIMIT = 3\n")
        self.write("tests/test_app.py", "from app import run  # noqa\n# run until the queue is empty\n")
        self.write("tests/fixtures/sample.py", "import until\n")
        self.write("tests/test_generated.py", "import until\n")
        self.write(".gitattributes", "tests/test_generated.py linguist-generated\n")
        self.write("src/page.html", "<p>page</p>\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        output = self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/app.py"]["tests"], [{"path": "tests/test_app.py", "signals": ["import", "name"]}])
        self.assertEqual(entries["src/cart.py"]["tests"], [{"path": "tests/test_cart.py", "signals": ["name"]}])
        self.assertEqual(entries["scripts/build-site.sh"]["tests"], [{"path": "tests/test_build.py", "signals": ["path"]}])
        self.assertEqual(entries["src/until.py"]["tests"], [])
        statuses = {path: entry["status"] for path, entry in entries.items()}
        self.assertEqual(statuses["src/app.py"], "referenced")
        self.assertEqual(statuses["src/until.py"], "unreferenced")
        self.assertEqual(statuses["src/page.html"], "no-test-kind")
        self.assertEqual(statuses[".gitignore"], "no-test-kind")
        self.assertIn("  unreferenced src/until.py\n", output)
        self.assertIn("  referenced   src/app.py  <- tests/test_app.py (import+name)\n", output)

    def test_test_map_reads_lcov_and_cobertura_coverage(self):
        self.write("src/until.py", "LIMIT = 3\n")
        lcov = self.top / "lcov.info"
        lcov.write_text(f"SF:{self.repo / 'src/until.py'}\nDA:1,2\nend_of_record\n"
                        "SF:src/new mod.py\nDA:1,0\nend_of_record\n")
        cobertura = self.top / "coverage.xml"
        cobertura.write_text(
            f'<?xml version="1.0"?>\n<coverage><sources><source>{self.repo / "src"}</source></sources><packages>'
            '<package><classes><class filename="extra file.py"><lines><line number="1" hits="0"/></lines></class>'
            "</classes></package></packages></coverage>\n"
        )
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map", "--coverage", str(lcov), str(cobertura))

        entries = self.read_test_map(work)
        self.assertEqual((entries["src/until.py"]["covered"], entries["src/until.py"]["status"]), (True, "referenced"))
        self.assertEqual((entries["src/new mod.py"]["covered"], entries["src/new mod.py"]["status"]),
                         (False, "unreferenced"))
        self.assertEqual(entries["src/extra file.py"]["covered"], False)
        self.assertIsNone(entries["src/app.py"]["covered"])

    def test_test_map_in_merge_request_mode_reads_tests_of_the_pushed_head(self):
        self.write("tests/test_local.py", "import app\n")
        self.write("tests/test_app.py", "def test_nothing():\n    pass\n")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        work, state = self.init_review("--mr", "7")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/app.py"]["tests"], [{"path": "tests/test_app.py", "signals": ["import", "name"]}])

    def test_test_map_refuses_without_groups_or_bad_coverage(self):
        work, state = self.init_review("--whole")
        self.assertIn("record the reading groups in review.json", self.read_review_error("test-map"))
        self.group_all_source_files(work, state)
        broken = self.top / "coverage.xml"
        broken.write_text("<coverage><unclosed></coverage>")
        self.assertIn("is not valid Cobertura XML", self.read_review_error("test-map", "--coverage", str(broken)))

    def test_new_names_lists_added_identifiers_missing_from_base_tree(self):
        self.write(
            "src/app.py",
            "def run():\n    return compute_größe(OLD, 0xFF)\n\n\ndef compute_größe(value, limit):\n    return value\n",
        )
        self.write("README.md", "# App\n\nUsage with documented_word.\n")
        self.init_review()

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 5 of 8 names on added lines",
            "  compute_größe  src/app.py:2 (+1 more)",
            "  value  src/app.py:5 (+1 more)",
            "  limit  src/app.py:5",
            "  EXTRA  src/extra file.py:1",
            "  NEW  src/new mod.py:1",
        ])

    def test_new_names_in_merge_request_mode_reads_pushed_head_only(self):
        self.write("src/app.py", "def run():\n    return pushed_total\n")
        self.git(self.repo, "commit", "--quiet", "-m", "pushed change", "--", "src/app.py")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("src/app.py", "def run():\n    return local_total\n")
        self.init_review("--mr", "7")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 1 of 2 names on added lines",
            "  pushed_total  src/app.py:2",
        ])

    def test_new_names_refuses_whole_review(self):
        self.init_review("--whole")
        self.assertIn("a whole review has no base", self.read_review_error("new-names"))


if __name__ == "__main__":
    unittest.main()
