"""The snapshot and base worktrees of a review, and the folder copy outside git."""
import base64
import json
import os
import re
import shutil
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.git import (
    SKIPPED_FOLDERS, create_snapshot_commit, get_working_tree_key, read_git_text, resolve_commit, run_git,
)
from review_tool.processes import is_process_running, run_child
from review_tool.work_folder import find_work, get_cache_folder, hash_root, load_state, locate_root, save_state

MUTATION_RECORD = "mutation-active.json"

# Outside git, fixes are made in a folder copy under this folder of the cache folder.
COPY_FOLDER = "copies"


def remove_path(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def require_git_state(state):
    if state["root_kind"] != "git":
        raise ReviewError("worktrees, patches and history need a git repository")
    return Path(state["root"])


def run_git_without_hooks(work, folder, *args):
    hooks = work / "no-hooks"
    hooks.mkdir(exist_ok=True)
    return run_git(folder, "-c", f"core.hooksPath={hooks}", *args)


def to_anchored_pattern(relative):
    """Turns a repo-relative path into a gitignore pattern that matches only that path."""
    return "/" + re.sub(r"([*?\[\]\\!#])", r"\\\1", relative)


def reset_worktree(work, worktree):
    path = Path(worktree["path"])
    run_git_without_hooks(work, path, "reset", "--quiet", "--hard", worktree["baseline"])
    keep = [argument for link in worktree.get("links", []) for argument in ("-e", to_anchored_pattern(link))]
    run_git_without_hooks(work, path, "clean", "-fdq", *keep)


def normalize_link_path(relative, purpose="link"):
    normalized = Path(os.path.normpath(relative)).as_posix()
    if Path(relative).is_absolute() or normalized == "." or normalized.split("/")[0] == "..":
        raise ReviewError(f"{purpose} {relative}: give a path inside the repo, relative to its top folder")
    return normalized


def link_into_worktree(root, worktree, paths):
    """Symlinks helper paths (dependencies, local config) from the user's repo into the worktree."""
    links = worktree.setdefault("links", [])
    for relative in map(normalize_link_path, paths):
        source = root / relative
        target = Path(worktree["path"]) / relative
        if not os.path.lexists(source):
            raise ReviewError(f"link {relative}: not found in {root}")
        if relative in links:
            continue
        if os.path.lexists(target):
            raise ReviewError(f"link {relative}: already in the worktree")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(source, target, target_is_directory=source.is_dir())
        except OSError as error:
            raise ReviewError(
                f"link {relative}: {error}; on Windows enable Developer Mode to allow symlinks"
            ) from error
        links.append(relative)


def find_worktree_root(state):
    """Returns the checkout from which git reaches the review's worktrees: the reviewed one or, when that was deleted,
    the current one, since all checkouts of a repository share one worktree list."""
    root = Path(state["root"])
    return root if root.exists() else locate_root()[0]


def remove_worktree(root, worktree):
    path = Path(worktree["path"])
    run_git(root, "worktree", "remove", "--force", str(path), check=False)
    run_git(root, "worktree", "prune")
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def remove_worktrees(root, state):
    """Removes the review's worktree and base worktree and clears them in the state; the caller saves it."""
    for key in ("worktree", "worktree_base"):
        if state.get(key):
            remove_worktree(root, state[key])
            state[key] = None


def add_detached_worktree(work, root, commit, suffix="", sparse=None):
    """Adds a worktree under the user's cache folder: outside the system temp folder, whose cleaner deletes
    old files, and outside .git, which test runners such as Jest skip. With sparse, a list of repository-relative
    paths, it checks out only those; git then keeps the sparse setting in the worktree's own configuration."""
    path = get_cache_folder() / "worktrees" / f"{work.name}-{hash_root(root)}{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if sparse is None:
        run_git_without_hooks(work, root, "worktree", "add", "--quiet", "--detach", str(path), commit)
        return path
    run_git_without_hooks(work, root, "worktree", "add", "--quiet", "--no-checkout", "--detach", str(path), commit)
    set_sparse_paths(path, sparse)
    run_git_without_hooks(work, path, "reset", "--quiet", "--hard", commit)
    return path


def set_sparse_paths(path, sparse):
    """Makes the worktree check out only these repository-relative paths, each matched exactly."""
    patterns = "".join(f"{to_anchored_pattern(relative)}\n" for relative in sparse)
    run_git(path, "sparse-checkout", "set", "--no-cone", "--stdin",
            input_bytes=patterns.encode("utf-8", "surrogateescape"))


def read_sparse_paths(state, arguments):
    """Returns the paths a sparse worktree checks out: the review's files and the paths given."""
    given = [normalize_link_path(relative, "sparse path") for relative in [*arguments.paths, *arguments.sparse]]
    return sorted({entry["path"] for entry in state["files"]} | set(given))


def check_worktree(root, path, commit):
    """Returns ok, missing (no folder), unregistered (git does not list it, or lists it as prunable) or
    changed-baseline (its HEAD is no longer the commit it was made from)."""
    path = Path(path)
    if not path.is_dir():
        return "missing"
    is_prunable = list_registered_worktrees(root).get(path.resolve())
    if is_prunable is None or is_prunable:
        return "unregistered"
    if resolve_commit(path, "HEAD") != commit:
        return "changed-baseline"
    return "ok"


def list_registered_worktrees(root):
    """Returns {resolved path: True when git lists it as prunable} of the repository's worktrees."""
    listed = run_git(root, "worktree", "list", "--porcelain", "-z").stdout.decode("utf-8", "surrogateescape")
    worktrees = {}
    current = None
    for field in listed.split("\0"):
        if field.startswith("worktree "):
            current = Path(field.removeprefix("worktree ")).resolve()
            worktrees[current] = False
        elif field.startswith("prunable") and current is not None:
            worktrees[current] = True
    return worktrees


def has_worktree_edits(worktree):
    """Returns True when the worktree holds changes that patch save would keep; linked paths do not count."""
    excludes = [f":(exclude,literal){link}" for link in worktree.get("links", [])]
    return bool(read_git_text(Path(worktree["path"]), "status", "--porcelain", "--", ".", *excludes))


def restore_unfinished_mutation(work, worktree):
    """Puts back the worktree file of a mutate run that was killed before it could restore the file.

    Raises ReviewError while the mutate run that wrote the record still runs.
    """
    record_path = work / MUTATION_RECORD
    if not record_path.is_file():
        return
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
        original = base64.b64decode(record["original"])
        relative = record["path"]
        pid = record.get("pid")
    except (ValueError, KeyError, TypeError) as error:
        raise ReviewError(f"{record_path} is damaged ({error}); delete it and run worktree reset") from error
    if isinstance(pid, int) and pid != os.getpid() and is_process_running(pid):
        raise ReviewError(f"mutate (process {pid}) is still testing a mutation of {relative}; retry when it ends")
    (Path(worktree["path"]) / relative).write_bytes(original)
    record_path.unlink()
    print(f"restored the unfinished mutation of {relative}")


def require_worktree(work, state):
    """Returns the worktree when it can be used, after restoring a killed mutate run's file."""
    root = require_git_state(state)
    worktree = state["worktree"]
    if not worktree:
        raise ReviewError("no worktree; run worktree create")
    condition = check_worktree(root, worktree["path"], worktree["baseline"])
    if condition != "ok":
        raise ReviewError(f"the worktree at {worktree['path']} is {condition}; run worktree create")
    restore_unfinished_mutation(work, worktree)
    return worktree


def move_worktree_to_current_code(work, state, root, worktree):
    """Returns exists, or "updated to the current code" after moving an unedited worktree to the user's code."""
    if state["mode"] == "mr":
        return "exists"
    tree = get_working_tree_key(root)
    if read_git_text(root, "rev-parse", f"{worktree['baseline']}^{{tree}}") == tree:
        return "exists"
    if has_worktree_edits(worktree):
        raise ReviewError("the worktree has unsaved edits and the code changed; patch save or worktree reset first")
    worktree["baseline"] = create_snapshot_commit(root, tree)
    reset_worktree(work, worktree)
    return "updated to the current code"


def widen_sparse_worktree(worktree, sparse):
    """Adds the sparse paths to an existing worktree; refuses one that checks out the whole repository."""
    if worktree.get("sparse") is None:
        raise ReviewError(f"{worktree['path']} checks out the whole repository; run worktree remove, then worktree "
                          "create --sparse")
    paths = sorted(set(worktree["sparse"]) | set(sparse))
    if paths != worktree["sparse"]:
        set_sparse_paths(Path(worktree["path"]), paths)
        worktree["sparse"] = paths


def create_snapshot_worktree(work, state, root, sparse):
    """Makes the worktree, or brings an existing one to the current code; prints its path and what was done. A
    sparse list makes a new worktree check out only those paths and adds them to an existing sparse one."""
    worktree = state["worktree"]
    condition = check_worktree(root, worktree["path"], worktree["baseline"]) if worktree else None
    if condition == "ok":
        restore_unfinished_mutation(work, worktree)
        if sparse is not None:
            widen_sparse_worktree(worktree, sparse)
        print(f"worktree: {worktree['path']} ({move_worktree_to_current_code(work, state, root, worktree)})")
        return
    links = []
    if worktree:
        remove_worktree(root, worktree)
        (work / MUTATION_RECORD).unlink(missing_ok=True)
        links = worktree.get("links", [])
        if worktree.get("sparse") is not None:
            sparse = sorted(set(worktree["sparse"]) | set(sparse or []))
    baseline = state["head"] if state["mode"] == "mr" else create_snapshot_commit(root, get_working_tree_key(root))
    path = add_detached_worktree(work, root, baseline, sparse=sparse)
    state["worktree"] = {"path": str(path), "baseline": baseline}
    if sparse is not None:
        state["worktree"]["sparse"] = sparse
    link_into_worktree(root, state["worktree"], links)
    print(f"worktree: {path}" + (f" (recreated: was {condition})" if worktree else ""))


def create_base_worktree(work, state, root):
    base_worktree = state.get("worktree_base")
    if base_worktree:
        condition = check_worktree(root, base_worktree["path"], base_worktree["commit"])
        if condition == "ok":
            print(f"base worktree: {base_worktree['path']} (exists)")
            return
        remove_worktree(root, base_worktree)
    path = add_detached_worktree(work, root, state["base"], "-base", sparse=state["worktree"].get("sparse"))
    state["worktree_base"] = {"path": str(path), "commit": state["base"]}
    link_into_worktree(root, state["worktree_base"], state["worktree"].get("links", []))
    print(f"base worktree: {path}" + (f" (recreated: was {condition})" if base_worktree else ""))


def has_worktree_config(root):
    return run_git(root, "config", "--local", "--get", "extensions.worktreeConfig", check=False).stdout.strip() != b""


def create_worktrees(work, state, root, with_base, sparse):
    if with_base and state["base"] is None:
        raise ReviewError("a whole review has no base; run worktree create without --base")
    had_worktree_config = has_worktree_config(root)
    try:
        create_snapshot_worktree(work, state, root, sparse)
        if with_base:
            create_base_worktree(work, state, root)
    finally:
        save_state(work, state)
    paths = state["worktree"].get("sparse")
    if paths is not None:
        print(f"sparse: {len(paths)} path{'s' if len(paths) != 1 else ''} checked out; worktree create --sparse "
              "<path> adds more")
    if not had_worktree_config and has_worktree_config(root):
        print("git set extensions.worktreeConfig in the repository's .git/config, which keeps the sparse setting "
              "to the worktree; the checkout itself stays whole")


def require_git_tool():
    if not shutil.which("git"):
        raise ReviewError("fix patches outside a git repository need git installed")


def get_copy_paths(work, state):
    """Returns the folder copy a fix is made in and the untouched copy it is compared with."""
    copy = get_cache_folder() / COPY_FOLDER / f"{work.name}-{hash_root(Path(state['root']))}"
    return copy, copy.with_name(f"{copy.name}-baseline")


def copy_folder(source, target):
    shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(*SKIPPED_FOLDERS))


