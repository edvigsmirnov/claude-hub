"""Tree keys of the reviewed state, and the check and artifact commands."""
import datetime
import hashlib
import os
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import Classing
from review_tool.git import get_working_tree_key, list_working_files, open_snapshot_index, read_git_text, run_git
from review_tool.work_folder import (
    ARCHIVE_FOLDER, CRITERIA_FOLDER, find_work, list_all_work_folders, load_state, locate_root, save_state,
)


def get_folder_key(state, skip=None):
    root = Path(state["root"])
    digest = hashlib.sha1()
    for name in list_working_files(state):
        path = root / name
        if not path.is_file() or (skip and skip(name)):
            continue
        content = path.read_bytes()
        digest.update(f"{name}\0{len(content)}\0".encode("utf-8", "surrogateescape"))
        digest.update(content)
    return digest.hexdigest()


def is_saved_criteria(path):
    return Path(path).as_posix().startswith(f"{CRITERIA_FOLDER}/")


def get_tree_key(state):
    """Returns the key of the code under review. It leaves out the saved field criteria, which the review itself
    writes, so saving them does not read as a change since init."""
    if state["root_kind"] != "git":
        return get_folder_key(state, skip=is_saved_criteria)
    root = Path(state["root"])
    if state["mode"] == "mr":
        return read_git_text(root, "rev-parse", f"{state['head']}^{{tree}}")
    return get_working_tree_key(root, left_out=CRITERIA_FOLDER)


def get_check_key(state):
    """Returns the key recorded checks are matched by: the working state without check-neutral files.

    A docs, image or task-file edit keeps the key, so recorded results stay reusable after it.
    """
    if state["mode"] == "mr":
        return get_tree_key(state)
    root = Path(state["root"])
    classing = Classing(root, state["root_kind"])
    if state["root_kind"] != "git":
        return get_folder_key(state, skip=classing.is_check_neutral)
    with open_snapshot_index(root) as env:
        listed = run_git(root, "ls-files", "--stage", "-z", env=env).stdout
    records = [(record, record.split(b"\t", 1)[1].decode("utf-8", "surrogateescape"))
               for record in listed.split(b"\0") if record]
    classing.read_attributes(path for _record, path in records)
    digest = hashlib.sha1()
    for record, path in records:
        if not classing.is_check_neutral(path):
            digest.update(record + b"\0")
    return digest.hexdigest()


def run_tree_key(arguments):
    root, root_kind = locate_root()
    if root_kind != "git":
        raise ReviewError("tree keys need a git repository")
    print(get_working_tree_key(root))


def verify_log_is_current(state, log_path):
    """Returns the log's absolute path when no file of the working state is newer than the log.

    Check-neutral files (docs, images, task folders) may be newer.
    """
    if state["mode"] == "mr":
        raise ReviewError("--log needs a review of the working state, not of a merge request")
    log_path = log_path.resolve()
    if not log_path.is_file():
        raise ReviewError(f"no log file {log_path}")
    log_time = log_path.stat().st_mtime
    root = Path(state["root"])
    names = list_working_files(state)
    classing = Classing(root, state["root_kind"])
    classing.read_attributes(names)
    newer = []
    for name in names:
        path = root / name
        if classing.is_check_neutral(name):
            continue
        if os.path.lexists(path) and path.lstat().st_mtime > log_time:
            newer.append(name)
    if newer:
        shown = ", ".join(sorted(newer)[:5]) + (" ..." if len(newer) > 5 else "")
        raise ReviewError(f"{len(newer)} file(s) changed after the log: {shown}")
    return log_path


def run_check(arguments):
    work = find_work(arguments)
    state = load_state(work)
    tree_key = get_tree_key(state)
    check_key = get_check_key(state)
    if arguments.action == "record":
        if not arguments.command or arguments.result is None:
            raise ReviewError("check record needs COMMAND and RESULT")
        check = {
            "command": arguments.command,
            "result": arguments.result,
            "tree_key": tree_key,
            "check_key": check_key,
            "recorded": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        if arguments.log:
            check["source"] = str(verify_log_is_current(state, Path(arguments.log)))
        state["checks"].append(check)
        save_state(work, state)
        print(f"recorded for tree {tree_key[:12]}")
        return
    matches = []
    work_base = work.parent.parent if work.parent.name == ARCHIVE_FOLDER else work.parent
    for folder in list_all_work_folders(work_base):
        try:
            checks = load_state(folder).get("checks", [])
        except ReviewError:
            continue
        for check in checks:
            # Records written before check keys existed match by the whole tree only.
            if check.get("check_key") == check_key or check["tree_key"] == tree_key:
                matches.append(check)
    if not matches:
        print("no recorded checks for the current code")
    for check in matches:
        source = f"  (from {check['source']})" if check.get("source") else ""
        print(f"{check['recorded']}  {check['command']}  ->  {check['result']}{source}")


def run_artifact(arguments):
    work = find_work(arguments)
    state = load_state(work)
    state["artifact"] = {"slug": arguments.slug, "version": arguments.version}
    save_state(work, state)
    print(f"artifact: {arguments.slug} version {arguments.version}")
