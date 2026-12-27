"""The start, size, file list and end of a review: the estimate, init, list and finish commands."""
import datetime
from pathlib import Path

from review_tool.checks import get_tree_key, is_saved_criteria
from review_tool.errors import ReviewError, ReviewHeldError
from review_tool.file_classes import Classing, get_file_lens, read_text_sample
from review_tool.git import list_working_files, run_git
from review_tool.progress import (
    count_open_findings, get_review_state, has_unreviewed_fixes, is_unfinished_fix_review,
)
from review_tool.runner_settings import tomllib
from review_tool.scope import (
    SESSION_READ_TOKENS, add_reading_sizes, count_sessions, describe_changes, describe_conversion, describe_folder,
    format_file_totals, format_lens_tokens, format_path, format_tokens, print_files, sum_lens_tokens,
)
from review_tool.sessions import REVIEW_SESSION_START_TOKENS, estimate_group_growth, read_context_budget
from review_tool.work_folder import (
    ARCHIVE_FOLDER, create_work_folder, find_work, format_earlier, format_held, get_free_path, get_session_process,
    get_work_base, is_held_by_another, is_recorded_by_earlier_skill, list_all_work_folders, list_work_folders,
    load_review, load_state, locate_root, lock_state, make_holder, read_holder, save_state, write_held_pointer,
)
from review_tool.worktrees import (
    MUTATION_RECORD, check_worktree, find_worktree_root, has_copy_edits, has_worktree_edits, remove_folder_copy,
    remove_path, remove_worktrees,
)

# Throwaway files of a review; an archived review keeps its state, review.json, candidates, report and patches.
ARCHIVE_DROPPED = ("scratch", "no-hooks", MUTATION_RECORD)


def read_review_target(root, root_kind, arguments):
    """Returns mode, base ref, base commit, head commit and the target's files with their class, lens and reading
    size."""
    if root_kind == "git":
        mode, base_ref, base, head, files = describe_changes(root, arguments)
    else:
        if arguments.base or arguments.since or getattr(arguments, "mr", None) is not None:
            raise ReviewError("--base, --since and --mr need a git repository")
        mode, base_ref, base, head, files = describe_folder(root, arguments)

    classing = Classing(root, root_kind)
    entries = {entry["path"]: entry for entry in files}
    classing.read_attributes(entries, lambda path: read_text_sample(root, mode, base, head, entries[path]))
    for entry in files:
        sample = read_text_sample(root, mode, base, head, entry)
        file_class = classing.classify(entry["path"], entry["binary"], entry.get("kind"), sample)
        entry["class"] = file_class.name
        entry["classStep"] = file_class.step
        if file_class.evidence:
            entry["classEvidence"] = file_class.evidence
        if file_class.rule:
            entry["classRule"] = file_class.rule
        if file_class.marks:
            entry["marks"] = sorted(file_class.marks)
        entry["lens"] = get_file_lens(entry["class"])
        describe_conversion(entry, file_class)
    add_reading_sizes(root, mode, base, head, files)
    return mode, base_ref, base, head, files


def print_estimate_size(base_ref, base, files):
    """Prints an estimate's base, files, reading size and sessions, and returns {"code": tokens, "work": tokens}.
    Sessions pack code and other work together, as the triage packs mixed groups; taskview.py's review gate reads
    them from the second line."""
    base_text = f"{base_ref} ({base[:7]})" if base else "none, whole files"
    print(f"estimate: base {base_text}; files {format_file_totals(files)}")
    sizes = sum_lens_tokens(files)
    reading = sum(sizes.values())
    sessions = count_sessions(reading) if reading else 0
    print(f"estimate: reading ~{format_tokens(reading)} tokens, {format_lens_tokens(sizes)}; sessions {sessions} "
          f"(~{format_tokens(SESSION_READ_TOKENS)} tokens each, the triage's packing)")
    return sizes


