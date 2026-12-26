"""What the commit history says about the changed files: the later-fixes and co-change commands."""
import collections
import re
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import CODE_CLASSES
from review_tool.git import resolve_commit, run_git
from review_tool.scope import format_path, format_places, get_rename_sources
from review_tool.work_folder import ARCHIVE_FOLDER, find_work, get_work_base, list_work_folders, load_review, load_state
from review_tool.worktrees import require_git_state

# code-maat's default of 5 shared commits finds almost no partners in a history under 200 commits.
CO_CHANGE_MIN_SHARED = 5
CO_CHANGE_MIN_SHARED_SHORT = 3
CO_CHANGE_SHORT_HISTORY = 200
CO_CHANGE_MIN_DEGREE = 30
CO_CHANGE_MAX_FILES = 30

# A commit subject that says it repairs something, in any of the usual formats.
FIX_SUBJECT = re.compile(r"\b(?:fix(?:es|ed)?|bugfix|hotfix|bugs?|regression|crash(?:es)?|revert)\b", re.IGNORECASE)
LISTED_OTHER_COMMITS = 20
LaterCommit = collections.namedtuple("LaterCommit", "id seconds date subject paths")


def read_commit_file_lists(root, commit, since):
    """Returns the changed paths of each non-merge commit reachable from commit since the given date."""
    output = run_git(
        root, "log", "-z", "--no-merges", "--no-renames", "--name-only", "--format=%x01", f"--since={since}",
        commit,
    ).stdout.decode("utf-8", "surrogateescape")
    commits = []
    for token in output.split("\0"):
        token = token.strip("\n")
        if token == "\x01":
            commits.append([])
        elif token and commits:
            commits[-1].append(token)
    return commits


def get_co_change_min_shared(used_commits):
    return CO_CHANGE_MIN_SHARED_SHORT if used_commits < CO_CHANGE_SHORT_HISTORY else CO_CHANGE_MIN_SHARED


def find_co_change_partners(commits, targets, existing_paths, min_shared):
    """Returns (target, partner, shared commits, degree percent) for partners above the co-change thresholds.

    Degree is shared commits over the average commit count of both files; commits of more than
    CO_CHANGE_MAX_FILES files are left out.
    """
    revisions = collections.Counter()
    shared = collections.defaultdict(collections.Counter)
    target_set = set(targets)
    for files in commits:
        if len(files) > CO_CHANGE_MAX_FILES:
            continue
        revisions.update(files)
        for target in target_set.intersection(files):
            shared[target].update(path for path in files if path != target)
    partners = []
    for target in targets:
        for partner, count in shared[target].most_common():
            if count < min_shared:
                break
            degree = count * 200 / (revisions[target] + revisions[partner])
            if degree >= CO_CHANGE_MIN_DEGREE and partner in existing_paths:
                partners.append((target, partner, count, degree))
    return partners


def list_archived_reviews(work_base, root):
    """Returns (state, read paths) of each archived review of this checkout that read files from a commit, oldest
    first. A review counts only for the files of its finished groups, so one left after its setup is no review."""
    reviews = []
    for folder in list_work_folders(work_base / ARCHIVE_FOLDER):
        try:
            state = load_state(folder)
        except ReviewError:
            continue
        review = load_review(folder)
        groups = review.get("groups") if isinstance(review, dict) else None
        if state.get("root") != str(root) or not state.get("head") or not isinstance(groups, list):
            continue
        read_paths = {
            path for number, group in enumerate(groups, 1) if f"group-{number}" in state["steps"]
            for path in group.get("files", [])
        }
        if read_paths:
            reviews.append((state, read_paths))
    return reviews


def map_former_names(state, since):
    """Returns {name: path} of the files under review: each present path, and the names renames since a time took
    from it."""
    paths = {entry["path"]: entry["path"] for entry in state["files"]}
    paths.update((old, path) for path, old in get_rename_sources(state).items() if old not in paths)
    output = run_git(
        Path(state["root"]), "log", "-z", "--no-merges", "--find-renames", "--diff-filter=R", "--name-status",
        "--format=", f"--since={since}", state["head"],
    ).stdout.decode("utf-8", "surrogateescape")
    fields = [field for field in output.split("\0") if field.strip("\n")]
    # Newest first, so a file renamed twice is followed back name by name.
    for old, new in zip(fields[1::3], fields[2::3]):
        if new in paths:
            paths.setdefault(old, paths[new])
    return paths


