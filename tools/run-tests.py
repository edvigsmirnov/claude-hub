#!/usr/bin/env python3
"""Run the unittest suites of tools/tests and of every tests/ folder inside the item folders, several processes at once.

run-tests.py [-v] [--jobs N] [FOLDER ...]   FOLDER limits the run to the suites inside it, such as an item folder
"""
import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIPPED_NAMES = {".git", ".claude", ".idea", ".vscode", "__pycache__", ".pytest_cache", "tools"}
# More processes than this made the run no faster on 24 cores.
MAX_DEFAULT_JOBS = 16
# Small enough that the last part does not keep the run waiting, large enough that few processes only start up.
TESTS_PER_PART = 20
# Runs in the suite's folder in its own process, since suites have modules of the same name. Without a range of tests it
# counts them. A range picks tests by position: a file that skips itself while it loads has no id to run it by. The
# result goes to a file, since a test may print anything at any time.
RUN_SUITE = """
import json, sys, unittest
from pathlib import Path
def walk(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from walk(item)
        else:
            yield item
result_path, *numbers = sys.argv[1:]
loader = unittest.TestLoader()
tests = list(walk(loader.discover(".")))
result = {"count": len(tests), "errors": loader.errors}
if numbers:
    start, stop, verbosity = map(int, numbers)
    runner = unittest.TextTestRunner(verbosity=verbosity, warnings="default")
    run = runner.run(unittest.TestSuite(tests[start:stop]))
    result = {"passed": run.wasSuccessful(), "skipped": len(run.skipped)}
Path(result_path).write_text(json.dumps(result), encoding="utf-8")
"""


def find_test_folders():
    folders = [ROOT / "tools" / "tests"]
    for category in sorted(ROOT.iterdir()):
        if category.is_dir() and category.name not in SKIPPED_NAMES and not category.name.startswith("."):
            # A mod's tests/ folder may hold only *.test.ts(x) files, which `claude plugin test` runs.
            folders.extend(sorted(path for path in category.rglob("tests") if any(path.glob("test_*.py"))))
    return folders


def select_test_folders(limits):
    """Returns the test folders inside the given folders, all without one; exits when a given folder holds none."""
    folders = find_test_folders()
    for limit in limits:
        if not any(folder.is_relative_to(limit.resolve()) for folder in folders):
            sys.exit(f"no test suite in {limit}")
    return [folder for folder in folders
            if not limits or any(folder.is_relative_to(limit.resolve()) for limit in limits)]


def run_suite(folder, *numbers):
    """Runs RUN_SUITE and returns the printed text and the result, {} when the process ended with an error or early."""
    with tempfile.TemporaryDirectory() as result_folder:
        result_path = Path(result_folder) / "result.json"
        command = [sys.executable, "-c", RUN_SUITE, str(result_path), *map(str, numbers)]
        # A test may print bytes that are not UTF-8.
        process = subprocess.run(command, cwd=folder, capture_output=True, text=True, errors="replace")
        finished = process.returncode == 0 and result_path.exists()
        result = json.loads(result_path.read_text(encoding="utf-8")) if finished else {}
    return process.stdout + process.stderr, result


def count_tests(folder):
    """Returns the number of a suite's tests and the text of what kept it from loading, "" when nothing did."""
    output, result = run_suite(folder)
    if not result:
        return 0, f"{output}\nthe suite ended while it loaded\n"
    return result["count"], "\n".join(result["errors"]) or ("" if result["count"] else "no tests found\n")


def format_skipped(count):
    return f", {count} skipped" if count else ""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--verbose", action="store_true", help="print a line per test")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 1, MAX_DEFAULT_JOBS),
                        help=f"processes at once (default: one per core, at most {MAX_DEFAULT_JOBS})")
    parser.add_argument("folders", nargs="*", type=Path, metavar="FOLDER")
    arguments = parser.parse_args()
    if arguments.jobs < 1:
        parser.error("--jobs needs at least 1")
    folders = select_test_folders(arguments.folders)
    verbosity = 2 if arguments.verbose else 1
    started = time.monotonic()
    failed, total, total_skipped = [], 0, 0
    pool = concurrent.futures.ThreadPoolExecutor(arguments.jobs)
    try:
        suites = []
        for folder, (count, problem) in zip(folders, pool.map(count_tests, folders)):
            starts = [] if problem else range(0, count, TESTS_PER_PART)
            runs = [pool.submit(run_suite, folder, start, start + TESTS_PER_PART, verbosity) for start in starts]
            suites.append((folder.relative_to(ROOT).as_posix(), count, problem, runs))
        for name, count, problem, runs in suites:
            print(f"== {name}", flush=True)
            results = [run.result() for run in runs]
            failures = [(output, result) for output, result in results if not result.get("passed")]
            for output, _ in results if arguments.verbose else failures:
                sys.stderr.write(output)
            sys.stderr.write(problem)
            sys.stderr.flush()
            skipped = sum(result.get("skipped", 0) for _, result in results)
            total += count
            total_skipped += skipped
            if problem or failures:
                failed.append(name)
            print(f"{count} tests, {'failed' if name in failed else 'ok'}{format_skipped(skipped)}", flush=True)
    finally:
        # Otherwise Ctrl-C ends the runner only after every waiting part has run.
        pool.shutdown(cancel_futures=True)
    print(f"{total} tests in {time.monotonic() - started:.0f} s{format_skipped(total_skipped)}")
    if failed:
        print("failed suites: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