def diff_folder_copy(folder_copy, *options):
    """Runs git diff --no-index from the copies' parent folder, so patch paths are <copy name>/<file>."""
    copy, baseline = Path(folder_copy["path"]), Path(folder_copy["baseline"])
    return run_child(["git", "diff", "--no-index", *options, baseline.name, copy.name], cwd=copy.parent)


def has_copy_edits(folder_copy):
    return diff_folder_copy(folder_copy, "--quiet").returncode == 1


def reset_folder_copy(folder_copy):
    copy = Path(folder_copy["path"])
    remove_path(copy)
    copy_folder(Path(folder_copy["baseline"]), copy)


def remove_folder_copy(state):
    folder_copy = state.get("copy")
    if folder_copy:
        remove_path(Path(folder_copy["path"]))
        remove_path(Path(folder_copy["baseline"]))
        state["copy"] = None


def require_folder_copy(state):
    folder_copy = state.get("copy")
    if not folder_copy or not Path(folder_copy["path"]).is_dir() or not Path(folder_copy["baseline"]).is_dir():
        raise ReviewError("no folder copy; run worktree create")
    return folder_copy


def run_folder_copy(work, state, arguments):
    """Outside git: creates, resets or removes the folder copy that fixes are made in."""
    if arguments.action == "link" or arguments.base:
        raise ReviewError("worktree link and --base need a git repository; outside git, worktree create makes a "
                          "folder copy")
    if arguments.action == "create":
        require_git_tool()
        remove_folder_copy(state)
        copy, baseline = get_copy_paths(work, state)
        copy_folder(Path(state["root"]), baseline)
        copy_folder(Path(state["root"]), copy)
        state["copy"] = {"path": str(copy), "baseline": str(baseline)}
        print(f"copy: {copy}")
    elif arguments.action == "reset":
        reset_folder_copy(require_folder_copy(state))
        print("copy reset")
    else:
        remove_folder_copy(state)
        print("copy removed")
    save_state(work, state)