def list_later_commits(root, reviewed, names, head):
    """Returns ([LaterCommit], lost heads) of the non-merge commits up to head that changed a file after the review
    that covered it, newest first.

    reviewed is {path: reviewed commit}, names that of map_former_names. A commit that a rebase copied from the
    reviewed history is no later one. A reviewed commit the repository no longer holds is lost.
    """
    commits = {}
    lost_heads = set()
    for reviewed_head in sorted(set(reviewed.values())):
        if resolve_commit(root, reviewed_head) is None:
            lost_heads.add(reviewed_head)
            continue
        output = run_git(
            root, "log", "-z", "--no-merges", "--no-renames", "--name-only", "--format=%x01%H%x02%ct%x02%cs%x02%s",
            "--cherry-pick", "--right-only", f"{reviewed_head}...{head}",
        ).stdout.decode("utf-8", "surrogateescape")
        commit = None
        for token in output.split("\0"):
            token = token.strip("\n")
            path = names.get(token)
            if token.startswith("\x01"):
                commit_id, seconds, date, subject = token[1:].split("\x02", 3)
                commit = commits.setdefault(commit_id, LaterCommit(commit_id, int(seconds), date, subject, set()))
            elif path and reviewed.get(path) == reviewed_head:
                commit.paths.add(path)
    found = [commit for commit in commits.values() if commit.paths]
    return sorted(found, key=lambda commit: (-commit.seconds, commit.id)), lost_heads


def run_later_fixes(arguments):
    work = find_work(arguments)
    state = load_state(work)
    root = require_git_state(state)
    if state["head"] is None:
        raise ReviewError("later-fixes needs a commit history")
    earlier_reviews = list_archived_reviews(get_work_base(root, state["root_kind"]), root)
    names = map_former_names(state, earlier_reviews[0][0]["created"]) if earlier_reviews else {}
    reviewed = {}
    for earlier, read_paths in earlier_reviews:
        reviewed.update((names[name], earlier["head"]) for name in read_paths if name in names)
    if not reviewed:
        print("later fixes: not checked, no archived review covered these files")
        return
    commits, lost_heads = list_later_commits(root, reviewed, names, state["head"])
    fixes = [commit for commit in commits if FIX_SUBJECT.search(commit.subject)]
    others = [commit for commit in commits if not FIX_SUBJECT.search(commit.subject)]
    print(f"later fixes: {len(fixes)} fixes and {len(others)} other commits changed files after the review that covered "
          f"them ({len(reviewed)} of {len(state['files'])} files covered)")
    for title, listed in (("fixes", fixes), ("other commits", others[:LISTED_OTHER_COMMITS])):
        if listed:
            print(f"{title}:")
        for commit in listed:
            print(f"  {commit.id[:7]}  {commit.date}  {commit.subject}  "
                  f"{format_places([format_path(path) for path in sorted(commit.paths)])}")
    if len(others) > LISTED_OTHER_COMMITS:
        print(f"  +{len(others) - LISTED_OTHER_COMMITS} more")
    if lost_heads:
        lost = sum(head in lost_heads for head in reviewed.values())
        print(f"not checked: {lost} files, whose review started from a commit this repository no longer has")


def run_co_change(arguments):
    state = load_state(find_work(arguments))
    root = require_git_state(state)
    commit = state["base"] or state["head"]
    if commit is None:
        raise ReviewError("co-change needs a commit history")
    is_whole = state["mode"] == "whole"
    if is_whole:
        targets = [entry["path"] for entry in state["files"] if entry["class"] in CODE_CLASSES]
    else:
        targets = [entry["path"] for entry in state["files"]]
    commits = read_commit_file_lists(root, commit, arguments.since)
    listing = run_git(root, "ls-tree", "-r", "-z", "--name-only", commit).stdout.decode("utf-8", "surrogateescape")
    used = sum(1 for files in commits if len(files) <= CO_CHANGE_MAX_FILES)
    min_shared = get_co_change_min_shared(used)
    partners = find_co_change_partners(commits, targets, set(listing.split("\0")), min_shared)
    with_partners = len({target for target, _partner, _count, _degree in partners})
    threshold = f"shared {min_shared} or more"
    if min_shared == CO_CHANGE_MIN_SHARED_SHORT:
        threshold += f" (history under {CO_CHANGE_SHORT_HISTORY} commits)"
    print(f"co-change partners: {len(partners)} for {with_partners} of {len(targets)} files; "
          f"{used} of {len(commits)} commits since {arguments.since} used; {threshold}")
    changed = {entry["path"] for entry in state["files"]}
    for target, partner, count, degree in partners:
        mark = "" if is_whole else ("  touched" if partner in changed else "  untouched")
        print(f"  {target} -> {partner}  shared {count}, degree {degree:.0f} %{mark}")
