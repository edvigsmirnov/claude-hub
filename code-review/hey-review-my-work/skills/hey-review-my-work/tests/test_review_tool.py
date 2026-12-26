"""Tests for the files of review_tool: python3 -m unittest discover -s tests"""
import ast
import unittest
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

SKILL_FOLDER = Path(__file__).resolve().parent.parent
PACKAGE = SKILL_FOLDER / "review_tool"
MAX_LINES = 1000


def list_modules():
    """Returns {dotted name: path} of the package's files, its __init__ files left out."""
    modules = {
        ".".join(path.relative_to(SKILL_FOLDER).with_suffix("").parts): path
        for path in PACKAGE.rglob("*.py") if path.name != "__init__.py"
    }
    if not modules:
        raise AssertionError(f"no Python files in {PACKAGE}")
    return modules


def list_imports(path):
    """Returns the dotted names a file may import: of `from a import b` both a and a.b, since b may be a file."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    return names


class PackageLayoutTest(unittest.TestCase):
    def test_no_file_imports_itself_through_others(self):
        modules = list_modules()
        links = {name: list_imports(path) & set(modules) for name, path in modules.items()}
        circle = None
        try:
            TopologicalSorter(links).prepare()
        except CycleError as error:
            circle = error.args[1]
        self.assertIsNone(circle)

    def test_no_file_imports_the_scripts_that_use_the_package(self):
        importers = [name for name, path in list_modules().items() if list_imports(path) & {"review", "build_report"}]
        self.assertEqual(importers, [])

    def test_no_file_is_over_the_line_limit(self):
        sizes = {name: len(path.read_text(encoding="utf-8").splitlines()) for name, path in list_modules().items()}
        self.assertEqual({name: size for name, size in sizes.items() if size > MAX_LINES}, {})


if __name__ == "__main__":
    unittest.main()
