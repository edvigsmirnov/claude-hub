"""Mutation runs in the worktree and their results."""
import base64
import contextlib
import json
import os
import re
import signal
import subprocess
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.processes import start_child
from review_tool.work_folder import find_work, load_state
from review_tool.worktrees import MUTATION_RECORD, normalize_link_path, require_worktree

MUTATION_KEYS = ("group", "path", "find", "replace", "command", "note")


def load_mutation_spec(spec_path):
    try:
        entries = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ReviewError(f"mutation spec {spec_path}: {error}") from error
    if not isinstance(entries, list) or not entries:
        raise ReviewError("mutation spec must be a non-empty JSON list")
    problems = []
    for index, entry in enumerate(entries):
        entry = entry if isinstance(entry, dict) else {}
        missing = [key for key in MUTATION_KEYS if not isinstance(entry.get(key), str)]
        if missing:
            problems.append(f"entry {index}: missing text for {', '.join(missing)}")
    if problems:
        raise ReviewError("mutation spec rejected:\n" + "\n".join(problems))
    return entries


def count_occurrences(text, part):
    return len(re.findall(f"(?={re.escape(part)})", text)) if part else 0


def stop_process_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def run_mutation_command(command, folder, log_path, timeout):
    """Returns caught when the command fails, survived when it passes, or a Not run reason on timeout."""
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    if os.name == "nt":
        group_option = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        group_option = {"start_new_session": True}
    with open(log_path, "wb") as log, start_child(
        command, stop=stop_process_tree, shell=True, cwd=folder, stdin=subprocess.DEVNULL, stdout=log,
        stderr=subprocess.STDOUT, env=environment, **group_option,
    ) as process:
        try:
            exit_code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"Not run: timed out after {timeout} seconds"
    return "caught" if exit_code else "survived"


def run_unmutated_command(command, folder, log_path, timeout):
    """Returns None when the command passes on the unmutated worktree, else the Not run reason."""
    result = run_mutation_command(command, folder, log_path, timeout)
    if result == "survived":
        return None
    if result == "caught":
        return f"Not run: command fails without a mutation (log {log_path.name})"
    return result.replace("Not run: ", "Not run: without a mutation, ", 1)


def apply_mutation(work, worktree, entry, log_path, timeout):
    """Mutates one worktree file, runs the entry's command and restores the file; returns (line, result).

    The original bytes and this process id go to MUTATION_RECORD first, so the next worktree command restores the
    file when a SIGKILL stops this run before its own restore, and leaves it alone while this run lasts.
    """
    try:
        relative = normalize_link_path(entry["path"], "mutation")
    except ReviewError as error:
        return None, f"Not run: {error}"
    if any(relative == link or relative.startswith(link + "/") for link in worktree.get("links", [])):
        return None, f"Not run: {relative} is inside a linked path, the user's copy"
    path = Path(worktree["path"]) / relative
    if not path.is_file():
        return None, f"Not run: no file {relative} in the worktree"
    original = path.read_bytes()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError:
        return None, f"Not run: {relative} is not UTF-8 text"
    count = count_occurrences(text, entry["find"])
    if count != 1:
        return None, f"Not run: find text occurs {count} times in {relative}"
    line = text.count("\n", 0, text.index(entry["find"])) + 1
    record_path = work / MUTATION_RECORD
    record = {"path": relative, "original": base64.b64encode(original).decode("ascii"), "pid": os.getpid()}
    record_path.write_text(json.dumps(record), encoding="utf-8")
    try:
        path.write_bytes(text.replace(entry["find"], entry["replace"]).encode("utf-8"))
        result = run_mutation_command(entry["command"], worktree["path"], log_path, timeout)
    finally:
        path.write_bytes(original)
        record_path.unlink(missing_ok=True)
    return line, result


def find_mutation_result(results, mutation, command):
    """Returns the index of an earlier result of the same mutation and command, else the index after the last."""
    for index, result in enumerate(results):
        if result.get("mutation") == mutation and result.get("command") == command:
            return index
    return len(results)


def run_mutate(arguments):
    work = find_work(arguments)
    state = load_state(work)
    worktree = require_worktree(work, state)
    entries = load_mutation_spec(arguments.spec)
    results_path = work / "mutations.json"
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.is_file() else []
    logs = work / "mutation-logs"
    logs.mkdir(exist_ok=True)
    unmutated_reasons = {}
    for entry in entries:
        mutation = {key: entry[key] for key in ("path", "find", "replace")}
        position = find_mutation_result(results, mutation, entry["command"])
        log_path = logs / f"{position + 1}.log"
        command = entry["command"]
        if command not in unmutated_reasons:
            unmutated_log_path = logs / f"{position + 1}-unmutated.log"
            unmutated_reasons[command] = run_unmutated_command(
                command, worktree["path"], unmutated_log_path, arguments.timeout,
            )
        if unmutated_reasons[command]:
            line, result = None, unmutated_reasons[command]
        else:
            line, result = apply_mutation(work, worktree, entry, log_path, arguments.timeout)
        location = f"{entry['path']}:{line}" if line else entry["path"]
        outcome = {
            "group": entry["group"], "change": f"{location} {entry['note']}", "command": entry["command"],
            "result": result, "mutation": mutation,
        }
        if position < len(results):
            results[position] = outcome
        else:
            results.append(outcome)
        results_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        log_text = f"log {log_path.name}" if log_path.is_file() else "no log"
        print(f"{result:<9} {location} {entry['note']}  [{entry['group']}; {log_text}]")
    print(f"results: {results_path}")
