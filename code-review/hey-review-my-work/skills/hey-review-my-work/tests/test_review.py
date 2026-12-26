import base64
import contextlib
import datetime
import hashlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "review.py"
sys.path.insert(0, str(SCRIPT.parent))
import review  # noqa: E402
from review import BYTES_PER_TOKEN, SESSION_READ_TOKENS  # noqa: E402


def load_steps(work):
    return json.loads((work / "state.json").read_text())["steps"]


# The areas that must judge every group of a review that reads only code, only other work, or both lenses.
CODE_AREAS = ["task", "correctness", "design", "simplicity", "conventions", "comments", "naming"]
WORK_AREAS = ["task", "robustness", "evidence", "fit", "simplicity", "clarity"]
BOTH_LENS_AREAS = ["task", "correctness", "robustness", "evidence", "fit", "design", "simplicity", "conventions",
                   "clarity", "comments", "naming"]
CODE_PROFILE = {"kinds": ["fix"], "emergency": False, "stage": "unreleased", "field": "brownfield",
                "greenfieldPaths": []}
# The triage record parts besides groups and exclusions that mark triage needs: the task, the areas and profile
# and, as the test repository's README has the work lens, the fields.
TRIAGE_PARTS = {"task": "Return 2 from run.", "areas": BOTH_LENS_AREAS, "profile": CODE_PROFILE, "fields": []}
# The triage's confirmation of the class init guesses for the .gitignore of ReviewScriptTest's repository.
GITIGNORE_CONFIRMED = {"glob": "**/.gitignore", "class": "config", "reason": "ignore list"}


def judge_by_all(files, areas=WORK_AREAS):
    """Returns a group's "judged" record in which each of the areas judged all these files."""
    return {area: files for area in areas}
# The counts mark group-N needs after the step: candidates noted and proofs run.
GROUP_COUNTS = ("--candidates", "0", "--proofs", "0")


def write_steps(work, steps):
    """Records steps as done in the review's state, as a test's arrangement."""
    state_path = work / "state.json"
    state = json.loads(state_path.read_text())
    state["steps"] = steps
    state_path.write_text(json.dumps(state))


class ScriptTestCase(unittest.TestCase):
    """Runs review.py in a temporary home, with its own git configuration and temporary folder, in a folder whose
    path holds spaces; subclasses name the folder by TEMP_PREFIX."""

    TEMP_PREFIX = "review test "

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=self.TEMP_PREFIX)
        self.addCleanup(self.temp.cleanup)
        top = Path(self.temp.name)
        (top / "tmp").mkdir()
        config = top / "gitconfig"
        config.write_text("[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n")
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        # Tests run inside a Claude Code session would otherwise read its transcript and make its process the holder
        # of every review they start.
        self.env.pop("CLAUDE_CODE_SESSION_ID", None)
        self.env.pop("CLAUDE_PID", None)
        self.env.pop("CLAUDE_CONFIG_DIR", None)
        self.env.update(
            GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(top),
            GIT_AUTHOR_NAME="Tester", GIT_AUTHOR_EMAIL="tester@example.com",
            GIT_COMMITTER_NAME="Tester", GIT_COMMITTER_EMAIL="tester@example.com",
            TMPDIR=str(top / "tmp"), TEMP=str(top / "tmp"), TMP=str(top / "tmp"),
            HOME=str(top / "home"), USERPROFILE=str(top / "home"), PYTHONDONTWRITEBYTECODE="1",
        )
        self.top = top

    def git(self, folder, *args):
        result = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()


