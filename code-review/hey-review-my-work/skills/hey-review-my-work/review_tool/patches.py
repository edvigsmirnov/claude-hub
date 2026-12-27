"""Fix patches: saving them from the worktree, their overlaps and applying them."""
import math
import re
import sys
from pathlib import Path

from review_tool.criteria import get_field_letters
from review_tool.errors import ReviewError
from review_tool.git import open_snapshot_index, read_git_text, resolve_commit, run_git
from review_tool.processes import run_child
from review_tool.record import AREAS, list_findings
from review_tool.work_folder import find_work, load_review, load_state, load_triage, save_state
from review_tool.worktrees import (
    diff_folder_copy, require_folder_copy, require_git_tool, require_worktree, reset_folder_copy, reset_worktree,
    run_git_without_hooks,
)

AREA_LETTERS = "".join(area["letter"] for area in AREAS)

# A finding id: one area letter or a field's two or three letters, then a number.
FINDING_ID = re.compile(r"^([A-Z]{1,3})([0-9]+)$")
# git diff --no-index puts a/<copy name>/ and b/<copy name>/ before each path of a folder copy's patch.
COPY_PATCH_STRIP = 2
OLD_SIDE_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def sort_finding_ids(ids, fields=()):
    """Returns the finding ids in report order: the registry areas' letters in their order, then the letters of
    the fields in the order given, then any other letters alphabetically; numbers ascending within one letter."""
    field_letters = [get_field_letters(field) for field in fields]

    def get_order(finding_id):
        letters, number = FINDING_ID.match(finding_id).groups()
        if len(letters) == 1 and letters in AREA_LETTERS:
            return AREA_LETTERS.index(letters), "", int(number)
        if letters in field_letters:
            return len(AREA_LETTERS) + field_letters.index(letters), "", int(number)
        return len(AREA_LETTERS) + len(field_letters), letters, int(number)
    return sorted(ids, key=get_order)


def read_review_fields(work):
    """Returns the fields of the review's triage record, an empty list while none are recorded."""
    review = load_review(work)
    fields = review.get("fields") if isinstance(review, dict) else None
    return [field for field in fields if isinstance(field, str)] if isinstance(fields, list) else []


def list_patch_ids(work):
    fixes = work / "fixes"
    if not fixes.is_dir():
        return []
    ids = [path.stem for path in fixes.glob("*.patch") if FINDING_ID.match(path.stem)]
    return sort_finding_ids(ids, read_review_fields(work))


def validate_finding_id(finding_id):
    match = FINDING_ID.match(finding_id)
    if not match or len(match.group(1)) == 1 and match.group(1) not in AREA_LETTERS:
        raise ReviewError(f"bad finding id {finding_id}; expected an area letter of {AREA_LETTERS} or a field's two "
                          "or three letters, and a number")


def list_patch_changes(patch):
    """Returns {file: [(first, end)]}: the old-side lines each change of a git patch replaces, as half-open ranges;
    an insertion is an empty range before the line it precedes, and a binary change covers the whole file. The file
    is the text after `diff --git `, the same for every patch of one file made with --no-renames."""
    changes = {}
    file_key, old_line, run_start, in_hunk = None, 0, None, False

    def close_run():
        nonlocal run_start
        if run_start is not None:
            changes[file_key].append((run_start, old_line))
            run_start = None

    # git ends a line only at "\n"; splitlines would also end one at a form feed inside the text.
    for line in patch.decode("utf-8", errors="replace").split("\n"):
        if line.startswith("diff --git "):
            close_run()
            file_key, in_hunk = line[len("diff --git "):], False
            changes.setdefault(file_key, [])
            continue
        if file_key is None:
            continue
        hunk = OLD_SIDE_HUNK.match(line)
        if hunk:
            close_run()
            old_count = int(hunk.group(2)) if hunk.group(2) is not None else 1
            old_line, in_hunk = int(hunk.group(1)) + (1 if old_count == 0 else 0), True
        elif not in_hunk:
            if line.startswith(("GIT binary patch", "Binary files ")):
                changes[file_key].append((0, math.inf))
        elif line.startswith("-"):
            run_start = old_line if run_start is None else run_start
            old_line += 1
        elif line.startswith("+"):
            run_start = old_line if run_start is None else run_start
        elif not line.startswith("\\"):
            close_run()
            old_line += 1
    close_run()
    return changes


def format_patch_file(file_key):
    """Returns the path of a `diff --git a/<path> b/<path>` file key, or the key itself in another form."""
    path_length = (len(file_key) - len("a/ b/")) // 2
    path = file_key[2:2 + path_length]
    return path if file_key == f"a/{path} b/{path}" else file_key


def find_patch_overlaps(patch, other_patches):
    """Returns (other id, file, first line, last line) for each change of patch that replaces or touches lines a
    change of another patch replaces: applied one after the other, such changes conflict. other_patches maps
    finding ids to patch bytes; all patches are against the same baseline."""
    overlaps = []
    changes = list_patch_changes(patch)
    for other_id, other_patch in other_patches.items():
        for file_key, other_ranges in list_patch_changes(other_patch).items():
            for first, end in changes.get(file_key, []):
                if any(first <= other_end and other_first <= end for other_first, other_end in other_ranges):
                    last = "the whole file" if end == math.inf else max(first, end - 1)
                    overlaps.append((other_id, format_patch_file(file_key), first, last))
    return overlaps


