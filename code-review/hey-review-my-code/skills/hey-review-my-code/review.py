#!/usr/bin/env python3
"""Work folder, snapshot worktree and fix patches for a verified review.

Commands (run inside the reviewed repo or folder):
  init [--base REF | --mr N [--remote NAME] | --whole] [--path P ...]
  status
  tree-key
  mark STEP          (mark triage refuses while a source or test file is in no group and not excluded)
  check record COMMAND RESULT [--log FILE] | check list
  artifact SLUG VERSION
  worktree create | reset | link PATH ... | remove
  patch save ID
  apply ID ... | apply all
  mutate SPEC.json [--timeout SECONDS]
  test-map [--coverage FILE ...]   (lcov or Cobertura XML)
  new-names          (identifiers on added lines that the base tree does not contain)

--work DIR before the command picks a work folder; the default is the newest one.
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

SECTION_ORDER = "TBXQDISCN"
FINDING_ID = re.compile(r"^([TBXQDISCN])([0-9]+)$")
BASE_CANDIDATES = [
    "origin/HEAD", "origin/main", "origin/master", "origin/develop", "origin/dev",
    "main", "master", "develop", "dev",
]
REVIEW_IDENTITY = ["-c", "user.name=review", "-c", "user.email=review@localhost"]
SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vs"}
LARGEST_COUNTED_FILE = 2_000_000
READ_CLASSES = {"source", "test", "docs"}
GROUPED_CLASSES = {"source", "test"}
BYTES_PER_TOKEN = 4
SESSION_READ_TOKENS = 80_000
MUTATION_KEYS = ("group", "path", "find", "replace", "command", "note")

LOCK_FILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "cargo.lock", "poetry.lock", "composer.lock",
    "go.sum", "gemfile.lock", "packages.lock.json", "uv.lock",
}
GENERATED_SUFFIXES = (
    ".meta", ".min.js", ".min.css", ".map", ".g.cs", ".designer.cs", ".pb.go", "_pb2.py", ".generated.cs",
)
GENERATED_FOLDERS = {"generated", "dist", "vendor", "node_modules", "third_party"}
TEST_FOLDERS = {"test", "tests", "spec", "specs", "__tests__", "testing"}
FIXTURE_FOLDERS = {"fixture", "fixtures", "__fixtures__", "testdata", "snapshots", "__snapshots__"}
TEST_STEM_ENDINGS = ("Test", "Tests", "Spec", "_test", "_spec")
DOC_SUFFIXES = {".md", ".rst", ".adoc", ".txt"}
IMPORT_LINE = re.compile(
    r"^\s*(#\s*include|@?import|from|use|using|require\w*|include\w*|load|source)\b"
    r"|\b(require|import|import_module)\s*\("
)
IDENTIFIER = re.compile(r"(?<!\w)[^\W\d]\w*")
HUNK_HEADER = re.compile(r"^@@ -[0-9,]+ \+([0-9]+)")
DATA_SUFFIXES = {
    ".json", ".yaml", ".yml", ".toml", ".xml", ".csv", ".tsv", ".ini", ".cfg", ".conf", ".properties",
    ".asset", ".prefab", ".unity", ".mat", ".anim", ".controller", ".png", ".jpg", ".jpeg", ".gif", ".bmp",
    ".tga", ".psd", ".svg", ".ico", ".ttf", ".otf", ".woff", ".woff2", ".wav", ".mp3", ".ogg", ".mp4",
    ".bytes", ".bin", ".dat", ".db", ".sqlite",
}


class ReviewError(Exception):
    pass


def run_git(root, *args, env=None, check=True, input_bytes=None):
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, env=env, input=input_bytes,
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


def find_default_base(root, head):
    for candidate in BASE_CANDIDATES:
        commit = resolve_commit(root, candidate)
        if commit is None:
            continue
        merge_base = find_merge_base(root, head, commit)
        if merge_base:
            return candidate, merge_base
    return None, None


@contextlib.contextmanager
def open_snapshot_index(root):
    """Yields a git environment whose index holds the working state, ignored files left out."""
    git_dir = Path(read_git_text(root, "rev-parse", "--absolute-git-dir"))
    real_index = Path(read_git_text(root, "rev-parse", "--git-path", "index"))
    if not real_index.is_absolute():
        real_index = root / real_index
    handle, temp_index = tempfile.mkstemp(prefix="review-index-", dir=git_dir)
    os.close(handle)
    try:
        if real_index.exists():
            shutil.copyfile(real_index, temp_index)
        else:
            os.remove(temp_index)
        env = dict(os.environ, GIT_INDEX_FILE=temp_index)
        run_git(root, "add", "-A", env=env)
        yield env
    finally:
        Path(temp_index).unlink(missing_ok=True)


def get_working_tree_key(root):
    with open_snapshot_index(root) as env:
        return read_git_text(root, "write-tree", env=env)


def list_working_files(state):
    """Returns the root-relative paths of the files that make up the working state."""
    root = Path(state["root"])
    if state["root_kind"] == "git":
        listed = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
        return [name for name in listed.decode("utf-8", "surrogateescape").split("\0") if name]
    targets = [root / path for path in state["paths"]] or [root]
    return [os.path.relpath(file_path, root) for target in targets for file_path in walk_folder_files(target)]


def get_folder_key(state):
    root = Path(state["root"])
    digest = hashlib.sha1()
    for name in list_working_files(state):
        path = root / name
        if not path.is_file():
            continue
        content = path.read_bytes()
        digest.update(f"{name}\0{len(content)}\0".encode("utf-8", "surrogateescape"))
        digest.update(content)
    return digest.hexdigest()


def get_tree_key(state):
    if state["root_kind"] != "git":
        return get_folder_key(state)
    root = Path(state["root"])
    if state["mode"] == "mr":
        return read_git_text(root, "rev-parse", f"{state['head']}^{{tree}}")
    return get_working_tree_key(root)


def parse_numstat(output):
    files = []
    for record in output.decode("utf-8", "replace").split("\0"):
        if not record:
            continue
        added, deleted, path = record.split("\t", 2)
        binary = added == "-"
        files.append({
            "path": path,
            "added": None if binary else int(added),
            "deleted": None if binary else int(deleted),
            "binary": binary,
        })
    return files


def read_generated_attributes(root, paths):
    if not paths:
        return set()
    stdin = "\0".join(paths).encode() + b"\0"
    result = run_git(
        root, "check-attr", "-z", "--stdin", "linguist-generated", "linguist-vendored",
        input_bytes=stdin, check=False,
    )
    fields = result.stdout.decode("utf-8", "replace").split("\0")
    generated = set()
    for index in range(0, len(fields) - 2, 3):
        path, _attribute, value = fields[index:index + 3]
        if value in ("set", "true"):
            generated.add(path)
    return generated


def is_test_name(name):
    lower = name.lower()
    stem = name.split(".")[0]
    return (
        lower.startswith("test_")
        or lower == "conftest.py"
        or stem.endswith(TEST_STEM_ENDINGS)
        or ".test." in lower
        or ".spec." in lower
    )


def classify_file(path, binary, generated_paths):
    parts = path.split("/")
    name = parts[-1]
    lower = name.lower()
    folders = {part.lower() for part in parts[:-1]}
    if path in generated_paths or lower in LOCK_FILES or lower.endswith(GENERATED_SUFFIXES):
        return "generated"
    if folders & GENERATED_FOLDERS:
        return "generated"
    if binary:
        return "data"
    if folders & TEST_FOLDERS or is_test_name(name):
        return "test"
    suffix = os.path.splitext(lower)[1]
    if suffix in DOC_SUFFIXES:
        return "docs"
    if suffix in DATA_SUFFIXES:
        return "data"
    return "source"


def count_file_lines(file_path):
    """Returns (line count, binary); large files count as binary without being read."""
    if file_path.stat().st_size > LARGEST_COUNTED_FILE:
        return None, True
    content = file_path.read_bytes()
    if b"\0" in content[:8000]:
        return None, True
    lines = content.count(b"\n")
    if content and not content.endswith(b"\n"):
        lines += 1
    return lines, False


def list_whole_files(base_folder, relative_paths):
    files = []
    for relative in relative_paths:
        lines, binary = count_file_lines(base_folder / relative)
        files.append({"path": relative, "added": lines, "deleted": 0 if lines is not None else None,
                      "binary": binary})
    return files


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
        absolute = Path(path).resolve()
        if not absolute.exists():
            raise ReviewError(f"path not found: {path}")
        relative.append(Path(os.path.relpath(absolute, root)).as_posix())
    return relative


def get_work_base(root, root_kind):
    if root_kind == "git":
        return Path(read_git_text(root, "rev-parse", "--absolute-git-dir")) / "hey-review-my-code"
    digest = hashlib.sha1(str(root).encode()).hexdigest()[:8]
    return Path.home() / ".cache" / "hey-review-my-code" / f"{root.name}-{digest}"


def locate_root():
    folder = Path.cwd()
    root = find_repo_root(folder)
    if root is not None:
        return root, "git"
    return folder, "folder"


def list_work_folders(work_base):
    if not work_base.is_dir():
        return []
    folders = [folder for folder in work_base.iterdir() if (folder / "state.json").is_file()]
    return sorted(folders, key=lambda folder: (load_state(folder).get("created", ""), folder.name))


def load_state(work):
    return json.loads((work / "state.json").read_text(encoding="utf-8"))


def save_state(work, state):
    temp_path = work / "state.json.tmp"
    temp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temp_path, work / "state.json")


def create_work_folder(work_base, label):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    work = work_base / f"{stamp}-{label}"
    suffix = 2
    while work.exists():
        work = work_base / f"{stamp}-{label}-{suffix}"
        suffix += 1
    work.mkdir(parents=True)
    return work


def fetch_merge_request(root, number, remote):
    for ref in (f"refs/merge-requests/{number}/head", f"refs/pull/{number}/head"):
        result = run_git(root, "fetch", "--quiet", remote, ref, check=False)
        if result.returncode == 0:
            return read_git_text(root, "rev-parse", "FETCH_HEAD"), ref
    raise ReviewError(f"no merge request or pull request {number} on {remote}")


def read_target_branch(root, number):
    commands = []
    if shutil.which("gh"):
        commands.append((["gh", "pr", "view", str(number), "--json", "baseRefName"], "baseRefName"))
    if shutil.which("glab"):
        commands.append((["glab", "mr", "view", str(number), "--output", "json"], "target_branch"))
    for command, key in commands:
        result = subprocess.run(command, cwd=root, capture_output=True)
        if result.returncode != 0:
            continue
        with contextlib.suppress(ValueError):
            branch = json.loads(result.stdout).get(key)
            if branch:
                return branch
    return None


def describe_changes(root, arguments):
    """Returns mode, base ref, base commit, head commit and changed files of the target."""
    pathspec = to_relative_paths(root, arguments.path)
    head = resolve_commit(root, "HEAD")
    if arguments.mr is not None:
        head, _ref = fetch_merge_request(root, arguments.mr, arguments.remote)
        target = read_target_branch(root, arguments.mr)
        base_ref, base = None, None
        if target:
            target_commit = resolve_commit(root, f"{arguments.remote}/{target}") or resolve_commit(root, target)
            if target_commit:
                base_ref, base = f"{arguments.remote}/{target}", find_merge_base(root, head, target_commit)
        if base is None:
            base_ref, base = find_default_base(root, head)
        if base is None:
            raise ReviewError("no base found for the merge request; pass --base")
        output = run_git(root, "diff", "--numstat", "-z", "--no-renames", base, head, "--", *pathspec).stdout
        return "mr", base_ref, base, head, parse_numstat(output)

    if arguments.whole or (arguments.path and not arguments.base) or head is None:
        listed = run_git(
            root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *pathspec,
        ).stdout.decode("utf-8", "replace").split("\0")
        existing = sorted({path for path in listed if path and (root / path).is_file()})
        return "whole", None, None, head, list_whole_files(root, existing)

    if arguments.base:
        base_commit = resolve_commit(root, arguments.base)
        if base_commit is None:
            raise ReviewError(f"unknown base ref: {arguments.base}")
        base_ref, base = arguments.base, find_merge_base(root, head, base_commit) or base_commit
    else:
        base_ref, base = find_default_base(root, head)
        if base is None:
            base_ref, base = "HEAD", head
    with open_snapshot_index(root) as env:
        output = run_git(
            root, "diff", "--cached", "--numstat", "-z", "--no-renames", base, "--", *pathspec, env=env,
        ).stdout
    return "diff", base_ref, base, head, parse_numstat(output)


def describe_folder(root, arguments):
    targets = [Path(path) for path in arguments.path] or [root]
    relative = []
    for target in targets:
        if not target.exists():
            raise ReviewError(f"path not found: {target}")
        for file_path in walk_folder_files(target):
            relative.append(Path(os.path.relpath(file_path.resolve(), root)).as_posix())
    return "whole", None, None, None, list_whole_files(root, sorted(set(relative)))


def estimate_tokens(byte_count):
    return -(-byte_count // BYTES_PER_TOKEN)


def count_sessions(tokens):
    return max(1, -(-tokens // SESSION_READ_TOKENS))


def read_file_diff(root, mode, base, head, path, env, context_option="--function-context"):
    pathspec = f":(literal){path}"
    if mode == "mr":
        return run_git(root, "diff", context_option, "--no-renames", base, head, "--", pathspec).stdout
    return run_git(
        root, "diff", "--cached", context_option, "--no-renames", base, "--", pathspec, env=env,
    ).stdout


def add_reading_sizes(root, mode, base, head, files):
    """Sets each read file's size in tokens: the whole file, or its diff with whole changed functions."""
    readable = [entry for entry in files if entry["class"] in READ_CLASSES and not entry["binary"]]
    for entry in files:
        entry["tokens"] = None
    if mode == "whole":
        for entry in readable:
            entry["tokens"] = estimate_tokens((root / entry["path"]).stat().st_size)
        return
    index = open_snapshot_index(root) if mode == "diff" else contextlib.nullcontext()
    with index as env:
        for entry in readable:
            diff = read_file_diff(root, mode, base, head, entry["path"], env)
            entry["tokens"] = estimate_tokens(len(diff))