class ReviewScriptTest(ScriptTestCase):
    """Runs review.py against a temporary repo whose path holds spaces."""

    def setUp(self):
        super().setUp()
        top = self.top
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

    def write(self, relative, content, folder=None):
        path = (folder or self.repo) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def commit(self, message):
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", message)

    def review(self, *args, cwd=None, expect=0, input_text=None, env=None):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo, capture_output=True, text=True,
            env=env or self.env, input=input_text,
        )
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)
        return result.stdout

    def read_review_error(self, *args, cwd=None, env=None):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo, capture_output=True, text=True,
            env=env or self.env,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        return result.stderr

    def init_review(self, *args, cwd=None, env=None):
        output = self.review("init", *args, cwd=cwd, env=env)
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
        self.assertTrue(str(work).startswith(str(self.repo / ".git" / "hey-review-my-work")))
        files = {entry["path"]: entry for entry in state["files"]}
        self.assertEqual(set(files), {"src/app.py", "README.md", "src/new mod.py", "src/extra file.py",
                                      "src/old name.py"})
        self.assertEqual((files["src/app.py"]["class"], files["src/app.py"]["lens"]), ("source", "code"))
        self.assertEqual((files["README.md"]["class"], files["README.md"]["lens"]), ("prose", "work"))
        self.assertEqual((files["src/old name.py"]["added"], files["src/old name.py"]["deleted"]), (0, 1))
        self.assertEqual(files["src/extra file.py"]["added"], 1)

    def test_init_sees_same_size_edit_whose_timestamp_equals_the_index_timestamp(self):
        racy_path = self.repo / "src/racy.py"
        recorded_ns = 1_700_000_000 * 10**9
        self.git(self.repo, "config", "core.trustctime", "false")
        self.write("src/racy.py", "VALUE = 4\n")
        os.utime(racy_path, ns=(recorded_ns, recorded_ns))
        self.commit("racy fixture")
        self.write("src/racy.py", "VALUE = 5\n")
        os.utime(racy_path, ns=(recorded_ns, recorded_ns))
        os.utime(self.repo / ".git/index", ns=(recorded_ns, recorded_ns))

        _work, state = self.init_review("--base", "HEAD", "--path", "src/racy.py")

        self.assertEqual([(entry["path"], entry["added"], entry["deleted"]) for entry in state["files"]],
                         [("src/racy.py", 1, 1)])

    def test_default_base_falls_back_without_origin_head(self):
        self.git(self.repo, "remote", "set-head", "origin", "--delete")
        _work, state = self.init_review()
        self.assertEqual((state["base_ref"], state["base"]), ("origin/main", self.base))

    def test_base_option_uses_merge_base(self):
        _work, state = self.init_review("--base", "main")
        self.assertEqual((state["base_ref"], state["base"]), ("main", self.base))

    def test_since_option_with_commit_reviews_from_that_commit_not_the_merge_base(self):
        main_head = self.git(self.repo, "rev-parse", "main")

        _work, state = self.init_review("--since", "main")

        self.assertEqual((state["base_ref"], state["base"]), ("main", main_head))
        files = {entry["path"]: (entry["added"], entry["deleted"]) for entry in state["files"]}
        self.assertEqual(files["main-only.txt"], (0, 1))

    def test_since_option_with_tree_reviews_only_changes_after_that_working_state(self):
        recorded_tree = self.review("tree-key").strip()
        self.write("src/app.py", "def run():\n    return 3\n")
        before = self.capture_user_state()

        _work, state = self.init_review("--since", recorded_tree)

        self.assertEqual(self.capture_user_state(), before)
        self.assertEqual(state["base_ref"], recorded_tree)
        self.assertEqual(self.git(self.repo, "rev-parse", f"{state['base']}^{{tree}}"), recorded_tree)
        self.assertEqual(self.git(self.repo, "rev-parse", f"{state['base']}^"), self.feature_head)
        self.assertEqual([(entry["path"], entry["added"], entry["deleted"]) for entry in state["files"]],
                         [("src/app.py", 1, 1)])

    def test_since_option_with_path_reviews_only_that_path_since_the_tree(self):
        recorded_tree = self.review("tree-key").strip()
        self.write("src/app.py", "def run():\n    return 3\n")
        self.write("src/other.py", "OTHER = 1\n")

        _work, state = self.init_review("--since", recorded_tree, "--path", "src/app.py")

        self.assertEqual((state["mode"], state["base_ref"]), ("diff", recorded_tree))
        self.assertEqual([(entry["path"], entry["added"], entry["deleted"]) for entry in state["files"]],
                         [("src/app.py", 1, 1)])

    def test_since_option_with_tree_gives_base_worktree_that_tree(self):
        recorded_tree = self.review("tree-key").strip()
        self.write("src/app.py", "def run():\n    return 3\n")
        self.init_review("--since", recorded_tree)

        base = self.read_worktree_paths(self.review("worktree", "create", "--base"))["base worktree"]

        self.assertEqual((base / "src/extra file.py").read_text(), "EXTRA = 1\n")
        self.assertEqual((base / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.review("worktree", "remove")

    def test_since_option_with_unknown_id_stops_without_work_folder(self):
        error = self.read_review_error("init", "--since", "0123456789abcdef0123456789abcdef01234567")

        self.assertIn("unknown commit or tree for --since: 0123456789abcdef0123456789abcdef01234567", error)
        self.assertNotIn("work dir", error)

    def test_since_option_refused_together_with_base(self):
        error = self.read_review_error("init", "--since", "main", "--base", "main")

        self.assertIn("argument --base: not allowed with argument --since", error)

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

    def test_since_option_refused_outside_git(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)

        error = self.read_review_error("init", "--since", "main", cwd=folder)

        self.assertIn("--base, --since and --mr need a git repository", error)

    def test_file_classes(self):
        self.write("tests/helpers.py", "X = 1\n")
        self.write("web/button.spec.ts", "it()\n")
        self.write("Assets/PlayerTests.cs", "class PlayerTests {}\n")
        self.write("package-lock.json", "{}\n")
        self.write("Assets/Player.cs.meta", "guid: 1\n")
        self.write("config/settings.yaml", "a: 1\n")
        self.write("config/README.md", "# Settings\n")
        self.write("app/config/routes.py", "ROUTES = []\n")
        self.write("icon.png", "\0binary")
        self.write("tests/snapshots/menu.png", "\0binary")
        self.write("tests/fixtures/blob.bin", "\0binary")
        self.write("art/brush.psd", "\0binary")
        self.write("src/latest.py", "X = 1\n")
        self.write("package.json", "{}\n")
        self.write("web/tsconfig.base.json", "{}\n")
        self.write("Dockerfile", "FROM scratch\n")
        self.write("Assets/Game.asmdef", "{}\n")
        self.write(".github/workflows/ci.yml", "on: push\n")
        self.write("Server/appsettings.Development.json", "{}\n")
        self.write("docs/guide.md", "# Guide\n")
        self.write("data/level 1.json", "{}\n")
        _work, state = self.init_review()
        classes = {entry["path"]: (entry["class"], entry["lens"]) for entry in state["files"]}
        self.assertEqual(classes["tests/helpers.py"], ("test", "code"))
        self.assertEqual(classes["web/button.spec.ts"], ("test", "code"))
        self.assertEqual(classes["Assets/PlayerTests.cs"], ("test", "code"))
        self.assertEqual(classes["tests/snapshots/menu.png"], ("test", "code"))
        self.assertEqual(classes["tests/fixtures/blob.bin"], ("binary", None))
        self.assertEqual(classes["package-lock.json"], ("generated", None))
        self.assertEqual(classes["Assets/Player.cs.meta"], ("generated", None))
        self.assertEqual(classes["config/settings.yaml"], ("config", "code"))
        self.assertEqual(classes["config/README.md"], ("prose", "work"))
        self.assertEqual(classes["app/config/routes.py"], ("source", "code"))
        self.assertEqual(classes["package.json"], ("config", "code"))
        self.assertEqual(classes["web/tsconfig.base.json"], ("config", "code"))
        self.assertEqual(classes["Dockerfile"], ("config", "code"))
        self.assertEqual(classes["Assets/Game.asmdef"], ("config", "code"))
        self.assertEqual(classes[".github/workflows/ci.yml"], ("config", "code"))
        self.assertEqual(classes["Server/appsettings.Development.json"], ("config", "code"))
        self.assertEqual(classes["icon.png"], ("image", "work"))
        self.assertEqual(classes["art/brush.psd"], ("binary", None))
        self.assertEqual(classes["docs/guide.md"], ("prose", "work"))
        self.assertEqual(classes["data/level 1.json"], ("data", "work"))
        self.assertEqual(classes["src/latest.py"], ("source", "code"))

    def test_unity_text_assets_are_data_not_source(self):
        paths = ["Assets/Intro.playable", "Assets/Day.lighting", "Assets/Water.shadergraph",
                 "Assets/Grass.terrainlayer", "Assets/Run.overridecontroller", "Assets/Map.rendertexture"]
        for path in paths:
            self.write(path, "%YAML 1.1\nm_Name: Intro\n")
        _work, state = self.init_review()
        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(classes.get(path), "data")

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
        self.assertEqual(worktree.parent, self.top / "home/.cache/hey-review-my-work/worktrees")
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

    def read_worktree_paths(self, output):
        paths = {}
        for line in output.splitlines():
            label, path = line.split(": ", 1)
            paths[label] = Path(path.removesuffix(" (exists)"))
        return paths

    def test_base_worktree_holds_base_commit_and_is_removed_with_snapshot(self):
        _work, state = self.init_review()
        paths = self.read_worktree_paths(self.review("worktree", "create", "--base"))
        snapshot, base = paths["worktree"], paths["base worktree"]
        for relative in ("src/app.py", "src/old name.py", "README.md"):
            expected = self.git(self.repo, "show", f"{self.base}:{relative}") + "\n"
            self.assertEqual((base / relative).read_text(), expected)
        self.assertFalse((base / "src/extra file.py").exists())
        self.assertEqual((snapshot / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertEqual(self.git(base, "rev-parse", "HEAD"), state["base"])
        self.assertIn(f"base worktree: {base}", self.review("status"))
        self.assertEqual(self.read_worktree_paths(self.review("worktree", "create", "--base")), paths)

        self.assertEqual(self.review("worktree", "remove").strip(), "worktree removed, base worktree removed")
        self.assertFalse(snapshot.exists())
        self.assertFalse(base.exists())
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 1)

    def test_base_worktree_added_beside_existing_snapshot_in_merge_request_mode(self):
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.init_review("--mr", "7")
        snapshot = self.read_worktree_paths(self.review("worktree", "create"))["worktree"]
        paths = self.read_worktree_paths(self.review("worktree", "create", "--base"))
        self.assertEqual(paths["worktree"], snapshot)
        self.assertEqual((paths["base worktree"] / "src/app.py").read_text(), "def run():\n    return 1\n")
        self.review("worktree", "remove")
        self.assertFalse(paths["base worktree"].exists())

    def test_base_worktree_refused_for_whole_review_and_other_actions(self):
        self.init_review("--whole")
        self.assertIn("a whole review has no base", self.read_review_error("worktree", "create", "--base"))
        self.assertIn("--base goes with worktree create only", self.read_review_error("worktree", "reset", "--base"))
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

    def test_linked_helpers_reach_the_base_worktree_before_and_after_it_exists(self):
        self.write(".gitignore", "node_modules/\n.venv/\n")
        self.write("node_modules/lib/index.js", "module.exports = 1;\n")
        self.write(".venv/bin/tool", "run\n")
        self.init_review()
        self.review("worktree", "create")
        self.review("worktree", "link", "node_modules")
        base = self.read_worktree_paths(self.review("worktree", "create", "--base"))["base worktree"]
        self.assertTrue((base / "node_modules").is_symlink())
        self.assertIn("also in the base worktree", self.review("worktree", "link", ".venv"))
        self.assertEqual((base / ".venv/bin/tool").read_text(), "run\n")

        self.review("worktree", "remove")
        self.assertEqual((self.repo / "node_modules/lib/index.js").read_text(), "module.exports = 1;\n")
        self.assertEqual((self.repo / ".venv/bin/tool").read_text(), "run\n")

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

    def list_worktree_files(self, worktree):
        return sorted(path.relative_to(worktree).as_posix() for path in worktree.rglob("*")
                      if path.is_file() and ".git" not in path.relative_to(worktree).parts)

    def test_sparse_worktree_checks_out_the_review_files_and_the_paths_given(self):
        self.init_review("--path", "src/app.py")

        output = self.review("worktree", "create", "--sparse", ".gitignore")

        worktree = Path(output.splitlines()[0].removeprefix("worktree: "))
        self.assertEqual(output.splitlines()[1:], [
            "sparse: 2 paths checked out; worktree create --sparse <path> adds more",
            "git set extensions.worktreeConfig in the repository's .git/config, which keeps the sparse setting to "
            "the worktree; the checkout itself stays whole",
        ])
        self.assertEqual(self.list_worktree_files(worktree), [".gitignore", "src/app.py"])
        self.assertIn("README.md", self.list_worktree_files(self.repo))

    def test_sparse_worktree_adds_paths_when_created_again(self):
        self.init_review("--path", "src/app.py")
        worktree = Path(self.review("worktree", "create", "--sparse").splitlines()[0].removeprefix("worktree: "))

        self.review("worktree", "create", "--sparse", "README.md")

        self.assertEqual(self.list_worktree_files(worktree), ["README.md", "src/app.py"])

    def test_sparse_worktree_saves_a_fix_without_the_files_it_left_out(self):
        self.init_review("--path", "src/app.py")
        worktree = Path(self.review("worktree", "create", "--sparse").splitlines()[0].removeprefix("worktree: "))
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.write("src/fix helper.py", "HELP = 1\n", folder=worktree)

        output = self.review("patch", "save", "B1")

        self.assertEqual(output.splitlines()[0].split(": ", 1)[1], "src/app.py, src/fix helper.py")
        self.assertEqual(self.list_worktree_files(worktree), ["src/app.py"])
        self.review("apply", "B1")
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")
        self.assertEqual((self.repo / "src/fix helper.py").read_text(), "HELP = 1\n")
        self.assertEqual((self.repo / "README.md").read_text(), "# App\n\nUsage.\n")

    def test_worktree_create_refuses_sparse_paths_on_a_whole_checkout(self):
        self.init_review("--path", "src/app.py")
        self.create_worktree()

        error = self.read_review_error("worktree", "create", "--sparse", "README.md")

        self.assertIn("checks out the whole repository; run worktree remove, then worktree create --sparse", error)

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
        for finding_id in ("Z1", "LDXY1", "B", "b1"):
            with self.subTest(finding_id=finding_id):
                error = self.read_review_error("apply", finding_id)

                self.assertEqual(error, f"error: bad finding id {finding_id}; expected an area letter of "
                                        "TABREXPKFUDSVLQCN or a field's two or three letters, and a number\n")

    def test_patches_list_in_area_order_then_field_order(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"fields": ["level design", "economy"]}))
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        for finding_id in ["ZZ1", "EC1", "LD1", "Q1", "L1", "B1", "T2"]:
            self.write(f"src/fix_{finding_id.lower()}.py", "FIXED = True\n", folder=worktree)
            self.review("patch", "save", finding_id)
        self.review("worktree", "remove")

        status = self.review("status")

        self.assertIn("patches: T2, B1, L1, Q1, LD1, EC1, ZZ1; applied: none\n", status)

    def test_apply_takes_field_findings_in_the_order_of_the_fields(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"fields": ["level design", "economy"]}))
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/app.py", "def run():\n    return 10\n", folder=worktree)
        self.review("patch", "save", "EC1")
        self.write("README.md", "# App\n\nUsage.\nMore.\n", folder=worktree)
        self.review("patch", "save", "LD1")
        self.review("worktree", "remove")

        output = self.review("apply", "EC1", "LD1")

        self.assertEqual(output, "applied: LD1 EC1\n")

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
        self.write("package-lock.json", "{}\n")
        output = self.review("init", "--whole")
        state = json.loads((Path(output.splitlines()[0].removeprefix("work dir: ")) / "state.json").read_text())
        tokens = {entry["path"]: entry["tokens"] for entry in state["files"]}
        self.assertEqual(tokens["src/big.py"], 6000 // 4)
        self.assertIsNone(tokens["package-lock.json"])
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

    def test_reading_size_counts_a_new_document_once(self):
        text = "# Guide\n\n" + "Step one.\n" * 40
        self.write("docs/guide.md", text)

        _work, state = self.init_review("--base", "HEAD", "--path", "docs/guide.md")

        # The reading unit is the whole file without its last newline; the change deletes nothing.
        self.assertEqual([entry["tokens"] for entry in state["files"]], [-(-(len(text) - 1) // 4)])

    def test_reading_size_of_a_changed_line_is_its_section_and_the_deleted_line(self):
        self.write("docs/design.md", "# Design\n\nIntro.\n\n## Waves\n\nForty units.\n\n## Boss\n\nBig.\n")
        self.commit("design")
        self.write("docs/design.md", "# Design\n\nIntro.\n\n## Waves\n\nForty-six units.\n\n## Boss\n\nBig.\n")

        _work, state = self.init_review("--base", "HEAD", "--path", "docs/design.md")

        section = "## Waves\n\nForty-six units.\n"
        deleted = "-Forty units."
        self.assertEqual([(entry["units"], entry["tokens"]) for entry in state["files"]],
                         [([[5, 8]], -(-(len(section) + len(deleted)) // 4))])

    def test_status_keeps_a_done_group_in_the_session_that_marked_it(self):
        work = self.write_two_group_review(40_000)
        self.write_session_transcript(100_000)
        self.review("mark", "group-1", *GROUP_COUNTS)
        self.env["CLAUDE_CODE_SESSION_ID"] = "second-session"

        status = self.review("status")

        groups = json.loads((work / "review.json").read_text())["groups"]
        self.assertIn("groups: 1 of 2 done; sessions planned: 2\n", status)
        self.assertIn(f"  group-1 ~40.0k session 1 done  {groups[0]['name']}\n", status)
        self.assertIn(f"next: group-2 {groups[1]['name']} (session 2 of 2)\n", status)

    def test_status_plans_the_next_group_where_the_stop_rule_puts_it(self):
        # A 40k-token group grows the context ~156.8k; a new session starts at ~53.0k.
        cases = ((100_000, "fits", 1, 2), (200_000, "stop before it", 2, 3))
        for context_tokens, verdict, next_session, sessions in cases:
            with self.subTest(context_tokens=context_tokens):
                self.write_two_group_review(40_000)
                self.write_session_transcript(context_tokens)

                status = self.review("status")

                self.assertIn(f"sessions planned: {sessions}\n", status)
                self.assertRegex(status, rf"next: group-1 .* \(session {next_session} of {sessions}\)\n")
                self.assertIn(f": {verdict}\n", status)

    def write_one_group_review(self):
        work, state = self.init_review()
        self.assertTrue(state["files"], "init listed no files")
        review = {"groups": [{"name": "app", "files": [state["files"][0]["path"]]}], "areas": ["correctness"]}
        (work / "review.json").write_text(json.dumps(review))
        return work

    def test_status_prints_context_budget_from_guard_setting(self):
        for setting, expected in ((None, "~350.0k"), ("420000", "~420.0k")):
            with self.subTest(setting=setting):
                self.env.pop("CONTEXT_GUARD_FIRST_WARNING", None)
                if setting is not None:
                    self.env["CONTEXT_GUARD_FIRST_WARNING"] = setting
                self.write_one_group_review()
                status = self.review("status")
                self.assertIn(f"context budget per session: {expected} tokens (CONTEXT_GUARD_FIRST_WARNING)\n",
                              status)

    def test_status_rejects_bad_context_budget_setting(self):
        for value in ("350k", "0"):
            with self.subTest(value=value):
                self.env["CONTEXT_GUARD_FIRST_WARNING"] = value
                self.write_one_group_review()
                error = self.read_review_error("status")
                self.assertIn(f"CONTEXT_GUARD_FIRST_WARNING must be a positive whole number of tokens, not '{value}'",
                              error)

    def write_session_transcript(self, context_tokens):
        """Writes a transcript whose last main-loop assistant entry holds context_tokens, split over usage fields."""
        session_id = "0b9e1c2d-session"
        claude_dir = self.top / "claude config"
        transcript = claude_dir / "projects" / "-some-project" / f"{session_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        main_usage = {"input_tokens": 1_000, "cache_read_input_tokens": context_tokens - 3_000,
                      "cache_creation_input_tokens": 2_000}
        entries = [
            {"type": "assistant", "message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": 10}}},
            {"type": "assistant", "message": {"usage": main_usage}},
            {"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 999_999}}},
            {"type": "user", "message": {"content": "next"}},
        ]
        transcript.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        self.env["CLAUDE_CONFIG_DIR"] = str(claude_dir)
        self.env["CLAUDE_CODE_SESSION_ID"] = session_id

    def write_two_group_review(self, code_tokens):
        work, state = self.init_review("--whole")
        files = [entry for entry in state["files"] if entry["lens"] == "code"][:2]
        self.assertEqual(len(files), 2, "init listed fewer than two code files")
        for entry in files:
            entry["tokens"] = code_tokens
        state["steps"] = ["triage", "baseline"]
        (work / "state.json").write_text(json.dumps(state))
        groups = [{"name": f"part {entry['path']}", "files": [entry["path"]],
                   "judged": {"correctness": [entry["path"]]}} for entry in files]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["correctness"]}))
        return work

    def test_status_says_whether_next_group_fits_the_context_budget(self):
        # A 40k-token group is expected to grow the context by 136k + 0.52 × 40k = 156.8k.
        cases = (
            (100_000, "context now: ~100.0k; together ~256.8k of ~350.0k: fits"),
            (193_200, "context now: ~193.2k; together ~350.0k of ~350.0k: fits"),
            (200_000, "context now: ~200.0k; together ~356.8k of ~350.0k: stop before it"),
        )
        for context_tokens, expected in cases:
            with self.subTest(context_tokens=context_tokens):
                self.write_two_group_review(40_000)
                self.write_session_transcript(context_tokens)

                status = self.review("status")

                self.assertIn(f"next group expected context growth: ~156.8k tokens (from code reviews); {expected}\n",
                              status)

    def test_status_gives_expected_growth_with_unknown_context_outside_a_session(self):
        self.write_two_group_review(40_000)

        status = self.review("status")

        self.assertIn("next group expected context growth: ~156.8k tokens (from code reviews); context now: unknown\n",
                      status)

    def test_mark_group_records_context_size_from_session_transcript(self):
        work = self.write_two_group_review(40_000)
        self.write_session_transcript(123_456)

        output = self.review("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("context at group-1: ~123.5k tokens\n", output)
        record = json.loads((work / "state.json").read_text())["groups"]["group-1"]
        self.assertEqual(record["context_after"], 123_456)

    def test_mark_group_records_no_context_outside_a_session(self):
        work = self.write_two_group_review(40_000)

        output = self.review("mark", "group-1", *GROUP_COUNTS)

        self.assertNotIn("context at", output)
        record = json.loads((work / "state.json").read_text())["groups"]["group-1"]
        self.assertEqual(record["context_after"], None)

    def read_progress(self, *args, env=None):
        return json.loads(self.review(*args, "progress", env=env))

    def read_step_states(self, work):
        return {step["id"]: step["state"] for step in self.read_progress("--work", str(work))["steps"]}

    def test_progress_lists_every_step_with_its_state(self):
        work = self.write_two_group_review(40_000)

        progress = self.read_progress("--work", str(work))

        self.assertEqual(
            {step["id"]: step["state"] for step in progress["steps"]},
            {"triage": "done", "baseline": "done", "group-1": "now", "group-2": "ahead", "seams": "ahead",
             "fixes": "ahead", "report": "ahead"},
        )
        self.assertEqual((progress["root"], progress["groupsDone"], progress["groups"], progress["findings"]),
                         ("user repo", 0, 2, 0))

    def test_progress_names_the_recorded_activity_and_the_group_begun_before_it(self):
        work = self.write_two_group_review(40_000)

        self.review("now", "group-2", "proving")

        steps = {step["id"]: step for step in self.read_progress("--work", str(work))["steps"]}
        recorded = json.loads((work / "state.json").read_text())["now"]["time"]
        self.assertEqual(steps["group-1"]["state"], "begun")
        self.assertEqual((steps["group-2"]["state"], steps["group-2"]["activity"]), ("now", "proving"))
        self.assertEqual(steps["group-2"]["since"], datetime.datetime.fromisoformat(recorded).timestamp())

    def test_same_activity_recorded_again_keeps_its_start(self):
        work = self.write_two_group_review(40_000)
        self.review("now", "group-1", "reading")
        state = json.loads((work / "state.json").read_text())
        state["now"]["time"] = "2026-01-02T03:04:05"
        (work / "state.json").write_text(json.dumps(state))

        self.assertEqual(self.review("now", "group-1", "reading"), "now: group-1 reading, since 2026-01-02T03:04:05\n")
        self.assertNotIn("2026-01-02T03:04:05", self.review("now", "group-1", "proving"))

    def test_progress_gives_the_start_of_the_part_beside_that_of_its_activity(self):
        work = self.write_two_group_review(40_000)
        self.review("now", "group-1", "reading")
        state = json.loads((work / "state.json").read_text())
        state["now"].update(time="2026-01-02T03:04:05", step_time="2026-01-02T03:04:05")
        (work / "state.json").write_text(json.dumps(state))
        part_start = datetime.datetime(2026, 1, 2, 3, 4, 5).timestamp()

        self.review("now", "group-1", "proving")
        first_part = self.read_progress("--work", str(work))["steps"][2]
        self.review("now", "group-2", "reading")
        second_part = self.read_progress("--work", str(work))["steps"][3]

        self.assertEqual(first_part["stepSince"], part_start)
        self.assertGreater(first_part["since"], part_start)
        self.assertEqual(second_part["stepSince"], second_part["since"])

    def test_progress_after_a_return_to_a_part_keeps_its_earlier_time_without_that_of_other_parts(self):
        work = self.write_two_group_review(40_000)

        def record_now(step, activity, minutes):
            """Records the activity and dates its start this many minutes back."""
            self.review("now", step, activity)
            state = json.loads((work / "state.json").read_text())
            for name in ("time", "step_time"):
                start = datetime.datetime.fromisoformat(state["now"][name]) - datetime.timedelta(minutes=minutes)
                state["now"][name] = start.isoformat(timespec="seconds")
            (work / "state.json").write_text(json.dumps(state))

        record_now("group-1", "reading", 30)
        record_now("group-2", "reading", 10)
        record_now("group-1", "proving", 5)
        part = self.read_progress("--work", str(work))["steps"][2]

        self.assertAlmostEqual(part["since"] - part["stepSince"], 30 * 60, delta=10)

    def test_progress_of_a_part_recorded_without_its_start_uses_the_start_of_the_activity(self):
        work = self.write_two_group_review(40_000)
        state = json.loads((work / "state.json").read_text())
        state["now"] = {"step": "group-1", "activity": "reading", "time": "2026-01-02T03:04:05"}
        (work / "state.json").write_text(json.dumps(state))
        start = datetime.datetime(2026, 1, 2, 3, 4, 5).timestamp()

        self.assertEqual(self.read_progress("--work", str(work))["steps"][2]["stepSince"], start)
        self.review("now", "group-1", "proving")
        self.assertEqual(self.read_progress("--work", str(work))["steps"][2]["stepSince"], start)

    def test_progress_counts_findings_per_report_section_largest_first(self):
        work = self.write_two_group_review(40_000)
        review = json.loads((work / "review.json").read_text())
        review["fields"] = ["Level design"]
        counts = {"naming": 1, "field-level-design": 2, "security": 0, "tests": 3, "correctness": 2}
        review["sections"] = {area: {"findings": [{"id": f"{area}-{n}"} for n in range(count)]}
                              for area, count in counts.items()}
        (work / "review.json").write_text(json.dumps(review))

        progress = self.read_progress("--work", str(work))

        self.assertEqual(progress["findings"], 8)
        self.assertEqual(progress["findingsPerSection"], [
            {"name": "Tests", "count": 3}, {"name": "Correctness", "count": 2}, {"name": "Level design", "count": 2},
            {"name": "Naming", "count": 1},
        ])

    def test_mark_ends_the_recorded_activity_of_its_group_only(self):
        work = self.write_two_group_review(40_000)
        self.review("now", "group-2", "reading")

        self.review("mark", "group-1", *GROUP_COUNTS)
        self.assertEqual(self.read_step_states(work)["group-2"], "now")
        self.assertIn("now: group-2 reading, since", self.review("status"))

        self.review("mark", "group-2", *GROUP_COUNTS)
        self.assertEqual(self.read_step_states(work)["seams"], "now")
        self.assertNotIn("now:", self.review("status"))

    def test_now_refuses_a_step_that_cannot_be_worked_on(self):
        cases = (
            (["baseline"], "baseline is already marked as finished"),
            (["group-3", "reading"], "review.json has no group 3; groups recorded: 2"),
            (["seams"], "comes after group-1, group-2"),
            (["seams", "reading"], "only a group has an activity"),
            (["group-1", "sleeping"], "invalid choice: 'sleeping'"),
        )
        self.write_two_group_review(40_000)
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                self.assertIn(message, self.read_review_error("now", *arguments))

    def test_progress_says_whether_the_review_takes_several_sessions(self):
        # Two groups grow the context by ~156.8k each, from ~53.0k at a session start.
        for budget, expected in (("900000", False), ("300000", True)):
            with self.subTest(budget=budget):
                self.env["CONTEXT_GUARD_FIRST_WARNING"] = budget
                work = self.write_two_group_review(40_000)
                self.assertIs(self.read_progress("--work", str(work))["hasSeveralSessions"], expected)

    def test_review_that_ran_over_two_sessions_counts_as_several_whatever_the_forecast(self):
        self.env["CONTEXT_GUARD_FIRST_WARNING"] = "900000"
        work = self.write_two_group_review(40_000)
        for session_id in ("session-a", "session-b"):
            self.review("status", env={**self.env, "CLAUDE_CODE_SESSION_ID": session_id})

        self.assertIs(self.read_progress("--work", str(work))["hasSeveralSessions"], True)

    def test_progress_shows_only_the_review_its_session_holds_and_changes_nothing(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        work = self.write_two_group_review(40_000)
        self.review("status", env=first_env)
        self.review("--work", str(work), "take", env=first_env)
        before = (work / "state.json").read_bytes()

        self.assertEqual(self.read_progress(env=first_env)["work"], str(work))
        self.assertIsNone(self.read_progress(env=second_env))
        self.assertEqual((work / "state.json").read_bytes(), before)

    def test_progress_is_null_before_the_triage_is_marked(self):
        work = self.write_two_group_review(40_000)
        write_steps(work, [])

        self.assertIsNone(self.read_progress("--work", str(work)))

    def test_status_gives_oversized_first_group_session_one(self):
        # With a 150k budget, a 90k-token group (growth ~182.8k) passes the budget even from a session's start.
        self.env["CONTEXT_GUARD_FIRST_WARNING"] = "150000"
        work, state = self.init_review("--whole")
        files = state["files"][:2]
        for entry, tokens in zip(files, [90_000, 10_000]):
            entry["tokens"] = tokens
        (work / "state.json").write_text(json.dumps(state))
        groups = [{"name": f"part {entry['path']}", "files": [entry["path"]]} for entry in files]
        (work / "review.json").write_text(json.dumps({"groups": groups}))
        status = self.review("status")
        self.assertIn("sessions planned: 2\n", status)
        self.assertIn("group-1 ~90.0k session 1  ", status)
        self.assertIn("group-2 ~10.0k session 2  ", status)

    def test_mark_triage_refuses_until_groups_cover_every_file_with_a_lens(self):
        work, state = self.init_review("--whole")
        lenses = {entry["path"]: (entry["class"], entry["lens"]) for entry in state["files"]}
        self.assertEqual(lenses["tests/test_app.py"], ("test", "code"))
        self.assertEqual(lenses[".gitignore"], ("config", "code"))
        self.assertEqual(lenses["README.md"], ("prose", "work"))
        self.assertIn("record the triage in review.json", self.read_review_error("mark", "triage"))

        review_path = work / "review.json"
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "src/missing.py"]}]
        excluded = {"src/extra file.py": " ", "src/new mod.py": "generated stub"}
        review_path.write_text(json.dumps({"groups": groups, "excluded": excluded}))
        error = self.read_review_error("mark", "triage")
        self.assertIn("both in a group and excluded (1):\n  src/new mod.py", error)
        self.assertIn("code files in no group and not excluded (2):\n  .gitignore\n  tests/test_app.py", error)
        self.assertIn("other work files in no group and not excluded (1):\n  README.md", error)
        self.assertIn("excluded without a reason (1):\n  src/extra file.py", error)
        self.assertIn("not under review (1):\n  src/missing.py", error)
        self.assertNotIn("triage", load_steps(work))

        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        review_path.write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                           "classMoves": [GITIGNORE_CONFIRMED]}))
        output = self.review("mark", "triage")
        self.assertIn("read 4 of 6 files: code 3 of 5, other work 1 of 1; excluded: 2", output)
        self.assertIn("triage", load_steps(work))
        self.assertIn("read 4 of 6 files: code 3 of 5, other work 1 of 1; excluded: 2", self.review("status"))

    def test_mark_triage_names_every_missing_part_of_the_triage_record(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "all", "files": ["src/app.py", "src/new mod.py", "src/extra file.py", "tests/test_app.py",
                                            ".gitignore", "README.md"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["correctness", "bugs", 3],
                                                      "classMoves": [GITIGNORE_CONFIRMED]}))

        error = self.read_review_error("mark", "triage")

        known = ("task, research, correctness, robustness, evidence, security, performance, compatibility, fit, ux, "
                 "design, simplicity, conventions, clarity, tests, comments, naming")
        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            "\"task\": the goal the work is checked against, from the task or the Goal question",
            "\"fields\": the list of fields the other work belongs to, such as [\"level design\"]",
            f"\"areas\": unknown bugs, 3; known: {known}, field-<name>",
        ])
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_of_a_code_only_review_needs_no_fields(self):
        self.commit("start")
        self.write("src/app.py", "def run():\n    return 3\n")
        work, state = self.init_review("--base", "HEAD")
        self.assertEqual([entry["lens"] for entry in state["files"]], ["code"])
        review = {"task": "Return 3.", "areas": CODE_AREAS, "profile": CODE_PROFILE,
                  "groups": [{"name": "app", "files": ["src/app.py"]}]}
        (work / "review.json").write_text(json.dumps(review))

        output = self.review("mark", "triage")

        self.assertEqual(output, "read 1 of 1 files: code 1 of 1; excluded: 0\nsteps done: triage\n")

    def test_mark_triage_refuses_areas_and_profile_the_report_would_refuse(self):
        self.commit("start")
        self.write("src/app.py", "def run():\n    return 3\n")
        work, _state = self.init_review("--base", "HEAD")
        without_naming = [area for area in CODE_AREAS if area != "naming"]
        cases = [
            ("required area missing", {"areas": without_naming},
             '"areas": missing naming; each judges every group'),
            ("profile missing", {"profile": None}, '"profile": the review profile, since the review reads code'),
        ]
        for name, changes, problem in cases:
            with self.subTest(name):
                review = {"task": "Return 3.", "areas": CODE_AREAS, "profile": CODE_PROFILE,
                          "groups": [{"name": "app", "files": ["src/app.py"]}]}
                review.update(changes)
                (work / "review.json").write_text(json.dumps({key: value for key, value in review.items()
                                                              if value is not None}))

                error = self.read_review_error("mark", "triage")

                self.assertIn(problem, error.splitlines())
        self.assertEqual(load_steps(work), [])

    def test_mark_triage_refuses_a_required_area_in_areas_skipped(self):
        self.commit("start")
        self.write("src/app.py", "def run():\n    return 3\n")
        work, _state = self.init_review("--base", "HEAD")
        review = {"task": "Return 3.", "areas": CODE_AREAS, "profile": CODE_PROFILE,
                  "areasSkipped": {"naming": "no new names"}, "groups": [{"name": "app", "files": ["src/app.py"]}]}
        (work / "review.json").write_text(json.dumps(review))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            '"areasSkipped": naming may not be skipped; only research, security, performance, compatibility, ux, '
            "tests and field areas may",
        ])

    def test_mark_triage_reads_the_lens_of_the_class_the_triage_moves_a_file_to(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = [{"glob": "README.md", "class": "config", "reason": "lists the command line options"},
                 {"glob": ".gitignore", "class": "prose", "reason": "release checklist"}]
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        output = self.review("mark", "triage")

        self.assertIn("read 4 of 6 files: code 4 of 5, other work 0 of 1; excluded: 2", output)

    def test_mark_triage_refuses_class_moves_it_cannot_apply(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = [GITIGNORE_CONFIRMED,
                 {"glob": "src/missing/**", "class": "source", "reason": "gone"},
                 {"glob": "README.md", "class": "docs", "reason": "x"},
                 {"glob": "src/app.py", "class": "data"},
                 {"class": "source", "reason": "no glob"},
                 {"glob": "src/new mod.py", "class": "submodule", "reason": "a git kind"}]
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        error = self.read_review_error("mark", "triage")

        classes = "binary, config, data, generated, image, prose, source, test"
        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            f'class moves without "glob", a "reason" and a "class" of {classes} (4):',
            "  README.md", "  src/app.py", "  classMoves[4]", "  src/new mod.py",
            "class moves whose glob matches no file under review (1):",
            "  src/missing/**",
        ])
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_refuses_class_moves_that_are_not_a_list(self):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = {"README.md": {"lens": "code", "reason": "lists the command line options"}}
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        error = self.read_review_error("mark", "triage")

        self.assertIn('"classMoves": a list of {"glob": "<pattern>", "class": "<class>", "reason": "...", '
                      '"save": true or false}', error.splitlines())
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_refuses_class_guesses_no_move_covers(self):
        self.write("package-lock.json", "{}\n")
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded}))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            'class guesses that no "classMoves" glob confirms or corrects; add a move per pattern, with the guessed '
            "class to confirm it (2):",
            "  **/.gitignore (config, configuration file name)",
            "  **/package-lock.json (generated, lock file name)",
        ])
        self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_reads_a_guessed_generated_file_the_triage_corrects(self):
        self.write("package-lock.json", "{}\n")
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "tests/test_app.py", "README.md"]}]
        excluded = {"src/extra file.py": "scratch file", ".gitignore": "ignore list, no code"}
        moves = [GITIGNORE_CONFIRMED, {"glob": "**/*.json", "class": "config", "reason": "hand-pinned versions"}]
        (work / "review.json").write_text(json.dumps({**TRIAGE_PARTS, "groups": groups, "excluded": excluded,
                                                      "classMoves": moves}))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines(), [
            "error: the triage record in review.json is not complete:",
            "code files in no group and not excluded (1):",
            "  package-lock.json",
        ])

    def write_marked_review(self, fields, steps):
        """Inits a whole review with two reading groups plus the given review.json fields and records steps as
        done; returns the work folder."""
        work, state = self.init_review("--whole")
        paths = [entry["path"] for entry in state["files"]]
        self.assertGreaterEqual(len(paths), 2, "init listed fewer than two files")
        groups = [{"name": "first", "files": paths[:1]}, {"name": "second", "files": paths[1:2]}]
        (work / "review.json").write_text(json.dumps({"groups": groups, **fields}))
        write_steps(work, steps)
        return work

    def test_mark_fixes_refuses_until_earlier_steps_are_marked(self):
        all_groups = ["triage", "baseline", "group-1", "group-2"]
        cases = (
            ("nothing marked", {"areas": ["correctness"]}, [], "triage, baseline, group-1, group-2, seams"),
            ("one group left", {"areas": ["correctness"]}, ["triage", "baseline", "group-1", "seams"], "group-2"),
            ("seams left", {"areas": ["correctness"]}, all_groups, "seams"),
            ("test pass left", {"areas": ["correctness", "tests"]}, [*all_groups, "seams"], "tests"),
        )
        for name, fields, steps, missing in cases:
            with self.subTest(name=name):
                work = self.write_marked_review(fields, steps)

                error = self.read_review_error("mark", "fixes")

                self.assertIn(f"mark fixes comes after {missing}; finish and mark them first", error)
                self.assertEqual(load_steps(work), steps)

    def test_mark_fixes_needs_no_test_pass_when_tests_area_does_not_apply(self):
        cases = (
            ("not in areas", {"areas": ["correctness"]}),
            ("skipped", {"areas": ["correctness", "tests"], "areasSkipped": {"tests": "no test code"}}),
            ("section does not apply",
             {"areas": ["correctness", "tests"], "sections": {"tests": {"applies": False, "reason": "no tests"}}}),
        )
        for name, fields in cases:
            with self.subTest(name=name):
                work = self.write_marked_review(fields, ["triage", "baseline", "group-1", "group-2", "seams"])

                output = self.review("mark", "fixes")

                self.assertEqual(output, "steps done: triage, baseline, group-1, group-2, seams, fixes\n")
                self.assertEqual(load_steps(work), ["triage", "baseline", "group-1", "group-2", "seams", "fixes"])

    def test_mark_fixes_refuses_without_reading_groups(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"areas": ["correctness"]}))

        error = self.read_review_error("mark", "fixes")

        self.assertIn("record the reading groups in review.json before mark fixes", error)

    def test_mark_report_refuses_before_fixes(self):
        steps = ["triage", "baseline", "group-1", "group-2", "seams"]
        work = self.write_marked_review({"areas": ["correctness"]}, steps)

        error = self.read_review_error("mark", "report")

        self.assertIn("mark report comes after fixes; finish and mark them first", error)
        self.assertNotIn("report", load_steps(work))

    def test_mark_report_follows_fixes(self):
        steps = ["triage", "baseline", "group-1", "group-2", "seams", "fixes"]
        work = self.write_marked_review({"areas": ["correctness"]}, steps)

        output = self.review("mark", "report")

        self.assertEqual(output, f"steps done: {', '.join(steps)}, report\n")
        self.assertEqual(load_steps(work), [*steps, "report"])

    def test_mark_refuses_a_step_before_the_steps_ahead_of_it(self):
        cases = (
            ("baseline", [], "triage"),
            ("group-2", ["triage"], "baseline"),
            ("seams", ["triage", "baseline", "group-2"], "group-1"),
            ("tests", ["triage", "baseline", "group-1", "group-2"], "seams"),
        )
        for step, steps, missing in cases:
            with self.subTest(step=step):
                work = self.write_marked_review({"areas": ["correctness", "tests"]}, steps)

                error = self.read_review_error("mark", step)

                self.assertEqual(error, f"error: mark {step} comes after {missing}; finish and mark them first\n")
                self.assertEqual(load_steps(work), steps)

    def test_planned_overview_comes_before_the_groups(self):
        work = self.write_marked_review({"areas": ["correctness"], "overview": True}, ["triage", "baseline"])

        error = self.read_review_error("now", "group-1", "reading")

        self.assertEqual(error, "error: mark group-1 comes after overview; finish and mark them first\n")
        states = self.read_step_states(work)
        self.assertEqual((states["overview"], states["group-1"]), ("now", "ahead"))
        self.assertIn("\noverview: planned\n", self.review("status"))

    def test_mark_overview_refuses_until_the_review_holds_it(self):
        steps = ["triage", "baseline"]
        fields = {"areas": ["correctness"], "overview": True}
        work = self.write_marked_review(fields, steps)

        error = self.read_review_error("mark", "overview")

        self.assertEqual(error, "error: save the overview as \"structure\" in review.json before mark overview\n")
        self.assertEqual(load_steps(work), steps)

    def test_mark_overview_records_an_overview_the_review_holds(self):
        structure = {"applies": False, "reason": "The project is one file."}
        fields = {"areas": ["correctness"], "overview": True, "structure": structure}
        work = self.write_marked_review(fields, ["triage", "baseline"])

        self.review("mark", "overview")

        self.assertEqual(load_steps(work), ["triage", "baseline", "overview"])
        self.assertEqual(self.read_step_states(work)["group-1"], "now")

    def add_triage_fields(self, work, fields):
        review = json.loads((work / "review.json").read_text())
        (work / "review.json").write_text(json.dumps({**review, **fields}))

    def test_mark_triage_refuses_a_whole_review_with_user_experience_without_a_real_use_answer(self):
        for name, answer in (("no answer", {}), ("answer in words", {"realUse": "yes"})):
            with self.subTest(case=name):
                work = self.write_two_group_triage("manual")
                self.add_triage_fields(work, {"areas": [*TRIAGE_PARTS["areas"], "ux"], **answer})

                error = self.read_review_error("mark", "triage")

                self.assertEqual(error.splitlines()[1:], [
                    "\"realUse\": true or false, the answer to the Real use question",
                ])

    def test_mark_triage_accepts_either_real_use_answer(self):
        for answer in (True, False):
            with self.subTest(answer=answer):
                work = self.write_two_group_triage("manual")
                self.add_triage_fields(work, {"areas": [*TRIAGE_PARTS["areas"], "ux"], "realUse": answer})

                self.review("mark", "triage")

                self.assertEqual(load_steps(work), ["triage"])

    def test_mark_triage_refuses_an_overview_answer_that_is_no_truth_value(self):
        work = self.write_two_group_triage("manual")
        review = json.loads((work / "review.json").read_text())
        (work / "review.json").write_text(json.dumps({**review, "overview": "yes"}))

        error = self.read_review_error("mark", "triage")

        self.assertEqual(error.splitlines()[1:], [
            "\"overview\": true when the overview of how the project is built runs, else leave it out",
        ])

    def test_mark_refuses_an_unknown_step(self):
        work = self.write_marked_review({"areas": ["correctness"]}, ["triage"])

        error = self.read_review_error("mark", "code")

        self.assertEqual(error, "error: unknown step code; steps: triage, baseline, overview, group-N, seams, tests, "
                                "fixes, report\n")
        self.assertEqual(load_steps(work), ["triage"])

    def write_two_group_triage(self, sessions_answer=None):
        work, _state = self.init_review("--whole")
        groups = [{"name": "app", "files": ["src/app.py", "src/new mod.py", "src/extra file.py", "README.md"]},
                  {"name": "tests", "files": ["tests/test_app.py", ".gitignore"]}]
        review = {**TRIAGE_PARTS, "groups": groups, "classMoves": [GITIGNORE_CONFIRMED]}
        if sessions_answer is not None:
            review["sessions"] = sessions_answer
        (work / "review.json").write_text(json.dumps(review))
        return work

    def test_mark_triage_refuses_several_groups_without_a_valid_sessions_answer(self):
        for answer in (None, "sometimes"):
            with self.subTest(answer=answer):
                work = self.write_two_group_triage(answer)

                error = self.read_review_error("mark", "triage")

                self.assertIn("\"sessions\": \"manual\" or \"auto\", the answer to the Sessions question for 2 "
                              "reading groups", error)
                self.assertNotIn("triage", load_steps(work))

    def test_mark_triage_accepts_several_groups_with_a_sessions_answer(self):
        cases = (("manual", []), ("auto", ["auto", "on"]))
        for answer, setup in cases:
            with self.subTest(answer=answer):
                work = self.write_two_group_triage(answer)
                if setup:
                    self.review(*setup)

                self.review("mark", "triage")

                self.assertIn("triage", load_steps(work))

    def test_mark_triage_refuses_an_auto_answer_while_automatic_sessions_are_off(self):
        work = self.write_two_group_triage("auto")

        error = self.read_review_error("mark", "triage")

        self.assertIn("\"sessions\": \"auto\" needs automatic sessions on; run auto on before mark triage", error)
        self.assertNotIn("triage", load_steps(work))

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

    def test_mark_group_refuses_while_an_area_has_not_judged_every_group_file(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "tests/test_app.py"]
        group = {"name": "app", "files": files, "judged": {"correctness": files, "naming": ["src/app.py"]}}
        review = {"groups": [group], "areas": ["correctness", "naming", "comments", "tests"]}
        (work / "review.json").write_text(json.dumps(review))
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("group 1 is not judged by every area; list the files each area judged in groups[0].judged",
                      error)
        self.assertIn("naming (1):\n  tests/test_app.py", error)
        self.assertIn("comments (2):\n  src/app.py\n  tests/test_app.py", error)
        self.assertNotIn("correctness (", error)
        self.assertNotIn("tests (", error)
        self.assertNotIn("group-1", load_steps(work))

    def test_mark_group_asks_each_area_only_for_the_files_of_its_lenses(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "README.md"]
        judged = {"correctness": ["src/app.py"], "clarity": ["README.md"], "task": ["src/app.py"]}
        group = {"name": "app and readme", "files": files, "judged": judged}
        areas = ["task", "correctness", "compatibility", "clarity", "field-level-design"]
        (work / "review.json").write_text(json.dumps({"groups": [group], "areas": areas}))
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("mark", "group-1", *GROUP_COUNTS)

        self.assertEqual(error.splitlines()[1:], [
            "task (1):", "  README.md",
            "compatibility (1):", "  src/app.py",
            "field-level-design (1):", "  README.md",
        ])
        self.assertNotIn("group-1", load_steps(work))

    def test_status_counts_judged_files_of_each_area_over_its_own_lens(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "README.md"]
        judged = {"correctness": ["src/app.py", "README.md"], "clarity": ["README.md"], "task": files}
        groups = [{"name": "app and readme", "files": files, "judged": judged}]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["task", "correctness", "clarity"]}))

        status = self.review("status")

        self.assertIn("files judged: task 2 of 2, correctness 1 of 1, clarity 1 of 1\n", status)

    def test_status_counts_files_a_cross_area_judged_in_the_other_lens(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "README.md"]
        groups = [{"name": "app and readme", "files": files, "judged": {"conventions": files}}]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["conventions"]}))

        status = self.review("status")

        self.assertIn("files judged: conventions 2 of 2\n", status)

    def test_mark_group_records_step_and_status_counts_judged_files_per_area(self):
        work, _state = self.init_review("--whole")
        files = ["src/app.py", "tests/test_app.py"]
        groups = [
            {"name": "app", "files": files, "judged": {"correctness": files, "naming": files}},
            {"name": "extra", "files": ["src/extra file.py"], "judged": {"correctness": ["src/extra file.py"]}},
        ]
        (work / "review.json").write_text(json.dumps({"groups": groups, "areas": ["correctness", "naming", "tests"]}))
        write_steps(work, ["triage", "baseline"])

        output = self.review("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("steps done: triage, baseline, group-1", output)
        self.assertIn("files judged: correctness 3 of 3, naming 2 of 3\n", self.review("status"))

    def test_mark_group_refuses_without_groups_areas_or_the_group(self):
        work, _state = self.init_review("--whole")
        write_steps(work, ["triage", "baseline"])
        group = {"name": "app", "files": ["src/app.py"], "judged": {"correctness": ["src/app.py"]}}
        cases = [
            ({"areas": ["correctness"]}, "group-1", "record the reading groups in review.json before mark group-1"),
            ({"groups": [group]}, "group-1", 'record "areas" in review.json before mark group-1'),
            ({"groups": [group], "areas": ["correctness"]}, "group-2",
             "review.json has no group 2; groups recorded: 1"),
        ]
        for review, step, message in cases:
            with self.subTest(step=step, message=message):
                (work / "review.json").write_text(json.dumps(review))
                self.assertIn(message, self.read_review_error("mark", step, *GROUP_COUNTS))
        self.assertEqual(load_steps(work), ["triage", "baseline"])

    def start_auto_review(self, *auto_args):
        """Inits a review inside session `session-1`, switches auto on and marks one step as progress; returns the
        work folder."""
        work = self.write_one_group_review()
        write_steps(work, ["triage"])
        self.env["CLAUDE_CODE_SESSION_ID"] = "session-1"
        self.review("auto", "on", *auto_args)
        self.review("mark", "baseline")
        return work

    def stop_hook(self, background_tasks, session_id="session-1"):
        hook_input = json.dumps({"session_id": session_id, "hook_event_name": "Stop",
                                 "background_tasks": background_tasks})
        return self.review("hook", "stop", input_text=hook_input)

    def take_handoff(self, reason="answer", *extra):
        return self.review("handoff", "take", "--session", "session-1", "--reason", reason, *extra)

    def test_auto_is_off_by_default_and_switches_on_and_off(self):
        self.write_one_group_review()
        self.assertIn("automatic sessions: off\n", self.review("status"))

        self.assertEqual(self.review("auto", "on"), "automatic sessions: on, 0 of 20 in a row\n")
        self.assertEqual(self.review("auto", "on", "--max", "3"), "automatic sessions: on, 0 of 3 in a row\n")
        self.assertIn("automatic sessions: on, 0 of 3 in a row\n", self.review("status"))
        self.assertEqual(self.review("auto", "off"), "automatic sessions: off\n")
        self.assertEqual(self.review("auto"), "automatic sessions: off\n")

    def test_auto_on_rejects_max_below_one(self):
        for value in ("0", "-2"):
            with self.subTest(value=value):
                self.write_one_group_review()

                error = self.read_review_error("auto", "on", "--max", value)

                self.assertIn(f"--max must be at least 1, not {value}", error)
                self.assertIn("automatic sessions: off\n", self.review("status"))

    def test_handoff_refuses_outside_a_claude_code_session(self):
        work = self.write_one_group_review()
        write_steps(work, ["triage"])
        self.review("auto", "on")
        self.review("mark", "baseline")

        error = self.read_review_error("handoff")

        self.assertIn("handoff runs only inside a Claude Code session (no CLAUDE_CODE_SESSION_ID)", error)

    def test_handoff_refuses_while_auto_is_off_without_progress_or_after_the_report(self):
        cases = (
            ("off", [], ["auto", "off"], "no handoff: automatic sessions are off"),
            ("no progress", [], [], None),
            ("finished", ["triage", "baseline", "group-1", "seams", "fixes"], ["mark", "report"],
             "no handoff: the review is finished"),
        )
        for name, steps_done, command, expected in cases:
            with self.subTest(name=name):
                work = self.write_one_group_review()
                write_steps(work, steps_done)
                self.env["CLAUDE_CODE_SESSION_ID"] = "session-1"
                self.review("auto", "on")
                if command:
                    self.review(*command)

                error = self.read_review_error("handoff")

                self.assertIn(expected or "no handoff: no step, fix, finding, judged file or test check saved since the "
                              "last automatic session started; auto mode stops without progress", error)
                self.assertEqual(self.take_handoff(), "handoff: none\n")

    def test_handoff_goes_after_a_stop_hook_without_background_runs(self):
        self.start_auto_review()

        self.assertIn("handoff: set;", self.review("handoff"))
        self.stop_hook([{"id": "b1", "type": "shell", "status": "completed"}])

        self.assertEqual(self.take_handoff(), "handoff: go\n")
        self.assertIn("automatic sessions: on, 1 of 20 in a row\n", self.review("status"))
        self.assertEqual(self.take_handoff(), "handoff: none\n")

    def test_handoff_refuses_when_an_automatic_session_saved_nothing(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.take_handoff()

        error = self.read_review_error("handoff")

        self.assertIn("no handoff: no step, fix, finding, judged file or test check saved", error)

    def test_handoff_goes_on_inside_a_step_when_the_session_saved_a_result(self):
        def save_fix(work, review):
            (work / "fixes").mkdir(exist_ok=True)
            (work / "fixes" / "B1.patch").write_text("patch\n")

        def save_finding(work, review):
            review["sections"] = {"correctness": {"findings": [{"id": "B1"}]}}

        def save_judged_file(work, review):
            review["groups"][0]["judged"] = {"clarity": ["src/app.py"]}

        def save_test_check(work, review):
            review["sections"] = {"tests": {"mutations": [{"result": "caught"}]}}

        for save_result in (save_fix, save_finding, save_judged_file, save_test_check):
            with self.subTest(result=save_result.__name__):
                work = self.start_auto_review()
                review = json.loads((work / "review.json").read_text())
                review["groups"][0]["judged"] = {}
                review["sections"] = {}
                (work / "review.json").write_text(json.dumps(review))
                self.review("handoff")
                self.stop_hook([])
                self.assertEqual(self.take_handoff(), "handoff: go\n")
                self.assertIn("no handoff:", self.read_review_error("handoff"))

                save_result(work, review)
                (work / "review.json").write_text(json.dumps(review))

                self.assertIn("handoff: set;", self.review("handoff"))

    def test_handoff_refuses_after_max_automatic_sessions_in_a_row(self):
        work = self.start_auto_review("--max", "1")
        self.review("handoff")
        self.stop_hook([])
        self.take_handoff()
        write_steps(work, [*load_steps(work), "group-1"])
        self.review("mark", "seams")

        error = self.read_review_error("handoff")

        self.assertIn("no handoff: 1 automatic sessions in a row; run auto on to go on", error)

    def test_handoff_holds_while_a_background_run_goes_then_goes(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([{"id": "b1", "type": "shell", "status": "running", "command": "sleep 30"}])

        self.assertEqual(self.take_handoff(), "handoff: held (1 background run(s) still going)\n")

        self.stop_hook([{"id": "b1", "type": "shell", "status": "completed"}])
        self.assertEqual(self.take_handoff(), "handoff: go\n")

    def test_handoff_goes_while_only_monitors_run(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([{"id": "m1", "type": "monitor", "status": "running",
                         "description": "live updates for artifact (auto-armed on publish)"}])

        self.assertEqual(self.take_handoff(), "handoff: go\n")

    def test_handoff_take_drops_the_marker_when_the_turn_gave_no_answer(self):
        cases = (
            ("aborted", [], "handoff: dropped (the turn ended: aborted)\n"),
            ("error", [], "handoff: dropped (the turn ended: error)\n"),
            ("refusal", [], "handoff: dropped (the turn ended: refusal)\n"),
            ("answer", ["--empty-answer"], "handoff: dropped (the turn ended without an answer)\n"),
        )
        for reason, extra, expected in cases:
            with self.subTest(reason=reason, extra=extra):
                self.start_auto_review()
                self.review("handoff")
                self.stop_hook([])

                self.assertEqual(self.take_handoff(reason, *extra), expected)
                self.assertEqual(self.take_handoff(), "handoff: none\n")
                self.assertIn("automatic sessions: on, 0 of 20 in a row\n", self.review("status"))

    def test_handoff_take_drops_the_marker_without_a_stop_hook_record(self):
        self.start_auto_review()
        self.review("handoff")

        self.assertEqual(self.take_handoff(), "handoff: dropped (no Stop hook record for the turn)\n")
        self.assertEqual(self.take_handoff(), "handoff: none\n")

    def set_stop_age(self, seconds):
        """Dates the marker's Stop hook record this many seconds back."""
        path = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff" / "session-1.json"
        marker = json.loads(path.read_text())
        self.assertIsInstance(marker["stop"], dict)
        moment = datetime.datetime.now().astimezone() - datetime.timedelta(seconds=seconds)
        marker["stop"]["time"] = moment.isoformat(timespec="seconds")
        path.write_text(json.dumps(marker))

    def test_handoff_take_after_a_plugin_reload_goes_only_right_after_the_turn_end(self):
        cases = (
            (0, "handoff: go\n"),
            (50, "handoff: go\n"),
            (70, "handoff: dropped (the turn ended too long before the plugin loaded)\n"),
        )
        for age, expected in cases:
            with self.subTest(age=age):
                self.start_auto_review()
                self.review("handoff")
                self.stop_hook([])
                self.set_stop_age(age)

                self.assertEqual(self.take_handoff("reload"), expected)
                self.assertEqual(self.take_handoff(), "handoff: none\n")

    def test_handoff_take_after_a_plugin_reload_drops_the_marker_without_a_stop_hook_record(self):
        self.start_auto_review()
        self.review("handoff")

        self.assertEqual(self.take_handoff("reload"), "handoff: dropped (no Stop hook record for the turn)\n")
        self.assertEqual(self.take_handoff(), "handoff: none\n")

    def test_plugin_reload_goes_again_for_a_taken_marker_and_counts_one_session(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")

        self.assertEqual(self.take_handoff("reload"), "handoff: go\n")
        self.assertIn("automatic sessions: on, 1 of 20 in a row\n", self.review("status"))

    def test_plugin_loaded_long_after_a_taken_marker_does_not_go(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")
        self.set_stop_age(70)

        self.assertEqual(self.take_handoff("reload"), "handoff: none\n")

    def test_plugin_reload_goes_when_the_replaced_version_takes_the_marker_first(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        path = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff" / "session-1.json"
        lock_state = review.lock_state

        def lock_after_other_take(work):
            self.assertEqual(self.take_handoff(), "handoff: go\n")
            return lock_state(work)

        with mock.patch.object(review, "lock_state", lock_after_other_take):
            self.assertEqual(review.decide_handoff(path, "reload", False), "go")
        self.assertIn("automatic sessions: on, 1 of 20 in a row\n", self.review("status"))

    def test_plugin_reload_after_a_later_turn_does_not_go_for_a_used_marker(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")
        self.stop_hook([])

        self.assertEqual(self.take_handoff("reload"), "handoff: none\n")

    def test_handoff_deletes_only_markers_older_than_30_days(self):
        self.start_auto_review()
        markers = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff"
        markers.mkdir(parents=True)
        for name, days in (("old", 31), ("recent", 29)):
            (markers / f"{name}.json").write_text("{}\n")
            age = time.time() - days * 24 * 3600
            os.utime(markers / f"{name}.json", (age, age))

        self.review("handoff")

        self.assertEqual({path.name for path in markers.iterdir()}, {"recent.json", "session-1.json"})

    def test_held_handoff_outlasts_a_plugin_reload_and_goes_at_the_next_turn_end(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([{"id": "b1", "status": "running"}])
        self.assertEqual(self.take_handoff(), "handoff: held (1 background run(s) still going)\n")

        self.assertEqual(self.take_handoff("reload"), "handoff: none\n")
        self.stop_hook([])
        self.assertEqual(self.take_handoff(), "handoff: go\n")

    def test_handoff_take_drops_the_marker_when_auto_was_switched_off_after_handoff(self):
        self.start_auto_review()
        self.review("handoff")
        self.stop_hook([])
        self.review("auto", "off")

        self.assertEqual(self.take_handoff(), "handoff: dropped (automatic sessions are off)\n")

    def test_handoff_take_refuses_without_session_or_reason(self):
        for args in (["--session", "session-1"], ["--reason", "answer"]):
            with self.subTest(args=args):
                error = self.read_review_error("handoff", "take", *args)

                self.assertIn("handoff take needs --session and --reason", error)

    def test_stop_hook_is_silent_without_a_marker_or_with_bad_input(self):
        handoff_folder = self.top / "home" / ".cache" / "hey-review-my-work" / "handoff"
        cases = ("not json", json.dumps({"session_id": "../escape"}), json.dumps({"session_id": "session-9"}),
                 json.dumps(["a list"]))
        for hook_input in cases:
            with self.subTest(hook_input=hook_input):
                output = self.review("hook", "stop", input_text=hook_input)

                self.assertEqual(output, "")
                self.assertFalse(handoff_folder.exists(), f"hook created {handoff_folder}")

    def test_mark_group_refuses_high_risk_group_without_second_pass(self):
        work, _state = self.init_review("--whole")
        group = {"name": "app", "files": ["src/app.py"], "judged": {"correctness": ["src/app.py"]}, "risk": "high"}
        (work / "review.json").write_text(json.dumps({"groups": [group], "areas": ["correctness"]}))
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("group 1 is high-risk; record groups[0].secondPass ('Ran: ...' or 'Not run: <reason>') "
                      "before mark group-1", error)
        self.assertEqual(load_steps(work), ["triage", "baseline"])
        group["secondPass"] = "Ran: second reader on the cache code."
        (work / "review.json").write_text(json.dumps({"groups": [group], "areas": ["correctness"]}))
        self.assertIn("steps done: triage, baseline, group-1", self.review("mark", "group-1", *GROUP_COUNTS))

    def write_old_review(self, work):
        """Writes a review recorded with the nine old areas: integration finding I1 with its applied patch."""
        files = ["src/app.py"]
        finding = {"id": "I1", "severity": "nit", "solutions": [{"title": "Use the helper", "patch": "fixes/I1.patch"}]}
        review = {
            "groups": [{"name": "app", "files": files,
                        "judged": {"bugs": files, "integration": files, "naming": files}}],
            "areas": ["task", "bugs", "integration", "naming"],
            "areasSkipped": {"security": "No input."},
            "labels": {"sections": {"bugs": "Fehler", "integration": "Einbindung"}},
            "sections": {
                "task": {"checked": ["Task."], "findings": []},
                "bugs": {"checked": ["Cache."], "findings": [{"id": "B1", "severity": "nit"}]},
                "integration": {"checked": ["Helpers."], "findings": [finding]},
                "security": {"applies": False, "reason": "No input."},
            },
        }
        (work / "review.json").write_text(json.dumps(review))
        (work / "fixes").mkdir()
        (work / "fixes" / "I1.patch").write_text("diff --git a/src/app.py b/src/app.py\n")
        state = json.loads((work / "state.json").read_text())
        state["applied"] = ["I1"]
        (work / "state.json").write_text(json.dumps(state))

    def test_status_upgrades_review_with_old_area_ids(self):
        work, _state = self.init_review("--whole")
        self.write_old_review(work)

        status = self.review("status")

        added = "added after this review's triage"
        self.assertIn("upgrade: area bugs is now correctness\n"
                      "upgrade: area integration is now conventions\n"
                      "upgrade: finding I1 is now V1\n"
                      "upgrade: fixes/I1.patch is now fixes/V1.patch\n"
                      f"upgrade: performance, compatibility, ux skipped: {added}\n"
                      "upgrade: conventions holds the old integration findings V1; refile reuse or breaking-change "
                      "findings by hand\n", status)
        self.assertIn("patches: V1; applied: V1", status)
        review = json.loads((work / "review.json").read_text())
        self.assertEqual(review["areas"], ["task", "correctness", "conventions", "naming"])
        self.assertEqual(review["areasSkipped"], {"security": "No input.", "performance": added,
                                                  "compatibility": added, "ux": added})
        self.assertEqual(review["groups"][0]["judged"], {"correctness": ["src/app.py"], "conventions": ["src/app.py"],
                                                         "naming": ["src/app.py"]})
        self.assertEqual(review["labels"]["sections"], {"correctness": "Fehler", "conventions": "Einbindung"})
        self.assertEqual(list(review["sections"]), ["task", "correctness", "conventions", "security", "performance",
                                                    "compatibility", "ux"])
        self.assertEqual(review["sections"]["ux"], {"applies": False, "reason": added})
        converted = review["sections"]["conventions"]["findings"][0]
        self.assertEqual((converted["id"], converted["solutions"][0]["patch"]), ("V1", "fixes/V1.patch"))
        self.assertIs(review["upgradedTriage"], True)
        self.assertEqual(sorted(path.name for path in (work / "fixes").iterdir()), ["V1.patch"])
        self.assertEqual(json.loads((work / "state.json").read_text())["applied"], ["V1"])

    def test_status_upgrade_runs_once_and_leaves_current_reviews_alone(self):
        work, _state = self.init_review("--whole")
        self.write_old_review(work)
        self.review("status")
        upgraded = (work / "review.json").read_bytes()

        status = self.review("status")

        self.assertNotIn("upgrade:", status)
        self.assertEqual((work / "review.json").read_bytes(), upgraded)

    def test_status_upgrade_leaves_triage_only_review_without_sections(self):
        work, _state = self.init_review("--whole")
        review = {"groups": [{"name": "app", "files": ["src/app.py"], "judged": {"bugs": ["src/app.py"]}}],
                  "areas": ["bugs"]}
        (work / "review.json").write_text(json.dumps(review))

        status = self.review("status")

        self.assertIn("upgrade: area bugs is now correctness\n", status)
        self.assertNotIn("conventions holds", status)
        review = json.loads((work / "review.json").read_text())
        self.assertNotIn("sections", review)
        self.assertEqual(sorted(review["areasSkipped"]), ["compatibility", "performance", "ux"])

    def test_path_outside_git(self):
        folder = self.top / "plain folder"
        self.write("code dir/a.py", "A = 1\nB = 2\n", folder=folder)
        self.write("code dir/node_modules/skip.js", "x\n", folder=folder)
        self.write("code dir/tests/.pytest_cache/CACHEDIR.TAG", "Signature: 8a477f597d28d172789f06886806bc55\n",
                   folder=folder)
        self.write("code dir/tests/.pytest_cache/v/cache/nodeids", "[]\n", folder=folder)
        work, state = self.init_review("--path", "code dir", cwd=folder)
        self.assertEqual(state["root_kind"], "folder")
        self.assertTrue(str(work).startswith(str(self.top / "home" / ".cache" / "hey-review-my-work")))
        self.assertEqual([(entry["path"], entry["added"]) for entry in state["files"]], [("code dir/a.py", 2)])
        self.assertIn("mode: whole", self.review("status", cwd=folder))

    def test_status_and_check_reuse(self):
        work, _state = self.init_review()
        write_steps(work, ["triage"])
        self.review("mark", "baseline")
        self.review("artifact", "slug-1", "v1")
        self.review("check", "record", "make test", "3 passed")
        review = {"sections": {
            "correctness": {"findings": [{"id": "B1", "severity": "blocker"},
                                  {"id": "B2", "severity": "nit", "status": "fixed"}]},
        }}
        (work / "review.json").write_text(json.dumps(review))
        status = self.review("status")
        self.assertIn("steps done: triage, baseline", status)
        self.assertIn("findings: 2 (fixed 1, open 1; blocker 1, nit 1)", status)
        self.assertIn("artifact: slug-1 version v1", status)
        self.assertIn("code since init: unchanged", status)
        self.assertIn("make test  ->  3 passed", self.review("check", "list"))

        self.write("src/extra file.py", "EXTRA = 5\n")
        self.assertIn("no recorded checks", self.review("check", "list"))
        self.assertIn("code since init: changed", self.review("status"))

    def test_status_prints_triage_record_for_resume(self):
        work, _state = self.init_review()
        review = {
            "task": "Cache the parsed config.",
            "taskSource": "ticket APP-7",
            "profile": {"kinds": ["feature", "fix"], "emergency": False, "stage": "released"},
            "areas": ["task", "correctness"],
            "areasSkipped": {"ux": "No user-facing change."},
        }
        (work / "review.json").write_text(json.dumps(review))
        status = self.review("status")
        self.assertIn("task: Cache the parsed config. (source: ticket APP-7)\n", status)
        self.assertIn("profile: kinds feature, fix; emergency False; stage released\n", status)
        self.assertIn("areas: task, correctness\n", status)
        self.assertIn("areas skipped:\n  ux: No user-facing change.\n", status)

    def test_status_prints_fields_and_criteria_files_of_the_triage_record(self):
        work, _state = self.init_review()
        review = {"task": "Tune wave 3.", "fields": ["level design"], "areas": ["task", "field-level-design"],
                  "criteriaFiles": {"level design": ".claude/review-criteria/level-design.md"}}
        (work / "review.json").write_text(json.dumps(review))

        status = self.review("status")

        self.assertIn("fields: level design\nareas: task, field-level-design\n"
                      "criteria files: level design .claude/review-criteria/level-design.md\n", status)

    def test_review_of_the_earlier_work_skill_is_outdated_and_only_status_and_finish_accept_it(self):
        work, state = self.init_review()
        for entry in state["files"]:
            del entry["lens"]
        (work / "state.json").write_text(json.dumps(state))
        expected_note = ("recorded by the earlier hey-review-my-work, which this version cannot continue; run finish, "
                         "then init to start the review again")

        status = self.review("status")
        error = self.read_review_error("mark", "triage")

        self.assertEqual(status, f"state: outdated\nwork dir: {work}\nreview: {expected_note}\n")
        self.assertEqual(error, f"error: {work}: {expected_note}\n")
        self.assertEqual(self.review("finish"), f"archived: {work.parent / '_done' / work.name} (in-progress)\n")

    def test_status_without_triage_record_prints_no_triage_lines(self):
        self.init_review()
        status = self.review("status")
        self.assertNotIn("task:", status)
        self.assertNotIn("profile:", status)
        self.assertNotIn("areas", status)

    def test_status_prints_areas_list_with_non_text_entry(self):
        work, _state = self.init_review()
        (work / "review.json").write_text(json.dumps({"areas": ["task", 3]}))
        status = self.review("status")
        self.assertIn("areas: task, 3\n", status)

    def test_status_first_line_names_review_state(self):
        self.assertEqual(self.review("status"), "state: none\n")
        work, _state = self.init_review()
        self.assertTrue(self.review("status").startswith("state: in-progress\n"))
        finding = {"id": "B1", "severity": "blocker"}
        (work / "review.json").write_text(json.dumps({"sections": {"correctness": {"findings": [finding]}}}))
        write_steps(work, ["fixes", "report"])
        self.assertTrue(self.review("status").startswith("state: findings-open\n"))
        finding["status"] = "fixed"
        (work / "review.json").write_text(json.dumps({"sections": {"correctness": {"findings": [finding]}}}))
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
                                      "result": "caught",
                                      "mutation": {"path": "src/app.py", "find": "return 2", "replace": "return 3"}})
        self.assertEqual(results[1]["change"], "src/app.py:1 adds spaces")
        self.assertEqual(results[2]["change"], "src/app.py missing text")
        self.assertIn("caught    src/app.py:2 returns 3  [app; log 1.log]", output)

    def create_worktree(self):
        return Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())

    def write_mutation_spec(self, work, entries):
        spec_path = work / "scratch" / "spec.json"
        spec_path.parent.mkdir(exist_ok=True)
        spec_path.write_text(json.dumps(entries))
        return spec_path

    def test_mutate_rerun_replaces_result_of_same_mutation_in_place(self):
        work, _state = self.init_review()
        self.create_worktree()
        check = f'"{sys.executable}" -c "exec(open(\'src/app.py\').read()); raise SystemExit(run() != 2)"'
        entry = {"group": "app", "path": "src/app.py", "command": check}
        spec = [
            dict(entry, find="return 2", replace="return 3", note="returns 3"),
            dict(entry, find="def run():", replace="def run():  ", note="adds spaces"),
        ]
        self.review("mutate", str(self.write_mutation_spec(work, spec)))

        self.review("mutate", str(self.write_mutation_spec(work, [dict(spec[0], note="returns 3 again")])))

        results = json.loads((work / "mutations.json").read_text())
        self.assertEqual([(result["change"], result["result"]) for result in results], [
            ("src/app.py:2 returns 3 again", "caught"), ("src/app.py:1 adds spaces", "survived"),
        ])

    def write_kill_spec(self, work, kill_signal):
        # The command passes on the unmutated file and stops review.py, its parent, only on the mutated one.
        command = f"if grep -q 'return 3' src/app.py; then kill -{kill_signal} $PPID; sleep 5; fi"
        entry = {"group": "app", "path": "src/app.py", "find": "return 2", "replace": "return 3",
                 "command": command, "note": "returns 3"}
        return self.write_mutation_spec(work, [entry])

    @unittest.skipIf(os.name == "nt", "kill and $PPID need a POSIX shell")
    def test_mutate_stopped_by_sigterm_restores_file_and_leaves_no_record(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        spec_path = self.write_kill_spec(work, "TERM")

        self.review("mutate", str(spec_path), expect=-signal.SIGTERM)

        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((work / "mutation-active.json").exists())

    @unittest.skipIf(os.name == "nt", "kill and $PPID need a POSIX shell")
    def test_mutate_killed_leaves_record_that_next_worktree_command_restores(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.review("mutate", str(self.write_kill_spec(work, "KILL")), expect=-9)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 3\n")
        self.assertIn("unfinished mutation: src/app.py", self.review("status").splitlines())

        output = self.review("patch", "save", "B1", expect=2)

        self.assertIn("restored the unfinished mutation of src/app.py", output)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertFalse((work / "mutation-active.json").exists())
        self.assertFalse((work / "fixes" / "B1.patch").exists())

    def test_worktree_commands_leave_mutation_of_running_mutate_in_place(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        (worktree / "src/app.py").write_text("def run():\n    return 3\n")
        original = base64.b64encode(b"def run():\n    return 2\n").decode("ascii")
        # This test process stands in for the mutate run that is still testing the mutation.
        record = {"path": "src/app.py", "original": original, "pid": os.getpid()}
        (work / "mutation-active.json").write_text(json.dumps(record))
        expected = f"mutate (process {os.getpid()}) is still testing a mutation of src/app.py; retry when it ends"
        for arguments in (["worktree", "create"], ["worktree", "reset"], ["worktree", "remove"],
                          ["patch", "save", "B1"]):
            with self.subTest(arguments=arguments):
                self.assertIn(expected, self.read_review_error(*arguments))
                self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 3\n")
                self.assertTrue((work / "mutation-active.json").is_file())

    def test_worktree_commands_stop_when_worktree_folder_is_missing(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        shutil.rmtree(worktree)
        spec_path = self.write_kill_spec(work, "TERM")
        expected = f"the worktree at {worktree} is missing; run worktree create"
        for arguments in (["patch", "save", "B1"], ["worktree", "reset"], ["mutate", str(spec_path)]):
            with self.subTest(arguments=arguments):
                self.assertIn(expected, self.read_review_error(*arguments))
        self.assertIn(f"worktree: {worktree} (missing)", self.review("status").splitlines())

    def test_worktree_create_recreates_missing_worktree(self):
        self.init_review()
        shutil.rmtree(self.create_worktree())

        output = self.review("worktree", "create")

        worktree = Path(output.split("worktree: ", 1)[1].split(" (", 1)[0].strip())
        self.assertIn("(recreated: was missing)", output)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 2\n")
        self.assertEqual(len(self.git(self.repo, "worktree", "list", "--porcelain").split("\n\n")), 2)

    def test_worktree_create_moves_unedited_worktree_to_current_code(self):
        self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 50\n")

        output = self.review("worktree", "create")

        self.assertEqual(output.strip(), f"worktree: {worktree} (updated to the current code)")
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 50\n")

    def test_worktree_create_refuses_to_move_edited_worktree(self):
        self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 50\n")
        self.write("src/app.py", "def run():\n    return 6\n", folder=worktree)

        error = self.read_review_error("worktree", "create")

        self.assertIn("the worktree has unsaved edits and the code changed; patch save or worktree reset first", error)
        self.assertEqual((worktree / "src/app.py").read_text(), "def run():\n    return 6\n")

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

    def test_check_list_reuses_result_recorded_by_archived_review(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.init_review()

        output = self.review("check", "list")

        self.assertIn("pytest  ->  3 passed", output)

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

    def start_session(self, session_id):
        """Starts a process that stands in for a Claude Code session until end_session; returns the environment of a
        command run in that session and the process."""
        process = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        self.addCleanup(self.end_session, process)
        return {**self.env, "CLAUDE_PID": str(process.pid), "CLAUDE_CODE_SESSION_ID": session_id}, process

    def end_session(self, process):
        """Ends the stand-in session; after the wait its pid no longer runs."""
        process.stdin.close()
        process.wait(timeout=10)

    def init_session_review(self, env, path):
        return self.init_review("--base", "HEAD", "--path", path, env=env)[0]

    def expect_held_line(self, work, session_id, process):
        """Returns the held: line of a review whose holder's session has no transcript, so it was last active when
        the hold began."""
        since = json.loads((work / "state.json").read_text())["holder"]["time"]
        return f"held: {work} by session {session_id} (pid {process.pid}), since {since}, last active {since}\n"

    def test_init_in_second_session_keeps_first_sessions_review_open(self):
        first_env, first_process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertNotIn("archived", output)
        self.assertIn(self.expect_held_line(first, "session-a", first_process), output)
        self.assertTrue((first / "state.json").is_file())

    def test_each_session_lists_only_its_own_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        self.init_session_review(first_env, "README.md")
        self.init_session_review(second_env, "src/new mod.py")

        first_list = self.review("list", env=first_env)
        second_list = self.review("list", env=second_env)

        self.assertEqual((("README.md" in first_list), ("src/new mod.py" in first_list)), (True, False))
        self.assertEqual((("README.md" in second_list), ("src/new mod.py" in second_list)), (False, True))

    def test_init_archives_review_of_ended_session(self):
        first_env, first_process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        self.end_session(first_process)

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertIn(f"archived the earlier review {first.name} (in-progress)", output)

    def test_init_archives_review_whose_holder_pid_runs_with_another_start_time(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        # A pid reused by a later process shows as the same pid with another start time.
        state = json.loads((first / "state.json").read_text())
        state["holder"]["start"] = "0"
        (first / "state.json").write_text(json.dumps(state))

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertIn(f"archived the earlier review {first.name} (in-progress)", output)

    def test_init_keeps_review_of_running_session_whose_memory_use_grew(self):
        # Stands in for a session that allocates memory once it reads a line, and says when it has.
        program = "import sys; sys.stdin.readline(); grown = bytearray(64_000_000); print('grown', flush=True); " \
                  "sys.stdin.read()"
        first_process = subprocess.Popen([sys.executable, "-c", program], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, text=True)
        self.addCleanup(first_process.stdout.close)
        self.addCleanup(self.end_session, first_process)
        first_env = {**self.env, "CLAUDE_PID": str(first_process.pid), "CLAUDE_CODE_SESSION_ID": "session-a"}
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        first_process.stdin.write("grow\n")
        first_process.stdin.flush()
        self.assertEqual(first_process.stdout.readline(), "grown\n")
        held_line = self.expect_held_line(first, "session-a", first_process)

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py", env=second_env)

        self.assertIn(held_line, output)

    def test_command_outside_claude_code_picks_newest_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        output = self.review("status")

        self.assertIn(f"work dir: {second}\n", output)

    def make_other_folder(self):
        """Returns a folder outside the reviewed repository, as the start folder of a session that reviews it."""
        folder = self.top / "other folder"
        folder.mkdir()
        return folder

    def test_session_finds_its_review_of_another_folder_after_a_clear(self):
        env, _process = self.start_session("session-a")
        work = self.init_session_review(env, "README.md")
        cleared_env = {**env, "CLAUDE_CODE_SESSION_ID": "session-a-cleared"}

        output = self.review("status", cwd=self.make_other_folder(), env=cleared_env)

        self.assertIn(f"work dir: {work}\nreviewed folder: {self.repo} (not the current folder)\n", output)

    def test_session_finds_no_review_of_another_folder_once_it_is_finished(self):
        env, _process = self.start_session("session-a")
        self.init_session_review(env, "README.md")
        self.review("finish", env=env)

        output = self.review("status", cwd=self.make_other_folder(), env=env)

        self.assertEqual(output, "state: none\n")

    def test_session_finds_no_review_of_another_folder_that_another_session_took(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        work = self.init_session_review(first_env, "README.md")
        self.review("--work", str(work), "take", env=second_env)

        output = self.review("status", cwd=self.make_other_folder(), env=first_env)

        self.assertEqual(output, "state: none\n")

    def test_init_outside_claude_code_keeps_review_a_running_session_holds(self):
        first_env, _process = self.start_session("session-a")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("init", "--base", "HEAD", "--path", "src/new mod.py")

        self.assertNotIn("archived", output)
        self.assertTrue((first / "state.json").is_file())

    def test_session_after_clear_goes_on_with_its_own_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        self.init_session_review(second_env, "src/new mod.py")
        cleared_env = {**first_env, "CLAUDE_CODE_SESSION_ID": "session-a-cleared"}

        output = self.review("status", env=cleared_env)

        self.assertIn(f"work dir: {first}\n", output)

    def test_session_takes_over_review_of_ended_session(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")
        self.end_session(first_process)

        output = self.review("status", env=third_env)

        self.assertIn(f"work dir: {first}\n", output)

    def test_status_of_session_without_review_names_reviews_other_sessions_hold(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("status", env=third_env)

        self.assertEqual(output, "state: none\n" + self.expect_held_line(first, "session-a", first_process))

    def test_held_line_shows_last_change_of_holder_transcript_as_last_active(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")
        transcript = self.top / "home" / ".claude" / "projects" / "user-repo" / "session-a.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("{}\n")
        last_change = datetime.datetime(2026, 1, 2, 3, 4, 5)
        os.utime(transcript, (last_change.timestamp(), last_change.timestamp()))
        since = json.loads((first / "state.json").read_text())["holder"]["time"]

        output = self.review("status", env=third_env)

        self.assertEqual(output, f"state: none\nheld: {first} by session session-a (pid {first_process.pid}), "
                                 f"since {since}, last active 2026-01-02T03:04:05\n")

    def test_status_names_reviews_other_sessions_hold_beside_this_sessions_review(self):
        first_env, first_process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        output = self.review("status", env=second_env)

        self.assertIn(f"work dir: {second}\n" + self.expect_held_line(first, "session-a", first_process), output)

    def test_command_of_session_without_review_names_reviews_other_sessions_hold(self):
        first_env, first_process = self.start_session("session-a")
        third_env, _process = self.start_session("session-c")
        first = self.init_session_review(first_env, "README.md")

        error = self.read_review_error("list", env=third_env)

        self.assertIn("no review of this session here; run init, or take a held review:\n"
                      + self.expect_held_line(first, "session-a", first_process), error)

    def test_take_moves_review_another_session_holds_to_this_session(self):
        first_env, first_process = self.start_session("session-a")
        second_env, second_process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")

        output = self.review("take", env=second_env)

        self.assertEqual(output, f"took: {first} from session session-a (pid {first_process.pid})\n")
        self.assertIn(f"work dir: {first}\n", self.review("status", env=second_env))
        self.assertEqual(self.review("status", env=first_env),
                         "state: none\n" + self.expect_held_line(first, "session-b", second_process))

    def test_take_of_review_no_session_holds_says_so(self):
        first = self.init_session_review(self.env, "README.md")
        second_env, _process = self.start_session("session-b")

        output = self.review("--work", str(first), "take", env=second_env)

        self.assertEqual(output, f"took: {first} (not held)\n")

    def test_take_of_review_this_session_holds_keeps_hold(self):
        first_env, _process = self.start_session("session-a")
        first = self.init_session_review(first_env, "README.md")
        holder = json.loads((first / "state.json").read_text())["holder"]

        output = self.review("--work", str(first), "take", env=first_env)

        self.assertEqual(output, f"took: {first} (already this session's)\n")
        self.assertEqual(json.loads((first / "state.json").read_text())["holder"], holder)

    def test_take_refuses(self):
        first_env, _process = self.start_session("session-a")
        finished = self.init_session_review(first_env, "README.md")
        self.review("finish", env=first_env)
        archived = finished.parent / "_done" / finished.name
        cases = [
            ("outside Claude Code", [], self.env, "take runs only inside a Claude Code session (no CLAUDE_PID)"),
            ("no held review", [], first_env, "no review held by another session here"),
            ("archived review", ["--work", str(archived)], first_env, f"{archived} is already archived"),
        ]
        for name, work_arguments, env, message in cases:
            with self.subTest(name):
                self.assertIn(message, self.read_review_error(*work_arguments, "take", env=env))

    def test_take_by_session_holding_its_own_review_refuses_and_leaves_held_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        error = self.read_review_error("take", env=second_env)

        self.assertIn(f"this session holds the review {second}; finish it first, then take", error)
        self.assertIn(f"work dir: {first}\n", self.review("status", env=first_env))

    def test_finish_archives_only_this_sessions_review(self):
        first_env, _process = self.start_session("session-a")
        second_env, _process = self.start_session("session-b")
        first = self.init_session_review(first_env, "README.md")
        second = self.init_session_review(second_env, "src/new mod.py")

        self.review("finish", env=first_env)

        self.assertTrue((first.parent / "_done" / first.name / "state.json").is_file())
        self.assertIn(f"work dir: {second}\n", self.review("status", env=second_env))

    CALC_LINES = [f"VALUE_{number} = {number}\n" for number in range(1, 13)]

    def edit_calc_line(self, worktree, index, text):
        edited = list(self.CALC_LINES)
        edited[index] = text
        self.write("src/calc.py", "".join(edited), folder=worktree)

    def save_calc_fixes(self, first_line, second_line):
        """Saves B1 and B2, each replacing one line of a 12-line file in the worktree; B2 is saved by hand when it
        conflicts with B1, as patch save refuses it."""
        self.write("src/calc.py", "".join(self.CALC_LINES))
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.edit_calc_line(worktree, *first_line)
        self.review("patch", "save", "B1")
        self.edit_calc_line(worktree, *second_line)
        if abs(first_line[0] - second_line[0]) <= 1:
            (work / "fixes" / "B2.patch").write_text(self.git(worktree, "diff") + "\n")
            self.git(worktree, "checkout", "--", "src/calc.py")
        else:
            self.review("patch", "save", "B2")
        return list(self.CALC_LINES)

    def test_patch_save_refuses_while_a_part_is_not_marked_and_keeps_the_fix(self):
        self.write("src/calc.py", "".join(self.CALC_LINES))
        work = self.write_one_group_review()
        worktree = self.create_worktree()
        self.edit_calc_line(worktree, 4, "VALUE_5 = 50\n")
        write_steps(work, ["triage", "baseline"])

        error = self.read_review_error("patch", "save", "B1")

        self.assertIn("patch save comes after group-1; save the findings and mark the parts that were read", error)
        self.assertEqual((worktree / "src/calc.py").read_text().splitlines()[4], "VALUE_5 = 50")

        write_steps(work, ["triage", "baseline", "group-1"])
        self.review("patch", "save", "B1")
        self.assertTrue((work / "fixes" / "B1.patch").is_file())

    def test_patch_save_refuses_a_fix_that_changes_or_touches_lines_of_another_finding(self):
        cases = ((4, "line 5"), (5, "line 6"))
        for index, lines in cases:
            with self.subTest(index=index):
                self.write("src/calc.py", "".join(self.CALC_LINES))
                work, _state = self.init_review()
                worktree = self.create_worktree()
                self.edit_calc_line(worktree, 4, "VALUE_5 = 50\n")
                self.review("patch", "save", "B1")
                self.edit_calc_line(worktree, index, "VALUE = 500\n")

                error = self.read_review_error("patch", "save", "B2")

                self.assertIn(f"not saved: fixes/B2.patch and fixes/B1.patch both change src/calc.py ({lines} of the "
                              "baseline), so they conflict when applied one after the other", error)
                self.assertIn("run patch save B1 (it replaces that patch), and set the solution patch of B2 to "
                              "fixes/B1.patch", error)
                self.assertFalse((work / "fixes" / "B2.patch").exists())
                self.assertEqual((worktree / "src/calc.py").read_text().splitlines()[index], "VALUE = 500")

    def test_patch_save_takes_separate_fixes_of_a_file_with_a_form_feed(self):
        self.write("src/page.py", "ONE = 1\n\f\nTHREE = 3\nFOUR = 4\nFIVE = 5\nSIX = 6\n")
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("src/page.py", "ONE = 1\n\f\nTHREE = 30\nFOUR = 4\nFIVE = 5\nSIX = 6\n", folder=worktree)
        self.review("patch", "save", "B1")
        self.write("src/page.py", "ONE = 1\n\f\nTHREE = 3\nFOUR = 4\nFIVE = 50\nSIX = 6\n", folder=worktree)

        self.review("patch", "save", "B2")

        self.assertEqual(sorted(path.name for path in (work / "fixes").iterdir()), ["B1.patch", "B2.patch"])

    def test_mark_fixes_refuses_patches_saved_by_hand_that_change_the_same_line(self):
        work = self.write_marked_review({"areas": ["correctness"]}, ["triage", "baseline", "group-1", "group-2",
                                                                     "seams"])
        (work / "fixes").mkdir()
        for finding_id, value in (("B1", "50"), ("B2", "500")):
            (work / "fixes" / f"{finding_id}.patch").write_text(
                "diff --git a/src/calc.py b/src/calc.py\n--- a/src/calc.py\n+++ b/src/calc.py\n"
                f"@@ -5 +5 @@\n-VALUE_5 = 5\n+VALUE_5 = {value}\n")

        error = self.read_review_error("mark", "fixes")

        self.assertIn("saved patches conflict when applied one after the other: fixes/B2.patch and fixes/B1.patch "
                      "both change src/calc.py (line 5 of the baseline)", error)
        self.assertNotIn("fixes", load_steps(work))

    def test_patch_save_refuses_a_second_change_of_a_binary_file(self):
        (self.repo / "src/icon.bin").write_bytes(b"\0first")
        work, _state = self.init_review()
        worktree = self.create_worktree()
        (worktree / "src/icon.bin").write_bytes(b"\0second")
        self.review("patch", "save", "B1")
        (worktree / "src/icon.bin").write_bytes(b"\0third")

        error = self.read_review_error("patch", "save", "B2")

        self.assertIn("fixes/B2.patch and fixes/B1.patch both change src/icon.bin (the whole file of the baseline)",
                      error)
        self.assertFalse((work / "fixes" / "B2.patch").exists())

    def test_apply_takes_a_finding_whose_solution_names_another_findings_patch(self):
        work, _state = self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.review("patch", "save", "B1")
        findings = [{"id": finding_id, "solutions": [{"patch": "fixes/B1.patch"}]} for finding_id in ("B1", "B2")]
        (work / "review.json").write_text(json.dumps({"sections": {"correctness": {"findings": findings}}}))

        first = self.review("apply", "all")
        second = self.review("apply", "B2")

        self.assertEqual(first.splitlines(), ["applied: B1 B2"])
        self.assertEqual(second.splitlines(), ["applied: none", "already applied: B2"])
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")

    def test_apply_merges_fix_whose_context_earlier_fix_changed(self):
        lines = self.save_calc_fixes((4, "VALUE_5 = 50\n"), (7, "VALUE_8 = 80\n"))

        output = self.review("apply", "all")

        expected = list(lines)
        expected[4], expected[7] = "VALUE_5 = 50\n", "VALUE_8 = 80\n"
        self.assertEqual(output.splitlines()[0], "applied: B1 B2")
        self.assertEqual((self.repo / "src/calc.py").read_text(), "".join(expected))

    def test_apply_reports_conflicting_fix_and_keeps_earlier_fix(self):
        # Fixes of the same line and of the next line both conflict, which is why patch save refuses both.
        for second_index in (4, 5):
            with self.subTest(second_index=second_index):
                lines = self.save_calc_fixes((4, "VALUE_5 = 50\n"), (second_index, "VALUE = 500\n"))
                staged_before = self.capture_user_state()[1]

                output = self.review("apply", "all", expect=1)

                expected = list(lines)
                expected[4] = "VALUE_5 = 50\n"
                self.assertEqual(output.splitlines(), [
                    "applied: B1", "failed: B2: conflicts with an earlier fix; apply by hand",
                ])
                self.assertEqual((self.repo / "src/calc.py").read_text(), "".join(expected))
                self.assertEqual(self.capture_user_state()[1], staged_before)

    def test_apply_rerun_skips_applied_fix(self):
        self.init_review()
        worktree = self.create_worktree()
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.review("patch", "save", "B1")
        self.review("apply", "all")

        output = self.review("apply", "all")

        self.assertEqual(output.splitlines(), ["applied: none", "already applied: B1"])
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")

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

    def test_check_list_keeps_results_after_docs_images_and_task_edits(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.write("README.md", "# App\n\nRewritten usage.\n")
        self.write("docs/images/shot.png", "not really a picture\n")
        self.write(".claude/tasks/sample/NOTES.md", "# Notes\n")
        self.assertIn("pytest  ->  3 passed", self.review("check", "list"))

    def test_check_list_drops_results_after_source_edit(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.assertEqual(self.review("check", "list"), "no recorded checks for the current code\n")

    def test_check_list_drops_results_after_document_edit_in_a_test_fixture_folder(self):
        self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        self.write("tests/fixtures/expected.md", "# Expected output\n")
        self.assertEqual(self.review("check", "list"), "no recorded checks for the current code\n")

    def test_check_list_matches_record_without_check_key_by_whole_tree(self):
        work, _state = self.init_review()
        self.review("check", "record", "pytest", "3 passed")
        state = json.loads((work / "state.json").read_text())
        self.assertEqual(len(state["checks"]), 1, "check record wrote no check")
        del state["checks"][0]["check_key"]
        (work / "state.json").write_text(json.dumps(state))
        self.assertIn("pytest  ->  3 passed", self.review("check", "list"))
        self.write("README.md", "# App\n\nRewritten usage.\n")
        self.assertEqual(self.review("check", "list"), "no recorded checks for the current code\n")

    def test_check_record_from_log_accepts_newer_docs(self):
        self.init_review()
        log = self.top / "round log.txt"
        log.write_text("build ok\n")
        now = time.time()
        os.utime(log, (now + 60, now + 60))
        os.utime(self.repo / "README.md", (now + 120, now + 120))
        self.review("check", "record", "npm run build", "ok", "--log", str(log))
        self.assertIn(f"npm run build  ->  ok  (from {log.resolve()})", self.review("check", "list"))

    def test_folder_review_keeps_checks_after_docs_edit(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)
        self.write("notes.md", "# Notes\n", folder=folder)
        self.init_review(cwd=folder)
        self.review("check", "record", "pytest", "1 passed", cwd=folder)
        self.write("notes.md", "# Notes, longer\n", folder=folder)
        self.assertIn("pytest  ->  1 passed", self.review("check", "list", cwd=folder))

    def test_saved_criteria_do_not_count_as_a_change_since_init(self):
        folder = self.top / "plain folder"
        self.write("a.py", "A = 1\n", folder=folder)
        for name, cwd in (("git", None), ("folder", folder)):
            with self.subTest(name):
                self.init_review(cwd=cwd)
                self.write(".claude/review-criteria/economy.md", "Field: economy\n", folder=cwd)

                status = self.review("status", cwd=cwd)

                self.assertIn("code since init: unchanged", status)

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
        self.assertNotIn(".gitignore", entries)
        self.assertIn("  unreferenced src/until.py\n", output)
        self.assertIn("  referenced   src/app.py  <- tests/test_app.py (import+name)\n", output)

    def test_test_map_reads_test_files_the_triage_moves_to_the_test_class(self):
        self.write("src/cart.py", "TOTAL = 0\n")
        self.write("checks/cart_check.py", "import cart\n")
        work, _state = self.init_review("--whole")
        moves = [{"glob": "checks/**", "class": "test", "reason": "the project's tests"}]
        (work / "review.json").write_text(json.dumps({"groups": [{"name": "cart", "files": ["src/cart.py"]}],
                                                      "classMoves": moves}))

        self.review("test-map")

        self.assertEqual(self.read_test_map(work)["src/cart.py"]["tests"],
                         [{"path": "checks/cart_check.py", "signals": ["import"]}])

    def test_test_map_leaves_out_source_files_the_change_deletes(self):
        work, state = self.init_review()
        self.group_all_source_files(work, state)

        self.review("test-map")

        self.assertEqual(sorted(self.read_test_map(work)), ["src/app.py", "src/extra file.py", "src/new mod.py"])

    def test_test_map_compares_names_by_one_key_and_links_sources_via_linked_sources(self):
        self.write("application/controllers/achievement_controller.php", "<?php\n")
        self.write("tests/AchievementControllerTest.php", "<?php\n")
        self.write("src/cart.py", "from prices import PRICE\n")
        self.write("src/prices.py", "PRICE = 2\n")
        self.write("tests/test_cart.py", "from cart import total\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        output = self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["application/controllers/achievement_controller.php"]["tests"],
                         [{"path": "tests/AchievementControllerTest.php", "signals": ["name"]}])
        self.assertEqual(entries["src/cart.py"]["tests"],
                         [{"path": "tests/test_cart.py", "signals": ["import", "name"]}])
        self.assertEqual(entries["src/prices.py"]["tests"],
                         [{"path": "tests/test_cart.py", "signals": ["via src/cart.py"]}])
        self.assertIn("  referenced   src/prices.py  <- tests/test_cart.py (via src/cart.py)\n", output)

    def test_test_map_adds_via_links_to_source_that_has_its_own_tests(self):
        self.write("src/cart.py", "from prices import PRICE\n")
        self.write("src/prices.py", "PRICE = 2\n")
        self.write("tests/test_cart.py", "from cart import total\n")
        self.write("tests/test_prices.py", "from prices import PRICE\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/prices.py"]["tests"], [
            {"path": "tests/test_prices.py", "signals": ["import", "name"]},
            {"path": "tests/test_cart.py", "signals": ["via src/cart.py"]},
        ])

    def test_test_map_links_nothing_through_a_stem_of_more_than_three_files(self):
        for folder in ("a", "b", "c", "d"):
            self.write(f"{folder}/utils.py", "VALUE = 1\n")
        self.write("src/cart.py", "import utils\n")
        self.write("tests/test_cart.py", "import cart\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual([entries[f"{folder}/utils.py"]["tests"] for folder in "abcd"], [[], [], [], []])

    def test_init_classes_compound_test_folders_as_tests(self):
        paths = {
            "functionaltests/helpers/Request.php": "test",
            "Assets/EditorTests/Spawn.cs": "test",
            "app/unit_tests/check.py": "test",
            "web/e2e/login.ts": "test",
            "application/helpers/url_helper.php": "source",
            "maps/map_ydtest/Loader.cs": "source",
            "Assets/Latests/Spawn.cs": "source",
        }
        for path in paths:
            self.write(path, "x\n")

        _work, state = self.init_review("--whole")

        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        self.assertEqual({path: classes.get(path) for path in paths}, paths)

    def test_test_map_links_many_sources_and_tests_each_by_its_own_signals(self):
        count = 200
        for number in range(count):
            self.write(f"src/unit{number}.py", f"VALUE = {number}\n")
            self.write(f"checks/test_case{number}.py", f"import unit{number}\nDATA = 'unit{(number + 1) % count}.py'\n")
        work, state = self.init_review("--whole")
        self.group_all_source_files(work, state)

        self.review("test-map")

        entries = self.read_test_map(work)
        self.assertEqual(entries["src/unit0.py"]["tests"], [
            {"path": "checks/test_case0.py", "signals": ["import"]},
            {"path": "checks/test_case199.py", "signals": ["path"]},
        ])
        self.assertEqual(entries["src/unit57.py"]["tests"], [
            {"path": "checks/test_case56.py", "signals": ["path"]},
            {"path": "checks/test_case57.py", "signals": ["import"]},
        ])
        linked = [len(entries[f"src/unit{number}.py"]["tests"]) for number in range(count)]
        self.assertEqual(linked, [2] * count)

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

    def test_new_names_lists_declarations_on_added_lines_with_base_mark(self):
        self.commit_files({"src/store.py": "data = {}\ncount = 0\n"})
        self.write("src/app.py", (
            "def run():\n    return 2\n# prose_words in a comment\ndata = 1\nlabel = 'string_word\\tsecond_word'\n"
            "\n\ndef fresh_helper(count):\n    return count\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 4 declared on added lines, 2 new words",
            "  data  variable  word in base (1 files)  src/app.py:4",
            "  label  variable  new word  src/app.py:5",
            "  fresh_helper  function  new word  uses 0  src/app.py:8",
            "  count  parameter  word in base (1 files)  src/app.py:8",
        ])

    def test_new_names_marks_exactly_new_words_among_thousands(self):
        self.commit_files({"src/base_names.py": "".join(f"BASE_{number} = {number}\n" for number in range(3000))})
        self.write("src/added.py", "".join(f"BASE_{number} = 1\nADDED_{number} = 2\n" for number in range(3000)))
        self.init_review("--base", "HEAD", "--path", "src/added.py")

        output = self.review("new-names").splitlines()

        new_words = {line.split()[0] for line in output if "  new word  " in line}
        self.assertEqual(output[0], "new names: 6000 declared on added lines, 3000 new words")
        self.assertEqual(new_words, {f"ADDED_{number}" for number in range(3000)})

    def test_new_names_word_rule_matches_git_grep_word_search(self):
        base_text = (
            "alphabet = 1\nbeta = 1\ngamma_ray and gammas\nx.delta()\ncall(_eps)\necho $zeta;\necho x$theta;\n"
            "$iota\n"
        )
        self.commit_files({"notes/base_words.txt": base_text})
        self.write("src/names.py", "alpha = 1\nbetamax = 1\ngamma = 1\ndelta = 1\n_eps = 1\niota = 1\n")
        self.write("src/names.php", "<?php\n$zeta = 1;\n$theta = 1;\n")
        self.init_review("--base", "HEAD", "--path", "src/names.py", "src/names.php")
        expected = {
            "alpha": "new word", "betamax": "new word", "gamma": "new word", "delta": "word in base (1 files)",
            "_eps": "word in base (1 files)", "iota": "word in base (1 files)", "$zeta": "word in base (1 files)",
            "$theta": "new word",
        }

        output = self.review("new-names").splitlines()

        marks = {line.split("  ")[1]: line.split("  ")[3] for line in output[1:]}
        self.assertEqual(marks, expected)
        for name, mark in expected.items():
            with self.subTest(name=name):
                grep = subprocess.run(["git", "-C", str(self.repo), "grep", "-q", "-w", "-F", "-e", name, "HEAD"],
                                      env=self.env)
                self.assertEqual(grep.returncode == 0, mark != "new word")

    def test_new_names_reports_data_and_large_files_it_did_not_search(self):
        self.commit_files({
            "data/app.yaml": "handler: data_only_name\n",
            "data/levels.csv": "name,count\ndata_only_name,1\n",
            "src/large.py": "# large_only_name\n" + "X = 1\n" * 360_000,
        })
        self.write("src/app.py", "def run():\n    return 2\n\n\ndata_only_name = 1\nlarge_only_name = 1\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 2 declared on added lines, 2 new words",
            "  data_only_name  variable  new word  src/app.py:5",
            "  large_only_name  variable  new word  src/app.py:6",
            "not searched: data files (2), files over 2 MB (1)",
        ])

    def test_new_names_in_merge_request_mode_reads_pushed_head_only(self):
        self.write("src/app.py", "def run():\n    pushed_total = 2\n    return pushed_total\n")
        self.git(self.repo, "commit", "--quiet", "-m", "pushed change", "--", "src/app.py")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("src/app.py", "def run():\n    local_total = 2\n    return local_total\n")
        self.init_review("--mr", "7")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 1 new words",
            "  pushed_total  variable  new word  src/app.py:2",
        ])

    def write_blocking_git(self):
        """Puts a git first on PATH whose cat-file --batch writes its PID to a FIFO and blocks; returns the FIFO."""
        real_git = shutil.which("git", path=self.env["PATH"])
        self.assertIsNotNone(real_git, "git is not on PATH")
        folder = self.top / "blocking git"
        folder.mkdir()
        fifo = self.top / "git.pid"
        os.mkfifo(fifo)
        wrapper = folder / "git"
        wrapper.write_text(
            "#!/bin/sh\n"
            'for argument in "$@"; do\n'
            '  if [ "$argument" = --batch ]; then echo $$ > "$PID_FIFO"; exec sleep 300; fi\n'
            "done\n"
            f'exec "{real_git}" "$@"\n'
        )
        wrapper.chmod(0o755)
        self.env.update(PATH=f"{folder}{os.pathsep}{self.env['PATH']}", PID_FIFO=str(fifo))
        return fifo

    def start_blocked_new_names(self):
        """Starts new-names with the blocking git; returns (review process, PID of the blocked git child)."""
        self.write("src/app.py", "def run():\n    blocked_name = 2\n    return blocked_name\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")
        fifo = self.write_blocking_git()
        reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reader)
        # A writer of the test's own keeps the FIFO from reading as ended before the git child opens it.
        idle_writer = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, idle_writer)
        process = subprocess.Popen([sys.executable, str(SCRIPT), "new-names"], cwd=self.repo, env=self.env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(process.stderr.close)
        ready, _writable, _failed = select.select([reader, process.stderr], [], [])
        if reader not in ready:
            process.wait()
            self.fail(f"review.py ended before git cat-file --batch started: {process.stderr.read().decode()}")
        child = int(os.read(reader, 64).decode().strip())
        self.addCleanup(self.kill_if_running, child)
        return process, child

    @staticmethod
    def kill_if_running(pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)

    @staticmethod
    def is_ended_or_killed(pid):
        """Tells whether a process on Linux is gone, a zombie, or holds a pending SIGKILL that ends it."""
        try:
            status = dict(line.split(":\t", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                          if ":\t" in line)
        except FileNotFoundError:
            return True
        kill_bit = 1 << (signal.SIGKILL - 1)
        pending = int(status["SigPnd"], 16) | int(status["ShdPnd"], 16)
        return status["State"].startswith(("Z", "X")) or bool(pending & kill_bit)

    @unittest.skipIf(os.name == "nt", "the test git is a POSIX shell script")
    def test_new_names_stopped_by_sigterm_stops_its_git_child_and_ends_by_sigterm(self):
        process, child = self.start_blocked_new_names()

        process.send_signal(signal.SIGTERM)

        self.assertEqual(process.wait(), -signal.SIGTERM)
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)

    @unittest.skipIf(os.name == "nt", "the test git is a POSIX shell script")
    def test_new_names_stopped_by_sigint_stops_its_git_child_and_ends_by_sigint(self):
        process, child = self.start_blocked_new_names()

        process.send_signal(signal.SIGINT)

        self.assertEqual(process.wait(), -signal.SIGINT)
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux kills a child when its parent dies")
    def test_new_names_killed_stops_its_git_child(self):
        process, child = self.start_blocked_new_names()

        process.kill()

        self.assertEqual(process.wait(), -signal.SIGKILL)
        self.assertTrue(self.is_ended_or_killed(child), f"git child {child} runs on after review.py was killed")

    def test_new_names_in_whole_review_lists_names_the_group_files_declare(self):
        self.write("src/Dispatch.cs", (
            "public sealed class Dispatcher\n{\n    // speed_note in m/s\n    private float speed = 1f;\n"
            "    public bool Send(Call call, int[] slots)\n    {\n        var url = \"http://x string_word\";\n"
            "        return call.Ready(speed);\n    }\n}\n"
        ))
        self.write("tools/calc.py", (
            "LIMIT = 3  # max_items\n\n\ndef scale(value, *rest, factor=2):\n    \"\"\"Scale value_name.\"\"\"\n"
            "    for item in rest:\n        value += item\n    return lambda extra: extra * factor\n"
        ))
        work, _state = self.init_review("--whole")
        groups = [{"name": "tools", "files": ["src/Dispatch.cs", "tools/calc.py"]},
                  {"name": "app", "files": ["src/app.py"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))

        output = self.review("new-names", "--group", "1")

        self.assertEqual(output.splitlines(), [
            "declared names: 13 in 2 files",
            "  Dispatcher  type  uses 0  src/Dispatch.cs:1",
            "  speed  field  uses 1, 0 in tests  src/Dispatch.cs:4",
            "  Send  method  uses 0  src/Dispatch.cs:5",
            "  call  parameter  src/Dispatch.cs:5",
            "  slots  parameter  src/Dispatch.cs:5",
            "  url  variable  src/Dispatch.cs:7",
            "  LIMIT  constant  uses 0  tools/calc.py:1",
            "  scale  function  uses 0  tools/calc.py:4",
            "  value  parameter  tools/calc.py:4",
            "  rest  parameter  tools/calc.py:4",
            "  factor  parameter  tools/calc.py:4",
            "  item  variable  tools/calc.py:6",
            "  extra  parameter  tools/calc.py:8",
        ])

    def list_whole_declared_names(self, path, text):
        """Returns the name lines `new-names` prints for one file in a whole review, without the header and without
        the uses column, which other tests cover."""
        self.write(path, text)
        work, _state = self.init_review("--whole", "--path", path)
        output = self.review("--work", str(work), "new-names").splitlines()
        self.assertTrue(output and output[0].startswith("declared names: "), output)
        return ["  ".join(field for field in line.split("  ") if not field.startswith("uses ")) for line in output[1:]]

    def test_new_names_in_whole_review_gives_each_declaration_its_kind(self):
        cases = {
            "python": ("src/cart.py", (
                "import json as codec\n"
                "MAX_SIZE = 3\n"
                "\n"
                "\n"
                "class Cart:\n"
                "    limit = 2\n"
                "\n"
                "    def total(self, items):\n"
                "        self.count = len(items)\n"
                "        first, *rest = items\n"
                "        squares = [value * value for value in rest]\n"
                "        with open('a') as handle:\n"
                "            match = handle.read()\n"
                "        try:\n"
                "            pass\n"
                "        except ValueError as error:\n"
                "            pass\n"
                "        for key, (entry, [low, high]), cache[slot] in pairs:\n"
                "            pass\n"
                "        result = compute(\n"
                "            retry=True,\n"
                "        )\n"
                "        return squares\n"
                "\n"
                "\n"
                "def helper(amount):\n"
                "    return amount\n"
            ), [
                "  codec  variable  src/cart.py:1",
                "  MAX_SIZE  constant  src/cart.py:2",
                "  Cart  type  src/cart.py:5",
                "  limit  field  src/cart.py:6",
                "  total  method  src/cart.py:8",
                "  items  parameter  src/cart.py:8",
                "  count  field  src/cart.py:9",
                "  first  variable  src/cart.py:10",
                "  rest  variable  src/cart.py:10",
                "  squares  variable  src/cart.py:11",
                "  value  variable  src/cart.py:11",
                "  handle  variable  src/cart.py:12",
                "  match  variable  src/cart.py:13",
                "  error  variable  src/cart.py:16",
                "  key  variable  src/cart.py:18",
                "  entry  variable  src/cart.py:18",
                "  low  variable  src/cart.py:18",
                "  high  variable  src/cart.py:18",
                "  result  variable  src/cart.py:20",
                "  helper  function  src/cart.py:26",
                "  amount  parameter  src/cart.py:26",
            ]),
            "typescript": ("src/client.ts", (
                "const LIMIT = 3;\n"
                "interface Options {\n"
                "    retries?: number;\n"
                "    timeout: number;\n"
                "}\n"
                "class Client {\n"
                "    #controller: AbortController;\n"
                "    private cache = new Map();\n"
                "    constructor(base: string) {}\n"
                "    fetch(path: string): Promise<Response> {\n"
                "        const { headers, body: content } = this.read(path);\n"
                "        const settings = {\n"
                "            method: 'GET',\n"
                "            mode: 'cors',\n"
                "        };\n"
                "        let count = 0;\n"
                "        const parse = (input: string): number => input.length;\n"
                "        return settings;\n"
                "    }\n"
                "}\n"
                "export function build(options: Options) {}\n"
                "export const load = (source: string): string | undefined => {\n"
                "    const trimmed = source.trim();\n"
                "    return trimmed;\n"
                "};\n"
                "export default {\n"
                "    retry: true,\n"
                "};\n"
                "export { load, type Options };\n"
            ), [
                "  LIMIT  constant  src/client.ts:1",
                "  Options  type  src/client.ts:2",
                "  retries  field  src/client.ts:3",
                "  timeout  field  src/client.ts:4",
                "  Client  type  src/client.ts:6",
                "  #controller  field  src/client.ts:7",
                "  cache  field  src/client.ts:8",
                "  base  parameter  src/client.ts:9",
                "  fetch  method  src/client.ts:10",
                "  path  parameter  src/client.ts:10",
                "  headers  variable  src/client.ts:11",
                "  content  variable  src/client.ts:11",
                "  settings  variable  src/client.ts:12",
                "  count  variable  src/client.ts:16",
                "  parse  variable  src/client.ts:17",
                "  input  parameter  src/client.ts:17",
                "  build  function  src/client.ts:21",
                "  options  parameter  src/client.ts:21",
                "  load  constant  src/client.ts:22",
                "  source  parameter  src/client.ts:22",
                "  trimmed  variable  src/client.ts:23",
            ]),
            "csharp": ("src/Dispatcher.cs", (
                "namespace Game.Units\n"
                "{\n"
                "    public class Dispatcher\n"
                "    {\n"
                "        private const int MaxUnits = 4;\n"
                "        private float speed = 1f;\n"
                "        public event Action Finished;\n"
                "        public int Count { get; set; }\n"
                "        public bool Send(Call call, int[] slots)\n"
                "        {\n"
                "            var order = new Order { Target = call, Units = slots };\n"
                "            foreach (KeyValuePair<string, int> entry in pairs) { }\n"
                "            return Ready(order, out var ready);\n"
                "        }\n"
                "    }\n"
                "}\n"
            ), [
                "  Dispatcher  type  src/Dispatcher.cs:3",
                "  MaxUnits  constant  src/Dispatcher.cs:5",
                "  speed  field  src/Dispatcher.cs:6",
                "  Finished  field  src/Dispatcher.cs:7",
                "  Count  field  src/Dispatcher.cs:8",
                "  Send  method  src/Dispatcher.cs:9",
                "  call  parameter  src/Dispatcher.cs:9",
                "  slots  parameter  src/Dispatcher.cs:9",
                "  order  variable  src/Dispatcher.cs:11",
                "  entry  variable  src/Dispatcher.cs:12",
                "  ready  variable  src/Dispatcher.cs:13",
            ]),
            "php": ("src/Order.php", (
                "<?php\n"
                "namespace App\\Models;\n"
                "use App\\Support\\Category;\n"
                "\n"
                "class Order\n"
                "{\n"
                "    const LIMIT = 5;\n"
                "    private $items = [];\n"
                "\n"
                "    public function total($rate, ...$extras)\n"
                "    {\n"
                "        $sum = 0;\n"
                "        foreach ($this->items as $key => $item) {\n"
                "            $sum += $item;\n"
                "        }\n"
                "        if (($cached = $this->read())) {\n"
                "            return $cached;\n"
                "        }\n"
                "        $map = [Category::BUILDING => 1];\n"
                "        return $sum * $rate;\n"
                "    }\n"
                "}\n"
            ), [
                "  Order  type  src/Order.php:5",
                "  LIMIT  constant  src/Order.php:7",
                "  $items  field  src/Order.php:8",
                "  total  method  src/Order.php:10",
                "  $rate  parameter  src/Order.php:10",
                "  $extras  parameter  src/Order.php:10",
                "  $sum  variable  src/Order.php:12",
                "  $key  variable  src/Order.php:13",
                "  $item  variable  src/Order.php:13",
                "  $cached  variable  src/Order.php:16",
                "  $map  variable  src/Order.php:19",
            ]),
        }
        for case, (path, text, expected) in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.list_whole_declared_names(path, text), expected)

    def test_new_names_with_group_refuses_without_recorded_groups(self):
        self.init_review()
        self.assertIn("record the reading groups in review.json before --group 1",
                      self.read_review_error("new-names", "--group", "1"))

    def test_new_names_counts_head_uses_of_new_functions_split_by_tests(self):
        self.write("src/app.py", (
            "def run():\n    return 2\n\n\ndef helper():\n    return 1\n\n\ndef unused(limit):\n"
            "    total = helper()\n    return total + helper()\n"
        ))
        self.write("tests/test_app.py", "from app import run\n\n\ndef test_helper():\n    assert helper() == 1\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 4 declared on added lines, 4 new words",
            "  helper  function  new word  uses 3, 1 in tests  src/app.py:5",
            "  unused  function  new word  uses 0  src/app.py:9",
            "  limit  parameter  new word  src/app.py:9",
            "  total  variable  new word  src/app.py:10",
        ])

    def test_new_names_pairs_renamed_names_and_lists_renamed_files(self):
        self.commit_files({
            "src/calc.py": (
                "def compute(items):\n    count = len(items)\n    if count > 2:\n        return count\n    return 0\n"
                "\n\ndef pair(a, b):\n    return a + b\n"
            ),
            "src/shapes.py": "".join(f"SHAPE_{number} = {number}\n" for number in range(10)),
        })
        self.write("src/calc.py", (
            "def compute(items):\n    total = len(items)\n    if total > 2:\n        return total\n    return 0\n"
            "\n\ndef pair(x, y):\n    return x + y\n"
        ))
        self.git(self.repo, "mv", "src/shapes.py", "src/forms.py")
        self.init_review("--base", "HEAD", "--path", "src")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 4 declared on added lines, 3 new words",
            "  total  variable  new word  src/calc.py:2",
            "  pair  function  word in base (1 files)  uses 0  src/calc.py:8",
            "  x  parameter  new word  src/calc.py:8",
            "  y  parameter  new word  src/calc.py:8",
            "renamed: 1 names, 1 files",
            "  count -> total  (3 lines)  src/calc.py:2",
            "  src/shapes.py -> src/forms.py",
        ])

    def test_new_names_leaves_out_old_name_that_becomes_two_new_names(self):
        self.commit_files({"src/calc.py": "count = 1\nvalue = count\nother = count\n"})
        self.write("src/calc.py", "count = 1\nvalue = amount\nother = total\n")
        self.init_review("--base", "HEAD", "--path", "src/calc.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 2 declared on added lines, 0 new words",
            "  value  variable  word in base (1 files)  src/calc.py:2",
            "  other  variable  word in base (1 files)  src/calc.py:3",
        ])

    def test_new_names_nearby_lists_changed_functions_with_parameters_and_untouched_locals(self):
        self.commit_files({
            "src/flow.py": (
                "def plan(orders, limit):\n    ready = []\n    for order in orders:\n        size = order.size\n"
                "        if size > limit:\n            continue\n        ready.append(order)\n    return ready\n"
                "\n\ndef other():\n    return 1\n"
            ),
            "src/Router.cs": (
                "public class Router\n{\n    public int Route(Call call, int depth)\n    {\n        var hops = 0;\n"
                "        if (call == null)\n        {\n            return hops;\n        }\n"
                "        return hops + depth;\n    }\n}\n"
            ),
        })
        self.write("src/flow.py", (
            "def plan(orders, limit):\n    ready = []\n    for order in orders:\n        size = order.size\n"
            "        if size > limit:\n            continue\n        ready.append(order.id)\n    return ready\n"
            "\n\ndef other():\n    return 1\n"
        ))
        self.write("src/Router.cs", (
            "public class Router\n{\n    public int Route(Call call, int depth)\n    {\n        var hops = 0;\n"
            "        if (call == null)\n        {\n            return hops;\n        }\n"
            "        return hops + depth + 1;\n    }\n}\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/flow.py", "src/Router.cs")

        output = self.review("new-names", "--nearby")

        self.assertEqual(output.splitlines(), [
            "changed functions: 2",
            "  src/Router.cs:3-11  Route(call, depth)  changed 1 of 9 lines",
            "    hops  variable",
            "  src/flow.py:1-8  plan(orders, limit)  changed 1 of 8 lines",
            "    ready  variable",
            "    order  variable",
            "    size  variable",
        ])

    def test_new_names_nearby_refuses_whole_review(self):
        self.init_review("--whole")
        self.assertIn("a whole review has no changed lines", self.read_review_error("new-names", "--nearby"))

    def test_comments_in_whole_review_lists_every_comment_unit_with_its_first_text_line(self):
        self.write("src/Dispatch.cs", (
            "class Dispatcher\n{\n    /* Sends units\n       to calls. */\n"
            "    string url = \"http://x\"; // default\n}\n"
        ))
        self.write("tools/calc.py", (
            "LIMIT = 3  # max\nTEXT = \"\"\"not # a comment\"\"\"\n\n\ndef scale():\n    \"\"\"Scale it.\"\"\"\n"
            "    return \"#\"\n\n\ndef shrink():\n    \"\"\"\n    Shrink it.\n    \"\"\"\n"
        ))
        self.init_review("--whole", "--path", "src/Dispatch.cs", "tools/calc.py")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments: 5 units in 2 of 2 files (code 0, task 0, doc 2, inline 3, directive 0, license 0)",
            "  tools/calc.py:6  doc  \"\"\"Scale it.\"\"\"",
            "  tools/calc.py:11-13  doc  Shrink it. (+2 lines)",
            "  src/Dispatch.cs:3-4  inline  /* Sends units (+1 lines)",
            "  src/Dispatch.cs:5  inline  string url = \"http://x\"; // default",
            "  tools/calc.py:1  inline  LIMIT = 3  # max",
        ])

    def test_comments_in_diff_review_lists_comment_units_on_added_lines_only(self):
        self.commit_files({"src/app.py": "# Old note.\ndef run():\n    return 2\n"})
        self.write("src/app.py", "# Old note.\ndef run():\n    # New note.\n    return 3  # three\n")
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments on added lines: 2 units in 1 of 1 files (code 0, task 0, doc 0, inline 2, directive 0, "
            "license 0)",
            "  src/app.py:3  inline  # New note.",
            "  src/app.py:4  inline  return 3  # three",
        ])

    def test_comments_sort_units_by_category_and_count_directives_and_licenses_only(self):
        self.write("src/job.py", (
            "# Copyright 2026 Example Ltd.\nimport os  # noqa: F401\n\n\ndef job(y):\n    \"\"\"Run the job.\"\"\"\n"
            "    # x = compute(y)\n    total = os.sep\n    # TODO(ana): retry\n    total += y\n"
            "    # Keeps the total small.\n    return total\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/job.py")
        header = "comments on added lines: 6 units in 1 of 1 files (code 1, task 1, doc 1, inline 1, directive 1, " \
                 "license 1)"
        listed = [
            "  src/job.py:7  code  # x = compute(y)",
            "  src/job.py:9  task  # TODO(ana): retry",
            "  src/job.py:6  doc  \"\"\"Run the job.\"\"\"",
            "  src/job.py:11  inline  # Keeps the total small.",
        ]
        counted_only = [
            "  src/job.py:2  directive  import os  # noqa: F401",
            "  src/job.py:1  license  # Copyright 2026 Example Ltd.",
        ]
        cases = {"default": ([], listed), "all": (["--all"], listed + counted_only)}
        for case, (options, expected) in cases.items():
            with self.subTest(case=case):
                output = self.review("comments", *options)

                self.assertEqual(output.splitlines(), [header, *expected])

    def test_comments_count_annotation_only_doc_blocks_as_directives(self):
        self.write("src/SlotTest.php", (
            "<?php\nclass SlotTest\n{\n    /**\n     * @dataProvider cases\n     */\n    public function testA() {}\n"
            "\n    /** @return int the count of free slots */\n    public function count() {}\n}\n"
        ))
        self.init_review("--whole", "--path", "src/SlotTest.php")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments: 2 units in 1 of 1 files (code 0, task 0, doc 1, inline 0, directive 1, license 0)",
            "  src/SlotTest.php:9  doc  /** @return int the count of free slots */",
        ])

    def test_comments_nearby_lists_unchanged_units_in_and_above_changed_functions(self):
        self.commit_files({"src/app.py": (
            "# Runs the job.\ndef run(items):\n    # Sum first.\n    total = sum(items)  # type: ignore\n"
            "    return total\n\n\n# Other helper.\ndef other():\n    # Untouched.\n    return 1\n"
        )})
        self.write("src/app.py", (
            "# Runs the job.\ndef run(items):\n    # Sum first.\n    total = sum(items)  # type: ignore\n"
            "    return total + 1\n\n\n# Other helper.\ndef other():\n    # Untouched.\n    return 1\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/app.py")

        output = self.review("comments", "--nearby")

        self.assertEqual(output.splitlines(), [
            "comments near changed functions: 2 units in 1 functions (1 directive or license units not listed)",
            "  src/app.py:1  inline  # Runs the job.",
            "  src/app.py:3  inline  # Sum first.",
        ])

    def test_comments_stale_names_lists_removed_names_and_literals_left_in_comments(self):
        self.commit_files({
            "src/calc.py": (
                "def old_total(items):\n    return sum(items)\n\n\nRETRY = \"retry_limit\"\n"
                "DEFAULT = \"fast_mode\"\nMESSAGE = \"retry later\"\n\n\ndef keep():\n    return 1\n"
            ),
            "src/notes.py": (
                "# old_total sums the list.\n# Reads retry_limit from config.\ndef show():\n"
                "    return keep()  # keep is used\n\n\nmode = \"fast_mode\"  # fast_mode is default\n"
                "# Then retry later.\n"
            ),
        })
        self.write("src/calc.py", "def keep():\n    return 1\n")
        self.init_review("--base", "HEAD", "--path", "src/calc.py")

        output = self.review("comments", "--stale-names")

        self.assertEqual(output.splitlines(), [
            "stale names: 2 of 6 found in comments (5 removed or renamed names, 1 literals)",
            "  old_total  src/notes.py:1  # old_total sums the list.",
            "  \"retry_limit\"  src/notes.py:2  # Reads retry_limit from config.",
        ])

    def test_comments_nearby_and_stale_names_refuse_whole_review(self):
        self.init_review("--whole")
        for option in ("--nearby", "--stale-names"):
            with self.subTest(option=option):
                self.assertIn("a whole review has no changed lines", self.read_review_error("comments", option))

    def list_whole_comment_lines(self, path, text, extra_files=None):
        """Returns the line numbers of the comment units `comments` lists for one file in a whole review."""
        for extra_path, extra_text in (extra_files or {}).items():
            self.write(extra_path, extra_text)
        self.write(path, text)
        work, _state = self.init_review("--whole", "--path", path)
        output = self.review("--work", str(work), "comments", "--all").splitlines()
        self.assertTrue(output and output[0].startswith("comments: "), output)
        prefix = f"  {path}:"
        numbers = []
        for line in output[1:]:
            self.assertTrue(line.startswith(prefix), line)
            first, _dash, last = line.removeprefix(prefix).split()[0].partition("-")
            numbers += range(int(first), int(last or first) + 1)
        return sorted(numbers)

    def test_comments_follow_string_forms_of_each_language(self):
        cases = {
            "csharp verbatim string ending in a backslash": (
                "src/Paths.cs", 'class Paths\n{\n    string root = @"C:\\dir\\"; // real\n    int depth = 1;\n}\n',
                [3],
            ),
            "csharp raw string over three lines": (
                "src/Raw.cs", 'var text = """\n    // not a comment\n    """;\n// real\n', [4],
            ),
            "typescript template literal over lines": (
                "src/template.ts", "const text = `first\n// not a comment\nlast`; // real\nconst next = 1;\n", [3],
            ),
            "typescript template literal with an interpolation": (
                "src/interpolated.ts", "const text = `a ${items.map((item) => `<${item}>`)} b`; // real\n", [1],
            ),
            "typescript regex literal holding a slash and a star": (
                "src/pattern.ts", "const pattern = /\\/*/g;\nconst next = 1;\n// real\n", [3],
            ),
            "typescript division is not a regex literal": (
                "src/ratio.ts", "const ratio = total / count; // real\nconst half = ratio / 2;\n", [1],
            ),
            "php heredoc": (
                "src/query.php", "<?php\n$sql = <<<SQL\nSELECT 1 # not a comment\nSQL;\n# real\n", [5],
            ),
            "php string over lines": (
                "src/multi.php", "<?php\n$sql = \"SELECT a\n  # not a comment\n  FROM t\";\n// real\n", [5],
            ),
            "python f-string holding a hash": (
                "src/fstring.py", "value = f\"{'#'}\"  # real\n", [1],
            ),
            "line holding only a block opening": (
                "src/Block.cs", "/*\n text\n */\nint depth = 1;\n", [1, 2, 3],
            ),
            "css url holding two slashes": (
                "src/site.css", "a { background: url(http://x/y.png); }\n/* real */\n", [2],
            ),
            "nested rust block comment": (
                "src/lib.rs", "/* outer\n/* inner */\nstill outer */\nfn main() {}\n", [1, 2, 3],
            ),
        }
        for case, (path, text, expected) in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.list_whole_comment_lines(path, text), expected)

    def test_php_hash_bracket_is_a_comment_only_below_php_8(self):
        cases = {
            "php 8 attribute": ('{"require": {"php": "^8.1"}}', []),
            "php 7 comment": ('{"require": {"php": "^7.1"}}', [3]),
            "no composer file: attribute": (None, []),
        }
        for case, (composer, expected) in cases.items():
            with self.subTest(case=case):
                extra = {f"{case}/composer.json": composer} if composer else {}
                text = "<?php\nclass Routes {\n    #[Route('/x')]\n    public function show() {}\n}\n"
                self.assertEqual(self.list_whole_comment_lines(f"{case}/src/Routes.php", text, extra), expected)

    def commit_renamed_function(self):
        self.commit_files({
            "src/calc.py": (
                "def compute_total(items):\n    return sum(items)\n\n\ndef keep_me():\n    return compute_total([])\n"
            ),
            "src/other.py": "from calc import keep_me\n",
            "docs/usage.md": "Call compute_total for sums.\n",
            "config/app.yaml": "handler: compute_total\n",
            "data/jobs.json": '{"handler": "compute_total"}\n',
        })
        self.write(
            "src/calc.py", "def sum_items(items):\n    return sum(items)\n\n\ndef keep_me():\n    return sum_items([])\n",
        )

    def test_listing_names_a_language_it_found_nothing_in_as_not_checked(self):
        self.commit_files({"src/view.erl": "start() -> ok.\n", "src/old.erl": "stop() -> ok.\n"})
        self.write("src/view.erl", "% view\nstart() -> error.\n")
        (self.repo / "src/old.erl").unlink()
        self.init_review("--base", "HEAD", "--path", "src")
        cases = {
            ("new-names",): ["not checked: no declared name found in 2 files .erl"],
            ("new-names", "--nearby"): ["not checked: no function found in 2 files .erl"],
            ("removed-names",): ["not checked: no declared name found in 2 files .erl"],
            ("comments",): ["not checked: no comment found in 2 files .erl"],
            ("comments", "--nearby"): ["not checked: no function found in 2 files .erl",
                                       "not checked: no comment found in 2 files .erl"],
            ("comments", "--stale-names"): ["not checked: no declared name found in 2 files .erl",
                                            "not checked: no comment found in 2 files .erl"],
        }
        for arguments, expected in cases.items():
            with self.subTest(" ".join(arguments)):
                output = self.review(*arguments).splitlines()
                self.assertEqual(expected, [line for line in output if line.startswith("not checked")])

    def test_listing_of_a_language_it_knows_reports_zero_without_a_not_checked_line(self):
        self.commit_files({"src/main.py": "print(1)\n", "src/tool.rb": "def run\nend\n", "src/data.json": "{}\n"})
        self.write("src/main.py", "print(2)\n")
        self.write("src/tool.rb", "def run\n  1\nend\n")
        self.init_review("--base", "HEAD", "--path", "src/main.py", "--path", "src/tool.rb")

        output = self.review("new-names") + self.review("comments")

        self.assertIn("new names: 0 declared on added lines", output)
        self.assertNotIn("not checked", output)

    def test_removed_names_lists_declarations_gone_from_head_code_with_docs_and_config_hits(self):
        self.commit_renamed_function()
        self.init_review("--base", "HEAD")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines(), [
            "removed names: 1 of 2 declared on deleted lines",
            "  compute_total  function  src/calc.py:1  renamed to sum_items  still in docs, config or data: "
            "docs/usage.md:1 (+1 more)",
            "not searched: data files (1)",
        ])

    def test_removed_names_with_data_option_also_names_data_files(self):
        self.commit_renamed_function()
        self.init_review("--base", "HEAD")

        output = self.review("removed-names", "--data")

        self.assertEqual(output.splitlines(), [
            "removed names: 1 of 2 declared on deleted lines",
            "  compute_total  function  src/calc.py:1  renamed to sum_items  still in docs, config or data: "
            "docs/usage.md:1 (+2 more)",
        ])

    def test_removed_names_skips_comment_words_and_removed_uses(self):
        self.commit_files({
            "src/tools.py": (
                "import json\n\n\ndef old_helper():\n    return 1\n\n\n# Widget handles drawing\ndef keep():\n"
                "    return json.dumps({})\n"
            ),
            "README.md": "# App\n\nCall old_helper first.\n",
        })
        self.write("src/tools.py", "import json\n\n\ndef keep():\n    return 0\n")
        self.init_review("--base", "HEAD", "--path", "src/tools.py")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines(), [
            "removed names: 1 of 1 declared on deleted lines",
            "  old_helper  function  src/tools.py:4  still in docs, config or data: README.md:3",
        ])

    def test_removed_names_searches_a_vendor_folder_the_repository_declares_its_own(self):
        self.commit_files({
            "src/tools.py": "def old_helper():\n    return 1\n\n\ndef keep():\n    return 0\n",
            "vendor/ours/use.py": "from tools import old_helper\n\nold_helper()\n",
            ".gitattributes": "vendor/ours/** -linguist-vendored\n",
        })
        self.write("src/tools.py", "def keep():\n    return 0\n")
        self.init_review("--base", "HEAD", "--path", "src/tools.py")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines()[0], "removed names: 0 of 1 declared on deleted lines")

    def test_removed_names_in_merge_request_mode_reads_pushed_head_only(self):
        self.commit_renamed_function()
        self.git(self.repo, "stash", "--quiet")
        self.git(self.repo, "push", "--quiet", "--force", "origin", "feature:main")
        self.git(self.repo, "stash", "pop", "--quiet")
        self.commit("rename compute_total")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("src/calc.py", "def sum_items(items):\n    return sum(items)\n")
        self.init_review("--mr", "7")

        output = self.review("removed-names")

        self.assertEqual(output.splitlines()[0], "removed names: 1 of 2 declared on deleted lines")
        self.assertNotIn("keep_me", output)

    def test_removed_names_refuses_whole_review(self):
        self.init_review("--whole")
        self.assertIn("a whole review has no base", self.read_review_error("removed-names"))

    def write_warning_file(self, name, form, entries):
        """Writes (path, line, column, rule, message) entries outside the repository as SARIF or as text lines.

        form "sarif" gives paths relative to a base id, "sarif-absolute" file:// URIs, "colon" lines
        path:line:col: rule message, "parenthesis" lines path(line,col): warning rule: message.
        """
        warning_path = self.top / name
        if form.startswith("sarif"):
            results = []
            for path, line, column, rule, message in entries:
                location = {"uri": (self.repo / path).as_uri()} if form == "sarif-absolute" else {
                    "uri": path, "uriBaseId": "SRC"}
                region = {"startLine": line, "startColumn": column}
                results.append({"ruleId": rule, "message": {"text": message}, "locations": [
                    {"physicalLocation": {"artifactLocation": location, "region": region}}]})
            run = {"originalUriBaseIds": {"SRC": {"uri": self.repo.as_uri() + "/"}}, "results": results}
            warning_path.write_text(json.dumps({"version": "2.1.0", "runs": [run]}))
        elif form == "colon":
            warning_path.write_text("".join(f"{p}:{l}:{c}: {r} {m}\n" for p, l, c, r, m in entries))
        else:
            warning_path.write_text("".join(f"{p}({l},{c}): warning {r}: {m}\n" for p, l, c, r, m in entries))
        return warning_path

    # Per form: the message prefix the listing keeps and the header label of entries it cannot read.
    WARNING_FORMS = {
        "sarif": ("", "unplaced results"), "sarif-absolute": ("", "unplaced results"),
        "colon": ("", "unread lines"), "parenthesis": ("warning: ", "unread lines"),
    }

    def review_moved_line(self):
        """Reviews src/calc.py, where line 2 is added, line 3 moved from base line 9 and line 7 unchanged."""
        self.commit_files({"src/calc.py": (
            "import os\n\n\ndef total(items):\n    unused = 1\n    return sum(items)\n\n\nvalue = compute(1)\n"
        )})
        self.write("src/calc.py", (
            "import os\nimport sys\nvalue = compute(1)\n\n\ndef total(items):\n    unused = 1\n    return sum(items)\n"
        ))
        self.init_review("--base", "HEAD", "--path", "src/calc.py")

    def write_moved_line_warnings(self, form):
        """Returns (head file, base file) for review_moved_line: head warns on lines 2, 3 and 7, base on line 9."""
        head = self.write_warning_file(f"head-{form}.txt", form, [
            ("src/calc.py", 2, 1, "F401", "'sys' imported but unused"),
            ("src/calc.py", 3, 9, "F821", "undefined name 'compute'"),
            ("src/calc.py", 7, 5, "F841", "local variable 'unused' is assigned to but never used"),
        ])
        base = self.write_warning_file(f"base-{form}.txt", form, [
            ("src/calc.py", 9, 9, "F821", "undefined name 'compute'"),
        ])
        return head, base

    def test_new_warnings_on_added_lines_lists_entries_base_lacks_after_line_moves(self):
        self.review_moved_line()
        for form, (prefix, unread_label) in self.WARNING_FORMS.items():
            with self.subTest(form=form):
                head, base = self.write_moved_line_warnings(form)

                output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "added")

                self.assertEqual(output.splitlines(), [
                    f"new warnings: 1 of 3 head entries (1 outside the filter, 1 also in base, 0 {unread_label})",
                    f"  src/calc.py:2:1  F401  {prefix}'sys' imported but unused",
                ])

    def test_new_warnings_in_changed_files_lists_entries_on_unchanged_lines_too(self):
        self.review_moved_line()
        for form, (prefix, unread_label) in self.WARNING_FORMS.items():
            with self.subTest(form=form):
                head, base = self.write_moved_line_warnings(form)

                output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "file")

                self.assertEqual(output.splitlines(), [
                    f"new warnings: 2 of 3 head entries (0 outside the filter, 1 also in base, 0 {unread_label})",
                    f"  src/calc.py:2:1  F401  {prefix}'sys' imported but unused",
                    f"  src/calc.py:7:5  F841  {prefix}local variable 'unused' is assigned to but never used",
                ])

    def test_new_warnings_matches_base_entry_by_line_text_and_message_without_numbers(self):
        self.review_moved_line()
        head = self.write_warning_file("head.txt", "colon", [("src/calc.py", 7, 5, "E501", "line too long (82 > 79)")])
        cases = {
            "same line text at another number": ((5, "line too long (82 > 79)"), "0 of 1", "1 also in base"),
            "other line text": ((6, "line too long (82 > 79)"), "1 of 1", "0 also in base"),
            "message differs in numbers only": ((5, "line too long (91 > 88)"), "0 of 1", "1 also in base"),
        }
        for name, ((base_line, base_message), listed, in_base) in cases.items():
            with self.subTest(name):
                base_entry = ("src/calc.py", base_line, 5, "E501", base_message)
                base = self.write_warning_file("base.txt", "colon", [base_entry])

                output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "file")

                self.assertEqual(
                    output.splitlines()[0],
                    f"new warnings: {listed} head entries (0 outside the filter, {in_base}, 0 unread lines)",
                )

    def test_new_warnings_matches_base_entry_under_old_path_of_renamed_file(self):
        self.commit_files({"src/legacy.py": "def total(items):\n    unused = 1\n    return sum(items)\n"})
        self.git(self.repo, "mv", "src/legacy.py", "src/modern.py")
        self.init_review("--base", "HEAD", "--path", "src")
        message = "local variable 'unused' is assigned to but never used"
        head = self.write_warning_file("head.txt", "colon", [("src/modern.py", 2, 5, "F841", message)])
        base = self.write_warning_file("base.txt", "colon", [("src/legacy.py", 2, 5, "F841", message)])

        output = self.review("new-warnings", "--head", str(head), "--base", str(base), "--filter", "file")

        self.assertEqual(output.splitlines(), [
            "new warnings: 0 of 1 head entries (0 outside the filter, 1 also in base, 0 unread lines)",
        ])

    def test_new_warnings_counts_lines_it_cannot_read(self):
        self.review_moved_line()
        head, _base = self.write_moved_line_warnings("colon")
        head.write_text(head.read_text() + "Found 3 errors.\n\nsrc/calc.py has no line number\n")

        output = self.review("new-warnings", "--head", str(head))

        self.assertEqual(output.splitlines()[0],
                         "new warnings: 2 of 3 head entries (1 outside the filter, 0 also in base, 2 unread lines)")

    def test_new_warnings_in_whole_review_lists_head_entries_of_reviewed_files(self):
        self.write("tools/calc.py", "import sys\n")
        self.init_review("--whole", "--path", "tools")
        head = self.write_warning_file("head.txt", "colon", [
            ("tools/calc.py", 1, 1, "F401", "'sys' imported but unused"),
            ("/elsewhere/other.py", 1, 1, "F401", "'os' imported but unused"),
        ])

        output = self.review("new-warnings", "--head", str(head))

        self.assertEqual(output.splitlines(), [
            "new warnings: 1 of 2 head entries (1 outside the filter, 0 also in base, 0 unread lines)",
            "  tools/calc.py:1:1  F401  'sys' imported but unused",
        ])

    def test_new_warnings_rejects_unreadable_input(self):
        cases = {
            "missing file": (None, "cannot read warning file"),
            "broken JSON": ('{"runs": [', "is not valid JSON"),
            "SARIF without runs": ('{"version": "2.1.0"}', "is not SARIF: it has no runs list"),
        }
        self.init_review()
        for name, (content, reason) in cases.items():
            with self.subTest(name):
                warning_path = self.top / f"{name}.json"
                if content is not None:
                    warning_path.write_text(content)

                error = self.read_review_error("new-warnings", "--head", str(warning_path))

                self.assertIn(reason, error)

    def test_new_warnings_in_whole_review_refuses_base_and_filter(self):
        head = self.top / "head.txt"
        head.write_text("")
        self.init_review("--whole")
        cases = {
            "filter": (["--filter", "file"], "a whole review has no changed lines"),
            "base": (["--base", str(head)], "a whole review has no base"),
        }
        for name, (options, reason) in cases.items():
            with self.subTest(name):
                self.assertIn(reason, self.read_review_error("new-warnings", "--head", str(head), *options))

    SHIP_ORDER = (
        "def ship_order(order, carrier):\n"
        "    weight = sum(item.weight for item in order.items)\n"
        "    if weight > carrier.limit:\n"
        "        raise ValueError(\"too heavy\")\n"
        "    label = carrier.make_label(order.address, weight)\n"
        "    order.mark_shipped(label)\n"
        "    return label\n"
    )

    def test_copies_lists_added_block_equal_to_existing_code_after_whitespace_and_comments(self):
        self.commit_files({
            "src/orders.py": self.SHIP_ORDER,
            "src/Other.cs": "class Other { void Pick(int kind) { Run(kind);\n"
                            "        break;\n    }\n\n    {\n        break;\n    }\n}\n}\n",
        })
        self.write("src/returns.py", (
            "def handle_return(order, carrier):\n"
            "    # Same steps as shipping.\n"
            "    weight = sum( item.weight for item in order.items )\n"
            "    if weight > carrier.limit:\n"
            "        raise ValueError(\"too heavy\")  # guard\n"
            "    label = carrier.make_label(order.address, weight)\n"
            "    order.mark_shipped(label)\n"
            "    return label\n"
        ))
        self.write("src/Switch.cs", "class Switcher { void Choose(int mode) { Stop(mode);\n"
                                    "        break;\n    }\n\n    {\n        break;\n    }\n}\n}\n")
        self.init_review("--base", "HEAD", "--path", "src/returns.py", "src/Switch.cs")

        output = self.review("copies")

        self.assertEqual(output.splitlines(), [
            "copies: 1 of 2 blocks have copies (5+ equal code lines)",
            "  src/returns.py:3-8  copy at src/orders.py:2-7 (6 lines)",
        ])

    def test_copies_leave_out_equal_import_and_namespace_lines(self):
        cases = {
            "csharp": ("src/{}.cs", "using System;\nusing System.Linq;\nusing UnityEngine;\nusing UnityEngine.UI;\n\n"
                       "namespace Game.Ui\n{\n", "    public class {0}\n    {{\n        int {0}Count;\n"
                       "        string {0}Name;\n        float {0}Size;\n    }}\n}}\n"),
            "python": ("src/{}.py", "import os\nimport sys\nfrom collections import OrderedDict\n"
                       "from pathlib import Path, PurePath\nimport json, logging\n\n",
                       "{0}_count = 0\n{0}_name = ''\n{0}_size = 1\n{0}_kind = 2\n{0}_mode = 3\n"),
        }
        for name, (path_form, header, body_form) in cases.items():
            with self.subTest(name):
                self.commit_files({path_form.format("first"): header + body_form.format("first")})
                self.write(path_form.format("second"), header + body_form.format("second"))
                work, _state = self.init_review("--base", "HEAD", "--path", path_form.format("second"))

                output = self.review("--work", str(work), "copies")

                self.assertEqual(output.splitlines(), ["copies: 0 of 1 blocks have copies (5+ equal code lines)"])

    def test_copies_compare_string_contents_unless_renamed(self):
        def make_checks(prefixes):
            lines = "".join(f'        type_id.startswith("{prefix}") or\n' for prefix in prefixes)
            return f"def is_depot(type_id):\n    return (\n{lines}        False\n    )\n"
        self.commit_files({"src/depots.py": make_checks(["B_CAR_A", "B_CAR_B", "B_CAR_C", "B_CAR_D", "B_CAR_E"])})
        self.write("src/more_depots.py", make_checks(["B_TRUCK_A", "B_TRUCK_B", "B_TRUCK_C", "B_TRUCK_D", "B_TRUCK_E"]))
        self.init_review("--base", "HEAD", "--path", "src/more_depots.py")
        cases = {
            "exact": ([], ["copies: 0 of 1 blocks have copies (5+ equal code lines)"]),
            "renamed": (["--renamed"], [
                "copies: 1 of 1 blocks have copies (5+ equal code lines)",
                "  src/more_depots.py:1-9  copy at src/depots.py:1-9 (9 lines)",
            ]),
        }
        for name, (options, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.review("copies", *options).splitlines(), expected)

    def test_copies_with_renamed_option_also_lists_copies_with_renamed_identifiers(self):
        self.commit_files({"src/orders.py": self.SHIP_ORDER})
        self.write("src/returns.py", self.SHIP_ORDER.replace("ship_order", "handle_return")
                   .replace("weight", "mass").replace("label", "tag"))
        self.init_review("--base", "HEAD", "--path", "src/returns.py")
        cases = {
            "exact": ([], ["copies: 0 of 1 blocks have copies (5+ equal code lines)"]),
            "renamed": (["--renamed"], [
                "copies: 1 of 1 blocks have copies (5+ equal code lines)",
                "  src/returns.py:1-7  copy at src/orders.py:1-7 (7 lines)",
            ]),
        }
        for name, (options, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.review("copies", *options).splitlines(), expected)

    def test_copies_leaves_out_files_over_2_mb(self):
        self.commit_files({"src/large.py": self.SHIP_ORDER + "X = 1\n" * 360_000})
        self.write("src/returns.py", self.SHIP_ORDER.replace("ship_order", "handle_return"))
        self.init_review("--base", "HEAD", "--path", "src/returns.py")

        output = self.review("copies")

        self.assertEqual(output.splitlines(), [
            "copies: 0 of 1 blocks have copies (5+ equal code lines)",
            "not searched: files over 2 MB (1)",
        ])

    def test_copies_in_whole_review_compares_each_group_file_whole(self):
        self.commit_files({"src/orders.py": self.SHIP_ORDER, "src/returns.py": self.SHIP_ORDER.replace(
            "ship_order", "handle_return")})
        work, _state = self.init_review("--whole", "--path", "src")
        groups = [{"name": "returns", "files": ["src/returns.py"]}, {"name": "rest", "files": ["src/orders.py"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))

        output = self.review("copies", "--group", "1")

        self.assertEqual(output.splitlines(), [
            "copies: 1 of 1 blocks have copies (5+ equal code lines)",
            "  src/returns.py:2-7  copy at src/orders.py:2-7 (6 lines)",
        ])

    def test_copies_in_whole_folder_review_reads_files_from_disk(self):
        folder = self.top / "plain folder"
        self.write("orders.py", self.SHIP_ORDER, folder=folder)
        self.write("returns.py", self.SHIP_ORDER.replace("ship_order", "handle_return"), folder=folder)
        work, _state = self.init_review(cwd=folder)
        groups = [{"name": "returns", "files": ["returns.py"]}, {"name": "rest", "files": ["orders.py"]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))

        output = self.review("copies", "--group", "1", cwd=folder)

        self.assertEqual(output.splitlines(), [
            "copies: 1 of 1 blocks have copies (5+ equal code lines)",
            "  returns.py:2-7  copy at orders.py:2-7 (6 lines)",
        ])

    def test_copies_in_whole_review_refuses_without_group(self):
        self.init_review("--whole")
        self.assertIn("a whole review compares group files: give --group N", self.read_review_error("copies"))

    def commit_together(self, paths, times, extra_paths=()):
        for _number in range(times):
            self.revision = getattr(self, "revision", 0) + 1
            for path in [*paths, *extra_paths]:
                self.write(path, f"REVISION = {self.revision}\n")
            self.commit(f"revision {self.revision}")

    def build_co_change_history(self):
        self.commit_together(["src/a.py", "src/b.py"], 5)
        self.commit_together(["src/a.py", "src/c.py"], 2)
        self.commit_together(["src/a.py"], 2)
        self.commit_together(["src/a.py", "src/d.py"], 5)
        self.commit_together(["src/d.py"], 30)
        self.commit_together(["src/a.py", "src/e.py"], 2)
        self.commit_together(["src/a.py"], 2)
        self.commit_together(["src/a.py", "src/e.py"], 1, extra_paths=[f"bulk/f{number}.txt" for number in range(30)])

    def commit_filler(self, count):
        """Adds count commits that each change only filler.txt, through one git fast-import run."""
        branch = self.git(self.repo, "symbolic-ref", "HEAD")
        head = self.git(self.repo, "rev-parse", "HEAD")
        stream = []
        for number in range(count):
            content = f"FILLER = {number}\n"
            parent = f"from {head}\n" if number == 0 else ""
            stream.append(
                f"commit {branch}\ncommitter Test <test@example.com> now\ndata 6\nfiller\n{parent}"
                f"M 100644 inline filler.txt\ndata {len(content)}\n{content}\n"
            )
        result = subprocess.run(
            ["git", "-C", str(self.repo), "fast-import", "--quiet", "--date-format=now"], input="".join(stream),
            capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.git(self.repo, "reset", "--quiet", "--hard")

    def test_co_change_threshold_is_three_shared_commits_in_history_under_200_commits(self):
        self.commit_together(["src/a.py", "src/b.py"], 3)
        self.commit_together(["src/a.py"], 3)
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 1 for 1 of 1 files; 8 of 8 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
            "  src/a.py -> src/b.py  shared 3, degree 67 %  untouched",
        ])

    def test_co_change_threshold_is_five_shared_commits_from_200_commits_on(self):
        self.commit_together(["src/a.py", "src/b.py"], 3)
        self.commit_together(["src/a.py"], 3)
        self.commit_filler(250)
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 0 for 0 of 1 files; 258 of 258 commits since 2 years ago used; shared 5 or more",
        ])

    def test_co_change_lists_partners_above_thresholds_with_touched_mark(self):
        self.build_co_change_history()
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 1 for 1 of 1 files; 50 of 51 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
            "  src/a.py -> src/b.py  shared 5, degree 43 %  untouched",
        ])

        self.write("src/b.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 2 for 2 of 2 files; 50 of 51 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
            "  src/a.py -> src/b.py  shared 5, degree 43 %  touched",
            "  src/b.py -> src/a.py  shared 5, degree 43 %  touched",
        ])

    def test_co_change_leaves_out_partners_deleted_before_the_base(self):
        self.build_co_change_history()
        self.git(self.repo, "rm", "--quiet", "src/b.py")
        self.commit("drop b")
        self.write("src/a.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("co-change").splitlines(), [
            "co-change partners: 0 for 0 of 1 files; 51 of 52 commits since 2 years ago used; "
            "shared 3 or more (history under 200 commits)",
        ])

    def test_co_change_in_merge_request_mode_marks_pushed_changes_only(self):
        self.build_co_change_history()
        self.git(self.repo, "push", "--quiet", "--force", "origin", "feature:main")
        self.write("src/a.py", "CHANGED = 1\n")
        self.git(self.repo, "commit", "--quiet", "-m", "change a", "--", "src/a.py")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("src/b.py", "CHANGED = 1\n")
        self.init_review("--mr", "7")

        self.assertEqual(self.review("co-change").splitlines()[1:], [
            "  src/a.py -> src/b.py  shared 5, degree 43 %  untouched",
        ])

    def test_co_change_in_whole_review_lists_partners_without_mark(self):
        self.build_co_change_history()
        self.init_review("--whole")

        output = self.review("co-change").splitlines()

        self.assertIn("  src/a.py -> src/b.py  shared 5, degree 43 %", output)
        self.assertIn("  src/b.py -> src/a.py  shared 5, degree 43 %", output)
        self.assertEqual(len(output), 3)

    def finish_read_review(self, *arguments, created="2026-01-01T00:00:00"):
        """Finishes a review started at the created time whose one group was read; returns its archive folder."""
        work, state = self.init_review(*arguments)
        groups = [{"name": "all", "files": [entry["path"] for entry in state["files"]]}]
        (work / "review.json").write_text(json.dumps({"groups": groups}))
        write_steps(work, ["triage", "baseline", "group-1"])
        state_path = work / "state.json"
        state_path.write_text(json.dumps({**json.loads(state_path.read_text()), "created": created}))
        self.review("finish")
        archive = work.parent / "_done" / work.name
        self.assertTrue(archive.is_dir(), "finish archived no review")
        return archive

    def test_later_fixes_lists_commits_after_the_review_that_covered_the_file(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: return the right number")
        self.write("src/later.py", "LATER = 1\n")
        self.commit("fix a crash in the new file")
        self.write("src/app.py", "def run():\n    return 4\n")
        self.write("tests/test_app.py", "from app import run  # noqa\n")
        self.commit("feat: return more")
        self.init_review("--whole")

        output = re.sub(r"[0-9a-f]{7}  \d{4}-\d\d-\d\d", "ID", self.review("later-fixes"))

        self.assertEqual(output.splitlines(), [
            "later fixes: 1 fixes and 1 other commits changed files after the review that covered them "
            "(6 of 7 files covered)",
            "fixes:",
            "  ID  fix: return the right number  src/app.py",
            "other commits:",
            "  ID  feat: return more  src/app.py (+1 more)",
        ])

    def test_later_fixes_counts_from_the_newest_review_of_each_file(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: the first miss")
        self.finish_read_review("--whole", "--path", "src/app.py", created="2026-01-02T00:00:00")
        self.write("src/app.py", "def run():\n    return 4\n")
        self.commit("fix: the second miss")
        self.init_review("--whole")

        output = self.review("later-fixes")

        self.assertIn("fix: the second miss", output)
        self.assertNotIn("fix: the first miss", output)

    def test_later_fixes_without_an_archived_review_says_not_checked(self):
        self.init_review("--whole")

        self.assertEqual(self.review("later-fixes"),
                         "later fixes: not checked, no archived review covered these files\n")

    def test_later_fixes_names_files_whose_review_commit_is_gone(self):
        self.commit("start")
        state_path = self.finish_read_review("--whole") / "state.json"
        state = json.loads(state_path.read_text())
        state_path.write_text(json.dumps({**state, "head": "0123456789" * 4}))
        self.init_review("--whole")

        self.assertEqual(self.review("later-fixes").splitlines()[1:], [
            "not checked: 6 files, whose review started from a commit this repository no longer has",
        ])

    def test_later_fixes_skips_a_review_that_read_no_file(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: return the right number")
        self.init_review("--whole")
        self.init_review("--whole")

        self.assertIn("  fix: return the right number  src/app.py", self.review("later-fixes"))

    def test_later_fixes_follows_a_file_renamed_after_the_fix(self):
        self.commit("start")
        self.finish_read_review("--whole")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: return the right number")
        for old, new in (("src/app.py", "src/main.py"), ("src/main.py", "src/start.py")):
            self.git(self.repo, "mv", old, new)
            self.commit(f"misc: move {old}")
        self.init_review("--whole")

        self.assertIn("  fix: return the right number  src/start.py", self.review("later-fixes"))

    def test_later_fixes_leaves_out_reviewed_commits_a_rebase_copied(self):
        self.commit("start")
        self.git(self.repo, "checkout", "--quiet", "-b", "reviewed")
        self.write("src/app.py", "def run():\n    return 3\n")
        self.commit("fix: the reviewed change")
        self.finish_read_review("--whole")
        self.git(self.repo, "checkout", "--quiet", "-b", "moved", "HEAD~1")
        self.write("src/other.py", "OTHER = 1\n")
        self.commit("feat: other")
        self.git(self.repo, "cherry-pick", "reviewed")
        self.write("src/app.py", "def run():\n    return 4\n")
        self.commit("fix: the later change")
        self.init_review("--whole")

        output = self.review("later-fixes")

        self.assertIn("fix: the later change", output)
        self.assertNotIn("fix: the reviewed change", output)

    def commit_files(self, files):
        for relative, content in files.items():
            self.write(relative, content)
        self.commit("fixture")

    def test_structure_lists_links_a_change_adds_with_base_counts_and_new_circles(self):
        self.commit_files({
            "game/Core/Service.cs": "using Game.Util;\nnamespace Game.Core;\npublic class Service { Helper helper; }\n",
            "game/Util/Helper.cs": "namespace Game.Util;\npublic class Helper {}\n",
        })
        self.write("game/Util/Helper.cs", (
            "using Game.Core;\nusing System.Linq;\nnamespace Game.Util;\npublic class Helper { Service service; }\n"
        ))
        self.init_review("--base", "HEAD")

        output = self.review("structure")

        self.assertEqual(output.splitlines(), [
            "new links: 1 (0 inside one folder, not listed), in 1 folder edges",
            "  game/Util -> game/Core  base: 0 forward, 1 back; I 0.00 -> 1.00  game/Util/Helper.cs:4",
            "new outside imports: 1",
            "  System.Linq  game/Util/Helper.cs:2",
            "new circles of folders: 1",
            "  game/Util -> game/Core -> game/Util",
            "    game/Util -> game/Core  game/Util/Helper.cs:4",
            "    game/Core -> game/Util  game/Core/Service.cs:3",
            "new circles of files: 1",
            "  game/Util/Helper.cs -> game/Core/Service.cs -> game/Util/Helper.cs",
            "    game/Util/Helper.cs -> game/Core/Service.cs  game/Util/Helper.cs:4",
            "    game/Core/Service.cs -> game/Util/Helper.cs  game/Core/Service.cs:3",
            "read: .cs 2 files, 2 linked; .py 4 files, 2 linked",
        ])

    def test_structure_reports_no_circle_when_the_change_deletes_the_way_back(self):
        self.commit_files({"core/service.py": "import util.helper\n", "util/helper.py": ""})
        self.write("core/service.py", "")
        self.write("util/helper.py", "import core.service\n")
        self.init_review("--base", "HEAD")

        output = self.review("structure").splitlines()

        self.assertIn("  util -> core  base: 0 forward, 1 back; I 0.00 -> 1.00  util/helper.py:1", output)
        self.assertIn("new circles of folders: 0", output)
        self.assertIn("new circles of files: 0", output)

    def test_structure_counts_no_link_of_a_renamed_file_as_new(self):
        body = "import util.helper\n\n\ndef serve(request):\n    return util.helper.clean(request)\n"
        self.commit_files({"core/service.py": body, "util/helper.py": ""})
        (self.repo / "core/service.py").unlink()
        self.write("core/server.py", body)
        self.git(self.repo, "add", "-A", "core")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("structure").splitlines()[0],
                         "new links: 0 (0 inside one folder, not listed), in 0 folder edges")

    def test_structure_of_a_merge_request_compares_the_pushed_head_with_its_base(self):
        self.commit_files({"core/service.py": "", "util/helper.py": ""})
        self.git(self.repo, "push", "--quiet", "--force", "origin", "feature:main")
        self.write("core/service.py", "import util.helper\n")
        self.commit("use the helper")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("core/service.py", "")
        self.init_review("--mr", "7")

        self.assertIn("  core -> util  base: 0 forward, 0 back; I - -> -  core/service.py:1",
                      self.review("structure").splitlines())

    def test_structure_of_a_whole_review_describes_the_tree(self):
        self.commit_files({
            "core/service.py": "import util.helper\nimport requests\n",
            "util/helper.py": "import core.service\nimport util.text\n",
            "util/text.py": "",
            "lua/a.lua": "local x = 1\n",
            "lua/b.lua": "local y = 1\n",
        })
        self.init_review("--whole")

        output = self.review("structure")

        self.assertEqual(output.splitlines(), [
            "structure: 9 files, 11 lines, 4 links",
            "read: .py 7 files, 5 linked",
            "not checked: no link found in 2 files .lua",
            "folders: 5, by lines",
            "  src: 3 files, 4 lines",
            "  core: 1 files, 2 lines",
            "  lua: 2 files, 2 lines",
            "  util: 2 files, 2 lines",
            "  tests: 1 files, 1 lines",
            "largest files:",
            "  core/service.py: 2 lines",
            "  src/app.py: 2 lines",
            "  util/helper.py: 2 lines",
            "  lua/a.lua: 1 lines",
            "  lua/b.lua: 1 lines",
            "  src/extra file.py: 1 lines",
            "  src/new mod.py: 1 lines",
            "  tests/test_app.py: 1 lines",
            "  util/text.py: 0 lines",
            "files that 8 or more use and that use 8 or more: 0",
            "files used from 4 or more other folders: 0",
            "links between folders: 3",
            "  core -> util  links: 1 forward, 1 back; I 0.50 -> 0.50  core/service.py:1",
            "  tests -> src  links: 1 forward, 0 back; I 1.00 -> 0.00  tests/test_app.py:1",
            "  util -> core  links: 1 forward, 1 back; I 0.50 -> 0.50  util/helper.py:1",
            "folders that use each other: 1",
            "  core <-> util  1 forward core/service.py:1, 1 back util/helper.py:1",
            "circles of folders: 1",
            "  2 folders: core, util",
            "    core -> util  core/service.py:1",
            "    util -> core  util/helper.py:1",
            "circles of files: 1",
            "  2 files: core/service.py, util/helper.py",
            "    core/service.py -> util/helper.py  core/service.py:1",
            "    util/helper.py -> core/service.py  util/helper.py:1",
        ])

    def test_structure_reads_no_data_file_as_code(self):
        self.commit_files({
            "sounds/step.ogg": "version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n",
            "tests/answers/search.json": '{"items": []}\n',
            "input/actions.inputactions": '{\n    "maps": []\n}\n',
            "fixes/app.patch":"--- a/src/app.py\n+++ b/src/app.py\n",
        })
        self.init_review("--whole")

        self.assertEqual(self.review("structure").splitlines()[1:3], [
            "read: .py 4 files, 2 linked", "folders: 2, by lines",
        ])

    def test_script_runs_in_isolated_mode(self):
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "--help"], cwd=self.repo, capture_output=True,
                                text=True, check=False)

        self.assertEqual((0, ""), (result.returncode, result.stderr))

    def test_structure_refuses_edges_when_the_review_is_not_whole(self):
        self.write("src/app.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertIn("--edges is for a whole review", self.read_review_error("structure", "--edges"))

    def test_user_output_settings_change_no_listing_or_patch(self):
        self.commit_files({
            "src/calc.py": "def compute_total(items):\n    return sum(items)\n",
            "src/report.py": "KEPT_NAME = 1\n",
        })
        changed = "import report\n\n\ndef sum_items(items):\n    return sum(items) + report.KEPT_NAME\n"
        fixed = "import report\n\n\ndef sum_items(items):\n    return sum(items)\n"
        self.write("src/calc.py", changed)
        settings = [
            ("color.ui", "always"), ("color.diff", "always"), ("color.grep", "always"),
            ("grep.lineNumber", "true"), ("grep.column", "true"),
            ("diff.external", "false"), ("diff.noprefix", "true"),
        ]
        for key, value in settings:
            with self.subTest(setting=f"{key}={value}"):
                self.git(self.repo, "config", key, value)
                try:
                    _work, state = self.init_review("--base", "HEAD")
                    self.assertEqual([entry["path"] for entry in state["files"]], ["src/calc.py"])
                    self.assertEqual(self.review("new-names").splitlines(), [
                        "new names: 2 declared on added lines, 1 new words",
                        "  sum_items  function  new word  uses 0  src/calc.py:4",
                        "  items  parameter  word in base (1 files)  src/calc.py:4",
                        "renamed: 1 names, 0 files",
                        "  compute_total -> sum_items  (1 lines)  src/calc.py:4",
                    ])
                    self.assertEqual(self.review("removed-names").splitlines(), [
                        "removed names: 1 of 2 declared on deleted lines",
                        "  compute_total  function  src/calc.py:1  renamed to sum_items",
                    ])
                    self.assertEqual(self.review("structure").splitlines()[0],
                                     "new links: 1 (1 inside one folder, not listed), in 0 folder edges")
                    worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
                    self.write("src/calc.py", fixed, folder=worktree)
                    self.review("patch", "save", "B1")
                    self.review("worktree", "remove")
                    self.assertIn("applied: B1", self.review("apply", "B1"))
                    self.assertEqual((self.repo / "src/calc.py").read_text(), fixed)
                finally:
                    self.git(self.repo, "config", "--unset", key)
                    self.write("src/calc.py", changed)

    def clone_feature(self, name, *options):
        self.git(self.repo, "push", "--quiet", "origin", "feature")
        clone = self.top / name
        self.git(self.top, "clone", "--quiet", *options, "--branch", "feature", f"file://{self.origin}", str(clone))
        self.git(clone, "remote", "set-head", "origin", "feature")
        return clone

    def test_init_stops_when_no_base_shares_history_in_shallow_clone(self):
        clone = self.clone_feature("shallow", "--depth", "1")
        self.write("src/app.py", "def run():\n    return 5\n", folder=clone)

        error = self.read_review_error("init", cwd=clone)

        self.assertIn("pass --base REF, or --base HEAD for the uncommitted changes only", error)
        self.assertIn("this is a shallow clone: git fetch --unshallow", error)

    def test_init_skips_remote_ref_of_current_feature_branch(self):
        clone = self.clone_feature("wide")

        _work, state = self.init_review(cwd=clone)

        self.assertEqual((state["base_ref"], state["base"]), ("origin/main", self.base))
        self.assertEqual([entry["path"] for entry in state["files"]], ["src/app.py"])

    def test_init_on_mainline_branch_takes_its_remote_ref(self):
        self.git(self.repo, "stash", "--quiet", "--include-untracked")
        self.git(self.repo, "checkout", "--quiet", "main")
        main_head = self.git(self.repo, "rev-parse", "HEAD")
        self.commit_files({"local.py": "LOCAL = 1\n"})

        _work, state = self.init_review()

        self.assertEqual((state["base_ref"], state["base"]), ("origin/HEAD", main_head))
        self.assertEqual([entry["path"] for entry in state["files"]], ["local.py"])

    def test_base_option_without_merge_base_stops(self):
        clone = self.clone_feature("shallow wide", "--depth", "1", "--no-single-branch")

        error = self.read_review_error("init", "--base", "origin/main", cwd=clone)

        self.assertIn("no merge base with origin/main", error)
        self.assertNotIn("work dir", error)

    def add_linked_checkout(self):
        self.commit("feature work")
        linked = self.top / "linked"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked), "HEAD")
        return linked

    def test_review_of_linked_checkout_survives_its_removal(self):
        linked = self.add_linked_checkout()
        work, _state = self.init_review("--base", "main", cwd=linked)

        self.git(self.repo, "worktree", "remove", "--force", str(linked))

        self.assertTrue((work / "state.json").is_file())
        self.assertEqual(json.loads((work / "state.json").read_text())["root"], str(linked))

    def test_checks_are_shared_between_checkouts_with_the_same_content(self):
        linked = self.add_linked_checkout()
        main_work, _state = self.init_review("--base", "main")
        self.review("check", "record", "make test", "3 passed")
        self.init_review("--base", "main", cwd=linked)

        output = self.review("check", "list", cwd=linked)

        self.assertIn("make test  ->  3 passed", output)
        self.assertIn(f"work dir: {main_work}", self.review("status"))

    def test_inherited_git_dir_of_other_repository_is_ignored(self):
        other = self.top / "other"
        self.git(self.top, "init", "--quiet", str(other))
        self.write("other.py", "OTHER = 1\n", folder=other)
        self.git(other, "add", "-A")
        self.git(other, "commit", "--quiet", "-m", "other")
        self.env["GIT_DIR"] = str(other / ".git")

        work, state = self.init_review()

        self.assertEqual({entry["path"] for entry in state["files"]},
                         {"src/app.py", "README.md", "src/new mod.py", "src/extra file.py", "src/old name.py"})
        self.assertTrue(str(work).startswith(str(self.repo / ".git" / "hey-review-my-work")))

    def save_merge_request_fix(self):
        self.git(self.repo, "stash", "--quiet", "--include-untracked")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.init_review("--mr", "7")
        worktree = Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())
        self.write("src/app.py", "def run():\n    return 3\n", folder=worktree)
        self.review("patch", "save", "B1")
        self.review("worktree", "remove")

    def test_apply_in_merge_request_review_refuses_other_checkout(self):
        self.save_merge_request_fix()
        self.git(self.repo, "checkout", "--quiet", "main")

        error = self.read_review_error("apply", "all")

        self.assertIn(f"apply needs the merge request head {self.feature_head[:7]} checked out", error)
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 1\n")

    def test_apply_in_merge_request_review_applies_on_request_head(self):
        self.save_merge_request_fix()
        self.git(self.repo, "checkout", "--quiet", "--detach", self.feature_head)

        output = self.review("apply", "all")

        self.assertIn("applied: B1", output)
        self.assertEqual((self.repo / "src/app.py").read_text(), "def run():\n    return 3\n")

    def test_status_of_merge_request_review_does_not_compare_code(self):
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.init_review("--mr", "7")

        output = self.review("status")

        self.assertIn("code since init: not compared (merge request; run init --mr again after new pushes)", output)

    def write_undecodable_name(self, folder):
        name = os.fsdecode(b"caf\xe9.py")
        content = "".join(f"CAFE_NAME_{number} = {number}\n" for number in range(1, 9))
        try:
            (folder / name).write_text(content)
        except OSError as error:
            self.skipTest(f"the file system refuses a name that is not UTF-8: {error}")
        return name

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux keeps file name bytes that are not UTF-8")
    def test_sparse_worktree_checks_out_file_whose_name_is_not_utf8(self):
        name = self.write_undecodable_name(self.repo)
        self.init_review("--base", "HEAD", "--path", name)

        output = self.review("worktree", "create", "--sparse")

        worktree = Path(output.splitlines()[0].removeprefix("worktree: "))
        self.assertEqual(self.list_worktree_files(worktree), [name])

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux keeps file name bytes that are not UTF-8")
    def test_name_listing_reads_file_whose_name_is_not_utf8(self):
        name = self.write_undecodable_name(self.repo)
        self.init_review("--base", "HEAD", "--path", name)

        output = self.review("new-names")

        self.assertEqual(output.splitlines()[:3], [
            "new names: 8 declared on added lines, 8 new words",
            '  CAFE_NAME_1  constant  new word  uses 0  "caf\\351.py":1',
            '  CAFE_NAME_2  constant  new word  uses 0  "caf\\351.py":2',
        ])

    @unittest.skipUnless(sys.platform.startswith("linux"), "only Linux keeps file name bytes that are not UTF-8")
    def test_whole_and_folder_reviews_list_file_whose_name_is_not_utf8(self):
        plain = self.top / "plain folder"
        plain.mkdir()
        for folder, option in ((self.repo, "--whole"), (plain, "--path")):
            with self.subTest(review=option):
                name = self.write_undecodable_name(folder)
                arguments = [option] if option == "--whole" else [option, str(folder / name)]

                _work, state = self.init_review(*arguments, cwd=folder)

                self.assertIn((name, 8), [(entry["path"], entry["added"]) for entry in state["files"]])

    def test_path_with_leading_colon_is_a_literal_path(self):
        self.write(":colon.py", "COLON = 1\n")

        _work, state = self.init_review("--base", "main", "--path", ":colon.py")

        self.assertEqual([entry["path"] for entry in state["files"]], [":colon.py"])

    def test_path_of_folder_lists_its_changed_files(self):
        _work, state = self.init_review("--base", "main", "--path", "src")

        self.assertEqual({entry["path"] for entry in state["files"]},
                         {"src/app.py", "src/new mod.py", "src/extra file.py", "src/old name.py"})

    def test_file_name_with_newline_is_printed_quoted_on_one_line(self):
        self.write("new\nline.py", "NEWLINE = 1\n")

        output = self.review("init", "--base", "HEAD", "--path", "new\nline.py")

        self.assertEqual(output.splitlines()[-1], '  source    code  +1 -0  ~0.0k  "new\\nline.py"')

    def test_submodule_pointer_is_its_own_class_and_needs_no_group(self):
        sub = self.repo / "sub"
        self.git(self.top, "init", "--quiet", str(sub))
        self.write("lib.py", "LIB = 1\n", folder=sub)
        self.git(sub, "add", "-A")
        self.git(sub, "commit", "--quiet", "-m", "one")
        self.commit("work with submodule")
        self.write("lib.py", "LIB = 2\n", folder=sub)
        self.git(sub, "commit", "--quiet", "-am", "two")
        self.write("src/app.py", "def run():\n    return 7\n")
        work, state = self.init_review("--base", "HEAD")
        review = {"task": "Return 7.", "areas": CODE_AREAS, "profile": CODE_PROFILE,
                  "groups": [{"name": "app", "files": ["src/app.py"]}]}
        (work / "review.json").write_text(json.dumps(review))

        self.assertEqual({entry["path"]: entry["class"] for entry in state["files"]},
                         {"sub": "submodule", "src/app.py": "source"})
        self.assertIn("read 1 of 1 files: code 1 of 1; excluded: 0", self.review("mark", "triage"))
        self.assertEqual(self.review("new-names").splitlines(), ["new names: 0 declared on added lines, 0 new words"])

    def test_new_file_over_two_megabytes_is_unread_binary_in_every_mode(self):
        self.write("src/large.py", "X = 1\n" * 360_000)
        for arguments in (["--base", "HEAD"], ["--whole", "--path", "src/large.py"]):
            with self.subTest(arguments=arguments):
                output = self.review("init", *arguments)
                work = Path(output.splitlines()[0].removeprefix("work dir: "))
                files = {entry["path"]: entry for entry in json.loads((work / "state.json").read_text())["files"]}

                self.assertEqual((files["src/large.py"]["class"], files["src/large.py"]["binary"]), ("binary", True))
                self.assertIn("  src/large.py  (over 2 MB, not read)", output)

    def test_text_file_marked_minus_diff_is_read_as_source(self):
        self.write(".gitattributes", "hidden.py -diff\n")
        self.write("hidden.py", "HIDDEN_DIFF_NAME = 1\n")
        _work, state = self.init_review("--base", "HEAD", "--path", "hidden.py")

        output = self.review("new-names")

        self.assertEqual([(entry["class"], entry["added"], entry["binary"]) for entry in state["files"]],
                         [("source", 1, False)])
        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 1 new words",
            "  HIDDEN_DIFF_NAME  constant  new word  uses 0  hidden.py:1",
        ])

    def commit_commented_module(self):
        text = "".join(f"# Note {number}.\nVALUE_{number} = {number}\n" for number in range(1, 21))
        self.commit_files({"src/legacy.py": text})
        self.git(self.repo, "mv", "src/legacy.py", "src/modern.py")
        return text

    def test_pure_move_lists_no_comment_lines(self):
        self.commit_commented_module()
        _work, state = self.init_review("--base", "HEAD", "--path", "src")

        output = self.review("comments")

        self.assertEqual([(entry["path"], entry.get("renamed_from"), entry["added"]) for entry in state["files"]],
                         [("src/modern.py", "src/legacy.py", 0)])
        self.assertEqual(output.splitlines(), [
            "comments on added lines: 0 units in 0 of 1 files (code 0, task 0, doc 0, inline 0, directive 0, "
            "license 0)",
        ])

    def test_move_with_one_edit_lists_only_the_edited_comment(self):
        text = self.commit_commented_module()
        self.write("src/modern.py", text.replace("# Note 1.", "# Note one."))
        self.init_review("--base", "HEAD", "--path", "src")

        output = self.review("comments")

        self.assertEqual(output.splitlines(), [
            "comments on added lines: 1 units in 1 of 1 files (code 0, task 0, doc 0, inline 1, directive 0, "
            "license 0)",
            "  src/modern.py:1  inline  # Note one.",
        ])

    def test_latin1_source_gives_whole_names(self):
        (self.repo / "src/legacy.py").write_bytes("Größe = 1\n".encode("latin-1"))
        self.init_review("--base", "HEAD", "--path", "src/legacy.py")

        output = self.review("new-names")

        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 1 new words",
            "  Größe  variable  new word  src/legacy.py:1",
        ])

    def test_utf16_source_with_byte_order_mark_is_source(self):
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n".encode("utf-16"))
        for arguments in (["--base", "HEAD", "--path", "src/wide.cs"], ["--whole", "--path", "src/wide.cs"]):
            with self.subTest(arguments=arguments):
                _work, state = self.init_review(*arguments)

                self.assertEqual([(entry["class"], entry["added"], entry["binary"]) for entry in state["files"]],
                                 [("source", 1, False)])

    def test_utf16_source_change_lists_names_of_decoded_added_line(self):
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n// WideCount\n".encode("utf-16"))
        self.commit("fixture")
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n// WideCount\nint WideCount;\n".encode("utf-16"))
        _work, state = self.init_review("--base", "HEAD", "--path", "src/wide.cs")

        output = self.review("new-names")

        self.assertEqual([(entry["added"], entry["deleted"]) for entry in state["files"]], [(1, 0)])
        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 0 new words",
            "  WideCount  variable  word in base (1 files)  src/wide.cs:3",
        ])

    def test_utf16_source_added_in_merge_request_lists_decoded_names(self):
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n".encode("utf-16"))
        self.git(self.repo, "add", "src/wide.cs")
        self.git(self.repo, "commit", "--quiet", "-m", "wide")
        self.git(self.repo, "push", "--quiet", "origin", "HEAD:refs/merge-requests/7/head")
        _work, state = self.init_review("--mr", "7")

        output = self.review("new-names")

        added = {entry["path"]: entry["added"] for entry in state["files"]}
        self.assertEqual(added["src/wide.cs"], 1)
        self.assertEqual([line for line in output.splitlines() if "src/wide.cs" in line],
                         ["  Wide  type  new word  uses 0  src/wide.cs:1"])

    def test_init_stops_on_unmerged_files(self):
        self.commit("feature work")
        self.git(self.repo, "checkout", "--quiet", "-b", "other", self.base)
        self.write("src/app.py", "def run():\n    return 8\n")
        self.commit("other change")
        self.git(self.repo, "checkout", "--quiet", "feature")
        merge = subprocess.run(["git", "-C", str(self.repo), "merge", "--quiet", "other"], capture_output=True,
                               env=self.env)
        self.assertEqual(merge.returncode, 1, merge.stderr)

        error = self.read_review_error("init")

        self.assertIn("unmerged files: src/app.py; finish the merge or rebase first", error)

    @unittest.skipIf(sys.platform == "win32", "symlinks need Developer Mode on Windows")
    def test_symlink_is_its_own_class_in_every_mode(self):
        os.symlink("app.py", self.repo / "src/app link.py")
        for arguments in (["--base", "HEAD", "--path", "src/app link.py"], ["--whole", "--path", "src/app link.py"]):
            with self.subTest(arguments=arguments):
                _work, state = self.init_review(*arguments)

                self.assertEqual([(entry["path"], entry["class"]) for entry in state["files"]],
                                 [("src/app link.py", "link")])

    def test_damaged_state_file_stops_commands_with_message(self):
        work, _state = self.init_review()
        (work / "state.json").write_text('{"version": 1, "root": ')

        error = self.read_review_error("status")

        self.assertIn(f"state.json in {work} is damaged", error)
        self.assertNotIn("Traceback", error)

    def test_parallel_check_records_are_all_kept(self):
        self.init_review()
        processes = [
            subprocess.Popen([sys.executable, str(SCRIPT), "check", "record", f"check {number}", "pass"],
                             cwd=self.repo, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for number in range(20)
        ]
        results = [(process.wait(timeout=60), process.communicate()[1]) for process in processes]

        self.assertEqual(results, [(0, "")] * 20)
        listed = self.review("check", "list").splitlines()
        self.assertEqual(sorted(line.split("  ")[1] for line in listed), sorted(f"check {n}" for n in range(20)))


class OtherWorkScriptTest(ScriptTestCase):
    """Runs review.py on other work in a temporary home, against a git repository of documents and data and a plain
    folder, both with spaces in their paths."""

    TEMP_PREFIX = "work test "

    def setUp(self):
        super().setUp()
        top = self.top
        self.repo = top / "work repo"
        self.git(top, "init", "--quiet", str(self.repo))
        self.write(self.repo, "docs/design.md", "# Design\n\nForty units.\n")
        self.write(self.repo, "data/level 1.json", '{"units": 40}\n')
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "initial")
        self.git(self.repo, "checkout", "--quiet", "-b", "feature")
        self.write(self.repo, "data/level 1.json", '{"units": 46}\n')
        self.git(self.repo, "commit", "--quiet", "-am", "more units")

    def write(self, folder, relative, content):
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def run_review(self, *args, cwd=None, script=SCRIPT):
        return subprocess.run(
            [sys.executable, str(script), *args], cwd=cwd or self.repo, capture_output=True, text=True, env=self.env,
        )

    def init_work(self, *args, cwd=None):
        result = self.run_review("init", *args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        first_line = result.stdout.splitlines()[0]
        self.assertTrue(first_line.startswith("work dir: "), result.stdout)
        work = Path(first_line.removeprefix("work dir: "))
        return work, json.loads((work / "state.json").read_text())


class OtherWorkInitTest(OtherWorkScriptTest):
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
        self.assertEqual(classes, {".gitattributes": "config", "docs/design.md": "prose",
                                   "data/level 1.json": "generated"})

    def init_classes(self, files, *args):
        for relative, content in files.items():
            self.write(self.repo, relative, content)
        _work, state = self.init_work("--whole", *args)
        return {entry["path"]: entry["class"] for entry in state["files"]}

    def test_unset_vendored_attribute_makes_a_vendor_folder_reviewed(self):
        classes = self.init_classes({
            ".gitattributes": "vendor/ours/** -linguist-vendored\n",
            "vendor/ours/lib.py": "X = 1\n",
            "vendor/theirs/lib.py": "Y = 1\n",
        }, "--path", "vendor")

        self.assertEqual(classes, {"vendor/ours/lib.py": "source", "vendor/theirs/lib.py": "generated"})

    def test_documentation_attribute_makes_a_document_in_a_test_folder_prose(self):
        classes = self.init_classes({
            ".gitattributes": "tests/guide.txt linguist-documentation\n",
            "tests/guide.txt": "How the tests run\n",
            "tests/expected.txt": "Expected output\n",
        }, "--path", "tests")

        self.assertEqual(classes, {"tests/guide.txt": "prose", "tests/expected.txt": "test"})

    def test_editorconfig_generated_code_declares_generated_and_not_generated_files(self):
        classes = self.init_classes({
            "src/.editorconfig": "[Gen/*.cs]\ngenerated_code = true\n\n[*.designer.cs]\ngenerated_code = false\n",
            "src/Gen/Model.cs": "class Model {}\n",
            "src/Form.designer.cs": "partial class Form {}\n",
            "src/Main.cs": "class Main {}\n",
        }, "--path", "src/Gen", "src/Form.designer.cs", "src/Main.cs")

        self.assertEqual(classes, {"src/Gen/Model.cs": "generated", "src/Form.designer.cs": "source",
                                   "src/Main.cs": "source"})

    def test_editorconfig_lookup_stops_at_the_file_that_says_root(self):
        classes = self.init_classes({
            ".editorconfig": "[*.cs]\ngenerated_code = true\n",
            "app/.editorconfig": "root = true\n",
            "app/Main.cs": "class Main {}\n",
            "lib/Model.cs": "class Model {}\n",
        }, "--path", "app/Main.cs", "lib/Model.cs")

        self.assertEqual(classes, {"app/Main.cs": "source", "lib/Model.cs": "generated"})

    def test_sonar_test_settings_declare_the_test_files(self):
        classes = self.init_classes({
            "sonar-project.properties": "sonar.sources=app\nsonar.tests=checks\nsonar.test.inclusions=**/*_check.py\n",
            "checks/order_check.py": "def check_order():\n    assert True\n",
            "checks/helper.py": "VALUE = 1\n",
            "app/main.py": "VALUE = 2\n",
        }, "--path", "checks", "app")

        self.assertEqual(classes, {"checks/order_check.py": "test", "checks/helper.py": "source",
                                   "app/main.py": "source"})

    def test_pytest_testpaths_declare_whole_test_folders_and_only_the_test_files_of_other_folders(self):
        classes = self.init_classes({
            "pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["qa/tests", "shop"]\n',
            "qa/tests/helpers.py": "VALUE = 1\n",
            "shop/checks/test_orders.py": "def test_order():\n    assert True\n",
            "shop/orders.py": "VALUE = 2\n",
            "app/main.py": "VALUE = 3\n",
        }, "--path", "qa", "shop", "app")

        self.assertEqual(classes, {"qa/tests/helpers.py": "test", "shop/checks/test_orders.py": "test",
                                   "shop/orders.py": "source", "app/main.py": "source"})

    def test_pytest_testpaths_of_the_repository_root_keep_source_and_settings_out_of_the_tests(self):
        classes = self.init_classes({
            "setup.cfg": "[tool:pytest]\ntestpaths = .\npython_files = check_*.py\n",
            "shop/check_orders.py": "def test_order():\n    assert True\n",
            "shop/orders.py": "VALUE = 2\n",
        }, "--path", "setup.cfg", "shop")

        self.assertEqual(classes, {"setup.cfg": "config", "shop/check_orders.py": "test", "shop/orders.py": "source"})

    def test_pytest_python_files_name_the_test_files_under_the_configuration_folder(self):
        classes = self.init_classes({
            "lib/pytest.ini": "[pytest]\npython_files = check_*.py\n",
            "lib/check_orders.py": "def test_order():\n    assert True\n",
            "lib/orders.py": "VALUE = 1\n",
            "other/check_stock.py": "VALUE = 2\n",
        }, "--path", "lib/check_orders.py", "lib/orders.py", "other")

        self.assertEqual(classes, {"lib/check_orders.py": "test", "lib/orders.py": "source",
                                   "other/check_stock.py": "source"})

    def test_phpunit_test_suites_declare_directories_and_files(self):
        classes = self.init_classes({
            "phpunit.xml.dist": (
                "<phpunit><testsuites><testsuite name=\"unit\"><directory>./qa/tests</directory>"
                "<directory suffix=\"Check.php\">src</directory>"
                "<file>extra/SmokeCheck.php</file></testsuite></testsuites></phpunit>\n"
            ),
            "qa/tests/Clock.php": "<?php\n",
            "extra/SmokeCheck.php": "<?php\n",
            "src/OrderCheck.php": "<?php\n",
            "src/Order.php": "<?php\n",
        }, "--path", "qa", "extra", "src")

        self.assertEqual(classes, {"qa/tests/Clock.php": "test", "extra/SmokeCheck.php": "test",
                                   "src/OrderCheck.php": "test", "src/Order.php": "source"})

    def test_cargo_test_target_path_declares_a_test_file(self):
        classes = self.init_classes({
            "engine/Cargo.toml": '[package]\nname = "engine"\n\n[[test]]\nname = "smoke"\npath = "checks/smoke.rs"\n',
            "engine/checks/smoke.rs": "fn main() {}\n",
            "engine/src/lib.rs": "pub fn run() {}\n",
        }, "--path", "engine/checks", "engine/src")

        self.assertEqual(classes, {"engine/checks/smoke.rs": "test", "engine/src/lib.rs": "source"})

    def test_dotnet_test_project_owns_its_folder_down_to_the_next_project(self):
        test_project = '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>' \
                       '<PackageReference Include="Microsoft.NET.Test.Sdk" /></ItemGroup></Project>\n'
        classes = self.init_classes({
            "Verify/Orders.Verify/Orders.Verify.csproj": test_project,
            "Verify/Orders.Verify/OrderRules.cs": "class OrderRules {}\n",
            "Verify/Orders.Verify/Shared/Shared.csproj": '<Project Sdk="Microsoft.NET.Sdk" />\n',
            "Verify/Orders.Verify/Shared/Clock.cs": "class Clock {}\n",
            "App/App.csproj": '<Project Sdk="Microsoft.NET.Sdk" />\n',
            "App/Program.cs": "class Program {}\n",
        }, "--path", "Verify/Orders.Verify/OrderRules.cs", "Verify/Orders.Verify/Shared/Clock.cs", "App/Program.cs")

        self.assertEqual(classes, {"Verify/Orders.Verify/OrderRules.cs": "test",
                                   "Verify/Orders.Verify/Shared/Clock.cs": "source", "App/Program.cs": "source"})

    def test_unity_test_assembly_owns_its_folder_and_the_folders_that_reference_it(self):
        classes = self.init_classes({
            "Assets/Game/Verify/Game.Verify.asmdef":
                '{"name": "Game.Verify", "precompiledReferences": ["nunit.framework.dll"]}\n',
            "Assets/Game/Verify/Game.Verify.asmdef.meta": "fileFormatVersion: 2\nguid: 0A1B2C\n",
            "Assets/Game/Verify/OrderVerify.cs": "class OrderVerify {}\n",
            "Assets/Game/Extra/Game.Extra.asmref": '{"reference": "GUID:0a1b2c"}\n',
            "Assets/Game/Extra/More.cs": "class More {}\n",
            "Assets/Game/Game.asmdef": '{"name": "Game"}\n',
            "Assets/Game/Player.cs": "class Player {}\n",
        }, "--path", "Assets/Game/Verify/OrderVerify.cs", "Assets/Game/Extra/More.cs", "Assets/Game/Player.cs")

        self.assertEqual(classes, {"Assets/Game/Verify/OrderVerify.cs": "test", "Assets/Game/Extra/More.cs": "test",
                                   "Assets/Game/Player.cs": "source"})

    def test_project_files_beside_each_other_or_unparsable_declare_nothing(self):
        test_project = '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" />' \
                       '</ItemGroup></Project>\n'
        classes = self.init_classes({
            "Game.Verify.csproj": test_project,
            "Game.csproj": "<Project />\n",
            "src/Player.cs": "class Player {}\n",
            "broken/Broken.csproj": "<Project",
            "broken/Thing.cs": "class Thing {}\n",
        }, "--path", "src/Player.cs", "broken/Thing.cs")

        self.assertEqual(classes, {"src/Player.cs": "source", "broken/Thing.cs": "source"})

    def test_tree_word_search_leaves_out_a_file_its_content_shows_generated_and_counts_it(self):
        self.write(self.repo, "src/order.py", "ORDER = 1\n")
        self.write(self.repo, "src/model.py", "# Code generated by schema-gen. DO NOT EDIT.\nORDER = 2\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "order")

        places, left_out = review.find_words(
            self.repo, "HEAD", ["ORDER"], review.Classing(self.repo, "git"), classes=review.CODE_CLASSES)

        self.assertEqual(places, {"ORDER": [("src/order.py", None)]})
        self.assertEqual(left_out, {"prose files": 1, "data files": 1, "generated files": 1})

    def test_test_map_leaves_out_a_test_file_its_content_shows_generated(self):
        self.write(self.repo, "tests/test_orders.py", "import pytest\n\n\ndef test_order():\n    assert True\n")
        self.write(self.repo, "tests/test_schema.py", "# @generated\nSCHEMA = {}\n")
        state = {"root": str(self.repo), "root_kind": "git", "mode": "diff", "head": None, "paths": []}

        tests = review.read_test_files(state, review.Classing(self.repo, "git"))

        self.assertEqual(sorted(tests), ["tests/test_orders.py"])

    def test_unity_yaml_file_marked_generated_is_data(self):
        self.write(self.repo, ".gitattributes", "*.asset linguist-generated\n")
        self.write(self.repo, "data/shop.asset",
                   "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n--- !u!114 &11400000\nMonoBehaviour:\n  price: 40\n")

        _work, state = self.init_work("--whole", "--path", "data/shop.asset")

        self.assertEqual([(entry["path"], entry["class"], entry["lens"]) for entry in state["files"]],
                         [("data/shop.asset", "data", "work")])

    def test_marked_generated_file_without_unity_header_stays_generated(self):
        self.write(self.repo, ".gitattributes", "*.asset linguist-generated\n")
        self.write(self.repo, "data/shop.asset", "price: 40\n%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n")

        _work, state = self.init_work("--whole", "--path", "data/shop.asset")

        self.assertEqual([(entry["path"], entry["class"], entry["lens"]) for entry in state["files"]],
                         [("data/shop.asset", "generated", None)])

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

        result = self.run_review("init", "--base", "main", cwd=folder)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), "error: --base, --since and --mr need a git repository")

    def test_new_review_archives_the_earlier_one(self):
        first, _state = self.init_work()

        second, _state = self.init_work()

        self.assertEqual(sorted(path.name for path in (first.parent / "_done").iterdir()), [first.name])
        self.assertTrue((second / "state.json").is_file())


