"""The git access of a review: commits, trees, changed files, diffs and file contents, the snapshots it stores in the
repository, and the files of a folder without git."""
import codecs
import contextlib
import difflib
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.processes import LIBC, held_stop, run_child, stop_with_review

BASE_CANDIDATES = [
    "origin/HEAD", "origin/main", "origin/master", "origin/develop", "origin/dev",
    "main", "master", "develop", "dev",
]
MAINLINE_BRANCHES = {candidate.removeprefix("origin/") for candidate in BASE_CANDIDATES} - {"HEAD"}

# Variables that choose transport, helpers and config files. Every other GIT_* variable, such as GIT_DIR or
# GIT_INDEX_FILE set by a git hook, would point the commands at another repository or index.
KEPT_GIT_VARIABLES = {
    "GIT_EXEC_PATH", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSL_CAINFO", "GIT_SSL_NO_VERIFY", "GIT_ASKPASS",
    "GIT_TERMINAL_PROMPT", "GIT_HTTP_PROXY_AUTHMETHOD", "GIT_ALLOW_PROTOCOL", "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_COUNT", "GIT_CEILING_DIRECTORIES",
}
KEPT_GIT_PREFIXES = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
REVIEW_IDENTITY = ["-c", "user.name=review", "-c", "user.email=review@localhost"]
SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vs"}
LARGEST_COUNTED_FILE = 2_000_000
LARGE_FILE_NOTE = "over 2 MB, not read"
BINARY_SAMPLE_BYTES = 8000
UTF16_MARKS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
FILE_KINDS = {"160000": "submodule", "120000": "link"}

# No command holds a snapshot index this long (the longest measured run took 36 s), so an older copy is left over.
INDEX_COPY_MAX_AGE_SECONDS = 3600
INDEX_COPY_NAME = re.compile(r"^review-index-([0-9]+)-")

# Names the work base in the common git dir and the cache folder under ~/.cache.
SKILL_NAME = "hey-review-my-work"


def get_git_environment(extra=None):
    """Returns the process environment without the GIT_* variables that select a repository, plus extra."""
    environment = {
        name: value for name, value in os.environ.items()
        if not name.startswith("GIT_") or name in KEPT_GIT_VARIABLES or name.startswith(KEPT_GIT_PREFIXES)
    }
    environment.update(extra or {})
    return environment


CHILD_SETUP = stop_with_review if LIBC else None


def run_git(root, *args, env=None, check=True, input_bytes=None):
    """Runs git in root; env holds only the variables to add, such as GIT_INDEX_FILE."""
    result = run_child(
        ["git", "-C", str(root), *args], input_bytes=input_bytes, env=get_git_environment(env),
        preexec_fn=CHILD_SETUP,
    )
    if check and result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise ReviewError(f"git {' '.join(args)} failed: {message}")
    return result


def read_git_text(root, *args, env=None):
    return run_git(root, *args, env=env).stdout.decode("utf-8", "replace").strip()


def find_repo_root(folder):
    result = run_git(folder, "rev-parse", "--show-toplevel", check=False)
    if result.returncode != 0:
        return None
    return Path(result.stdout.decode("utf-8", "replace").strip())


def resolve_commit(root, ref):
    result = run_git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    if result.returncode != 0:
        return None
    return result.stdout.decode().strip()


def find_merge_base(root, first, second):
    result = run_git(root, "merge-base", first, second, check=False)
    if result.returncode != 0:
        return None
    return result.stdout.decode().strip()