def format_patch_overlap(finding_id, overlap):
    other_id, path, first, last = overlap
    lines = last if isinstance(last, str) else f"line {first}" if first == last else f"lines {first}-{last}"
    return f"fixes/{finding_id}.patch and fixes/{other_id}.patch both change {path} ({lines} of the baseline)"


def read_other_patches(work, finding_id):
    return {other_id: (work / "fixes" / f"{other_id}.patch").read_bytes()
            for other_id in list_patch_ids(work) if other_id != finding_id}


def require_no_patch_overlap(work, finding_id, diff):
    """Raises ReviewError when the change to be saved for finding_id conflicts with another finding's saved patch;
    the worktree or copy keeps the change."""
    overlaps = find_patch_overlaps(diff, read_other_patches(work, finding_id))
    if overlaps:
        other_id = overlaps[0][0]
        details = "; ".join(format_patch_overlap(finding_id, overlap) for overlap in overlaps)
        raise ReviewError(
            f"not saved: {details}, so they conflict when applied one after the other. Make both fixes in one "
            f"change: git apply {work / 'fixes' / f'{other_id}.patch'} in the worktree or copy, keep this edit, run "
            f"patch save {other_id} (it replaces that patch), and set the solution patch of {finding_id} to "
            f"fixes/{other_id}.patch")


def list_shared_patch_findings(work, review):
    """Returns {finding id: patch path} for each finding without a patch of its own whose solution names another
    finding's saved patch: two fixes that change the same lines are saved as one patch."""
    own_ids = set(list_patch_ids(work))
    shared = {}
    for finding in list_findings(review) if isinstance(review, dict) else []:
        finding_id = finding.get("id")
        if not isinstance(finding_id, str) or finding_id in own_ids:
            continue
        for solution in finding.get("solutions") or []:
            patch = solution.get("patch") if isinstance(solution, dict) else None
            if isinstance(patch, str) and Path(patch) in {Path("fixes") / f"{own_id}.patch" for own_id in own_ids}:
                shared[finding_id] = work / patch
                break
    return shared


def list_ready_fix_ids(work, review, findings):
    """Returns the ids of the findings with a saved patch, their own or a shared one, or with a solution that records
    its check without a patch, as for a fix that cannot run in the worktree."""
    patched_ids = {*list_patch_ids(work), *list_shared_patch_findings(work, review)}
    return {finding.get("id") for finding in findings
            if finding.get("id") in patched_ids or has_checked_solution(finding)}


def has_checked_solution(finding):
    return any(isinstance(solution, dict) and solution.get("verified") and not solution.get("patch")
               for solution in finding.get("solutions") or [])


def require_patches_apart(work):
    """Raises ReviewError when two saved patches change the same lines, also patches saved without patch save."""
    details = []
    checked = {}
    for finding_id in list_patch_ids(work):
        patch = (work / "fixes" / f"{finding_id}.patch").read_bytes()
        details += [format_patch_overlap(finding_id, overlap) for overlap in find_patch_overlaps(patch, checked)]
        checked[finding_id] = patch
    if details:
        raise ReviewError(f"saved patches conflict when applied one after the other: {'; '.join(details)}. Save each "
                          "pair as one patch of the first finding and point the other finding's solution patch at it")


def save_patch(work, finding_id, diff):
    fixes = work / "fixes"
    fixes.mkdir(exist_ok=True)
    patch_path = fixes / f"{finding_id}.patch"
    patch_path.write_bytes(diff)
    return patch_path


def require_groups_marked(work, state):
    """Raises ReviewError while a reading group of the review is not marked, so that the plan panel counts the parts
    that were read before the long work on fixes starts."""
    if "triage" not in state["steps"]:
        return
    groups = load_triage(work, "patch save")["groups"]
    names = [f"group-{number}" for number in range(1, len(groups) + 1)] if isinstance(groups, list) else []
    missing = [name for name in names if name not in state["steps"]]
    if missing:
        raise ReviewError(f"patch save comes after {', '.join(missing)}; save the findings and mark the parts that "
                          "were read, then save the fix (the worktree keeps it)")


