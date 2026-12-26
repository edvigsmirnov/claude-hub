"""The base classes, helpers and sample texts that the tests of several files share."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "review.py"
sys.path.insert(0, str(SCRIPT.parent))


def load_steps(work):
    return json.loads((work / "state.json").read_text())["steps"]


# The areas that must judge every group of a review that reads only code, only other work, or both lenses.
CODE_AREAS = ["task", "correctness", "design", "simplicity", "conventions", "comments", "naming"]
WORK_AREAS = ["task", "robustness", "evidence", "fit", "simplicity", "clarity"]
BOTH_LENS_AREAS = ["task", "correctness", "robustness", "evidence", "fit", "design", "simplicity", "conventions",
                   "clarity", "comments", "naming"]
CODE_PROFILE = {"kinds": ["fix"], "emergency": False, "stage": "unreleased", "field": "brownfield",
                "greenfieldPaths": []}

# The triage record parts besides groups and exclusions that mark triage needs: the task, the areas and
# profile, the Report page answer and, as the test repository's README has the work lens, the fields.
TRIAGE_PARTS = {"task": "Return 2 from run.", "areas": BOTH_LENS_AREAS, "profile": CODE_PROFILE, "fields": [],
                "reportPage": True}

# The triage's confirmation of the class init guesses for the .gitignore of RepositoryTestCase's repository.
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


class RepositoryTestCase(ScriptTestCase):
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

    def write_one_group_review(self):
        work, state = self.init_review()
        self.assertTrue(state["files"], "init listed no files")
        review = {"groups": [{"name": "app", "files": [state["files"][0]["path"]]}], "areas": ["correctness"]}
        (work / "review.json").write_text(json.dumps(review))
        return work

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

    def read_progress(self, *args, env=None):
        return json.loads(self.review(*args, "progress", env=env))

    def read_step_states(self, work):
        return {step["id"]: step["state"] for step in self.read_progress("--work", str(work))["steps"]}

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

    def create_worktree(self):
        return Path(self.review("worktree", "create").split("worktree: ", 1)[1].strip())

    def write_mutation_spec(self, work, entries):
        spec_path = work / "scratch" / "spec.json"
        spec_path.parent.mkdir(exist_ok=True)
        spec_path.write_text(json.dumps(entries))
        return spec_path

    def write_kill_spec(self, work, kill_signal):
        # The command passes on the unmutated file and stops review.py, its parent, only on the mutated one.
        command = f"if grep -q 'return 3' src/app.py; then kill -{kill_signal} $PPID; sleep 5; fi"
        entry = {"group": "app", "path": "src/app.py", "find": "return 2", "replace": "return 3",
                 "command": command, "note": "returns 3"}
        return self.write_mutation_spec(work, [entry])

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

    def commit_files(self, files):
        for relative, content in files.items():
            self.write(relative, content)
        self.commit("fixture")

    def add_linked_checkout(self):
        self.commit("feature work")
        linked = self.top / "linked"
        self.git(self.repo, "worktree", "add", "--quiet", "--detach", str(linked), "HEAD")
        return linked

    def write_undecodable_name(self, folder):
        name = os.fsdecode(b"caf\xe9.py")
        content = "".join(f"CAFE_NAME_{number} = {number}\n" for number in range(1, 9))
        try:
            (folder / name).write_text(content)
        except OSError as error:
            self.skipTest(f"the file system refuses a name that is not UTF-8: {error}")
        return name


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
            "reportPage": True,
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