def run_estimate(arguments):
    root, root_kind = locate_root()
    _mode, base_ref, base, _head, files = read_review_target(root, root_kind, arguments)
    budget = read_context_budget()
    sizes = print_estimate_size(base_ref, base, files)
    growth, label = estimate_group_growth(sizes["code"], sizes["work"])
    fits = "yes" if REVIEW_SESSION_START_TOKENS + growth <= budget else "no"
    print(f"estimate: one group of this size grows the context ~{format_tokens(growth)} tokens ({label}); start "
          f"~{format_tokens(REVIEW_SESSION_START_TOKENS)}; fits one session of ~{format_tokens(budget)}: {fits}")


def find_review_with_fixes(arguments, root, root_kind):
    """Returns the work folder and state of the review whose applied fixes `init --fixes` reviews; raises ReviewError
    when it is a review of another folder, has no fixes to review or cannot be archived now."""
    named = find_work(arguments)
    # The archive step compares paths, and --work may name the folder by a relative path or through a link.
    folders = list_all_work_folders(get_work_base(root, root_kind))
    work = next((folder for folder in folders if folder.samefile(named)), named)
    state = load_state(work)
    if state.get("fixes_of"):
        condition = "it has no report yet: go on with it from the step that status names" \
            if is_unfinished_fix_review(state) else "its own fixes need no further review"
        raise ReviewError(f"{work} is itself a review of applied fixes; {condition}. "
                          f"To start it again: review.py --work {state['fixes_of']} init --fixes")
    if not has_unreviewed_fixes(state, load_review(work)):
        raise ReviewError(f"no applied fixes in {work}")
    require_separable_fixes(work, state, root)
    # An archived review keeps the holder it had, which holds nothing any more.
    if work.parent.name != ARCHIVE_FOLDER and is_held_by_another(state, get_session_process()):
        raise ReviewHeldError(read_holder(state))
    if has_unsaved_fix_edits(root, state):
        raise ReviewError(f"the {get_fix_place(state)} has unsaved edits; patch save or worktree reset first")
    return work, state


def require_separable_fixes(work, state, root):
    """Raises ReviewError when a command in root cannot tell the applied fixes of this review from other changes."""
    if state["root"] != str(root):
        if Path(state["root"]).exists():
            raise ReviewError(f"{work} is a review of {state['root']}; run init --fixes there")
        raise ReviewError(f"{work} is a review of {state['root']}, which no longer exists")
    if state["root_kind"] != "git":
        return
    tree = state["tree_key"]
    if not tree:
        raise ReviewError("the review began before the first commit, so its fixes cannot be told apart; "
                          "run init --whole")
    if run_git(root, "cat-file", "-e", tree, check=False).returncode != 0:
        raise ReviewError(f"git has removed the state before the fixes ({tree[:7]}), so they cannot be told apart; "
                          "review them with the other changes: init --base REF")


def has_unsaved_fix_edits(root, state):
    """Returns whether the worktree or folder copy that fixes are made in has edits patch save has not stored."""
    worktree = state.get("worktree")
    if worktree and check_worktree(root, worktree["path"], worktree["baseline"]) == "ok" \
            and has_worktree_edits(worktree):
        return True
    folder_copy = state.get("copy")
    return bool(folder_copy) and Path(folder_copy["path"]).is_dir() and has_copy_edits(folder_copy)


def get_fix_place(state):
    return "folder copy" if state.get("copy") else "worktree"


def read_fixes_target(root, root_kind, arguments, reviewed_state):
    """Returns what read_review_target returns, for all changes since the review with the fixes began: also fixes made
    by hand and changes from the user's answers, which no patch holds."""
    if root_kind != "git":
        if not arguments.path:
            raise ReviewError("outside git, init --fixes needs --path with the files the fixes changed")
        return read_review_target(root, root_kind, arguments)
    arguments.since = reviewed_state["tree_key"]
    mode, _base_ref, base, head, files = read_review_target(root, root_kind, arguments)
    # The recorded tree leaves the saved criteria out, so they would all count as added.
    return mode, "the state before the fixes", base, head, [
        entry for entry in files if not is_saved_criteria(entry["path"])]