def get_current_branch(root):
    result = run_git(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    return result.stdout.decode("utf-8", "surrogateescape").strip() or None


def is_own_remote_ref(root, candidate, branch):
    """Returns True when the candidate resolves to a remote ref of the branch, as origin/HEAD to origin/<branch>."""
    full_name = read_git_text(root, "rev-parse", "--symbolic-full-name", candidate)
    return full_name.startswith("refs/remotes/") and full_name.split("/", 3)[-1] == branch


def find_default_base(root, head, branch):
    """Returns the first base candidate sharing history with head, its merge base, and the candidates tried.

    On a branch other than a mainline branch, a candidate naming the branch's own remote ref is skipped: its merge
    base is the head itself, so the review would hold only the uncommitted changes.
    """
    tried = []
    for candidate in BASE_CANDIDATES:
        commit = resolve_commit(root, candidate)
        if commit is None:
            continue
        if branch and branch not in MAINLINE_BRANCHES and is_own_remote_ref(root, candidate, branch):
            continue
        tried.append(candidate)
        merge_base = find_merge_base(root, head, commit)
        if merge_base:
            return candidate, merge_base, tried
    return None, None, tried


def describe_missing_base(root, problem):
    message = f"{problem}; pass --base REF, or --base HEAD for the uncommitted changes only"
    if read_git_text(root, "rev-parse", "--is-shallow-repository") == "true":
        message += "; this is a shallow clone: git fetch --unshallow"
    return message


@contextlib.contextmanager
def open_snapshot_index(root):
    """Yields a git environment whose index holds the working state, ignored files left out."""
    git_dir = Path(read_git_text(root, "rev-parse", "--absolute-git-dir"))
    real_index = Path(read_git_text(root, "rev-parse", "--git-path", "index"))
    if not real_index.is_absolute():
        real_index = root / real_index
    remove_old_index_copies(git_dir)
    temp_index = None
    try:
        with held_stop():
            handle, temp_index = tempfile.mkstemp(prefix=f"review-index-{int(time.time())}-", dir=git_dir)
        os.close(handle)
        if real_index.exists():
            # The copy keeps the index timestamp: git rereads the entries written in that same second (racy
            # entries), so an edit that kept the file size and timestamp still reaches the snapshot.
            shutil.copy2(real_index, temp_index)
        else:
            os.remove(temp_index)
        env = {"GIT_INDEX_FILE": temp_index}
        run_git(root, "add", "-A", env=env)
        yield env
    finally:
        if temp_index:
            # A git command killed when a signal stops review.py leaves its lock beside the index, and may still
            # be renaming the lock to the index: the lock goes first, so a later rename finds nothing.
            Path(f"{temp_index}.lock").unlink(missing_ok=True)
            Path(temp_index).unlink(missing_ok=True)


def remove_old_index_copies(git_dir):
    """Deletes the snapshot index copies that a killed command left in the git dir.

    A copy's age is the creation time in its name, since the copy keeps the timestamp of the index it copies;
    copies named without one are aged by their timestamp.
    """
    oldest_kept = time.time() - INDEX_COPY_MAX_AGE_SECONDS
    for copy in git_dir.glob("review-index-*"):
        named_time = INDEX_COPY_NAME.match(copy.name)
        with contextlib.suppress(OSError):
            created = int(named_time.group(1)) if named_time else copy.stat().st_mtime
            if created < oldest_kept:
                copy.unlink()


def get_working_tree_key(root, left_out=None):
    """Returns the tree id of the working state; left_out names a folder whose files the tree leaves out."""
    with open_snapshot_index(root) as env:
        if left_out:
            run_git(root, "rm", "-r", "--cached", "--quiet", "--ignore-unmatch", "--", left_out, env=env)
        return read_git_text(root, "write-tree", env=env)


def list_working_files(state):
    """Returns the root-relative paths of the files that make up the working state."""
    root = Path(state["root"])
    if state["root_kind"] == "git":
        listed = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
        return [name for name in listed.decode("utf-8", "surrogateescape").split("\0") if name]
    targets = [root / path for path in state["paths"]] or [root]
    return [os.path.relpath(file_path, root) for target in targets for file_path in walk_folder_files(target)]


def parse_numstat(output):
    """Parses `--numstat -z` output; a rename record has an empty path, then the old and the new path."""
    files = []
    tokens = iter(output.decode("utf-8", "surrogateescape").split("\0"))
    for record in tokens:
        if not record:
            continue
        added, deleted, path = record.split("\t", 2)
        entry = {}
        if not path:
            entry["renamed_from"] = next(tokens)
            path = next(tokens)
        binary = added == "-"
        files.append({
            "path": path,
            "added": None if binary else int(added),
            "deleted": None if binary else int(deleted),
            "binary": binary,
            **entry,
        })
    return files


def parse_raw_modes(output):
    """Returns {path: mode} from `--raw -z` output: the new mode, or the old one for a deleted path."""
    modes = {}
    tokens = iter(output.decode("utf-8", "surrogateescape").split("\0"))
    for record in tokens:
        if not record.startswith(":"):
            continue
        old_mode, new_mode, _old_id, _new_id, status = record[1:].split(" ", 4)
        if status[0] in "RC":
            next(tokens)
        modes[next(tokens)] = old_mode if new_mode == "000000" else new_mode
    return modes


def is_binary_content(sample):
    """Returns True for content git counts as binary (a NUL byte), except UTF-16 text with a byte order mark."""
    return b"\0" in sample[:BINARY_SAMPLE_BYTES] and not sample.startswith(UTF16_MARKS)


def decode_source_line(content):
    """Returns the text of source bytes without a byte order mark: UTF-8, else cp1252, which reads Latin-1 words."""
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("cp1252", "replace")


def decode_source(content):
    for mark, encoding in ((codecs.BOM_UTF8, "utf-8-sig"), *((mark, "utf-16") for mark in UTF16_MARKS)):
        if content.startswith(mark):
            return content.decode(encoding, "replace")
    return decode_source_line(content)


def build_diff_command(mode, base, head, *options):
    """Returns the git arguments that diff the reviewed state against base; diff mode reads the snapshot index.

    Plumbing commands, so user settings for colour, external diff tools and path prefixes do not apply.
    """
    if mode == "mr":
        return ["diff-tree", "-r", *options, base, head]
    return ["diff-index", "--cached", *options, base]


def read_content_sample(root, mode, base, head, entry):
    """Returns the first bytes of the file at the reviewed state, or at the base when the change deletes it."""
    path = entry["path"]
    base_side = (base, entry.get("renamed_from", path))
    if mode == "mr":
        sides = [(head, path), base_side]
    elif (root / path).is_file():
        with open(root / path, "rb") as handle:
            return handle.read(BINARY_SAMPLE_BYTES)
    else:
        sides = [base_side]
    for commit, name in sides:
        result = run_git(root, "cat-file", "blob", f"{commit}:{name}", check=False)
        if result.returncode == 0:
            return result.stdout[:BINARY_SAMPLE_BYTES]
    return b""


def read_head_sizes(root, mode, head):
    """Returns {path: size in bytes} of the files at the reviewed state; diff mode reads the working tree."""
    if mode == "diff":
        return None
    sizes = {}
    listed = run_git(root, "ls-tree", "-r", "-l", "-z", head).stdout.decode("utf-8", "surrogateescape")
    for record in listed.split("\0"):
        if record:
            details, path = record.split("\t", 1)
            size = details.split()[3]
            sizes[path] = int(size) if size.isdigit() else 0
    return sizes


def get_head_size(root, head_sizes, path):
    if head_sizes is not None:
        return head_sizes.get(path, 0)
    with contextlib.suppress(OSError):
        return os.lstat(root / path).st_size
    return 0


def list_changed_files(root, mode, base, head, pathspec, env=None):
    """Returns the changed files with line counts, rename sources, file kinds and the 2 MB reading limit.

    git counts a file as binary by a NUL byte or by a -diff attribute; a file that is_binary_content does not
    count as binary is counted again from its text patch, so a -diff source or a UTF-16 source is still read.
    A text file over 2 MB stays readable while its patch is under 2 MB: a large data file changed in a few
    records is read at those records.
    """
    def run_diff(*options, paths=pathspec):
        command = build_diff_command(mode, base, head, "-z", "-M", *options)
        return run_git(root, *command, "--", *paths, env=env).stdout

    files = parse_numstat(run_diff("--numstat"))
    modes = parse_raw_modes(run_diff("--raw"))
    head_sizes = read_head_sizes(root, mode, head)
    recount = []
    for entry in files:
        kind = FILE_KINDS.get(modes.get(entry["path"]))
        is_text_file = not kind and not entry["binary"]
        if kind:
            entry["kind"] = kind
        elif entry["binary"] and not is_binary_content(read_content_sample(root, mode, base, head, entry)):
            recount.append(entry)
            is_text_file = True
        if get_head_size(root, head_sizes, entry["path"]) > LARGEST_COUNTED_FILE and not (
                is_text_file and is_patch_within_limit(root, mode, base, head, entry, env)):
            entry.update(binary=True, note=LARGE_FILE_NOTE)
    for entry in recount:
        patch = read_line_diff(root, mode, base, head, entry["path"], env, entry.get("renamed_from"))
        added, deleted = count_patch_lines(patch)
        entry.update(added=added, deleted=deleted, binary=bool(entry.get("note")))
    return files


def is_patch_within_limit(root, mode, base, head, entry, env):
    """Returns True when the -U0 patch of a changed text file is at most the 2 MB reading limit."""
    patch = read_line_diff(root, mode, base, head, entry["path"], env, entry.get("renamed_from"))
    return len(patch) <= LARGEST_COUNTED_FILE


def count_patch_lines(patch):
    """Returns (added, deleted) line counts of a one-file patch.

    Counted from the patch because --numstat ignores --text for a file with a -diff attribute.
    """
    added = deleted = 0
    in_hunks = False
    for line in patch.split(b"\n"):
        if line.startswith(b"@@"):
            in_hunks = True
        elif in_hunks and line.startswith(b"+"):
            added += 1
        elif in_hunks and line.startswith(b"-"):
            deleted += 1
    return added, deleted


def is_skipped_folder(parent, name):
    """Skips known tool folders and cache folders marked by the CACHEDIR.TAG convention."""
    return name in SKIPPED_FOLDERS or (Path(parent) / name / "CACHEDIR.TAG").is_file()


def walk_folder_files(target):
    if target.is_file():
        yield target
        return
    for folder, subfolders, names in os.walk(target):
        subfolders[:] = sorted(name for name in subfolders if not is_skipped_folder(folder, name))
        for name in sorted(names):
            yield Path(folder) / name


def to_relative_paths(root, paths):
    relative = []
    for path in paths:
        # abspath keeps a symbolic link as given; resolve would replace it by its target.
        absolute = Path(os.path.abspath(path))
        if not os.path.lexists(absolute):
            raise ReviewError(f"path not found: {path}")
        relative.append(Path(os.path.relpath(absolute, root)).as_posix())
    return relative


def read_file_diff(root, mode, base, head, path, env, context_option="--function-context", renamed_from=None):
    """Returns the diff of one text file; for a renamed file only the lines the move changed."""
    pathspec = [f":(literal){name}" for name in (renamed_from, path) if name]
    command = build_diff_command(mode, base, head, "-p", "--text", "-M", context_option)
    return run_git(root, *command, "--", *pathspec, env=env).stdout


def read_line_diff(root, mode, base, head, path, env, renamed_from=None):
    """Returns the -U0 diff of one text file. A UTF-16 file is diffed by its decoded lines: git splits it at
    bytes, so its own diff lines hold half characters."""
    patch = read_file_diff(root, mode, base, head, path, env, "-U0", renamed_from)
    # A listed text file holds a NUL byte only when it is UTF-16 with a byte order mark (is_binary_content).
    if b"\0" not in patch:
        return patch
    head_name = f"{head}:{path}" if mode == "mr" else f":{path}"
    old_lines = split_text_lines(read_blob_text(root, f"{base}:{renamed_from or path}", env))
    new_lines = split_text_lines(read_blob_text(root, head_name, env))
    return "\n".join(difflib.unified_diff(old_lines, new_lines, n=0, lineterm="")).encode("utf-8")


def read_blob_text(root, name, env):
    """Returns the decoded text of a blob such as HEAD:src/app.py; empty when the side does not hold the file."""
    result = run_git(root, "cat-file", "blob", name, env=env, check=False)
    return decode_source(result.stdout) if result.returncode == 0 else ""


def split_text_lines(text):
    """Splits at newlines only, as git counts lines; str.splitlines also splits at form feeds and others."""
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def create_snapshot_commit(root, tree):
    head = resolve_commit(root, "HEAD")
    parents = ["-p", head] if head else []
    return read_git_text(
        root, *REVIEW_IDENTITY, "commit-tree", "--no-gpg-sign", tree, *parents, "-m", f"{SKILL_NAME} snapshot",
    )