DESIGN = "# Design\n\nIntro.\n\n## Waves\n\nForty units.\n\n## Boss\n\nBig.\n"
BOSS_FIELDS = "".join(f'    "f{number}": {number},\n' for number in range(1, 25)) + '    "f25": 25\n'
LEVEL = '{\n  "intro": 1,\n  "boss": {\n' + BOSS_FIELDS + '  },\n  "outro": 2\n}\n'
TABLE = "name,cost\nsword,10\nshield,12\nbow,8\n"


class FileClassTest(OtherWorkScriptTest):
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
            "docs/design.md": "prose", "data/level 1.json": "data", "tools/build.py": "source",
            "package-lock.json": "generated", "art/icon.png": "image", "art/brush.psd": "binary",
        })

    def test_office_file_without_converter_is_binary_with_install_hint(self):
        self.write_bytes("docs/spec.docx", b"PK\3\4\0\0")

        _work, state = self.init_work("--whole", "--path", "docs/spec.docx")

        self.assertEqual(
            [(entry["class"], entry.get("note")) for entry in state["files"]],
            [("binary", "no converter; install pandoc to read it")],
        )

    def test_office_file_in_a_test_folder_is_unread_binary_without_converter_or_hint(self):
        self.add_converter("pandoc")
        self.write_bytes("tests/fixtures/spec.docx", b"PK\3\4\0\0")
        self.write_bytes("tests/fixtures/old.doc", b"\xd0\xcf\x11\xe0\0\0")

        _work, state = self.init_work("--whole", "--path", "tests/fixtures")

        self.assertEqual(
            {entry["path"]: (entry["class"], entry.get("converter"), entry.get("note")) for entry in state["files"]},
            {"tests/fixtures/spec.docx": ("binary", None, None), "tests/fixtures/old.doc": ("binary", None, None)},
        )

    def test_office_file_with_converter_is_read_through_it(self):
        self.add_converter("soffice")
        self.write_bytes("data/costs.xlsx", b"PK\3\4\0\0")

        _work, state = self.init_work("--whole", "--path", "data/costs.xlsx")

        self.assertEqual(
            [(entry["class"], entry.get("converter"), entry["tokens"]) for entry in state["files"]],
            [("data", "soffice", None)],
        )

    def test_markup_document_under_a_test_folder_is_prose_unless_in_a_fixture_folder(self):
        files = {
            "docs/specs/plan.md": "prose",
            "spec/notes.rst": "prose",
            "tests/README.md": "prose",
            "tests/specs/expected.md": "prose",
            "tests/fixtures/expected.md": "test",
            "tests/expected.txt": "test",
            "spec/fixtures/expected_output.txt": "test",
            "spec/model_spec.rb": "test",
            "specs/runner.js": "test",
        }
        for path in files:
            self.write(self.repo, path, "x\n")

        _work, state = self.init_work("--whole", "--path", "docs/specs", "spec", "tests", "specs")

        self.assertEqual(self.read_classes(state), files)

    def read_listed_details(self, output):
        """Returns {path: details} of the file lines that init or list printed, details being the text in the
        closing parentheses or None."""
        line_pattern = re.compile(r"^  \S+ +\S+ +\+\d+ -\d+  ~\S+  (.+?)(?:  \((.*)\))?$")
        details = {}
        for line in output.splitlines():
            match = line_pattern.match(line)
            if match:
                details[match.group(1)] = match.group(2)
        return details

    def test_init_names_the_evidence_and_marks_behind_each_class(self):
        self.write(self.repo, ".gitattributes", "gen/** linguist-generated\n")
        self.write(self.repo, "gen/out.py", "x = 1\n")
        self.write(self.repo, "qa/test_orders.py", "def test_total():\n    pass\n")
        self.write(self.repo, "config/balance.json", '{"gold": 5}\n')
        self.write(self.repo, "tests/fixtures/expected.txt", "x\n")
        self.write(self.repo, "package-lock.json", "{}\n")
        self.write(self.repo, "tools/build.py", "print(1)\n")
        paths = ["gen", "qa", "config", "tests", "package-lock.json", "tools", "docs"]

        result = self.run_review("init", "--whole", "--path", *paths)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_listed_details(result.stdout), {
            "gen/out.py": "by .gitattributes linguist-generated",
            "qa/test_orders.py": "by pytest default test_*.py, *_test.py",
            "config/balance.json": 'guess: folder name "config"',
            "tests/fixtures/expected.txt": 'guess: folder name "tests"; fixture',
            "package-lock.json": "guess: lock file name; lock",
            "tools/build.py": None,
            "docs/design.md": None,
        })

    def test_init_groups_guessed_files_by_class_evidence_and_rule(self):
        self.write(self.repo, "config/balance.json", '{"gold": 5}\n')
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        self.write(self.repo, "tests/helpers.rb", "def helper; end\n")
        self.write(self.repo, "web/package-lock.json", "{}\n")

        result = self.run_review("init", "--whole", "--path", "config", "tests", "web", "docs")

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        heading = "class guesses (triage confirms or corrects each pattern):"
        self.assertIn(heading, lines, result.stdout)
        self.assertEqual(lines[lines.index(heading) + 1:], [
            '  config    folder name "config"  config/**             2 files',
            '  generated lock file name        **/package-lock.json  1 file',
            '  test      folder name "tests"   tests/**              1 file',
        ])

    def test_init_without_a_toml_reader_names_the_test_settings_it_left_out(self):
        self.write(self.repo, "pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["qa"]\n')
        self.write(self.repo, "lib/pyproject.toml", '[project]\nname = "lib"\n')
        self.write(self.repo, "engine/Cargo.toml", '[package]\nname = "engine"\n')
        script = self.top / "review_without_toml.py"
        script.write_text(f"import runpy, sys\nsys.modules['tomllib'] = None\nrunpy.run_path({str(SCRIPT)!r}, "
                          "run_name='__main__')\n")

        result = self.run_review("init", "--whole", script=script)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test settings not read (TOML needs Python 3.11 or later): engine/Cargo.toml, pyproject.toml",
                      result.stdout.splitlines())

    def test_init_without_guesses_prints_no_guess_block(self):
        self.write(self.repo, "tools/build.py", "print(1)\n")

        result = self.run_review("init", "--whole", "--path", "tools", "docs", "data")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("class guesses", result.stdout)
        self.assertEqual(self.read_listed_details(result.stdout),
                         {"tools/build.py": None, "docs/design.md": None, "data/level 1.json": None})

    def test_init_keeps_the_class_evidence_in_the_state(self):
        self.write(self.repo, "tests/fixtures/expected.txt", "x\n")

        _work, state = self.init_work("--whole", "--path", "tests")

        self.assertEqual(
            [{key: entry.get(key) for key in ("class", "classStep", "classEvidence", "classRule", "marks")}
             for entry in state["files"]],
            [{"class": "test", "classStep": "guess", "classEvidence": 'folder name "tests"',
              "classRule": "tests/**", "marks": ["fixture"]}],
        )

    def test_whole_text_file_size_is_its_bytes_in_tokens(self):
        _work, state = self.init_work("--whole", "--path", "docs/design.md")

        size = len("# Design\n\nForty units.\n")
        self.assertEqual([entry["tokens"] for entry in state["files"]], [-(-size // 4)])


class ReadingUnitTest(OtherWorkScriptTest):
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

    def test_changed_line_in_data_file_over_two_megabytes_reads_its_record_in_a_diff_with_or_without_minus_diff(self):
        padding = '  "pad": [\n' + "    0,\n" * 300_000 + "    0\n  ]\n}\n"
        large = LEVEL.replace('  "outro": 2\n}\n', '  "outro": 2,\n') + padding
        self.assertGreater(len(large), 2_000_000)
        self.write(self.repo, ".gitattributes", "data/marked.json -diff\n")
        self.write(self.repo, "data/large.json", large)
        self.write(self.repo, "data/marked.json", large)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "large")
        self.write(self.repo, "data/large.json", large.replace('"f1": 1,', '"f1": 2,'))
        self.write(self.repo, "data/marked.json", large.replace('"f1": 1,', '"f1": 2,'))

        _work, state = self.init_work("--since", "HEAD")

        reading = {entry["path"]: (entry["binary"], entry.get("note"), entry.get("units")) for entry in state["files"]}
        self.assertEqual(reading, {"data/large.json": (False, None, [[1, 29]]),
                                   "data/marked.json": (False, None, [[1, 29]])})

    def test_changed_line_in_test_folder_data_file_reads_its_record_not_the_whole_file(self):
        self.write(self.repo, "tests/fixtures/level.json", LEVEL)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "fixture")
        self.write(self.repo, "tests/fixtures/level.json", LEVEL.replace('"f1": 1,', '"f1": 2,'))

        _work, state = self.init_work("--since", "HEAD")

        files = {entry["path"]: entry for entry in state["files"]}
        fixture = files["tests/fixtures/level.json"]
        self.assertEqual((fixture["class"], fixture["lens"], fixture.get("units")), ("test", "code", [[1, 29]]))

    def test_added_yaml_list_item_at_its_key_indent_reads_the_item_and_ten_lines_around(self):
        entries = "".join(f"  - m_GUID: g{number}\n    m_Address: a{number}\n" for number in range(30))
        group = "MonoBehaviour:\n  m_Name: Shared\n  m_SerializedEntries:\n" + entries
        self.write(self.repo, "data/group.asset", group)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "group")
        added = "  - m_GUID: new\n    m_Address: new\n"
        self.write(self.repo, "data/group.asset", group.replace("  - m_GUID: g15\n", added + "  - m_GUID: g15\n"))

        self.assertEqual(self.read_units("data/group.asset"), [[24, 45]])

    def test_top_level_data_line_reads_ten_lines_around(self):
        self.write(self.repo, "data/level 1.json", LEVEL.replace('"outro": 2', '"outro": 3'))

        self.assertEqual(self.read_units("data/level 1.json"), [[20, 31]])

    def test_changed_table_row_reads_the_header_and_the_row(self):
        self.write(self.repo, "data/items.csv", TABLE.replace("shield,12", "shield,14"))

        self.assertEqual(self.read_units("data/items.csv"), [[1, 1], [3, 3]])

    def test_list_prints_the_files_of_the_newest_review(self):
        self.write(self.repo, "data/items.csv", TABLE.replace("shield,12", "shield,14"))
        work, _state = self.init_work("--since", "HEAD")

        result = self.run_review("list")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "files: 1 (data 1), +1 -1")
        self.assertRegex(result.stdout.splitlines()[2],
                         r"^  data +work  \+1 -1  ~\d+\.\dk  data/items\.csv  \(lines 1, 3\)$")
        self.assertTrue(work.is_dir())


