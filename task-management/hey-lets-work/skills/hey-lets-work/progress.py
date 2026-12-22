#!/usr/bin/env python3
"""Run a command and keep its progress file, which the plugin draws above the prompt.

progress.py run "<title>" [options] -- <command>

The command's output passes through (stderr joins stdout) and its exit code is kept. Without options the count comes from
output lines such as "item 3 of 40" or "3/40". Each run has one .json file in ~/.cache/hey-lets-work/progress; its writer
replaces it as a whole on every write and deletes it at the end. title, claudePid, startedAt and updatedAt are required:

title, unit            what runs, and what it counts ("tests")
claudePid              the Claude Code process whose chat shows the run: CLAUDE_PID in the environment of its commands
runPid                 the process that keeps the file; when it is gone, the run stopped without an end. Without runPid,
                       such a run stays on screen as quiet
startedAt, updatedAt   seconds since 1970; updatedAt is the last sign of progress
done, total, failed    finished count, planned count or null, names of what failed. total without done: a run of that many
                       things whose finished ones cannot be counted
doneAt                 the second `done` last rose; without it, updatedAt stands for it
items                  every part in order as {name, result, note, seconds}; a part without result ("ok", "failed",
                       "skipped") is still ahead. Without `done` the parts are what is counted
now, itemStartedAt     current part and the second it started
steps, step            the names of the current part's steps, and the current one
"""
import argparse
import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
import time

from taskview import get_cache_folder, write_json_file

WRITE_PERIOD_SECONDS = 1
OUTPUT_END_SECONDS = 2
MAX_AGE_SECONDS = 24 * 3600
MAX_LINE_BYTES = 65536
COUNT = re.compile(r"(?<![\w/.-])(\d+) ?(?:/|of) ?(\d+)(?![\w/-])")
LINE_END = re.compile(rb"\r\n|\n|\r")


def delete_old_files(folder):
    """Delete files of runs that ended without deleting them, a day after their last write."""
    for path in folder.iterdir():
        with contextlib.suppress(FileNotFoundError):
            if time.time() - path.stat().st_mtime > MAX_AGE_SECONDS:
                path.unlink()


class RunProgress:
    """The progress of one command, read from its output lines."""

    def __init__(self, title, unit="items", total=None, items=None, done=None, failed=None, now=None):
        self.done_pattern, self.failed_pattern, self.now_pattern = done, failed, now
        started = time.time()
        self.fields = {
            "title": title, "unit": unit, "claudePid": os.environ.get("CLAUDE_PID"), "runPid": os.getpid(),
            "startedAt": started, "updatedAt": started,
        }
        if items:
            self.fields["items"] = [{"name": name} for name in items]
        self.is_counted_by_items = bool(items) and done is None
        if not self.is_counted_by_items:
            self.fields.update(total=total, failed=[])
        # Without a pattern, `done` waits for the first line with a count: a command may never print one.
        if done:
            self.fields["done"] = 0
        self.has_item_failed = False

    def note_output(self):
        """Record that the command printed something, also when it has not ended the line."""
        self.fields["updatedAt"] = time.time()

    def read_line(self, line):
        start = self.now_pattern.search(line) if self.now_pattern else None
        if start:
            self.start_item(get_match_name(start))
        failure = self.failed_pattern.search(line) if self.failed_pattern else None
        self.has_item_failed = self.has_item_failed or failure is not None
        if self.is_counted_by_items:
            return
        finished = self.done_pattern.search(line) if self.done_pattern else None
        count = None if self.done_pattern else COUNT.search(line)
        if finished:
            self.set_done(self.fields["done"] + 1)
        elif count and int(count[1]) <= int(count[2]):
            self.set_done(int(count[1]))
            self.fields["total"] = int(count[2])
        if failure:
            self.fields["failed"].append(get_match_name(finished if finished and finished.re.groups else failure))

    def set_done(self, done):
        if done != self.fields.get("done"):
            self.fields.update(done=done, doneAt=time.time())

    def start_item(self, name):
        """Make `name` the current item and, in a run with known items, finish the one before it."""
        items = self.fields.get("items")
        if name == self.fields.get("now") or (items and all(item["name"] != name for item in items)):
            return
        started = time.time()
        for item in items or []:
            if item["name"] == self.fields.get("now"):
                item["result"] = "failed" if self.has_item_failed else "ok"
                item["seconds"] = round(started - self.fields["itemStartedAt"], 1)
        self.fields.update(now=name, itemStartedAt=started)
        self.has_item_failed = False


