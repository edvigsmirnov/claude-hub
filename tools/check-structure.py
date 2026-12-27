#!/usr/bin/env python3
"""Check the hub layout, item READMEs and part names."""
import argparse
import ast
import hashlib
import json
import posixpath
import re
import sys
from dataclasses import dataclass
from pathlib import Path

CATEGORIES = (
    "task-management",
    "code-review",
    "context-efficiency",
    "toolset-improvement",
    "writing",
    "projects",
)
PROJECTS_CATEGORY = "projects"
TOP_LEVEL_FILES = {"README.md", "CLAUDE.md", "LICENSE", ".gitattributes", ".gitignore"}
TOP_LEVEL_FOLDERS = {".github", "tools", *CATEGORIES}
SKIPPED_NAMES = {".git", ".claude", ".idea", ".vscode", "__pycache__", ".pytest_cache"}
ITEM_ENTRIES = {"README.md", "skills", "plugins", "rules", "output-styles"}
REQUIRED_HEADINGS = ("## What it does", "## How to use")
SCOPES = {"user", "project"}
NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FRONTMATTER_KEY = re.compile(r"^([A-Za-z][\w-]*):\s*(.*)$")
# A folder right after a host name ("example.edu/home/name/") is part of a web address, not a personal path.
PERSONAL_PATH = re.compile(r"(?<![\w.-])(?:/home/[a-z_][\w.-]*/|/Users/[A-Za-z][\w.-]*/)|C:\\Users\\", re.IGNORECASE)
PLUGIN_ROOT_PATH = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}/([^\s\"']+)")
REQUIRED_WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
DUPLICATE_MIN_BYTES = 200
# Python lists only the modules of its own version, and the hub supports Python 3.10; scripts import these in a try.
MODULES_NEWER_THAN_PYTHON_3_10 = {"tomllib"}


@dataclass(frozen=True)
class Finding:
    path: str
    rule: int
    message: str

    def __str__(self):
        return f"{self.path}: rule {self.rule}: {self.message}"


class Checker:
    def __init__(self, root):
        self.root = root
        self.findings = []
        self.items = []
        self.part_owners = {}
        self.rule_owners = {}
        self.style_owners = {}
        self.style_name_owners = {}
        self.file_owners = {}

    def report(self, path, rule, message):
        relative = path.relative_to(self.root).as_posix() if path.is_absolute() else str(path)
        self.findings.append(Finding(relative or ".", rule, message))

    def run(self):
        self.check_top_level()
        for category in CATEGORIES:
            folder = self.root / category
            if folder.is_dir():
                self.check_category(folder)
        return self.findings

    def check_top_level(self):
        for entry in list_entries(self.root):
            allowed = TOP_LEVEL_FOLDERS if entry.is_dir() else TOP_LEVEL_FILES
            if entry.name not in allowed:
                self.report(entry, 1, "not allowed at the top level")

    def check_category(self, category):
        for entry in list_entries(category):
            if not entry.is_dir():
                self.report(entry, 2, "file outside an item folder")
            elif category.name == PROJECTS_CATEGORY:
                self.check_projects_group(entry)
            else:
                self.check_item(entry)

    def check_projects_group(self, group):
        if (group / "README.md").exists():
            self.report(group, 2, "item folder directly under projects/; use projects/<repository-name>/ or projects/shared/")
            return
        self.check_name(group)
        for entry in list_entries(group):
            if entry.is_dir():
                self.check_item(entry)
            else:
                self.report(entry, 2, "file outside an item folder")

    def check_name(self, path, name=None):
        name = name or path.name
        if not NAME_PATTERN.match(name):
            self.report(path, 3, "name is not lowercase words joined by hyphens")

    def check_item(self, folder):
        self.check_name(folder)
        for entry in list_entries(folder):
            if entry.name not in ITEM_ENTRIES:
                self.report(entry, 5, "item folder holds only README.md, skills/, plugins/, rules/ and output-styles/")
        skills = self.list_parts(folder / "skills")
        plugins = self.list_parts(folder / "plugins")
        self.check_item_readme(folder)
        required_modules = self.list_required_modules(folder)
        self.items.append(folder)
        for skill in skills:
            self.check_part_name(skill)
            self.check_skill(skill)
        for plugin in plugins:
            self.check_part_name(plugin)
            self.check_plugin(plugin, {part.name: part for part in skills + plugins})
        for part in skills + plugins:
            self.check_python_imports(part, required_modules)
            self.check_python_tests(part)
        for rule in self.list_file_parts(folder / "rules", self.rule_owners):
            self.check_rule_paths(rule)
        for style in self.list_file_parts(folder / "output-styles", self.style_owners):
            self.check_style_name(style)
        self.check_files(folder)

    def list_file_parts(self, folder, owners):
        """Checks a folder of single-file parts, such as rules/ or output-styles/, and returns its Markdown files.
        owners maps each file name of that part kind to the first file seen with it, across all items."""
        if not folder.is_dir():
            return []
        parts = []
        for entry in list_entries(folder):
            if entry.is_dir() or entry.suffix != ".md":
                self.report(entry, 5, f"{folder.name}/ holds only .md files")
                continue
            self.check_name(entry, entry.stem)
            owner = owners.setdefault(entry.name, entry)
            if owner != entry:
                owner_path = owner.relative_to(self.root).as_posix()
                self.report(entry, 8, f"{folder.name}/ file name also used by {owner_path}")
            parts.append(entry)
        return parts

    def check_style_name(self, style):
        """Reports a style whose name, the value users pick with outputStyle, an earlier style already has: Claude
        Code lists one of them and the other cannot be picked. The name is the frontmatter name, else the file name."""
        name = parse_frontmatter(style.read_text(encoding="utf-8")).get("name") or style.stem
        owner = self.style_name_owners.setdefault(name, style)
        if owner != style:
            owner_path = owner.relative_to(self.root).as_posix()
            self.report(style, 8, f"output style name {name!r} also used by {owner_path}")

    def check_rule_paths(self, rule):
        header = parse_frontmatter(rule.read_text(encoding="utf-8"))
        if "paths" in header and not list_rule_paths(header["paths"]):
            self.report(rule, 14, "paths must be a non-empty list or comma-separated string of patterns")

    def list_parts(self, folder):
        if not folder.is_dir():
            return []
        parts = []
        for entry in list_entries(folder):
            if entry.is_dir():
                parts.append(entry)
            else:
                self.report(entry, 5, f"{folder.name}/ holds only folders")
        return parts

    def check_item_readme(self, folder):
        readme = folder / "README.md"
        if not readme.is_file():
            self.report(folder, 6, "README.md is missing")
            return
        text = readme.read_text(encoding="utf-8")
        header = parse_frontmatter(text)
        if header.get("name") != folder.name:
            self.report(readme, 6, f"name must be {folder.name!r}")
        for key in ("description", "author"):
            if not header.get(key):
                self.report(readme, 6, f"{key} is missing")
        if "\n" in header.get("description", ""):
            self.report(readme, 6, "description must be one line")
        if folder.relative_to(self.root).parts[0] == PROJECTS_CATEGORY and not header.get("repositories"):
            self.report(readme, 6, "repositories is missing")
        scope = header.get("scope")
        if scope is not None and scope not in SCOPES:
            self.report(readme, 6, "scope must be user or project")
        lines = text.splitlines()
        for heading in REQUIRED_HEADINGS:
            if heading not in lines:
                self.report(readme, 6, f"heading {heading!r} is missing")

    def check_part_name(self, part):
        self.check_name(part)
        owner = self.part_owners.setdefault(part.name, part)
        if owner != part:
            self.report(part, 8, f"part name also used by {owner.relative_to(self.root).as_posix()}")

    def check_skill(self, skill):
        skill_file = skill / "SKILL.md"
        if not skill_file.is_file():
            self.report(skill, 7, "SKILL.md is missing")
            return
        header = parse_frontmatter(skill_file.read_text(encoding="utf-8"))
        if header.get("name") != skill.name:
            self.report(skill_file, 7, f"name must be {skill.name!r}")
        if not header.get("description"):
            self.report(skill_file, 7, "description is missing")

    def check_plugin(self, plugin, install_parts):
        manifest = read_json(plugin / ".claude-plugin" / "plugin.json")
        if manifest is None:
            self.report(plugin, 9, ".claude-plugin/plugin.json is missing or not valid JSON")
        elif manifest.get("name") != plugin.name:
            self.report(plugin / ".claude-plugin" / "plugin.json", 9, f"name must be {plugin.name!r}")
        hooks_file = plugin / "hooks" / "hooks.json"
        if not hooks_file.exists():
            return
        hooks = read_json(hooks_file)
        if hooks is None:
            self.report(hooks_file, 9, "not valid JSON")
            return
        for text in collect_strings(hooks):
            for path in PLUGIN_ROOT_PATH.findall(text):
                if not resolve_installed(plugin.name, path, install_parts):
                    self.report(hooks_file, 9, f"${{CLAUDE_PLUGIN_ROOT}}/{path} does not exist after install")
        for module in hooks.get("modules", []) if isinstance(hooks, dict) else []:
            if not (hooks_file.parent / module).is_file():
                self.report(hooks_file, 9, f"module {module} does not exist")

    def list_item_folders(self):
        for category in CATEGORIES:
            folder = self.root / category
            if not folder.is_dir():
                continue
            for entry in list_entries(folder):
                if not entry.is_dir():
                    continue
                if category == PROJECTS_CATEGORY:
                    yield from (child for child in list_entries(entry) if child.is_dir())
                else:
                    yield entry

    def list_required_modules(self, item):
        """Returns the names of the modules and package folders in the skill folders of the other hub items that the
        item README's requires names; installed, those skills sit beside the item's own, where its scripts import
        them from."""
        readme = item / "README.md"
        if not readme.is_file():
            return set()
        names = set(REQUIRED_WORD.findall(parse_frontmatter(readme.read_text(encoding="utf-8")).get("requires", "")))
        modules = set()
        for required in self.list_item_folders():
            if required == item or required.name not in names or not (required / "skills").is_dir():
                continue
            for skill in list_entries(required / "skills"):
                if skill.is_dir():
                    modules |= {path.stem for path in skill.glob("*.py")}
                    modules |= {path.parent.name for path in skill.glob("*/__init__.py")}
        return modules

    def check_python_imports(self, part, required_modules):
        python_files = [path for path in walk_files(part) if path.suffix == ".py"]
        packages = {path.parent for path in python_files if path.name == "__init__.py"}
        local_modules = {path.name for path in packages if path.parent not in packages}
        local_modules |= {path.stem for path in python_files if path.parent not in packages}
        standard_modules = set(sys.stdlib_module_names) | MODULES_NEWER_THAN_PYTHON_3_10 | {"__future__"}
        allowed = standard_modules | local_modules | required_modules
        for path in python_files:
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as error:
                self.report(path, 11, f"does not parse: {error.msg}")
                continue
            for module in list_imported_modules(tree):
                if module not in allowed:
                    self.report(path, 11, f"imports {module}, which is not in the standard library")

    def check_python_tests(self, part):
        tests = part / "tests"
        has_code = any(path.suffix == ".py" and tests not in path.parents for path in walk_files(part))
        if has_code and not any(tests.glob("test_*.py")):
            self.report(part, 13, "has Python code but no tests/test_*.py")

    def check_files(self, item):
        for path in walk_files(item):
            data = path.read_bytes()
            if PERSONAL_PATH.search(data.decode("utf-8", errors="ignore")):
                self.report(path, 10, "contains a personal path")
            if len(data) <= DUPLICATE_MIN_BYTES:
                continue
            digest = hashlib.sha256(data).hexdigest()
            owner_item, owner_path = self.file_owners.setdefault(digest, (item, path))
            if owner_item != item:
                self.report(path, 12, f"same content as {owner_path.relative_to(self.root).as_posix()}")

def list_entries(folder):
    return sorted(entry for entry in folder.iterdir() if entry.name not in SKIPPED_NAMES)


def walk_files(folder):
    for entry in list_entries(folder):
        if entry.is_dir():
            yield from walk_files(entry)
        elif entry.is_file():
            yield entry


def parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    header = {}
    key = None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = FRONTMATTER_KEY.match(line)
        if match:
            key = match.group(1)
            header[key] = match.group(2).strip().strip("\"'")
        elif key and line.startswith((" ", "\t")):
            header[key] = f"{header[key]}\n{line.strip()}".strip()
    return header


def list_rule_paths(value):
    lines = value.splitlines()
    if lines and all(line.startswith("-") for line in lines):
        patterns = [line[1:] for line in lines]
    else:
        if value.startswith("[") and value.endswith("]"):
            value = value[1:-1]
        patterns = value.split(",")
    patterns = [pattern.strip().strip("\"'") for pattern in patterns]
    return patterns if all(patterns) else []


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def collect_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from collect_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from collect_strings(child)


def resolve_installed(plugin_name, path, install_parts):
    installed = posixpath.normpath(posixpath.join(plugin_name, path))
    part_name, _, inner = installed.partition("/")
    part = install_parts.get(part_name)
    return part is not None and (part / inner).exists()


def list_imported_modules(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0]


def check(root):
    return Checker(Path(root).resolve()).run()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent, help="hub folder")
    arguments = parser.parse_args()
    checker = Checker(arguments.root.resolve())
    findings = checker.run()
    for finding in findings:
        print(finding)
    if findings:
        return 1
    print(f"ok: {len(checker.items)} items")
    return 0


if __name__ == "__main__":
    sys.exit(main())