class OtherWorkTriageBase(OtherWorkScriptTest):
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
            "areas": WORK_AREAS,
            "groups": [{"name": "Level 1", "files": ["docs/design.md", "data/level 1.json"]}],
            "excluded": {"tools/build.py": "reviewed by hey-review-my-code"},
        }
        review.update(changes)
        (self.work / "review.json").write_text(json.dumps(review))

    def mark(self, step, candidates=0, proofs=0, cwd=None):
        counts = ["--candidates", str(candidates), "--proofs", str(proofs)] if step.startswith("group-") else []
        return self.run_review("mark", step, *counts, cwd=cwd)

    def judged_group(self):
        files = ["docs/design.md", "data/level 1.json"]
        return {"name": "Level 1", "files": files, "judged": judge_by_all(files)}

    def mark_in_order(self, *steps, cwd=None):
        for step in steps:
            result = self.mark(step, cwd=cwd)
            self.assertEqual(result.returncode, 0, f"mark {step}: {result.stderr}")


class OtherWorkTriageTest(OtherWorkTriageBase):

    def test_complete_triage_is_marked_with_its_coverage(self):
        self.write_review()

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "read 2 of 3 files: code 0 of 1, other work 2 of 2; excluded: 1",
            "steps done: triage",
        ])

    def test_triage_saves_the_class_moves_marked_save_as_project_rules(self):
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        self.work, self.state = self.init_work("--whole")
        rules_path = self.repo / ".claude/review-criteria/classes.json"
        kept = {"glob": "art/**", "class": "image", "reason": "concept art", "approved": "2026-01-05"}
        replaced = {"glob": "config/**", "class": "config", "reason": "loader settings", "approved": "2026-01-05"}
        self.write(self.repo, ".claude/review-criteria/classes.json", json.dumps({"rules": [replaced, kept]}))
        move = {"glob": "config/**", "class": "data", "reason": "balance tables designers edit", "save": True}
        self.write_review(groups=[{"name": "Level 1",
                                   "files": ["docs/design.md", "data/level 1.json", "config/units.json"]}],
                          classMoves=[move])

        # The date may change while the command runs, so the date before and the date after are both right.
        approval_dates = [datetime.date.today().isoformat()]
        result = self.mark("triage")
        approval_dates.append(datetime.date.today().isoformat())

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "saved 1 class rule to .claude/review-criteria/classes.json")
        rules = json.loads(rules_path.read_text())["rules"]
        self.assertIn(rules[-1].pop("approved"), approval_dates)
        self.assertEqual(rules, [
            kept, {"glob": "config/**", "class": "data", "reason": "balance tables designers edit"},
        ])

    def test_triage_without_moves_marked_save_writes_no_project_rules(self):
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        self.work, self.state = self.init_work("--whole")
        move = {"glob": "config/**", "class": "data", "reason": "balance tables designers edit"}
        self.write_review(groups=[{"name": "Level 1",
                                   "files": ["docs/design.md", "data/level 1.json", "config/units.json"]}],
                          classMoves=[move])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("saved", result.stdout)
        self.assertFalse((self.repo / ".claude/review-criteria/classes.json").exists())

    def test_saved_project_rule_classes_files_without_a_guess_in_the_next_init(self):
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        rule = {"glob": "config/**", "class": "data", "reason": "balance tables", "approved": "2026-01-05"}
        self.write(self.repo, ".claude/review-criteria/classes.json", json.dumps({"rules": [rule]}))

        result = self.run_review("init", "--whole", "--path", "config")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\n  data +work  \+1 -0  ~\S+  config/units\.json  "
                                        r"\(by project rule config/\*\*\)\n")
        self.assertNotIn("class guesses", result.stdout)

    def test_invalid_saved_class_rule_stops_init_naming_the_file_and_rule(self):
        rules_path = self.repo / ".claude/review-criteria/classes.json"
        rules = [{"glob": "config/**", "class": "data", "reason": "balance tables"},
                 {"glob": "art/**", "class": "pictures", "reason": "concept art"}]
        self.write(self.repo, ".claude/review-criteria/classes.json", json.dumps({"rules": rules}))

        result = self.run_review("init", "--whole", "--path", "docs")

        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(result.stderr, f'error: {rules_path}: rules[1] needs a "glob", a "reason" and a "class" of '
                                        "binary, config, data, generated, image, prose, source, test\n")

    def test_file_in_no_group_is_refused(self):
        self.write_review(groups=[{"name": "Design", "files": ["docs/design.md"]}])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "other work files in no group and not excluded (1):", "  data/level 1.json",
        ])

    def test_code_file_in_no_group_and_not_excluded_is_refused(self):
        self.write_review(excluded={})

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "code files in no group and not excluded (1):", "  tools/build.py",
        ])

    def test_code_file_in_a_group_counts_as_read(self):
        self.write_review(
            groups=[{"name": "Level 1", "files": ["docs/design.md", "data/level 1.json", "tools/build.py"]}],
            excluded={}, areas=BOTH_LENS_AREAS, profile=CODE_PROFILE,
        )

        result = self.mark("triage")

        self.assertEqual((result.returncode, result.stdout.splitlines()[0]),
                         (0, "read 3 of 3 files: code 1 of 1, other work 2 of 2; excluded: 0"))

    def test_missing_goal_fields_and_areas_are_named(self):
        self.write_review(task="", fields=None, areas=[])

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines(), [
            "error: the triage record in review.json is not complete:",
            "\"task\": the goal the work is checked against, from the task or the Goal question",
            "\"fields\": the list of fields the other work belongs to, such as [\"level design\"]",
            "\"areas\": the ids of the areas that judge every group",
        ])

    def test_two_groups_need_the_sessions_answer(self):
        two_groups = [{"name": "Design", "files": ["docs/design.md"]}, {"name": "Data", "files": ["data/level 1.json"]}]
        self.write_review(groups=two_groups)

        result = self.mark("triage")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], [
            "\"sessions\": \"manual\" or \"auto\", the answer to the Sessions question for 2 reading groups",
        ])

    def test_two_groups_with_the_sessions_answer_pass(self):
        two_groups = [{"name": "Design", "files": ["docs/design.md"]}, {"name": "Data", "files": ["data/level 1.json"]}]
        self.write_review(groups=two_groups, sessions="manual")

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_status_shows_the_session_plan_and_the_next_group_fit(self):
        self.write_review()
        tokens = sum(entry["tokens"] for entry in self.state["files"] if entry["class"] in ("prose", "data"))

        result = self.run_review("status")

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "state: in-progress")
        self.assertEqual(lines[3:], [
            "code since init: unchanged",
            "steps done: none",
            "automatic sessions: off",
            "task: Level 1 matches the design",
            "fields: level design",
            "areas: task, robustness, evidence, fit, simplicity, clarity",
            "findings: 0",
            "groups: 0 of 1 done; sessions planned: 1",
            "context budget per session: ~350.0k tokens (CONTEXT_GUARD_FIRST_WARNING)",
            "read 2 of 3 files: code 0 of 1, other work 2 of 2; excluded: 1",
            "files judged: task 0 of 2, robustness 0 of 2, evidence 0 of 2, fit 0 of 2, simplicity 0 of 2, "
            "clarity 0 of 2",
            f"  group-1 ~{review.format_tokens(tokens)} session 1  Level 1",
            "next: group-1 Level 1 (session 1 of 1)",
            "next group expected context growth: ~43.3k tokens (provisional, from 5 runs); context now: unknown",
            "patches: none; applied: none",
            "artifact: none",
            "worktree: none",
        ])

    def test_group_before_triage_is_refused(self):
        self.write_review(groups=[self.judged_group()])

        result = self.mark("group-1")

        self.assertEqual((result.returncode, result.stderr),
                         (2, "error: mark group-1 comes after triage, baseline; finish and mark them first\n"))

    def test_group_not_judged_by_every_area_is_refused(self):
        group = self.judged_group()
        group["judged"]["evidence"] = ["docs/design.md"]
        self.write_review(groups=[group])
        self.mark_in_order("triage", "baseline")

        result = self.mark("group-1")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[1:], ["evidence (1):", "  data/level 1.json"])

    def test_closing_steps_follow_every_group_in_order(self):
        self.write_review(groups=[self.judged_group()])

        self.mark_in_order("triage", "baseline", "group-1", "seams", "fixes")
        result = self.mark("report")

        self.assertEqual(result.stdout, "steps done: triage, baseline, group-1, seams, fixes, report\n")

    def test_seams_before_every_group_is_refused(self):
        self.write_review(groups=[self.judged_group()])
        self.mark_in_order("triage", "baseline")

        result = self.mark("seams")

        self.assertEqual(result.stderr, "error: mark seams comes after group-1; finish and mark them first\n")

    def test_report_names_every_missing_closing_step(self):
        self.write_review(groups=[self.judged_group()])
        self.mark_in_order("triage", "baseline", "group-1")

        result = self.mark("report")

        self.assertEqual(result.stderr, "error: mark report comes after seams, fixes; finish and mark them first\n")

    def test_unknown_step_is_refused(self):
        result = self.mark("code")

        self.assertEqual(result.stderr,
                         "error: unknown step code; steps: triage, baseline, overview, group-N, seams, tests, fixes, "
                         "report\n")

    def test_recorded_report_page_shows_in_status(self):
        self.write_review()

        recorded = self.run_review("artifact", "a1b2-page", "v3")
        result = self.run_review("status")

        self.assertEqual(recorded.stdout, "artifact: a1b2-page version v3\n")
        self.assertIn("artifact: a1b2-page version v3", result.stdout.splitlines())

    def test_status_without_a_review(self):
        folder = self.top / "empty folder"
        folder.mkdir()

        result = self.run_review("status", cwd=folder)

        self.assertEqual((result.returncode, result.stdout), (0, "state: none\n"))

    def test_status_with_a_damaged_state_names_the_file(self):
        (self.work / "state.json").write_text("{broken")

        result = self.run_review("status")

        expected = (f"error: state.json in {self.work} is damaged (Expecting property name enclosed in double quotes: "
                    "line 1 column 2 (char 1)); restore it or delete the work folder\n")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (2, "", expected))