def format_count(value):
    return "-" if value is None else str(value)


def format_tokens(value):
    return "-" if value is None else f"{value / 1000:.1f}k"


def print_files(files):
    totals = {}
    for entry in files:
        totals[entry["class"]] = totals.get(entry["class"], 0) + 1
    added = sum(entry["added"] or 0 for entry in files)
    deleted = sum(entry["deleted"] or 0 for entry in files)
    breakdown = ", ".join(f"{name} {count}" for name, count in sorted(totals.items()))
    print(f"files: {len(files)} ({breakdown}), +{added} -{deleted}")
    reading = sum(entry.get("tokens") or 0 for entry in files)
    print(f"reading: ~{format_tokens(reading)} tokens; sessions at {format_tokens(SESSION_READ_TOKENS)} "
          f"each: {count_sessions(reading)}")
    for entry in files:
        print(f"  {entry['class']:<9} +{format_count(entry['added'])} -{format_count(entry['deleted'])}  "
              f"~{format_tokens(entry.get('tokens'))}  {entry['path']}")


def run_init(arguments):
    root, root_kind = locate_root()
    if root_kind == "git":
        mode, base_ref, base, head, files = describe_changes(root, arguments)
    else:
        if arguments.base or arguments.mr is not None:
            raise ReviewError("--base and --mr need a git repository")
        mode, base_ref, base, head, files = describe_folder(root, arguments)

    generated = read_generated_attributes(root, [entry["path"] for entry in files]) if root_kind == "git" else set()
    for entry in files:
        entry["class"] = classify_file(entry["path"], entry["binary"], generated)
    add_reading_sizes(root, mode, base, head, files)

    work = create_work_folder(get_work_base(root, root_kind), head[:7] if head else "nohead")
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
        "applied": [],
        "files": files,
    }
    if root_kind == "folder" or head is not None:
        state["tree_key"] = get_tree_key(state)
    save_state(work, state)

    print(f"work dir: {work}")
    base_text = f"{base_ref} ({base[:7]})" if base else "none, whole files"
    head_text = head[:7] if head else "none"
    if mode == "diff":
        head_text += " + working tree"
    print(f"mode: {mode}; base: {base_text}; head: {head_text}")
    if not files:
        print("no changes found; pass --base REF, --whole or --path")
    print_files(files)