def run_init(arguments):
    root, root_kind = locate_root()
    reviewed = None
    if arguments.fixes:
        reviewed, reviewed_state = find_review_with_fixes(arguments, root, root_kind)
        target = read_fixes_target(root, root_kind, arguments, reviewed_state)
    else:
        target = read_review_target(root, root_kind, arguments)
    mode, base_ref, base, head, files = target

    work_base = get_work_base(root, root_kind)
    work = create_work_folder(work_base, head[:7] if head else "nohead")
    session = get_session_process()
    state = {
        "version": 1,
        "root": str(root),
        "root_kind": root_kind,
        "mode": mode,
        "paths": arguments.path,
        "base_ref": base_ref,
        "base": base,
        "head": head,
        "tree_key": None,
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "steps": [],
        "checks": [],
        "artifact": None,
        "worktree": None,
        "worktree_base": None,
        "copy": None,
        "applied": [],
        "files": files,
        "holder": make_holder(session) if session else None,
    }
    if reviewed:
        state["fixes_of"] = str(reviewed)
    if root_kind == "folder" or head is not None:
        state["tree_key"] = get_tree_key(state)
    save_state(work, state)
    if session:
        write_held_pointer(work, session)

    print(f"work dir: {work}")
    base_text = f"{base_ref} ({base[:7]})" if base else "none, whole files"
    head_text = head[:7] if head else "none"
    if mode == "diff":
        head_text += " + working tree"
    print(f"mode: {mode}; base: {base_text}; head: {head_text}")
    if not files:
        print("no changes found; pass --base REF, --since TREEISH, --whole or --path")
    print_files(files)
    unread_settings = list_unread_settings(root, root_kind)
    if unread_settings:
        print("test settings not read (TOML needs Python 3.11 or later): "
              + ", ".join(format_path(path) for path in unread_settings))
    archived = archive_earlier_reviews(work_base, root, work, reviewed)
    if reviewed:
        state["fixes_of"] = str(archived.get(reviewed, reviewed))
        save_state(work, state)
        print(f"reviews the applied fixes of: {state['fixes_of']}")
        return
    earlier = find_earlier_review(work_base, root, files)
    if earlier:
        state["earlier"] = earlier
        save_state(work, state)
        print(format_earlier(earlier, len(files)))


def list_unread_settings(root, root_kind):
    """Returns the paths of the repository's pytest and Cargo settings files in TOML when this Python has no TOML
    reader, else an empty list."""
    if tomllib is not None:
        return []
    unread = []
    for path in list_working_files({"root": str(root), "root_kind": root_kind, "paths": []}):
        name = path.rpartition("/")[2].lower()
        if name in ("pytest.toml", ".pytest.toml", "cargo.toml") or (
                name == "pyproject.toml"
                and "[tool.pytest" in (root / path).read_text(encoding="utf-8", errors="replace")):
            unread.append(path)
    return unread


def run_list(arguments):
    print_files(load_state(find_work(arguments))["files"])


def find_earlier_review(work_base, root, files):
    """Returns {path, state, open, shared} of the newest archived review of this checkout that read one of these
    files, when it has open findings; otherwise None. Reviews of the earlier hey-review-my-work are skipped."""
    paths = {entry["path"] for entry in files}
    for folder in reversed(list_work_folders(work_base / ARCHIVE_FOLDER)):
        try:
            earlier = load_state(folder)
        except ReviewError:
            continue
        if earlier.get("root") != str(root) or is_recorded_by_earlier_skill(earlier):
            continue
        shared = len(paths & {entry["path"] for entry in earlier.get("files", [])})
        if not shared:
            continue
        review = load_review(folder)
        open_count = count_open_findings(review)
        if not open_count:
            return None
        return {"path": str(folder), "state": get_review_state(earlier, review), "open": open_count, "shared": shared}
    return None


def is_archived_with(earlier_root, root):
    """Returns True when init in root archives a review of earlier_root: the same checkout, or one that no longer
    exists. A review of another existing checkout of the repository may be running in another session."""
    return earlier_root == str(root) or not Path(earlier_root).exists()