class OddLayoutInitTest(OtherWorkTriageBase):
    """init on repositories whose folders carry no standard names, with the evidence each class came from."""

    def read_class_evidence(self, state, paths):
        """Returns {path: (class, step, evidence)} of the state's entries for paths."""
        entries = {entry["path"]: entry for entry in state["files"]}
        self.assertTrue(set(paths) <= set(entries), f"init listed {sorted(entries)}")
        return {path: (entries[path]["class"], entries[path]["classStep"], entries[path].get("classEvidence"))
                for path in paths}

    def test_tests_outside_test_folders_are_found_by_their_content(self):
        files = {
            "Game/Scripts/Shop.cs": "public class Shop { public int Price = 40; }\n",
            "Game/Checks/ShopChecks.cs": "using NUnit.Framework;\n\npublic class ShopChecks\n{\n    [Test]\n"
                                         "    public void BuysTheTank() { }\n}\n",
            "lib/orders.py": "TOTAL = 0\n",
            "tools/verify/orders_check.py": "import unittest\n\n\nclass OrdersCheck(unittest.TestCase):\n"
                                            "    def test_total_starts_at_zero(self):\n        pass\n",
        }
        for path, content in files.items():
            self.write(self.repo, path, content)

        _work, state = self.init_work("--whole", "--path", "Game", "lib", "tools/verify")

        self.assertEqual(self.read_class_evidence(state, files), {
            "Game/Scripts/Shop.cs": ("source", "default", None),
            "Game/Checks/ShopChecks.cs": ("test", "content", "test definitions"),
            "lib/orders.py": ("source", "default", None),
            "tools/verify/orders_check.py": ("test", "content", "test definitions"),
        })

    def test_vendored_folder_the_repository_unsets_is_read_as_source(self):
        self.write(self.repo, ".gitattributes", "server/vendor/** -linguist-vendored\n")
        self.write(self.repo, "server/vendor/acme/Client.php", "<?php\nclass Client {}\n")
        self.write(self.repo, "web/vendor/chart.js", "export const draw = () => 1;\n")

        _work, state = self.init_work("--whole", "--path", "server", "web")

        self.assertEqual(self.read_class_evidence(state, ["server/vendor/acme/Client.php", "web/vendor/chart.js"]), {
            "server/vendor/acme/Client.php": ("source", "default", None),
            "web/vendor/chart.js": ("generated", "guess", 'folder name "vendor"'),
        })

    def test_balance_data_under_config_corrected_and_saved_is_data_in_the_next_init(self):
        self.write(self.repo, "config/balance/units.json", '{"tank": 40}\n')
        self.write(self.repo, "config/balance/shop.json", '{"tank": 120}\n')
        balance = ["config/balance/shop.json", "config/balance/units.json"]
        first = self.run_review("init", "--whole")
        self.assertIn('  config    folder name "config"  config/**  2 files', first.stdout.splitlines())
        self.work = Path(first.stdout.splitlines()[0].removeprefix("work dir: "))
        move = {"glob": "config/balance/**", "class": "data", "reason": "balance tables designers edit",
                "save": True}
        self.write_review(groups=[{"name": "Level 1", "files": ["docs/design.md", "data/level 1.json", *balance]}],
                          classMoves=[move])
        triage = self.mark("triage")
        self.assertEqual(triage.returncode, 0, triage.stderr)

        _work, state = self.init_work("--whole")

        self.assertEqual(self.read_class_evidence(state, balance), {
            path: ("data", "project", "project rule config/balance/**") for path in balance})
        self.assertNotIn("guess", [entry["classStep"] for entry in state["files"]])


