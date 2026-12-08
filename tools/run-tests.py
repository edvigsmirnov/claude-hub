#!/usr/bin/env python3
"""Run the unittest suites of tools/tests and of every tests/ folder inside the item folders."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIPPED_NAMES = {".git", ".claude", ".idea", ".vscode", "__pycache__", ".pytest_cache", "tools"}


def find_test_folders():
    folders = [ROOT / "tools" / "tests"]
    for category in sorted(ROOT.iterdir()):
        if category.is_dir() and category.name not in SKIPPED_NAMES and not category.name.startswith("."):
            folders.extend(sorted(path for path in category.rglob("tests") if path.is_dir()))
    return folders


def main():
    failed = []
    for folder in find_test_folders():
        name = folder.relative_to(ROOT).as_posix()
        print(f"== {name}", flush=True)
        result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(folder)])
        if result.returncode != 0:
            failed.append(name)
    if failed:
        print("failed suites: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
