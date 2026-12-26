import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
SCRIPT = TOOLS / "check-structure.py"
VALID = Path(__file__).resolve().parent / "fixtures" / "valid"
ITEM = "code-review/sample-item"
SHARED_ITEM = "projects/shared/sample-shared-item"
SKILL = f"{ITEM}/skills/sample-skill"
HOOKS = f"{ITEM}/plugins/sample-plugin/hooks/hooks.json"
RULE = f"{ITEM}/rules/sample-rule.md"
RULE_PATHS = 'paths:\n  - "src/**/*.py"\n  - "tests/**/*.py"\n'

specification = importlib.util.spec_from_file_location("check_structure", SCRIPT)
check_structure = importlib.util.module_from_spec(specification)
specification.loader.exec_module(check_structure)


def write(root, path, text):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def replace(root, path, old, new):
    target = root / path
    text = target.read_text(encoding="utf-8")
    if old not in text:
        raise AssertionError(f"{old!r} not in {path}")
    target.write_text(text.replace(old, new), encoding="utf-8")


def import_shared_skill_script(root):
    """Gives the shared item's skill a script with tests, and makes sample-item's run.py import it."""
    shared_skill = f"{SHARED_ITEM}/skills/sample-shared-skill"
    write(root, f"{shared_skill}/shared_tool.py", "NAME = 'shared'\n")
    write(root, f"{shared_skill}/tests/test_shared_tool.py", "import shared_tool\n")
    replace(root, f"{SKILL}/run.py", "import helper\n", "import helper\nimport shared_tool\n")


def move_helper_into_package(root):
    """Moves the sample skill's helper.py into the package folder tool/, and makes run.py import it from there."""
    write(root, f"{SKILL}/tool/__init__.py", "")
    (root / SKILL / "helper.py").rename(root / SKILL / "tool" / "helper.py")
    replace(root, f"{SKILL}/run.py", "import helper", "import tool.helper")


def add_style_named_like_a_file(root):
    """Gives sample-item a style without a name, so its file name plain is its name, and the shared item a style
    whose frontmatter name is plain."""
    write(root, f"{ITEM}/output-styles/plain.md", "Answer plainly.\n")
    write(root, f"{SHARED_ITEM}/output-styles/other.md", "---\nname: plain\n---\n")


def rename_item(root, new_name):
    (root / ITEM).rename(root / "code-review" / new_name)
    replace(root, f"code-review/{new_name}/README.md", "name: sample-item", f"name: {new_name}")


BREAK_CASES = {
    "top-level folder": (1, lambda root: write(root, "misc/notes.md", "x")),
    "item directly under projects": (2, lambda root: write(root, "projects/stray-item/README.md", "x")),
    "file outside an item": (2, lambda root: write(root, "code-review/notes.md", "x")),
    "name format": (3, lambda root: rename_item(root, "Sample_Item")),
    "item entry": (5, lambda root: write(root, f"{ITEM}/scripts/tool.sh", "true")),
    "rule file type": (5, lambda root: write(root, f"{ITEM}/rules/notes.txt", "x")),
    "rule subfolder": (5, lambda root: write(root, f"{ITEM}/rules/python/style.md", "x")),
    "rule name format": (3, lambda root: write(root, f"{ITEM}/rules/Test_Rules.md", "x")),
    "duplicate rule name": (8, lambda root: write(root, f"{SHARED_ITEM}/rules/sample-rule.md", "# Other\n")),
    "style file type": (5, lambda root: write(root, f"{ITEM}/output-styles/notes.txt", "x")),
    "style subfolder": (5, lambda root: write(root, f"{ITEM}/output-styles/dark/plain.md", "x")),
    "style name format": (3, lambda root: write(root, f"{ITEM}/output-styles/Plain_Style.md", "x")),
    "duplicate style name": (
        8,
        lambda root: write(root, f"{SHARED_ITEM}/output-styles/sample-style.md", "---\nname: Other\n---\n"),
    ),
    "duplicate style frontmatter name": (
        8,
        lambda root: write(root, f"{SHARED_ITEM}/output-styles/other-style.md", "---\nname: Sample style\n---\n"),
    ),
    "style name equal to another style's file name": (8, add_style_named_like_a_file),
    "empty rule paths": (14, lambda root: replace(root, RULE, RULE_PATHS, "paths:\n")),
    "empty rule pattern": (14, lambda root: replace(root, RULE, RULE_PATHS, 'paths:\n  - "src/**"\n  - ""\n')),
    "trailing comma in rule paths": (14, lambda root: replace(root, RULE, RULE_PATHS, 'paths: "src/**, "\n')),
    "author missing": (6, lambda root: replace(root, f"{ITEM}/README.md", "author: Sample Author\n", "")),
    "scope value": (
        6,
        lambda root: replace(root, f"{ITEM}/README.md", "requires: python3", "requires: python3\nscope: global"),
    ),
    "skill name": (7, lambda root: replace(root, f"{SKILL}/SKILL.md", "name: sample-skill", "name: other")),
    "duplicate part name": (
        8,
        lambda root: write(
            root, f"{SHARED_ITEM}/skills/sample-skill/SKILL.md", "---\nname: sample-skill\ndescription: Copy.\n---\n"
        ),
    ),
    "missing hook script": (9, lambda root: replace(root, HOOKS, "hooks/guard.py", "hooks/missing.py")),
    "personal path": (10, lambda root: write(root, f"{SKILL}/notes.md", "See /home/someone/notes.")),
    "third-party import": (11, lambda root: replace(root, f"{SKILL}/run.py", "import json", "import requests")),
    "import from an item requires does not name": (11, import_shared_skill_script),
    "import of a file inside a package without the package's name": (
        11,
        lambda root: (
            write(root, f"{SKILL}/tool/__init__.py", ""),
            write(root, f"{SKILL}/tool/reader.py", "NAME = 'reader'\n"),
            replace(root, f"{SKILL}/run.py", "import json", "import reader"),
        ),
    ),
    "copied file": (
        12,
        lambda root: [write(root, f"{part}/data.txt", "x" * 300) for part in (SKILL, f"{SHARED_ITEM}/skills/sample-shared-skill")],
    ),
    "python without tests": (13, lambda root: shutil.rmtree(root / SKILL / "tests")),
}


class CheckStructureTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "hub"
        shutil.copytree(VALID, self.root)

    def tearDown(self):
        self.temporary.cleanup()

    def test_valid_fixture_passes(self):
        self.assertEqual(check_structure.check(self.root), [])

    def test_project_scope_item_with_plugin_passes(self):
        replace(self.root, f"{ITEM}/README.md", "requires: python3", "requires: python3\nscope: project")
        self.assertTrue((self.root / ITEM / "plugins").is_dir())
        self.assertEqual(check_structure.check(self.root), [])

    def test_import_of_a_standard_module_newer_than_python_3_10_passes(self):
        guarded_import = "try:\n    import tomllib\nexcept ImportError:\n    tomllib = None"
        replace(self.root, f"{SKILL}/run.py", "import json", guarded_import)
        self.assertEqual(check_structure.check(self.root), [])

    def test_rule_paths_forms_pass(self):
        for form in ('paths: "src/**/*.py, tests/**"\n', 'paths: ["src/**/*.py", "tests/**"]\n', "paths: src/**\n"):
            with self.subTest(form):
                shutil.rmtree(self.root)
                shutil.copytree(VALID, self.root)
                replace(self.root, RULE, RULE_PATHS, form)
                self.assertEqual(check_structure.check(self.root), [])

    def test_style_with_the_name_of_a_rule_passes(self):
        write(self.root, f"{ITEM}/output-styles/sample-rule.md", "---\nname: Sample rule style\n---\n")
        self.assertEqual(check_structure.check(self.root), [])

    def test_import_from_an_item_named_in_requires_passes(self):
        import_shared_skill_script(self.root)
        replace(self.root, f"{ITEM}/README.md", "requires: python3", "requires: python3, the sample-shared-item item")

        self.assertEqual(check_structure.check(self.root), [])

    def test_import_of_a_package_from_an_item_named_in_requires_passes(self):
        import_shared_skill_script(self.root)
        replace(self.root, f"{ITEM}/README.md", "requires: python3", "requires: python3, the sample-shared-item item")
        script = self.root / SHARED_ITEM / "skills" / "sample-shared-skill" / "shared_tool.py"
        package = script.with_suffix("")
        package.mkdir()
        script.rename(package / "__init__.py")

        self.assertEqual(check_structure.check(self.root), [])

    def test_import_from_a_package_of_the_same_skill_passes(self):
        move_helper_into_package(self.root)

        self.assertEqual(check_structure.check(self.root), [])

    def test_home_folder_inside_web_address_passes(self):
        write(self.root, f"{SKILL}/notes.md", "See <https://www.example.edu/home/someone/page.html>.")
        self.assertEqual(check_structure.check(self.root), [])

    def test_hub_passes(self):
        findings = check_structure.check(TOOLS.parent)
        self.assertEqual(findings, [], [str(finding) for finding in findings])

    def test_each_break_case_reports_its_rule(self):
        for name, (rule, apply_break) in BREAK_CASES.items():
            with self.subTest(name):
                shutil.rmtree(self.root)
                shutil.copytree(VALID, self.root)
                apply_break(self.root)
                findings = check_structure.check(self.root)
                self.assertEqual([finding.rule for finding in findings], [rule], [str(f) for f in findings])

    def test_every_rule_has_a_break_case(self):
        self.assertEqual(sorted({rule for rule, _ in BREAK_CASES.values()}), [1, 2, 3, *range(5, 15)])

    def test_command_line_exit_codes(self):
        passing = subprocess.run([sys.executable, SCRIPT, "--root", self.root], capture_output=True, text=True)
        self.assertEqual((passing.returncode, passing.stdout), (0, "ok: 2 items\n"))
        write(self.root, "misc/notes.md", "x")
        failing = subprocess.run([sys.executable, SCRIPT, "--root", self.root], capture_output=True, text=True)
        self.assertEqual(failing.returncode, 1)
        self.assertEqual(failing.stdout, "misc: rule 1: not allowed at the top level\n")


if __name__ == "__main__":
    unittest.main()