def find_work(arguments):
    if arguments.work:
        work = Path(arguments.work)
        if not (work / "state.json").is_file():
            raise ReviewError(f"no state.json in {work}")
        return work
    root, root_kind = locate_root()
    folders = list_work_folders(get_work_base(root, root_kind))
    if not folders:
        raise ReviewError("no review work folder here; run init first")
    return folders[-1]


def load_review(work):
    """Returns review.json as a dict, None when missing, or the parse error message."""
    review_path = work / "review.json"
    if not review_path.is_file():
        return None
    try:
        return json.loads(review_path.read_text(encoding="utf-8"))
    except ValueError as error:
        return f"review.json is not valid JSON: {error}"


def summarize_findings(review):
    if review is None:
        return "none recorded"
    if isinstance(review, str):
        return review
    statuses, severities = {}, {}
    total = 0
    for section in (review.get("sections") or {}).values():
        for finding in section.get("findings") or []:
            total += 1
            status = finding.get("status", "open")
            statuses[status] = statuses.get(status, 0) + 1
            severity = finding.get("severity", "?")
            severities[severity] = severities.get(severity, 0) + 1
    by_status = ", ".join(f"{name} {count}" for name, count in sorted(statuses.items()))
    by_severity = ", ".join(f"{name} {count}" for name, count in sorted(severities.items()))
    return f"{total} ({by_status}; {by_severity})" if total else "0"