class GroupRecordTest(OtherWorkTriageBase):
    """mark group-N records what the work model is fitted from (session, position, context growth, sizes)."""

    def setUp(self):
        super().setUp()
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        design, level = ["docs/design.md"], ["data/level 1.json"]
        self.write_review(groups=[
            {"name": "Design", "files": design, "judged": judge_by_all(design)},
            {"name": "Level 1", "files": level, "judged": judge_by_all(level)},
        ], sessions="manual")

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

    def test_group_with_candidates_is_refused_until_candidates_file_exists(self):
        self.mark_in_order("triage", "baseline")

        result = self.mark("group-1", candidates=2, proofs=0)

        self.assertEqual((result.returncode, result.stderr.strip()), (2, (
            "error: mark group-1 counts 2 candidates, but candidates.md does not exist; write the group's "
            "candidates there first, so a later session keeps them")))

    def test_group_without_candidates_needs_no_candidates_file(self):
        self.mark_in_order("triage", "baseline")

        result = self.mark("group-1", candidates=0, proofs=0)

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_groups_of_one_session_record_position_and_growth_from_the_previous_mark(self):
        self.enter_session("session-a", 40_000)
        self.run_review("status")
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage", "baseline")
        (self.work / "candidates.md").write_text("- level 1 wave 3: unit cap\n")
        self.enter_session("session-a", 120_000)
        first = self.mark("group-1", candidates=3, proofs=2)
        self.enter_session("session-a", 170_000)
        second = self.mark("group-2", candidates=1, proofs=1)

        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stderr + second.stderr)
        records = self.read_group_records()
        skill_version = hashlib.sha256((SCRIPT.parent / "SKILL.md").read_bytes()).hexdigest()[:12]
        design_tokens = self.file_tokens("docs/design.md")
        self.assertEqual(records["group-1"], {
            "session": "session-a", "position": 1, "context_before": 50_000, "context_after": 120_000,
            "code_tokens": 0, "work_tokens": design_tokens, "class_tokens": {"prose": design_tokens},
            "criteria_tokens": 0, "candidates": 3, "proofs": 2, "skill_version": skill_version, "host": "cli",
        })
        self.assertEqual({key: records["group-2"][key] for key in ("position", "context_before", "context_after")},
                         {"position": 2, "context_before": 120_000, "context_after": 170_000})

    def test_first_group_of_a_new_session_grows_from_its_first_status(self):
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage", "baseline", "group-1")
        self.enter_session("session-b", 30_000)
        self.run_review("status")
        self.enter_session("session-b", 90_000)

        self.mark_in_order("group-2")

        record = self.read_group_records()["group-2"]
        self.assertEqual({key: record[key] for key in ("session", "position", "context_before", "context_after")},
                         {"session": "session-b", "position": 1, "context_before": 30_000, "context_after": 90_000})

    def test_group_marked_again_keeps_the_record_of_its_first_mark(self):
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage", "baseline")
        self.enter_session("session-a", 120_000)
        self.mark_in_order("group-1")
        self.enter_session("session-a", 125_000)

        self.mark_in_order("group-1")

        record = self.read_group_records()["group-1"]
        self.assertEqual({key: record[key] for key in ("position", "context_before", "context_after")},
                         {"position": 1, "context_before": 50_000, "context_after": 120_000})

    def test_group_outside_a_session_records_sizes_without_context(self):
        self.mark_in_order("triage", "baseline")

        self.mark_in_order("group-2")

        record = self.read_group_records()["group-2"]
        self.assertEqual({key: record[key] for key in ("session", "position", "context_before", "context_after",
                                                       "work_tokens")},
                         {"session": None, "position": None, "context_before": None, "context_after": None,
                          "work_tokens": self.file_tokens("data/level 1.json")})

    def test_mixed_group_records_code_and_other_work_tokens_by_lens_after_moves(self):
        files = ["docs/design.md", "tools/build.py"]
        design, tool = self.file_tokens("docs/design.md"), self.file_tokens("tools/build.py")
        cases = [("classes as read", [], (tool, design), "source"),
                 ("tool moved to data", [{"glob": "tools/build.py", "class": "data", "reason": "a level script"}],
                  (0, design + tool), "data")]
        for name, moves, (code_tokens, work_tokens), tool_class in cases:
            with self.subTest(name):
                self.work, self.state = self.init_work("--whole")
                self.write_review(groups=[{"name": "Mixed", "files": files,
                                           "judged": judge_by_all(files, BOTH_LENS_AREAS)},
                                          {"name": "Level 1", "files": ["data/level 1.json"],
                                           "judged": judge_by_all(["data/level 1.json"])}],
                                  areas=BOTH_LENS_AREAS, profile=CODE_PROFILE, sessions="manual", excluded={},
                                  classMoves=moves)
                self.mark_in_order("triage", "baseline")

                self.mark_in_order("group-1")

                record = self.read_group_records()["group-1"]
                self.assertEqual({key: record[key] for key in ("code_tokens", "work_tokens", "class_tokens")},
                                 {"code_tokens": code_tokens, "work_tokens": work_tokens,
                                  "class_tokens": {"prose": design, tool_class: tool}})

    def test_field_criteria_size_is_recorded(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        review = json.loads((self.work / "review.json").read_text())
        review["areas"].append("field-level-design")
        review["criteriaFiles"] = {"level design": LEVEL_DESIGN_PATH}
        for group in review["groups"]:
            group["judged"]["field-level-design"] = group["files"]
        (self.work / "review.json").write_text(json.dumps(review))
        self.mark_in_order("triage", "baseline")

        self.mark_in_order("group-1")

        self.assertEqual(self.read_group_records()["group-1"]["criteria_tokens"],
                         -(-len(LEVEL_DESIGN_CRITERIA.encode()) // BYTES_PER_TOKEN))

    def test_group_mark_without_counts_is_refused(self):
        self.mark_in_order("triage", "baseline")

        result = self.run_review("mark", "group-1")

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

        records = [review.find_record(lines, index, known) for index in range(len(lines))]

        self.assertEqual(records, [(0, 0), (1, 1), (1, 4), (1, 4), (4, 4), (5, 5), (6, 6)])

    def test_every_line_of_markdown_reads_its_section_and_plain_text_its_paragraph(self):
        lines = ["intro", "# One", "a", "", "b", "## Two", "c"]
        cases = [(".md", [(0, 0), (1, 4), (1, 4), (1, 4), (1, 4), (5, 6), (5, 6)]),
                 (".txt", [(0, 2), (0, 2), (0, 2), (0, 6), (4, 6), (4, 6), (4, 6)])]
        for suffix, sections in cases:
            with self.subTest(suffix):
                self.assertEqual(review.list_sections(lines, suffix), sections)


class ClassMoveTest(unittest.TestCase):
    FILES = [{"path": "config/balance.json", "class": "config"}, {"path": "config/units.json", "class": "config"},
             {"path": "dist/app.js", "class": "source"}]

    def test_later_move_wins_for_the_files_both_globs_match(self):
        moves = [{"glob": "config/**", "class": "data", "reason": "balance tables designers edit"},
                 {"glob": "config/units.json", "class": "config", "reason": "unit loader settings"}]

        classes, problems = review.read_file_classes(self.FILES, {"classMoves": moves})

        self.assertEqual((classes, problems), ({"config/balance.json": ("data", "work"),
                                                "config/units.json": ("config", "code"),
                                                "dist/app.js": ("source", "code")}, []))

    def test_move_to_a_never_read_class_leaves_the_file_without_a_lens(self):
        moves = [{"glob": "dist/**", "class": "generated", "reason": "bundler output"}]

        lenses, problems = review.read_file_lenses(self.FILES, {"classMoves": moves})

        self.assertEqual((lenses, problems), ({"config/balance.json": "code", "config/units.json": "code"}, []))


class GlobTest(unittest.TestCase):
    """compile_glob reads class correction and EditorConfig patterns the way git reads .gitattributes patterns."""

    def test_pattern_matches_paths_as_git_wildmatch(self):
        cases = [
            ("config/balance/**", "config/balance/a.json", True),
            ("config/balance/**", "config/balance/deep/a.json", True),
            ("config/balance/**", "other/config/balance/a.json", False),
            ("*.json", "a/b/c.json", True),
            ("src/*.py", "src/a.py", True),
            ("src/*.py", "src/sub/a.py", False),
            ("**/Tests/**", "Assets/Game/Tests/A.cs", True),
            ("**/Tests/**", "Assets/GameTests/A.cs", False),
            ("/docs/*.md", "docs/a.md", True),
            ("docs/", "docs/a/b.md", True),
            ("docs/", "src/docs/b.md", False),
            ("file?.txt", "file1.txt", True),
            ("file?.txt", "file12.txt", False),
            ("[!a]b.txt", "cb.txt", True),
            ("[!a]b.txt", "ab.txt", False),
            ("[^a]b.txt", "cb.txt", True),
            ("[^a]b.txt", "ab.txt", False),
            ("[a^]b.txt", "^b.txt", True),
            ("[]a]b.txt", "]b.txt", True),
            ("[!]a]b.txt", "]b.txt", False),
            ("[a-c]b.txt", "bb.txt", True),
            ("[user-id]b.txt", "db.txt", True),
            ("[user-id]b.txt", "rb.txt", True),
            ("[user-id]b.txt", "ib.txt", False),
            ("a[!b]c.txt", "a/c.txt", False),
            ("[[]slug]/a.txt", "[slug]/a.txt", True),
            ("a+b(1).txt", "a+b(1).txt", True),
            ("{a,b}.txt", "{a,b}.txt", True),
        ]
        for pattern, path, matches in cases:
            with self.subTest(pattern=pattern, path=path):
                self.assertEqual(bool(review.compile_glob(pattern).fullmatch(path)), matches)

    def test_braces_match_one_of_their_parts(self):
        cases = [
            ("*.{cs,vb}", "src/a.vb", True),
            ("*.{cs,vb}", "src/a.js", False),
            ("{a,{b,c}}.x", "c.x", True),
            ("{a,b}.txt", "{a,b}.txt", False),
            ("{unclosed.txt", "{unclosed.txt", True),
        ]
        for pattern, path, matches in cases:
            with self.subTest(pattern=pattern, path=path):
                self.assertEqual(bool(review.compile_glob(pattern, braces=True).fullmatch(path)), matches)

    def test_extended_glob_groups_match_as_jest_reads_them(self):
        cases = [
            ("**/?(*.)+(spec|test).[jt]s?(x)", "src/order.test.tsx", True),
            ("**/?(*.)+(spec|test).[jt]s?(x)", "test.js", True),
            ("**/?(*.)+(spec|test).[jt]s?(x)", "src/order.check.js", False),
            ("@(src|lib)/*.js", "lib/a.js", True),
            ("@(src|lib)/*.js", "app/a.js", False),
            ("*(ab).js", "ababab.js", True),
            ("!(draft)*.md", "final.md", True),
            ("!(draft)*.md", "draft-1.md", False),
            ("?(x).js", "?(x).js", False),
        ]
        for pattern, path, matches in cases:
            with self.subTest(pattern=pattern, path=path):
                compiled = review.compile_glob(pattern, braces=True, extglob=True)
                self.assertEqual(bool(compiled.fullmatch(path)), matches)

    def test_extended_glob_groups_are_plain_characters_without_extglob(self):
        self.assertTrue(review.compile_glob("?(x).js").fullmatch("a(x).js"))


class ClassingTest(unittest.TestCase):
    """Classing names the kind of evidence behind each class, so init can show which classes are guesses."""

    def make_classing(self, files, triage=None):
        """Writes files into a new folder and returns a Classing of that folder, with the triage record if given."""
        temp = tempfile.TemporaryDirectory(prefix="classing-")
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        for relative, content in files.items():
            (folder / relative).parent.mkdir(parents=True, exist_ok=True)
            (folder / relative).write_text(content, encoding="utf-8")
        return review.Classing(folder, "folder", triage)

    def classify_in_folder(self, files, paths):
        """Writes files into a new folder and returns {path: (class, step, evidence)} for paths."""
        classing = self.make_classing(files)
        return {path: tuple(classing.classify(path))[:3] for path in paths}

    def classify_samples(self, samples, settings=None):
        """Writes settings files into a new folder and returns {path: (class, step, evidence)} of each sample's
        path, classed with the sample as the file's first bytes."""
        classing = self.make_classing(settings or {})
        return {path: tuple(classing.classify(path, sample=sample.encode()))[:3] for path, sample in samples.items()}

    def test_triage_moves_outrank_saved_rules_and_the_later_saved_rule_wins(self):
        rules = [{"glob": "config/**", "class": "data", "reason": "balance tables"},
                 {"glob": "config/loader/**", "class": "config", "reason": "loader settings"},
                 {"glob": "**/package-lock.json", "class": "generated", "reason": "npm lock"},
                 {"glob": "tools/fixtures/**", "class": "test", "reason": "tool test inputs"}]
        moves = [{"glob": "config/units.json", "class": "source", "reason": "a script, not a table"}]
        classing = self.make_classing({".claude/review-criteria/classes.json": json.dumps({"rules": rules})},
                                      {"classMoves": moves})
        paths = ["config/balance.json", "config/loader/paths.json", "config/units.json", "web/package-lock.json",
                 "tools/fixtures/input.txt"]

        classes = {path: tuple(classing.classify(path)) for path in paths}

        self.assertEqual(classes, {
            "config/balance.json": ("data", "project", "project rule config/**", None, set()),
            "config/loader/paths.json": ("config", "project", "project rule config/loader/**", None, set()),
            "config/units.json": ("source", "review", "triage move config/units.json", None, set()),
            "web/package-lock.json": ("generated", "project", "project rule **/package-lock.json", None, {"lock"}),
            "tools/fixtures/input.txt": ("test", "project", "project rule tools/fixtures/**", None, {"fixture"}),
        })

    def test_guess_rule_matches_the_file_it_was_guessed_from(self):
        cases = {
            "Gui/Form1.Designer.cs": "**/*.Designer.cs",
            "Assets/Test_Scene.json": "**/Test_*",
            "web/Order.Spec.rb": "**/*.Spec.*",
            "Tools/App.CSPROJ": "**/*.CSPROJ",
            "app/[slug]/tests/a.json": "app/[[]slug]/tests/**",
        }
        classing = self.make_classing({})
        for path, rule in cases.items():
            with self.subTest(path):
                self.assertEqual(classing.classify(path).rule, rule)
                self.assertIsNotNone(review.compile_glob(rule).fullmatch(path))

    def test_guess_names_its_rule_and_marks(self):
        classing = self.make_classing({})
        paths = [
            "package-lock.json", "web/app.min.js", "lib/vendor/x/y.js", "src/OrderTest.cs",
            "game/Tests/Fixtures/order.json", "config/balance/units.json", "Shop.csproj", ".github/workflows/ci.yml",
        ]

        classes = {path: tuple(classing.classify(path)) for path in paths}

        self.assertEqual(classes, {
            "package-lock.json": ("generated", "guess", "lock file name", "**/package-lock.json", {"lock"}),
            "web/app.min.js": ("generated", "guess", "generated file ending", "**/*.min.js", set()),
            "lib/vendor/x/y.js": ("generated", "guess", 'folder name "vendor"', "lib/vendor/**", set()),
            "src/OrderTest.cs": ("test", "guess", "test file name", "**/*Test.*", set()),
            "game/Tests/Fixtures/order.json": ("test", "guess", 'folder name "Tests"', "game/Tests/**", {"fixture"}),
            "config/balance/units.json": ("config", "guess", 'folder name "config"', "config/**", set()),
            "Shop.csproj": ("config", "guess", "configuration file suffix", "**/*.csproj", set()),
            ".github/workflows/ci.yml": ("config", "guess", 'folder name ".github"', ".github/**", set()),
        })

    def test_markup_document_under_a_declared_test_root_is_prose(self):
        classes = self.classify_in_folder({"pytest.ini": "[pytest]\ntestpaths = tests\n"},
                                          ["tests/README.md", "tests/expected.txt"])

        self.assertEqual(classes, {
            "tests/README.md": ("prose", "default", "document format"),
            "tests/expected.txt": ("test", "declared", "pytest.ini testpaths"),
        })

    def test_go_testdata_inside_a_module_is_declared_test_data_with_the_fixture_mark(self):
        classing = self.make_classing({"svc/go.mod": "module shop/svc\n"})

        classes = {path: tuple(classing.classify(path)) for path in ["svc/parser/testdata/input.json",
                                                                     "tools/testdata/input.json"]}

        self.assertEqual(classes, {
            "svc/parser/testdata/input.json": ("test", "declared", "go testdata", None, {"fixture"}),
            "tools/testdata/input.json": ("data", "default", "data format", None, set()),
        })

    def test_lock_and_meta_files_inside_a_test_project_are_generated(self):
        classing = self.make_classing({
            "Shop.Verify/Shop.Verify.csproj":
                '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" /></ItemGroup></Project>\n',
        })
        paths = ["Shop.Verify/packages.lock.json", "Shop.Verify/Order.cs.meta", "Shop.Verify/Order.cs"]

        classes = {path: tuple(classing.classify(path)) for path in paths}

        self.assertEqual(classes, {
            "Shop.Verify/packages.lock.json":
                ("generated", "guess", "lock file name", "**/packages.lock.json", {"lock"}),
            "Shop.Verify/Order.cs.meta": ("generated", "guess", "generated file ending", "**/*.meta", set()),
            "Shop.Verify/Order.cs": ("test", "declared", "Shop.Verify/Shop.Verify.csproj test project", None, set()),
        })

    def test_check_neutral_files_are_task_files_and_documents_or_images_classed_prose_or_image(self):
        classing = self.make_classing({})
        cases = {
            ".claude/tasks/x/PLAN.md": True,
            "docs/guide.md": True,
            "tests/README.md": True,
            "assets/logo.png": True,
            "tests/fixtures/expected.md": False,
            "tests/snapshots/home.png": False,
            "requirements.txt": False,
            "src/main.py": False,
        }

        neutral = {path: classing.is_check_neutral(path) for path in cases}

        self.assertEqual(neutral, cases)

    def test_content_signals_class_a_file_that_its_path_leaves_open(self):
        classes = self.classify_samples({
            "api/order.pb.go": "// Code generated by protoc-gen-go. DO NOT EDIT.\npackage api\n",
            "Models/Order.cs": "// <auto-generated>\n//   This code was generated by a tool.\n// </auto-generated>\n"
                               "class Order {}\n",
            "web/order.js": "/*\n * This file is automatically generated.\n */\nexport const order = 1;\n",
            "app/orders.py": "import os\n# @generated\n",
            "Assets/Player.cs.meta": "fileFormatVersion: 2\nguid: 0a1b\n",
            "web/app.js": "var a=" + "1," * 200 + "2;\n",
            "web/app.js.map": '{"version":3,"sources":["a.ts"],"mappings":"AAAA"}\n',
            "checks/orders.py": "import pytest\n\n\ndef test_order():\n    assert True\n",
            "app/helpers.py": "def test_value():\n    return 1\n",
            "web/order.check.ts": "import { describe, it, expect } from 'vitest';\n"
                                  "describe('order', () => { it('adds', () => expect(1).toBe(1)); });\n",
            "web/math.ts": "export const add = (a, b) => a + b;\nif (import.meta.vitest) {\n"
                           "  const { it, expect } = import.meta.vitest;\n  it('adds', () => expect(add(1, 2)).toBe(3));\n}\n",
            "Game/OrderChecks.cs": "using NUnit.Framework;\n\n[TestFixture]\nclass OrderChecks\n{\n    [Test]\n"
                                   "    public void Adds() {}\n}\n",
            "app/OrderCheck.php": "<?php\nclass OrderCheck extends \\PHPUnit\\Framework\\TestCase {}\n",
        })

        generated_comment = ("generated", "content", "generated-code comment")
        test_definitions = ("test", "content", "test definitions")
        self.assertEqual(classes, {
            "api/order.pb.go": generated_comment,
            "Models/Order.cs": generated_comment,
            "web/order.js": generated_comment,
            "app/orders.py": ("source", "default", ""),
            "Assets/Player.cs.meta": ("generated", "content", "Unity .meta file"),
            "web/app.js": ("generated", "content", "minified"),
            "web/app.js.map": ("generated", "content", "source map"),
            "checks/orders.py": test_definitions,
            "app/helpers.py": ("source", "default", ""),
            "web/order.check.ts": test_definitions,
            "web/math.ts": ("source", "default", ""),
            "Game/OrderChecks.cs": test_definitions,
            "app/OrderCheck.php": test_definitions,
        })

    def test_words_about_other_generated_files_leave_a_file_handwritten(self):
        classes = self.classify_samples({
            "docs/clients.md": "# Automatically generated clients\n\nWe write the retry layer by hand.\n",
            "docs/api.md": "<!-- Automatically generated by docgen. -->\n# API\n",
            "app/check.py": '"""\nSuch scripts are automatically generated and cannot contain markers.\n"""\n',
            "app/tables.py": "# Automatically generated by scripts/make_tables.py.\nTABLES = {}\n",
            "app/tokens.py": "# DO NOT MODIFY: automatically generated code\nTOKENS = []\n",
            "app/nodes.py": '"""\nThis module was auto-generated from nodes.cfg.\n"""\n',
        })

        generated_comment = ("generated", "content", "generated-code comment")
        self.assertEqual(classes, {
            "docs/clients.md": ("prose", "default", "document format"),
            "docs/api.md": generated_comment,
            "app/check.py": ("source", "default", ""),
            "app/tables.py": generated_comment,
            "app/tokens.py": generated_comment,
            "app/nodes.py": generated_comment,
        })

    def test_declarations_win_over_content_signals(self):
        classes = self.classify_samples({
            "Models/Order.cs": "// <auto-generated />\nclass Order {}\n",
            "tests/values.py": "# @generated\nVALUES = [1]\n",
        }, settings={
            ".editorconfig": "[*.cs]\ngenerated_code = false\n",
            "pytest.ini": "[pytest]\ntestpaths = tests\n",
        })

        self.assertEqual(classes, {
            "Models/Order.cs": ("source", "default", ""),
            "tests/values.py": ("test", "declared", "pytest.ini testpaths"),
        })

    def test_refine_corrects_a_path_class_only_where_content_ranks_higher(self):
        classing = review.Classing(Path(tempfile.gettempdir()) / "no-such-classing-folder", "folder")
        sample = b"import pytest\n\ndef test_order():\n    assert True\n"
        cases = {
            "guess": (review.FileClass("generated", "guess", "generated folder name"), ("test", "content")),
            "default": (review.FileClass("source", "default", ""), ("test", "content")),
            "declared": (review.FileClass("source", "declared", "x"), ("source", "declared")),
            "fact": (review.FileClass("binary", "fact", "binary content"), ("binary", "fact")),
        }
        for step, (path_class, expected) in cases.items():
            with self.subTest(step):
                refined = classing.refine(path_class, "app/orders.py", sample)
                self.assertEqual((refined.name, refined.step), expected)

    def test_folder_scan_leaves_out_a_file_its_content_shows_generated_and_counts_it(self):
        temp = tempfile.TemporaryDirectory(prefix="classing-")
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        (folder / "src").mkdir()
        (folder / "src/order.py").write_text("ORDER = 1\n")
        (folder / "src/model.py").write_text("# Code generated by schema-gen. DO NOT EDIT.\nORDER = 2\n")
        state = {"root": str(folder), "root_kind": "folder", "paths": []}

        sources, left_out = review.list_head_sources(state, None, review.CODE_CLASSES, review.Classing(folder, "folder"))

        self.assertEqual([path for path, _content in sources], ["src/order.py"])
        self.assertEqual(left_out, {"generated files": 1})

    def test_jest_test_match_in_package_json_declares_tests_and_replaces_the_default_names(self):
        classes = self.classify_in_folder({
            "package.json": '{"name": "shop", "jest": {"testMatch": ["**/checks/**/*.js"]}}\n',
            "checks/order.js": "test('order', () => {});\n",
            "src/order.test.js": "test('order', () => {});\n",
        }, ["checks/order.js", "src/order.test.js"])

        self.assertEqual(classes, {
            "checks/order.js": ("test", "declared", "package.json testMatch"),
            "src/order.test.js": ("test", "guess", "test file name"),
        })

    def test_jest_script_configuration_gives_literal_roots_and_extended_globs(self):
        classes = self.classify_in_folder({
            "jest.config.ts": (
                "import type { Config } from 'jest';\n"
                "// testMatch: ['**/*.js'] is the old setting\n"
                "const config: Config = {\n"
                "  roots: ['<rootDir>/web'],\n"
                "  testMatch: ['<rootDir>/web/**/?(*.)+(check).[jt]s?(x)'],\n"
                "};\n"
                "export default config;\n"
            ),
            "web/cart/order.check.tsx": "it('orders', () => {});\n",
            "lib/order.check.ts": "export const order = 1;\n",
        }, ["web/cart/order.check.tsx", "lib/order.check.ts"])

        self.assertEqual(classes, {
            "web/cart/order.check.tsx": ("test", "declared", "jest.config.ts testMatch"),
            "lib/order.check.ts": ("source", "default", ""),
        })

    def test_jest_test_match_that_is_not_literal_falls_back_to_the_default_names(self):
        classes = self.classify_in_folder({
            "jest.config.js": "const patterns = ['**/*.check.js'];\nmodule.exports = { testMatch: patterns };\n",
            "src/order.check.js": "test('order', () => {});\n",
            "src/order.test.js": "test('order', () => {});\n",
        }, ["src/order.check.js", "src/order.test.js"])

        self.assertEqual(classes, {
            "src/order.check.js": ("source", "default", ""),
            "src/order.test.js": ("test", "runner", "jest.config.js testMatch not literal: jest default test files"),
        })

    def test_jest_test_regex_matches_the_path_as_jest_matches_an_absolute_one(self):
        classes = self.classify_in_folder({
            "jest.config.json": '{"testRegex": "/__checks__/.*\\\\.js$"}\n',
            "__checks__/order.js": "test('order', () => {});\n",
            "src/order.js": "export const order = 1;\n",
        }, ["__checks__/order.js", "src/order.js"])

        self.assertEqual(classes, {
            "__checks__/order.js": ("test", "declared", "jest.config.json testRegex"),
            "src/order.js": ("source", "default", ""),
        })

    def test_vitest_include_of_the_test_section_declares_tests_and_coverage_include_does_not(self):
        classes = self.classify_in_folder({
            "vite.config.ts": (
                "export default defineConfig({\n"
                "  plugins: [react()],\n"
                "  test: {\n"
                "    include: ['checks/**/*.ts'],\n"
                "    coverage: { include: ['src/**'] },\n"
                "  },\n"
                "});\n"
            ),
            "checks/order.ts": "it('orders', () => {});\n",
            "src/order.ts": "export const order = 1;\n",
        }, ["checks/order.ts", "src/order.ts"])

        self.assertEqual(classes, {
            "checks/order.ts": ("test", "declared", "vite.config.ts include"),
            "src/order.ts": ("source", "default", ""),
        })

    def test_vite_configuration_without_test_section_leaves_the_default_names(self):
        classes = self.classify_in_folder({
            "vite.config.ts": "export default defineConfig({ plugins: [react()] });\n",
            "src/order.test.ts": "it('orders', () => {});\n",
        }, ["src/order.test.ts"])

        self.assertEqual(classes, {"src/order.test.ts": ("test", "runner", "jest and vitest default test files")})

    def test_runner_default_names_hold_only_for_their_own_language(self):
        classes = self.classify_in_folder({
            "svc/go.mod": "module shop/svc\n",
            "svc/order_test.go": "package svc\n",
            "tools/order_test.go": "package tools\n",
            "app/test_orders.py": "def test_order():\n    assert True\n",
            "app/conftest.py": "import pytest\n",
            "web/__tests__/order.js": "test('order', () => {});\n",
            "lib/test_orders.rb": "class TestOrders; end\n",
        }, ["svc/order_test.go", "tools/order_test.go", "app/test_orders.py", "app/conftest.py",
            "web/__tests__/order.js", "lib/test_orders.rb"])

        self.assertEqual(classes, {
            "svc/order_test.go": ("test", "runner", "go *_test.go"),
            "tools/order_test.go": ("test", "guess", "test file name"),
            "app/test_orders.py": ("test", "runner", "pytest default test_*.py, *_test.py"),
            "app/conftest.py": ("test", "runner", "pytest conftest.py"),
            "web/__tests__/order.js": ("test", "runner", "jest and vitest default test files"),
            "lib/test_orders.rb": ("test", "guess", "test file name"),
        })

    def test_pytest_configuration_replaces_the_default_names_under_its_folder(self):
        classes = self.classify_in_folder({
            "lib/pytest.ini": "[pytest]\npython_files = check_*.py\n",
            "lib/test_orders.py": "def test_order():\n    assert True\n",
            "other/test_stock.py": "def test_stock():\n    assert True\n",
        }, ["lib/test_orders.py", "other/test_stock.py"])

        self.assertEqual(classes, {
            "lib/test_orders.py": ("test", "guess", "test file name"),
            "other/test_stock.py": ("test", "runner", "pytest default test_*.py, *_test.py"),
        })

    def test_jest_settings_that_leave_files_out_keep_them_out_of_the_tests(self):
        cases = {
            "negated testMatch": '"testMatch": ["**/checks/**/*.js", "!**/checks/support/**"]',
            "testPathIgnorePatterns":
                '"testMatch": ["**/checks/**/*.js"], "testPathIgnorePatterns": ["<rootDir>/checks/support/"]',
        }
        for name, options in cases.items():
            with self.subTest(name):
                classes = self.classify_in_folder({
                    "package.json": f'{{"jest": {{{options}}}}}\n',
                    "checks/order.js": "test('order', () => {});\n",
                    "checks/support/clock.js": "export const now = 1;\n",
                }, ["checks/order.js", "checks/support/clock.js"])

                self.assertEqual(classes, {
                    "checks/order.js": ("test", "declared", "package.json testMatch"),
                    "checks/support/clock.js": ("source", "default", ""),
                })

    def test_vitest_exclude_keeps_files_out_of_the_tests(self):
        classes = self.classify_in_folder({
            "vitest.config.ts": "export default defineConfig({\n"
                                "  test: { include: ['checks/**/*.ts'], exclude: ['checks/support/**'] },\n});\n",
        }, ["checks/order.ts", "checks/support/clock.ts"])

        self.assertEqual(classes, {
            "checks/order.ts": ("test", "declared", "vitest.config.ts include"),
            "checks/support/clock.ts": ("source", "default", ""),
        })

    def test_declaration_wins_over_a_runner_default_of_another_settings_file(self):
        classes = self.classify_in_folder({
            "package.json": '{"jest": {}}\n',
            "vitest.config.ts": "export default defineConfig({ test: { include: ['src/**/*.test.js'] } });\n",
        }, ["src/order.test.js"])

        self.assertEqual(classes, {"src/order.test.js": ("test", "declared", "vitest.config.ts include")})

    def test_cargo_package_without_autotests_declares_no_tests_folder(self):
        classes = self.classify_in_folder({
            "engine/Cargo.toml": '[package]\nname = "engine"\nautotests = false\n',
        }, ["engine/tests/smoke.rs"])

        self.assertEqual(classes, {"engine/tests/smoke.rs": ("test", "guess", 'folder name "tests"')})

    def test_sonar_tests_of_the_repository_root_without_inclusions_declare_nothing(self):
        classes = self.classify_in_folder({"sonar-project.properties": "sonar.tests=.\n"}, ["app/main.py"])

        self.assertEqual(classes, {"app/main.py": ("source", "default", "")})

    def test_later_editorconfig_section_wins(self):
        classes = self.classify_in_folder({
            ".editorconfig": "[*.cs]\ngenerated_code = true\n\n[src/*.cs]\ngenerated_code = false\n",
        }, ["src/Main.cs", "gen/Model.cs"])

        self.assertEqual(classes, {
            "src/Main.cs": ("source", "default", ""),
            "gen/Model.cs": ("generated", "declared", ".editorconfig generated_code"),
        })

    def test_unity_folder_joins_the_test_assembly_it_references_by_name(self):
        classes = self.classify_in_folder({
            "Assets/Verify/Verify.asmdef": '{"name": "Game.Verify", "defineConstraints": ["UNITY_INCLUDE_TESTS"]}\n',
            "Assets/More/More.asmref": '{"reference": "Game.Verify"}\n',
        }, ["Assets/More/Clock.cs"])

        self.assertEqual(classes, {"Assets/More/Clock.cs": (
            "test", "declared", "Assets/More/More.asmref reference to test assembly Assets/Verify/Verify.asmdef")})

    def test_class_comes_with_the_kind_of_evidence_that_decided_it(self):
        cases = [
            ("package-lock.json", False, None, ("generated", "guess")),
            ("lib/vendor/x.js", False, None, ("generated", "guess")),
            ("tests/helpers.py", False, None, ("test", "guess")),
            ("tests/blob.bin", True, None, ("binary", "fact")),
            ("config/app.json", False, None, ("config", "guess")),
            ("docs/guide.md", False, None, ("prose", "default")),
            ("data/levels.csv", False, None, ("data", "default")),
            ("src/main.py", False, None, ("source", "default")),
            ("deps/lib", False, "submodule", ("submodule", "fact")),
        ]
        classing = self.make_classing({})
        for path, binary, kind, expected in cases:
            with self.subTest(path):
                file_class = classing.classify(path, binary, kind)
                self.assertEqual((file_class.name, file_class.step), expected)


class GroupModelTest(unittest.TestCase):
    """A group's growth: the code model when it has code, else the work model's median for its place in the
    session, and at least the group's reading size."""

    def test_recorded_medians_apply_by_place_in_the_session(self):
        for position, growth in [(1, 60_000), (2, 25_000), (5, 25_000)]:
            with self.subTest(position=position), \
                    mock.patch.dict(review.WORK_GROUP_GROWTH_TOKENS, {"first": 60_000, "later": 25_000}), \
                    mock.patch.object(review, "WORK_MODEL_RUNS", 3):
                self.assertEqual(review.estimate_group_growth(0, 9_500, position),
                                 (growth, "provisional, from 3 runs"))

    def test_work_group_larger_than_the_median_grows_by_its_reading_size(self):
        cases = [(1, 60_000, 60_000), (1, 60_001, 60_001), (2, 200_000, 200_000)]
        for position, work_tokens, growth in cases:
            with self.subTest(position=position, work_tokens=work_tokens), \
                    mock.patch.dict(review.WORK_GROUP_GROWTH_TOKENS, {"first": 60_000, "later": 25_000}):
                self.assertEqual(review.estimate_group_growth(0, work_tokens, position)[0], growth)

    def test_group_with_code_uses_the_code_model_over_all_its_tokens(self):
        with mock.patch.dict(review.WORK_GROUP_GROWTH_TOKENS, {"first": 60_000, "later": 25_000}):
            result = review.estimate_group_growth(4_000, 9_500, 2)

        self.assertEqual(result, (review.estimate_group_context(13_500), "from code reviews"))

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
                self.assertEqual(review.get_next_group_position(state), position)


class CriteriaFileTest(unittest.TestCase):
    def test_valid_file_gives_header_and_criteria_with_wrapped_lines_joined(self):
        header, criteria, problems = review.check_criteria(LEVEL_DESIGN_CRITERIA)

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

        self.assertEqual(review.check_criteria(draft, is_draft=True)[2], [])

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
                self.assertEqual(review.check_criteria(text)[2], [problem])

    def test_saved_path_follows_the_field_area_id(self):
        self.assertEqual(review.get_criteria_path("Level Design"), LEVEL_DESIGN_PATH)


class FieldCriteriaTriageTest(OtherWorkTriageBase):
    def write_field_review(self, **changes):
        review = {"areas": [*WORK_AREAS, "field-level-design"],
                  "criteriaFiles": {"level design": LEVEL_DESIGN_PATH}}
        review.update(changes)
        self.write_review(**review)

    def test_field_area_with_approved_criteria_is_marked(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        self.write_field_review()

        result = self.mark("triage")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "steps done: triage")

    def test_field_area_in_a_linked_worktree_uses_the_main_worktree_criteria(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        linked = self.top / "linked worktree"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked))
        self.work, self.state = self.init_work("--whole", cwd=linked)
        self.write_field_review()

        result = self.run_review("mark", "triage", cwd=linked)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "steps done: triage")

    def test_group_in_a_linked_worktree_records_the_main_worktree_criteria_size(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        linked = self.top / "linked worktree"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked))
        self.work, self.state = self.init_work("--whole", cwd=linked)
        files = ["docs/design.md", "data/level 1.json"]
        group = {"name": "Level 1", "files": files, "judged": judge_by_all(files, [*WORK_AREAS, "field-level-design"])}
        self.write_field_review(groups=[group])
        self.mark_in_order("triage", "baseline", cwd=linked)

        self.mark_in_order("group-1", cwd=linked)

        records = json.loads((self.work / "state.json").read_text())["groups"]
        self.assertEqual(records["group-1"]["criteria_tokens"],
                         -(-len(LEVEL_DESIGN_CRITERIA.encode()) // BYTES_PER_TOKEN))

    def test_field_area_without_approved_criteria_is_refused(self):
        cases = [
            ("no file named", {"criteriaFiles": {}}, None,
             f"\"criteriaFiles\": must hold {{\"level design\": \"{LEVEL_DESIGN_PATH}\"}}, the approved criteria "
             "the area applies"),
            ("list in place of an object", {"criteriaFiles": [LEVEL_DESIGN_PATH]}, None,
             "\"criteriaFiles\": must be an object of {\"<field>\": \"<saved criteria path>\"}"),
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


class CriteriaCommandTest(OtherWorkScriptTest):
    def test_list_names_each_saved_file_with_its_state(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        self.write(self.repo, ".claude/review-criteria/economy.md", "Field: economy\n")

        result = self.run_review("criteria")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            ".claude/review-criteria/economy.md: economy, not approved, 0 criteria; 6 problems, shown by: criteria "
            ".claude/review-criteria/economy.md",
            f"{LEVEL_DESIGN_PATH}: level design, approved 2026-12-20, 1 criterion",
        ])

    def test_list_names_files_without_field_criteria_by_their_content(self):
        self.write(self.repo, ".claude/review-criteria/structure.md", "# Structure\n\nDate: 2026-12-26\n")
        self.write(self.repo, ".claude/review-criteria/earlier-misses.md", "- 2026-12-26: empty cart; order it.\n")

        result = self.run_review("criteria")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "checks from earlier misses: .claude/review-criteria/earlier-misses.md",
            "saved overview: .claude/review-criteria/structure.md",
        ])

    def test_list_names_one_problem_in_the_singular(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""))

        result = self.run_review("criteria")

        self.assertEqual((result.returncode, result.stdout), (0, f"{LEVEL_DESIGN_PATH}: level design, not approved, "
                                                                 f"1 criterion; 1 problem, shown by: criteria "
                                                                 f"{LEVEL_DESIGN_PATH}\n"))

    def test_list_in_a_linked_worktree_reads_the_main_worktree_criteria(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        linked = self.top / "linked worktree"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked))

        result = self.run_review("criteria", cwd=linked)

        self.assertEqual(result.returncode, 0, result.stderr)
        main = self.repo.resolve()
        self.assertEqual(result.stdout.splitlines(), [
            f"saved criteria live in the main worktree: {main}",
            f"{main / LEVEL_DESIGN_PATH}: level design, approved 2026-12-20, 1 criterion",
        ])

    def test_list_without_saved_files_says_so(self):
        result = self.run_review("criteria")

        self.assertEqual((result.returncode, result.stdout), (0, "no saved criteria in .claude/review-criteria/\n"))

    def test_draft_check_passes_without_approval_and_a_saved_check_refuses_it(self):
        draft = self.top / "draft.md"
        draft.write_text(LEVEL_DESIGN_CRITERIA.replace(APPROVED_HEADER, ""))

        as_draft = self.run_review("criteria", str(draft), "--draft")
        as_saved = self.run_review("criteria", str(draft))

        self.assertEqual((as_draft.returncode, as_draft.stdout),
                         (0, "criteria ok: level design, not approved, 1 criterion\n"))
        self.assertEqual((as_saved.returncode, as_saved.stderr),
                         (2, f"error: {draft} is not valid criteria:\nheader Approved: missing\n"))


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
            f"estimate: reading ~{review.format_tokens(code_tokens + notes_tokens)} tokens, code "
            f"~{review.format_tokens(code_tokens)}, other work ~{review.format_tokens(notes_tokens)}; sessions 1 "
            f"(~{review.format_tokens(SESSION_READ_TOKENS)} tokens each, the triage's packing)"))