def run_worktree(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if state["root_kind"] != "git":
        if arguments.sparse is not None:
            raise ReviewError("--sparse needs a git repository; outside git the folder copy holds the whole folder")
        run_folder_copy(work, state, arguments)
        return
    root = Path(state["root"])
    worktree = state["worktree"]
    if arguments.base and arguments.action != "create":
        raise ReviewError("--base goes with worktree create only")
    if arguments.sparse is not None and arguments.action != "create":
        raise ReviewError("--sparse goes with worktree create only")
    if arguments.action == "create":
        if arguments.paths and arguments.sparse is None:
            raise ReviewError("worktree create takes paths only with --sparse")
        sparse = read_sparse_paths(state, arguments) if arguments.sparse is not None else None
        create_worktrees(work, state, root, arguments.base, sparse)
        return
    if not worktree:
        raise ReviewError("no worktree; run worktree create")
    if arguments.action == "reset":
        worktree = require_worktree(work, state)
        reset_worktree(work, worktree)
        print(f"worktree reset to {worktree['baseline'][:7]}")
        return
    if arguments.action == "link":
        if not arguments.paths:
            raise ReviewError("worktree link needs one or more paths")
        base_worktree = state.get("worktree_base")
        try:
            link_into_worktree(root, worktree, arguments.paths)
            if base_worktree:
                link_into_worktree(root, base_worktree, arguments.paths)
        finally:
            save_state(work, state)
        also_base = ", also in the base worktree" if base_worktree else ""
        print(f"linked, left out of patches: {', '.join(worktree['links'])}{also_base}")
        return
    root = find_worktree_root(state)
    if check_worktree(root, worktree["path"], worktree["baseline"]) == "ok":
        restore_unfinished_mutation(work, worktree)
    had_base_worktree = bool(state.get("worktree_base"))
    remove_worktrees(root, state)
    (work / MUTATION_RECORD).unlink(missing_ok=True)
    save_state(work, state)
    print("worktree removed" + (", base worktree removed" if had_base_worktree else ""))