def run_patch(arguments):
    validate_finding_id(arguments.id)
    work = find_work(arguments)
    state = load_state(work)
    require_groups_marked(work, state)
    if state["root_kind"] != "git":
        require_git_tool()
        folder_copy = require_folder_copy(state)
        diff = diff_folder_copy(folder_copy, "--binary").stdout
        if not diff:
            raise ReviewError("no changes in the folder copy")
        require_no_patch_overlap(work, arguments.id, diff)
        patch_path = save_patch(work, arguments.id, diff)
        reset_folder_copy(folder_copy)
        print(f"saved {patch_path}; the folder copy is reset")
        return
    worktree = require_worktree(work, state)
    path = Path(worktree["path"])
    excludes = [f":(exclude,literal){link}" for link in worktree.get("links", [])]
    # In a sparse worktree, --sparse lets a fix add a file outside the checked-out paths.
    sparse = ["--sparse"] if worktree.get("sparse") is not None else []
    run_git_without_hooks(work, path, "add", "-A", *sparse, "--", ".", *excludes)
    diff = run_git_without_hooks(
        work, path, "diff-index", "--cached", "-p", "--binary", "--no-renames", worktree["baseline"],
    ).stdout
    if not diff:
        raise ReviewError("no changes in the worktree")
    changed = read_git_text(path, "diff-index", "--cached", "--name-only", "--no-renames", worktree["baseline"])
    require_no_patch_overlap(work, arguments.id, diff)
    patch_path = save_patch(work, arguments.id, diff)
    reset_worktree(work, worktree)
    print(f"saved {patch_path}: {', '.join(changed.splitlines())}")
    print("worktree reset to baseline")


def is_patch_applied(root, patch_path):
    return run_git(root, "apply", "--reverse", "--check", str(patch_path), check=False).returncode == 0


def apply_patch(root, patch_path):
    """Applies a saved patch to the user's files; returns None, or why it was not applied.

    A patch whose context an earlier fix changed is merged with --3way against a snapshot index, so the user's
    own index stays as it is. A merge that conflicts puts the touched files back as they were.
    """
    result = run_git(root, "apply", str(patch_path), check=False)
    if result.returncode == 0:
        return None
    numstat = run_git(root, "apply", "--numstat", "-z", str(patch_path)).stdout.decode("utf-8", "surrogateescape")
    touched = [record.split("\t", 2)[2] for record in numstat.split("\0") if record]
    before = {path: (root / path).read_bytes() if (root / path).is_file() else None for path in touched}
    with open_snapshot_index(root) as env:
        merged = run_git(root, "apply", "--3way", str(patch_path), env=env, check=False)
    if merged.returncode == 0:
        return None
    for path, content in before.items():
        if content is None:
            (root / path).unlink(missing_ok=True)
        else:
            (root / path).write_bytes(content)
    if b"with conflicts" in merged.stderr:
        return "conflicts with an earlier fix; apply by hand"
    return result.stderr.decode("utf-8", "replace").strip()


def apply_folder_patch(root, patch_path):
    """Applies a folder copy patch to the user's folder; returns None, or why it was not applied."""
    result = run_child(["git", "apply", f"-p{COPY_PATCH_STRIP}", str(patch_path)], cwd=root)
    return None if result.returncode == 0 else result.stderr.decode("utf-8", "replace").strip()


def is_folder_patch_applied(root, patch_path):
    command = ["git", "apply", f"-p{COPY_PATCH_STRIP}", "--reverse", "--check", str(patch_path)]
    return run_child(command, cwd=root).returncode == 0


def run_apply(arguments):
    work = find_work(arguments)
    state = load_state(work)
    root = Path(state["root"])
    is_git = state["root_kind"] == "git"
    if not is_git:
        require_git_tool()
    elif state["mode"] == "mr" and resolve_commit(root, "HEAD") != state["head"]:
        short = state["head"][:7]
        raise ReviewError(
            f"apply needs the merge request head {short} checked out: git checkout --detach {short}, "
            "or the request branch at that commit"
        )
    review = load_review(work)
    shared = list_shared_patch_findings(work, review)
    if arguments.ids == ["all"]:
        ids = sort_finding_ids(list_patch_ids(work) + list(shared), read_review_fields(work))
    else:
        for finding_id in arguments.ids:
            validate_finding_id(finding_id)
        ids = sort_finding_ids(arguments.ids, read_review_fields(work))
    if not ids:
        raise ReviewError("no patches to apply")

    def find_patch(finding_id):
        own = work / "fixes" / f"{finding_id}.patch"
        return own if own.is_file() else shared.get(finding_id)

    applied_before = {find_patch(finding_id) for finding_id in state["applied"]}
    applied_now = set()
    applied, skipped, failed = [], [], []
    for finding_id in ids:
        patch_path = find_patch(finding_id)
        if patch_path is None:
            failed.append((finding_id, "no saved patch"))
            continue
        if patch_path in applied_now:
            applied.append(finding_id)
            continue
        is_applied = is_patch_applied(root, patch_path) if is_git else is_folder_patch_applied(root, patch_path)
        if patch_path in applied_before and is_applied:
            skipped.append(finding_id)
            continue
        failure = apply_patch(root, patch_path) if is_git else apply_folder_patch(root, patch_path)
        if failure:
            failed.append((finding_id, failure))
        else:
            applied.append(finding_id)
            applied_now.add(patch_path)
    state["applied"] = sort_finding_ids(set(state["applied"]) | set(applied), read_review_fields(work))
    save_state(work, state)
    print(f"applied: {' '.join(applied) or 'none'}")
    if skipped:
        print(f"already applied: {' '.join(skipped)}")
    for finding_id, reason in failed:
        print(f"failed: {finding_id}: {reason}")
    if failed:
        sys.exit(1)