def get_match_name(match):
    """Return group 1 of a match, or the whole match when the pattern has no group."""
    return (match[1] if match.re.groups else match[0]) or match[0]


def run_command(command, progress):
    """Run `command`, pass its output through and keep the progress file; return the exit code."""
    folder = get_cache_folder() / "progress"
    path = folder / f"run-{os.getpid()}.json"
    lock = threading.Lock()
    is_finished = threading.Event()
    # The command also runs when its progress cannot be written.
    try:
        folder.mkdir(parents=True, exist_ok=True)
        delete_old_files(folder)
    except OSError as error:
        print(f"progress.py: the progress may not be shown: {error}", file=sys.stderr)

    def write():
        with lock, contextlib.suppress(OSError):
            write_json_file(path, progress.fields)

    def keep_writing():
        last_update = None
        while not is_finished.wait(WRITE_PERIOD_SECONDS):
            if progress.fields["updatedAt"] != last_update:
                last_update = progress.fields["updatedAt"]
                write()

    # Python commands buffer output that goes to a pipe, so their lines would arrive only at the end.
    environment = {"PYTHONUNBUFFERED": "1", **os.environ}
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment)
    except OSError as error:
        print(f"progress.py: cannot run {command[0]}: {error.strerror}", file=sys.stderr)
        return 127
    signal.signal(signal.SIGTERM, lambda *_: process.terminate())
    write()
    writer = threading.Thread(target=keep_writing, daemon=True)
    writer.start()
    reader = threading.Thread(target=pass_output, args=(process.stdout, lock, progress), daemon=True)
    reader.start()
    try:
        code = process.wait()
    except KeyboardInterrupt:
        code = process.wait()
    finally:
        is_finished.set()
        writer.join()
        with contextlib.suppress(OSError):
            path.unlink()
    # A process that the command left in the background can keep the output open; the run ends without it.
    reader.join(OUTPUT_END_SECONDS)
    return code if code >= 0 else 128 - code


def pass_output(output, lock, progress):
    """Copy `output` to stdout and read its lines until it ends or nobody reads stdout."""
    rest = b""
    with output:
        while chunk := os.read(output.fileno(), 65536):
            try:
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
            except BrokenPipeError:
                # Python flushes stdout again when it exits, which would fail a second time.
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
                return
            *lines, rest = LINE_END.split(rest + chunk)
            rest = rest[-MAX_LINE_BYTES:]
            with lock:
                progress.note_output()
                for line in lines:
                    progress.read_line(line.decode("utf-8", "replace"))


def parse_pattern(text):
    try:
        return re.compile(text)
    except re.error as error:
        raise argparse.ArgumentTypeError(f"not a regular expression: {error}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    run = commands.add_parser("run", help="run a command and show its progress")
    run.add_argument("title")
    run.add_argument("--unit", default="items", help="what is counted, such as tests")
    run.add_argument("--total", type=int, help="planned count")
    run.add_argument("--done", type=parse_pattern, metavar="REGEX", help="a line that finishes one; group 1 names it")
    run.add_argument("--failed", type=parse_pattern, metavar="REGEX", help="a line that reports a failure")
    run.add_argument("--now", type=parse_pattern, metavar="REGEX", help="a line that starts an item; group 1 names it")
    run.add_argument("--items", metavar="A,B,C", help="every item in order, for runs whose --now lines name them")
    arguments = sys.argv[1:]
    if "--" not in arguments or arguments[-1] == "--":
        if "-h" not in arguments and "--help" not in arguments:
            parser.error("no command: end the options with -- and the command")
        command = []
    else:
        split = arguments.index("--")
        arguments, command = arguments[:split], arguments[split + 1:]
    options = parser.parse_args(arguments)
    items = [name for name in (options.items or "").split(",") if name]
    if items and options.now is None:
        parser.error("--items needs --now, whose lines name the items")
    if items and options.total is not None and options.done is None:
        parser.error("--total with --items needs --done, since without it the items are counted")
    progress = RunProgress(options.title, options.unit, options.total, items, options.done, options.failed, options.now)
    return run_command(command, progress)


if __name__ == "__main__":
    sys.exit(main())