class OtherWorkFixTest(OtherWorkScriptTest):
    def run_ok(self, *args, cwd=None):
        result = self.run_review(*args, cwd=cwd)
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

        result = self.run_review("patch", "save", "e1")

        self.assertEqual(
            (result.returncode, result.stderr),
            (2, "error: bad finding id e1; expected an area letter of TABREXPKFUDSVLQCN or a field's two or three "
                "letters, and a number\n"),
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

    def test_folder_patch_applied_before_is_not_applied_twice(self):
        folder = self.make_plain_folder()
        self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)
        (copy / "notes.md").write_text("# Notes\n\nForty-six units.\n")
        self.run_ok("patch", "save", "C1", cwd=folder)
        self.run_ok("apply", "C1", cwd=folder)

        result = self.run_ok("apply", "all", cwd=folder)

        self.assertEqual(result, "applied: none\nalready applied: C1\n")
        self.assertEqual((folder / "notes.md").read_text(), "# Notes\n\nForty-six units.\n")

    def test_git_only_worktree_options_are_refused_in_a_plain_folder(self):
        folder = self.make_plain_folder()
        work, _state = self.init_work(cwd=folder)
        cases = [("link", ["worktree", "link", "notes.md"]), ("base", ["worktree", "create", "--base"])]
        for name, args in cases:
            with self.subTest(name):
                result = self.run_review(*args, cwd=folder)

                self.assertEqual((result.returncode, result.stderr), (2, (
                    "error: worktree link and --base need a git repository; outside git, worktree create makes a "
                    "folder copy\n")))
                self.assertEqual(json.loads((work / "state.json").read_text())["copy"], None)

    def test_finish_refuses_unsaved_copy_edits(self):
        folder = self.make_plain_folder()
        self.init_work(cwd=folder)
        copy = self.create_place("copy: ", cwd=folder)
        (copy / "notes.md").write_text("changed\n")

        result = self.run_review("finish", cwd=folder)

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