def list_problem_paths(problems, label, paths):
    if paths:
        problems.append(f"{label} ({len(paths)}):\n  " + "\n  ".join(paths))


def get_coverage(files, review):
    """Returns how many source and test files the triage groups read, the excluded files and triage problems."""
    review = review if isinstance(review, dict) else {}
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    excluded = review.get("excluded") if isinstance(review.get("excluded"), dict) else {}
    grouped = set()
    for group in groups:
        if isinstance(group, dict) and isinstance(group.get("files"), list):
            grouped.update(path for path in group["files"] if isinstance(path, str))
    known = {entry["path"] for entry in files}
    required = [entry["path"] for entry in files if entry["class"] in GROUPED_CLASSES]

    problems = [] if groups else ["no reading groups recorded in review.json"]
    list_problem_paths(problems, "source and test files in no group and not excluded",
                       [path for path in required if path not in grouped and path not in excluded])
    list_problem_paths(problems, "excluded without a reason",
                       sorted(path for path, reason in excluded.items() if not str(reason or "").strip()))
    list_problem_paths(problems, "both in a group and excluded", sorted(grouped & set(excluded)))
    list_problem_paths(problems, "paths in groups or excluded that are not under review",
                       sorted((grouped | set(excluded)) - known))
    return {
        "read": sum(path in grouped for path in required),
        "total": len(required),
        "excluded": {path: excluded[path] for path in sorted(excluded)},
        "problems": problems,
    }


def format_coverage(coverage):
    return (f"files read: {coverage['read']} of {coverage['total']} source and test; "
            f"excluded: {len(coverage['excluded'])}")


def plan_sessions(groups, file_tokens):
    """Packs reading groups in order into sessions; returns (number, name, tokens, session) per group."""
    planned = []
    session, used = 1, 0
    for number, group in enumerate(groups, 1):
        tokens = sum(file_tokens.get(path) or 0 for path in group.get("files") or [])
        if used and used + tokens > SESSION_READ_TOKENS:
            session, used = session + 1, 0
        used += tokens
        planned.append((number, group.get("name", ""), tokens, session))
    return planned


def print_session_plan(state, review):
    groups = review.get("groups") if isinstance(review, dict) else None
    if not groups:
        return
    file_tokens = {entry["path"]: entry.get("tokens") for entry in state["files"]}
    planned = plan_sessions(groups, file_tokens)
    sessions = planned[-1][3]
    done = [number for number, *_rest in planned if f"group-{number}" in state["steps"]]
    print(f"groups: {len(done)} of {len(planned)} done; sessions planned: {sessions}")
    print(format_coverage(get_coverage(state["files"], review)))
    for number, name, tokens, session in planned:
        mark = " done" if number in done else ""
        print(f"  group-{number} ~{format_tokens(tokens)} session {session}{mark}  {name}")
    pending = [entry for entry in planned if entry[0] not in done]
    if pending:
        number, name, _tokens, session = pending[0]
        print(f"next: group-{number} {name} (session {session} of {sessions})")


def count_open_findings(review):
    if not isinstance(review, dict):
        return 0
    return sum(
        finding.get("status", "open") == "open"
        for section in (review.get("sections") or {}).values()
        for finding in section.get("findings") or []
    )


def get_review_state(state, review):
    if "report" not in state["steps"]:
        return "in-progress"
    return "findings-open" if count_open_findings(review) else "fixed"


def run_status(arguments):
    try:
        work = find_work(arguments)
    except ReviewError:
        if arguments.work:
            raise
        print("state: none")
        return
    state = load_state(work)
    review = load_review(work)
    print(f"state: {get_review_state(state, review)}")
    print(f"work dir: {work}")
    base_text = f"{state['base_ref']} ({state['base'][:7]})" if state["base"] else "none"
    print(f"mode: {state['mode']}; base: {base_text}; created: {state['created']}")
    if state["tree_key"]:
        same = get_tree_key(state) == state["tree_key"]
        print(f"code since init: {'unchanged' if same else 'changed'}")
    print(f"steps done: {', '.join(state['steps']) or 'none'}")
    print(f"findings: {summarize_findings(review)}")
    print_session_plan(state, review)
    patches = list_patch_ids(work)
    print(f"patches: {', '.join(patches) or 'none'}; applied: {', '.join(state['applied']) or 'none'}")
    artifact = state["artifact"]
    print(f"artifact: {artifact['slug']} version {artifact['version']}" if artifact else "artifact: none")
    worktree = state["worktree"]
    print(f"worktree: {worktree['path']}" if worktree else "worktree: none")