def archive_earlier_reviews(work_base, root, current_work, reviewed=None):
    """Moves the earlier reviews of this checkout, and those of deleted checkouts, to <work base>/_done/ without
    their worktrees and scratch files. A review another running Claude Code session holds stays open, and so does
    one whose worktree or folder copy has unsaved edits, which is named. Names each review with applied fixes that no
    finished review covered, except `reviewed`, whose fixes the current review covers. Returns the new folder of each
    archived review by its old one."""
    archived_folders = {}
    for folder in list_work_folders(work_base):
        if folder == current_work:
            continue
        try:
            earlier_root = load_state(folder).get("root", "")
        except ReviewError:
            continue
        if not is_archived_with(earlier_root, root):
            continue
        try:
            archived = archive_review(root, folder, keeps_held=True)
        except ReviewHeldError as held:
            print(format_held(folder, held.holder))
            continue
        if archived is None:
            print(f"kept the earlier review {folder.name}, its {get_fix_place(load_state(folder))} has unsaved edits: "
                  f"review.py --work {folder} worktree remove")
            continue
        archived_folder, review_state = archived
        archived_folders[folder] = archived_folder
        print(f"archived the earlier review {folder.name} ({review_state})")
        archived_state = load_state(archived_folder)
        if folder != reviewed and has_unreviewed_fixes(archived_state, load_review(archived_folder)):
            print_fix_review_command("its applied fixes were not reviewed", archived_folder, root)
        elif is_unfinished_fix_review(archived_state) and archived_state["fixes_of"] != str(reviewed):
            print_fix_review_command("its review of applied fixes was not finished", Path(archived_state["fixes_of"]),
                                     root)
    return archived_folders


def print_fix_review_command(gap, work, root):
    """Prints the gap with the command that reviews the applied fixes of the review in work, or with the reason why
    that command cannot run."""
    try:
        if not (work / "state.json").is_file():
            raise ReviewError(f"no state.json in {work}")
        require_separable_fixes(work, load_state(work), root)
    except ReviewError as obstacle:
        print(f"{gap}, and init --fixes cannot do it: {obstacle}")
        return
    print(f"{gap}: review.py --work {work} init --fixes")


def archive_review(root, work, keeps_held=False):
    """Moves an open review's work folder to _done/ beside it, without its worktrees, folder copies and scratch files.

    root is the git checkout that registered the worktrees. Returns (archived folder, review state), or None when
    the worktree or folder copy has unsaved edits: the review then stays open and unchanged. With keeps_held, a review
    another running Claude Code session holds also stays open, and ReviewHeldError names its holder.
    """
    with lock_state(work):
        state = load_state(work)
        # Checked under the state lock, so a session that takes the review at the same moment keeps it.
        if keeps_held and is_held_by_another(state, get_session_process()):
            raise ReviewHeldError(read_holder(state))
        if has_unsaved_fix_edits(root, state):
            return None
        remove_worktrees(root, state)
        remove_folder_copy(state)
        for name in ARCHIVE_DROPPED:
            remove_path(work / name)
        save_state(work, state)
        review_state = get_review_state(state, load_review(work))
    archive = work.parent / ARCHIVE_FOLDER
    archive.mkdir(exist_ok=True)
    archived = get_free_path(archive, work.name)
    work.rename(archived)
    return archived, review_state


def run_finish(arguments):
    work = find_work(arguments, allows_earlier_skill=True)
    if work.parent.name == ARCHIVE_FOLDER:
        raise ReviewError(f"{work} is already archived")
    with lock_state(work):
        state = load_state(work)
        if arguments.unreviewed:
            state["fixes_unreviewed"] = arguments.unreviewed
        elif has_unreviewed_fixes(state, load_review(work)):
            raise ReviewError("the applied fixes are not reviewed yet: init --fixes starts their review and archives "
                              "this one; finish --unreviewed \"<reason>\" leaves them without a review")
        elif is_unfinished_fix_review(state):
            raise ReviewError("this review of applied fixes has no report yet: go on with it, or finish --unreviewed "
                              "\"<reason>\" leaves the fixes without a review")
        save_state(work, state)
    archived = archive_review(find_worktree_root(state), work)
    if archived is None:
        raise ReviewError(f"the {get_fix_place(state)} has unsaved edits; patch save or worktree reset first")
    archived_folder, review_state = archived
    print(f"archived: {archived_folder} ({review_state})")