def run_tree_key(arguments):
    root, root_kind = locate_root()
    if root_kind != "git":
        raise ReviewError("tree keys need a git repository")
    print(get_working_tree_key(root))


def require_full_coverage(work, state):
    review = load_review(work)
    if review is None:
        raise ReviewError("record the triage in review.json before mark triage")
    if isinstance(review, str):
        raise ReviewError(review)
    coverage = get_coverage(state["files"], review)
    if coverage["problems"]:
        raise ReviewError("triage does not cover the review; add each file to a group or to \"excluded\" "
                          "with a reason:\n" + "\n".join(coverage["problems"]))
    print(format_coverage(coverage))


def run_mark(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if arguments.step == "triage":
        require_full_coverage(work, state)
    if arguments.step not in state["steps"]:
        state["steps"].append(arguments.step)
    save_state(work, state)
    print(f"steps done: {', '.join(state['steps'])}")


def verify_log_is_current(state, log_path):
    """Returns the log's absolute path when no file of the working state is newer than the log."""
    if state["mode"] == "mr":
        raise ReviewError("--log needs a review of the working state, not of a merge request")
    log_path = log_path.resolve()
    if not log_path.is_file():
        raise ReviewError(f"no log file {log_path}")
    log_time = log_path.stat().st_mtime
    root = Path(state["root"])
    newer = []
    for name in list_working_files(state):
        path = root / name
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
    if arguments.action == "record":
        if not arguments.command or arguments.result is None:
            raise ReviewError("check record needs COMMAND and RESULT")
        check = {
            "command": arguments.command,
            "result": arguments.result,
            "tree_key": tree_key,
            "recorded": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        if arguments.log:
            check["source"] = str(verify_log_is_current(state, Path(arguments.log)))
        state["checks"].append(check)
        save_state(work, state)
        print(f"recorded for tree {tree_key[:12]}")
        return
    matches = []
    for folder in list_work_folders(work.parent):
        for check in load_state(folder).get("checks", []):
            if check["tree_key"] == tree_key:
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


def require_git_state(state):
    if state["root_kind"] != "git":
        raise ReviewError("worktrees and patches need a git repository")
    return Path(state["root"])


def run_git_without_hooks(work, folder, *args):
    hooks = work / "no-hooks"
    hooks.mkdir(exist_ok=True)
    return run_git(folder, "-c", f"core.hooksPath={hooks}", *args)


def create_snapshot_commit(root):
    tree = get_working_tree_key(root)
    head = resolve_commit(root, "HEAD")
    parents = ["-p", head] if head else []
    return read_git_text(
        root, *REVIEW_IDENTITY, "commit-tree", "--no-gpg-sign", tree, *parents, "-m", "hey-review-my-code snapshot",
    )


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


def remove_worktree(root, worktree):
    path = Path(worktree["path"])
    run_git(root, "worktree", "remove", "--force", str(path), check=False)
    run_git(root, "worktree", "prune")
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def run_worktree(arguments):
    work = find_work(arguments)
    state = load_state(work)
    root = require_git_state(state)
    worktree = state["worktree"]
    if arguments.action == "create":
        if worktree and Path(worktree["path"]).is_dir():
            print(f"worktree: {worktree['path']} (exists)")
            return
        baseline = state["head"] if state["mode"] == "mr" else create_snapshot_commit(root)
        path = Path(tempfile.mkdtemp(prefix="hey-review-my-code-worktree-"))
        run_git_without_hooks(work, root, "worktree", "add", "--quiet", "--detach", str(path), baseline)
        state["worktree"] = {"path": str(path), "baseline": baseline}
        save_state(work, state)
        print(f"worktree: {path}")
        return
    if not worktree:
        raise ReviewError("no worktree; run worktree create")
    if arguments.action == "reset":
        reset_worktree(work, worktree)
        print(f"worktree reset to {worktree['baseline'][:7]}")
        return
    if arguments.action == "link":
        if not arguments.paths:
            raise ReviewError("worktree link needs one or more paths")
        try:
            link_into_worktree(root, worktree, arguments.paths)
        finally:
            save_state(work, state)
        print(f"linked, left out of patches: {', '.join(worktree['links'])}")
        return
    remove_worktree(root, worktree)
    state["worktree"] = None
    save_state(work, state)
    print("worktree removed")


def sort_finding_ids(ids):
    def get_order(finding_id):
        match = FINDING_ID.match(finding_id)
        return SECTION_ORDER.index(match.group(1)), int(match.group(2))
    return sorted(ids, key=get_order)


def list_patch_ids(work):
    fixes = work / "fixes"
    if not fixes.is_dir():
        return []
    ids = [path.stem for path in fixes.glob("*.patch") if FINDING_ID.match(path.stem)]
    return sort_finding_ids(ids)


def validate_finding_id(finding_id):
    if not FINDING_ID.match(finding_id):
        raise ReviewError(f"bad finding id {finding_id}; expected a section letter of {SECTION_ORDER} and a number")


def run_patch(arguments):
    validate_finding_id(arguments.id)
    work = find_work(arguments)
    state = load_state(work)
    require_git_state(state)
    worktree = state["worktree"]
    if not worktree:
        raise ReviewError("no worktree; run worktree create")
    path = Path(worktree["path"])
    excludes = [f":(exclude,literal){link}" for link in worktree.get("links", [])]
    run_git_without_hooks(work, path, "add", "-A", "--", ".", *excludes)
    diff = run_git_without_hooks(
        work, path, "diff", "--cached", "--binary", "--no-renames", worktree["baseline"],
    ).stdout
    if not diff:
        raise ReviewError("no changes in the worktree")
    changed = read_git_text(path, "diff", "--cached", "--name-only", "--no-renames", worktree["baseline"])
    fixes = work / "fixes"
    fixes.mkdir(exist_ok=True)
    patch_path = fixes / f"{arguments.id}.patch"
    patch_path.write_bytes(diff)
    reset_worktree(work, worktree)
    print(f"saved {patch_path}: {', '.join(changed.splitlines())}")
    print("worktree reset to baseline")


def run_apply(arguments):
    work = find_work(arguments)
    state = load_state(work)
    root = require_git_state(state)
    if arguments.ids == ["all"]:
        ids = list_patch_ids(work)
    else:
        for finding_id in arguments.ids:
            validate_finding_id(finding_id)
        ids = sort_finding_ids(arguments.ids)
    if not ids:
        raise ReviewError("no patches to apply")
    applied, failed = [], []
    for finding_id in ids:
        patch_path = work / "fixes" / f"{finding_id}.patch"
        if not patch_path.is_file():
            failed.append((finding_id, "no saved patch"))
            continue
        result = run_git(root, "apply", str(patch_path), check=False)
        if result.returncode == 0:
            applied.append(finding_id)
        else:
            failed.append((finding_id, result.stderr.decode("utf-8", "replace").strip()))
    state["applied"] = sort_finding_ids(set(state["applied"]) | set(applied))
    save_state(work, state)
    print(f"applied: {' '.join(applied) or 'none'}")
    for finding_id, reason in failed:
        print(f"failed: {finding_id}: {reason}")
    if failed:
        sys.exit(1)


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
    with open(log_path, "wb") as log:
        process = subprocess.Popen(
            command, shell=True, cwd=folder, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            env=environment, **group_option,
        )
        try:
            exit_code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            stop_process_tree(process)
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


def apply_mutation(worktree, entry, log_path, timeout):
    """Mutates one worktree file, runs the entry's command and restores the file; returns (line, result)."""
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
    try:
        path.write_bytes(text.replace(entry["find"], entry["replace"]).encode("utf-8"))
        result = run_mutation_command(entry["command"], worktree["path"], log_path, timeout)
    finally:
        path.write_bytes(original)
    return line, result


def run_mutate(arguments):
    work = find_work(arguments)
    state = load_state(work)
    require_git_state(state)
    worktree = state["worktree"]
    if not worktree:
        raise ReviewError("no worktree; run worktree create")
    entries = load_mutation_spec(arguments.spec)
    results_path = work / "mutations.json"
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.is_file() else []
    logs = work / "mutation-logs"
    logs.mkdir(exist_ok=True)
    unmutated_reasons = {}
    for entry in entries:
        log_path = logs / f"{len(results) + 1}.log"
        command = entry["command"]
        if command not in unmutated_reasons:
            unmutated_log_path = logs / f"{len(results) + 1}-unmutated.log"
            unmutated_reasons[command] = run_unmutated_command(
                command, worktree["path"], unmutated_log_path, arguments.timeout,
            )
        if unmutated_reasons[command]:
            line, result = None, unmutated_reasons[command]
        else:
            line, result = apply_mutation(worktree, entry, log_path, arguments.timeout)
        location = f"{entry['path']}:{line}" if line else entry["path"]
        results.append({
            "group": entry["group"], "change": f"{location} {entry['note']}", "command": entry["command"],
            "result": result,
        })
        results_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        log_text = f"log {log_path.name}" if log_path.is_file() else "no log"
        print(f"{result:<9} {location} {entry['note']}  [{entry['group']}; {log_text}]")
    print(f"results: {results_path}")


def is_text(content):
    return len(content) <= LARGEST_COUNTED_FILE and b"\0" not in content[:8000]


def read_test_files(state):
    """Returns {path: text} of the repository's test files at the reviewed state, fixture folders left out."""
    root = Path(state["root"])
    if state["mode"] == "mr":
        listed = run_git(root, "ls-tree", "-r", "-z", "--name-only", state["head"]).stdout
        names = [name for name in listed.decode("utf-8", "surrogateescape").split("\0") if name]
    elif state["root_kind"] == "git":
        names = [name for name in list_working_files(state) if (root / name).is_file()]
    else:
        names = [Path(os.path.relpath(path, root)).as_posix() for path in walk_folder_files(root)]
    candidates = [
        name for name in names
        if classify_file(name, False, set()) == "test" and not FIXTURE_FOLDERS & set(name.lower().split("/")[:-1])
    ]
    generated = read_generated_attributes(root, candidates) if state["root_kind"] == "git" else set()
    tests = {}
    for name in candidates:
        if name in generated:
            continue
        if state["mode"] == "mr":
            content = run_git(root, "show", f"{state['head']}:{name}").stdout
        else:
            content = (root / name).read_bytes()
        if is_text(content):
            tests[name] = content.decode("utf-8", "replace")
    return tests


def normalize_module_name(name):
    return name.lower().replace("-", "_")


def get_tested_name(test_path):
    """Returns the source name a test file name points to: test_cart.py, cart_test.go, CartTests.cs give cart."""
    stem = test_path.rsplit("/", 1)[-1].split(".")[0]
    if stem.lower().startswith("test_"):
        stem = stem[len("test_"):]
    for ending in TEST_STEM_ENDINGS:
        if stem.endswith(ending):
            stem = stem[:-len(ending)]
            break
    return normalize_module_name(stem)


def find_test_signals(source_path, test_path, text):
    """Returns how a test file refers to a source file: by file name, by an import line, by its own name."""
    name = source_path.rsplit("/", 1)[-1]
    stem = name.split(".")[0]
    signals = []
    if re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text):
        signals.append("path")
    if not stem:
        return signals
    module_word = re.compile(rf"(?<![\w-])({re.escape(stem)}|{re.escape(stem.replace('-', '_'))})(?![\w-])")
    if any(IMPORT_LINE.search(line) and module_word.search(line) for line in text.splitlines()):
        signals.append("import")
    test_name = test_path.rsplit("/", 1)[-1]
    if is_test_name(test_name) and get_tested_name(test_path) == normalize_module_name(stem):
        signals.append("name")
    return signals


def to_root_path(root, path, sources):
    """Returns a coverage file path relative to the root, or None when it lies outside."""
    candidates = [path] if os.path.isabs(path) else [os.path.join(root, path)]
    candidates += [os.path.join(root, source, path) for source in sources]
    for candidate in candidates:
        if os.path.isfile(candidate):
            relative = os.path.relpath(candidate, root)
            return None if relative.startswith("..") else Path(relative).as_posix()
    return None


def read_lcov(text):
    """Yields (path, covered) per lcov record; covered means at least one line ran."""
    path, hits = None, 0
    for line in text.splitlines():
        if line.startswith("SF:"):
            path, hits = line[3:].strip(), 0
        elif line.startswith("DA:"):
            fields = line[3:].split(",")
            if len(fields) > 1 and fields[1].strip().isdigit():
                hits += int(fields[1]) > 0
        elif line.startswith("end_of_record") and path:
            yield path, hits > 0
            path = None


def read_cobertura(text):
    """Returns (sources, [(path, covered)]) of a Cobertura XML report."""
    document = ElementTree.fromstring(text)
    sources = [source.text.strip() for source in document.iter("source") if source.text]
    files = []
    for element in document.iter("class"):
        hits = [int(line.get("hits", "0")) for line in element.iter("line") if line.get("hits", "").isdigit()]
        files.append((element.get("filename", ""), any(hits)))
    return sources, files


def read_coverage(root, coverage_paths):
    """Returns {root-relative path: covered} from lcov and Cobertura reports."""
    covered = {}
    for coverage_path in coverage_paths:
        try:
            text = Path(coverage_path).read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise ReviewError(f"cannot read coverage file {coverage_path}: {error.strerror}") from None
        if text.lstrip().startswith("<"):
            try:
                sources, files = read_cobertura(text)
            except ElementTree.ParseError as error:
                raise ReviewError(f"{coverage_path} is not valid Cobertura XML: {error}") from None
        else:
            sources, files = [], list(read_lcov(text))
        for path, ran in files:
            relative = to_root_path(str(root), path, sources)
            if relative is not None:
                covered[relative] = covered.get(relative, False) or ran
    return covered


def list_grouped_source_files(state, review):
    grouped = []
    for group in review.get("groups") or []:
        grouped.extend(path for path in group.get("files") or [] if path not in grouped)
    classes = {entry["path"]: entry["class"] for entry in state["files"]}
    return [path for path in grouped if classes.get(path) == "source"]


def build_test_map(state, review, coverage_paths):
    root = Path(state["root"])
    tests = read_test_files(state)
    covered = read_coverage(root, coverage_paths)
    entries = []
    for path in list_grouped_source_files(state, review):
        matches = []
        for test_path, text in tests.items():
            signals = find_test_signals(path, test_path, text)
            if signals:
                matches.append({"path": test_path, "signals": signals})
        entries.append({"path": path, "tests": matches, "covered": covered.get(path)})
    kinds = {os.path.splitext(path)[1] for path in tests if is_test_name(path.rsplit("/", 1)[-1])}
    kinds.update(os.path.splitext(test["path"])[1] for entry in entries for test in entry["tests"])
    for entry in entries:
        if entry["tests"] or entry["covered"]:
            entry["status"] = "referenced"
        elif os.path.splitext(entry["path"])[1] in kinds:
            entry["status"] = "unreferenced"
        else:
            entry["status"] = "no-test-kind"
    return {"tree_key": state["tree_key"], "coverage": coverage_paths, "kinds": sorted(kinds), "files": entries}


def print_test_map(test_map):
    counts = {}
    for entry in test_map["files"]:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    summary = ", ".join(f"{status} {counts.get(status, 0)}" for status in ("referenced", "unreferenced", "no-test-kind"))
    print(f"source files: {len(test_map['files'])} ({summary}); test kinds: {', '.join(test_map['kinds']) or 'none'}")
    for entry in test_map["files"]:
        references = [f"{test['path']} ({'+'.join(test['signals'])})" for test in entry["tests"]]
        if entry["covered"] is not None:
            references.append("coverage: ran" if entry["covered"] else "coverage: not run")
        print(f"  {entry['status']:<12} {entry['path']}" + (f"  <- {'; '.join(references)}" if references else ""))


def run_test_map(arguments):
    work = find_work(arguments)
    state = load_state(work)
    review = load_review(work)
    if isinstance(review, str):
        raise ReviewError(review)
    if not review or not review.get("groups"):
        raise ReviewError("record the reading groups in review.json before test-map")
    coverage_paths = [str(Path(path).resolve()) for path in arguments.coverage]
    state["test_map"] = build_test_map(state, review, coverage_paths)
    save_state(work, state)
    print_test_map(state["test_map"])


def list_added_lines(diff):
    """Yields (line number, text) of the added lines of a one-file diff made with -U0."""
    line_number = None
    for line in diff.decode("utf-8", "replace").split("\n"):
        header = HUNK_HEADER.match(line)
        if header:
            line_number = int(header.group(1))
        elif line_number is not None and line.startswith("+"):
            yield line_number, line[1:]
            line_number += 1


def find_added_names(state):
    """Returns {name: ["path:line", ...]} of the identifiers on added lines of source and test files."""
    root = Path(state["root"])
    names = {}
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        for entry in state["files"]:
            if entry["class"] not in GROUPED_CLASSES or entry["binary"]:
                continue
            diff = read_file_diff(root, state["mode"], state["base"], state["head"], entry["path"], env, "-U0")
            for line_number, text in list_added_lines(diff):
                for match in IDENTIFIER.finditer(text):
                    names.setdefault(match.group(), []).append(f"{entry['path']}:{line_number}")
    return names


def find_base_names(state, names):
    """Returns the names that occur as whole words anywhere in the base tree."""
    patterns = "".join(f"{name}\n" for name in names).encode("utf-8")
    result = run_git(
        Path(state["root"]), "grep", "-o", "-h", "-w", "-F", "-I", "-f", "-", state["base"],
        check=False, input_bytes=patterns,
    )
    if result.returncode > 1:
        raise ReviewError(f"git grep failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return set(result.stdout.decode("utf-8", "replace").split("\n"))


def run_new_names(arguments):
    state = load_state(find_work(arguments))
    if state["mode"] == "whole":
        raise ReviewError("a whole review has no base; every name in the target is new")
    names = find_added_names(state)
    known = find_base_names(state, names) if names else set()
    new_names = {name: places for name, places in names.items() if name not in known}
    print(f"new names: {len(new_names)} of {len(names)} names on added lines")
    for name, places in new_names.items():
        more = f" (+{len(places) - 1} more)" if len(places) > 1 else ""
        print(f"  {name}  {places[0]}{more}")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", help="work folder; default: newest of this repo or folder")
    commands = parser.add_subparsers(dest="command_name", required=True)

    init = commands.add_parser("init", help="create a work folder and list the changed files")
    target = init.add_mutually_exclusive_group()
    target.add_argument("--base", help="review changes since the merge base with REF")
    target.add_argument("--mr", type=int, help="review GitHub pull request or GitLab merge request N")
    target.add_argument("--whole", action="store_true", help="review every file as new code")
    init.add_argument("--remote", default="origin", help="remote of the merge request")
    init.add_argument("--path", nargs="+", default=[], help="limit the review to these paths")
    init.set_defaults(handler=run_init)

    commands.add_parser("status", help="show the state of the newest review").set_defaults(handler=run_status)
    commands.add_parser("tree-key", help="print the hash of the working state").set_defaults(handler=run_tree_key)

    mark = commands.add_parser("mark", help="record a finished step")
    mark.add_argument("step")
    mark.set_defaults(handler=run_mark)

    check = commands.add_parser("check", help="record or list check results for the current code")
    check.add_argument("action", choices=["record", "list"])
    check.add_argument("command", nargs="?")
    check.add_argument("result", nargs="?")
    check.add_argument(
        "--log", help="reuse a check that ran outside the review: refused when a file is newer than this log "
        "(a file deleted after the log goes unseen)",
    )
    check.set_defaults(handler=run_check)

    artifact = commands.add_parser("artifact", help="record the published report")
    artifact.add_argument("slug")
    artifact.add_argument("version")
    artifact.set_defaults(handler=run_artifact)

    worktree = commands.add_parser("worktree", help="manage the snapshot worktree")
    worktree.add_argument("action", choices=["create", "reset", "link", "remove"])
    worktree.add_argument("paths", nargs="*", help="link: repo-relative paths to symlink from the user's repo")
    worktree.set_defaults(handler=run_worktree)

    patch = commands.add_parser("patch", help="save the worktree changes as a fix patch")
    patch.add_argument("action", choices=["save"])
    patch.add_argument("id")
    patch.set_defaults(handler=run_patch)

    apply = commands.add_parser("apply", help="apply saved fix patches to the working tree")
    apply.add_argument("ids", nargs="+", metavar="ID")
    apply.set_defaults(handler=run_apply)

    mutate = commands.add_parser("mutate", help="run mutations in the worktree and record caught or survived")
    mutate.add_argument("spec", help="JSON list of {group, path, find, replace, command, note}")
    mutate.add_argument("--timeout", type=int, default=600, help="seconds per command (default 600)")
    mutate.set_defaults(handler=run_mutate)

    test_map = commands.add_parser("test-map", help="map each grouped source file to the tests that refer to it")
    test_map.add_argument("--coverage", nargs="+", default=[], help="lcov or Cobertura XML coverage reports")
    test_map.set_defaults(handler=run_test_map)

    commands.add_parser(
        "new-names", help="list identifiers on added lines that the base tree does not contain",
    ).set_defaults(handler=run_new_names)
    return parser


def main():
    with contextlib.suppress(AttributeError):
        sys.stdout.reconfigure(errors="replace")
    arguments = build_parser().parse_args()
    try:
        arguments.handler(arguments)
    except ReviewError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
