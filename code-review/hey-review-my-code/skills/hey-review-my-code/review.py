#!/usr/bin/env python3
"""Work folder, snapshot worktree and fix patches for a verified review.

Commands (run inside the reviewed repo or folder):
  init [--base REF | --mr N [--remote NAME] | --whole] [--path P ...]
  status
  tree-key
  mark STEP          (mark triage refuses while a source or test file is in no group and not excluded;
                      mark group-N refuses while an area other than tests lacks a file of group N in
                      groups[N-1].judged.<area>)
  check record COMMAND RESULT [--log FILE] | check list
  artifact SLUG VERSION
  worktree create [--base] | reset | link PATH ... | remove
  patch save ID
  apply ID ... | apply all
  mutate SPEC.json [--timeout SECONDS]
  test-map [--coverage FILE ...]   (lcov or Cobertura XML)
  new-names [--group N]  (identifiers on added lines that the base tree does not contain; a whole review lists
                      the names the files likely declare, found by a language-neutral pattern match)
  comments [--group N]   (comment lines on added lines; a whole review lists every comment line)
  new-imports        (dependency lines the change adds: source and target module, base edge counts both ways,
                      instability of both ends, new module cycles; a whole review lists all dependency lines)
  removed-names      (identifiers on deleted lines that the head's source and test files no longer contain,
                      with the docs and data files that still name them)
  co-change [--since DATE]  (history partners of each changed file: at least 5 shared commits and 30 % degree,
                      marked touched or untouched by the change; a whole review lists partners only)

--work DIR before the command picks a work folder; the default is the newest one.
"""
import argparse
import collections
import contextlib
import datetime
import hashlib
import json
import os
import posixpath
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
PASS_AREAS = {"tests"}
GROUP_STEP = re.compile(r"^group-([0-9]+)$")
BYTES_PER_TOKEN = 4
SESSION_READ_TOKENS = 80_000
MUTATION_KEYS = ("group", "path", "find", "replace", "command", "note")
CO_CHANGE_MIN_SHARED = 5
CO_CHANGE_MIN_DEGREE = 30
CO_CHANGE_MAX_FILES = 30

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
# Files that builds and tests do not read. ".txt" stays out because of requirements files.
CHECK_NEUTRAL_SUFFIXES = {".md", ".rst", ".adoc", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
CHECK_NEUTRAL_FOLDERS = (".claude/tasks/",)
IMPORT_LINE = re.compile(
    r"^\s*(#\s*include|@?import|from|use|using|require\w*|include\w*|load|source)\b"
    r"|\b(require|import|import_module)\s*\("
)
IDENTIFIER = re.compile(r"(?<![\w\\])[^\W\d]\w*")
HUNK_HEADER = re.compile(r"^@@ -([0-9]+)(?:,[0-9]+)? \+([0-9]+)")
SCRIPT_SUFFIXES = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")
DependencyRule = collections.namedtuple("DependencyRule", "suffixes pattern kind option")
DeclarationRule = collections.namedtuple("DeclarationRule", "suffixes pattern separator")
DEPENDENCY_RULES = [
    DependencyRule((".cs",), re.compile(
        r"^\s*(?:global\s+)?using\s+(?:static\s+)?(?:\w+\s*=\s*)?([\w.]+)\s*;"), "namespace", "."),
    DependencyRule((".java", ".kt", ".kts"), re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)"), "namespace", "."),
    DependencyRule((".php",), re.compile(r"^\s*use\s+(?:function\s+|const\s+)?\\?(\w+(?:\\\w+)+)"), "namespace", "\\"),
    DependencyRule((".php",), re.compile(
        r"\b(?:require|include)(?:_once)?\b[^'\"]*['\"]([^'\"]+\.php)['\"]"), "path", ("", "")),
    DependencyRule((".php",), re.compile(r"->load->model\(\s*['\"]([^'\"]+)['\"]"), "loader", ("models/", "")),
    DependencyRule((".php",), re.compile(r"->load->library\(\s*['\"]([^'\"]+)['\"]"), "loader", ("libraries/", "")),
    DependencyRule((".php",), re.compile(
        r"->load->helper\(\s*['\"]([^'\"]+)['\"]"), "loader", ("helpers/", "_helper")),
    DependencyRule((".php",), re.compile(r"(?<![>\w$])model\(\s*['\"]([^'\"\\]+)['\"]"), "loader", ("Models/", "")),
    DependencyRule((".php",), re.compile(
        r"(?<![>\w$])model\(\s*['\"]\\*(\w+(?:\\+\w+)+)['\"]"), "namespace", "\\"),
    DependencyRule(SCRIPT_SUFFIXES, re.compile(
        r"^\s*import\s+(?:[^'\"]*?\bfrom\s*)?['\"]([^'\"]+)['\"]"), "script", None),
    DependencyRule(SCRIPT_SUFFIXES, re.compile(
        r"^\s*(?:export\s[^'\"]*?|\}\s*)from\s*['\"]([^'\"]+)['\"]"), "script", None),
    DependencyRule(SCRIPT_SUFFIXES, re.compile(r"\b(?:require|import)\(\s*['\"]([^'\"]+)['\"]\s*\)"), "script", None),
    DependencyRule((".py",), re.compile(r"^\s*from\s+(\.*[\w.]*)\s+import\b"), "python", None),
    DependencyRule((".py",), re.compile(r"^\s*import\s+([\w.]+(?:\s*,\s*[\w.]+)*)"), "python", None),
    DependencyRule((".go",), re.compile(
        r"^\s*(?:import\s+)?(?:(?!return\b|case\b)[\w.]+\s+)?\"([^\"]+)\"\s*$"), "go", None),
    DependencyRule((".rs",), re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+(?:::)?([\w:]+)"), "rust", None),
    DependencyRule((".c", ".h", ".cc", ".cpp", ".hpp"), re.compile(
        r"^\s*#\s*include\s*\"([^\"]+)\""), "path", ("", "")),
]
DECLARATION_RULES = [
    DeclarationRule((".cs",), re.compile(r"^\s*namespace\s+([\w.]+)"), "."),
    DeclarationRule((".java", ".kt", ".kts"), re.compile(r"^\s*package\s+([\w.]+)"), "."),
    DeclarationRule((".php",), re.compile(r"^\s*namespace\s+\\?([\w\\]+)\s*[;{]"), "\\"),
    DeclarationRule(("go.mod",), re.compile(r"^\s*module\s+(\S+)"), None),
]
DEPENDENCY_LINE_FILTER = (
    r"import|using|use[[:space:]]|require|include|from|package|namespace|module|model\(|load->"
    r'|^[[:space:]]*([[:alnum:]_.]+[[:space:]]+)?"[^"]+"[[:space:]]*$'
)
RESOLVED_EXTENSIONS = ("", ".py", ".php", ".rs", ".go", ".h", ".hpp", *SCRIPT_SUFFIXES)
SLASH_COMMENTS = (("//",), (("/*", "*/"),))
MARKUP_SUFFIXES = (".html", ".htm", ".xml", ".xaml", ".vue", ".svelte")
COMMENT_SYNTAX = {
    **dict.fromkeys(
        (".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".java", ".kt", ".kts", ".go", ".rs", ".swift", ".scala", ".dart",
         ".css", ".scss", ".less", *SCRIPT_SUFFIXES),
        SLASH_COMMENTS,
    ),
    **dict.fromkeys((".py", ".sh", ".bash", ".zsh", ".rb", ".pl", ".r", ".ps1", ".yaml", ".yml", ".toml"), (("#",), ())),
    **dict.fromkeys((".lua", ".hs"), (("--",), ())),
    **dict.fromkeys(MARKUP_SUFFIXES, ((), (("<!--", "-->"),))),
    ".php": (("//", "#"), (("/*", "*/"),)),
    ".sql": (("--",), (("/*", "*/"),)),
}
UNKNOWN_COMMENTS = (("#", "//"), ())
TRIPLE_QUOTES = ('"""', "'''")
CODE_TOKEN = re.compile(r"\$?[^\W\d]\w*|::|=>|:=|==|\d\w*|\S")
WORD_TOKEN = re.compile(r"\$?[^\W\d]\w*")
DECLARING_WORDS = {
    "class", "struct", "interface", "enum", "record", "trait", "type", "typedef", "union", "delegate", "event",
    "namespace", "module", "def", "function", "fn", "func", "lambda", "var", "let", "const", "val", "mut", "auto",
    "for", "void", "bool", "boolean", "int", "uint", "long", "ulong", "short", "ushort", "byte", "sbyte", "char",
    "float", "double", "decimal", "string", "object", "dynamic", "unsigned", "signed",
}
LANGUAGE_WORDS = DECLARING_WORDS | {
    "return", "new", "throw", "await", "yield", "case", "default", "in", "is", "as", "not", "and", "or", "else",
    "if", "elif", "while", "do", "switch", "match", "break", "continue", "pass", "goto", "import", "from", "using",
    "package", "typeof", "sizeof", "nameof", "instanceof", "delete", "echo", "print", "then", "of", "where",
    "select", "orderby", "by", "on", "equals", "into", "when", "with", "except", "catch", "try", "finally", "raise",
    "assert", "public", "private", "protected", "internal", "static", "readonly", "final", "abstract", "virtual",
    "override", "sealed", "async", "extern", "volatile", "unsafe", "partial", "export", "pub", "ref", "out",
    "params", "this", "base", "self", "super", "true", "false", "null", "None", "True", "False", "nil",
    "undefined", "global", "nonlocal", "get", "set", "operator", "implicit", "explicit", "fixed", "lock",
    "checked", "unchecked", "stackalloc", "impl", "extends", "implements", "del", "$this", "_",
}
DEFINING_WORDS = {"def", "function", "fn", "func"}
PARAMETER_OPENERS = {"(", ",", "*", "&"}
PARAMETER_ENDS = {",", ")", ":", "="}
DECLARATION_ENDS = {"=", ";", ",", ")", "(", "{", ":", "=>", None}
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


def is_check_neutral(path):
    """Returns True for docs and images outside test folders and for task folders."""
    relative = Path(path).as_posix()
    if relative.startswith(CHECK_NEUTRAL_FOLDERS):
        return True
    parts = relative.lower().split("/")
    if set(parts[:-1]) & (TEST_FOLDERS | FIXTURE_FOLDERS):
        return False
    return os.path.splitext(parts[-1])[1] in CHECK_NEUTRAL_SUFFIXES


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


def get_tree_key(state):
    if state["root_kind"] != "git":
        return get_folder_key(state)
    root = Path(state["root"])
    if state["mode"] == "mr":
        return read_git_text(root, "rev-parse", f"{state['head']}^{{tree}}")
    return get_working_tree_key(root)


def get_check_key(state):
    """Returns the key recorded checks are matched by: the working state without check-neutral files.

    A docs, image or task-file edit keeps the key, so recorded results stay reusable after it.
    """
    if state["mode"] == "mr":
        return get_tree_key(state)
    if state["root_kind"] != "git":
        return get_folder_key(state, skip=is_check_neutral)
    root = Path(state["root"])
    with open_snapshot_index(root) as env:
        listed = run_git(root, "ls-files", "--stage", "-z", env=env).stdout
    digest = hashlib.sha1()
    for record in listed.split(b"\0"):
        if not record:
            continue
        path = record.split(b"\t", 1)[1].decode("utf-8", "surrogateescape")
        if not is_check_neutral(path):
            digest.update(record + b"\0")
    return digest.hexdigest()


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
        "worktree_base": None,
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


def list_judging_areas(review):
    """Returns the recorded areas that judge each group's files: areas minus skipped ones and the test pass."""
    areas = review.get("areas") if isinstance(review.get("areas"), list) else []
    skipped = review.get("areasSkipped") if isinstance(review.get("areasSkipped"), dict) else {}
    return [area for area in areas if area not in skipped and area not in PASS_AREAS]


def list_group_files(group):
    files = group.get("files") if isinstance(group, dict) else None
    return [path for path in files if isinstance(path, str)] if isinstance(files, list) else []


def list_judged_files(group, area):
    judged = group.get("judged") if isinstance(group, dict) else None
    listed = judged.get(area) if isinstance(judged, dict) else None
    return {path for path in listed if isinstance(path, str)} if isinstance(listed, list) else set()


def find_unjudged_files(group, areas):
    """Returns {area: [paths]} of the group's files that the area's "judged" list of the group leaves out."""
    unjudged = {}
    for area in areas:
        judged = list_judged_files(group, area)
        missing = [path for path in list_group_files(group) if path not in judged]
        if missing:
            unjudged[area] = missing
    return unjudged


def get_area_coverage(review):
    """Returns (area, files judged, files in groups) per judging area, over the distinct files of all groups."""
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    files = set()
    judged = {area: set() for area in list_judging_areas(review)}
    for group in groups:
        group_files = set(list_group_files(group))
        files |= group_files
        for area, judged_files in judged.items():
            judged_files |= group_files & list_judged_files(group, area)
    return [(area, len(judged_files), len(files)) for area, judged_files in judged.items()]


def format_area_coverage(area_coverage):
    return "files judged: " + ", ".join(f"{area} {count} of {total}" for area, count, total in area_coverage)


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
    area_coverage = get_area_coverage(review)
    if area_coverage:
        print(format_area_coverage(area_coverage))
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
    base_worktree = state.get("worktree_base")
    if base_worktree:
        print(f"base worktree: {base_worktree['path']}")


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


def load_triage(work, command):
    """Returns review.json as a dict; raises ReviewError when it is missing, invalid or holds no groups."""
    review = load_review(work)
    if isinstance(review, str):
        raise ReviewError(review)
    if not review or not review.get("groups"):
        raise ReviewError(f"record the reading groups in review.json before {command}")
    return review


def read_group(review, number):
    groups = review["groups"] if isinstance(review["groups"], list) else []
    if not 1 <= number <= len(groups) or not isinstance(groups[number - 1], dict):
        raise ReviewError(f"review.json has no group {number}; groups recorded: {len(groups)}")
    return groups[number - 1]


def require_group_judged(work, number):
    review = load_triage(work, f"mark group-{number}")
    if not isinstance(review.get("areas"), list) or not review["areas"]:
        raise ReviewError(f"record \"areas\" in review.json before mark group-{number}")
    unjudged = find_unjudged_files(read_group(review, number), list_judging_areas(review))
    if unjudged:
        problems = []
        for area, paths in unjudged.items():
            list_problem_paths(problems, area, paths)
        raise ReviewError(
            f"group {number} is not judged by every area; list the files each area judged in "
            f"groups[{number - 1}].judged.<area>. Files not judged:\n" + "\n".join(problems)
        )


def run_mark(arguments):
    work = find_work(arguments)
    state = load_state(work)
    group_step = GROUP_STEP.match(arguments.step)
    if arguments.step == "triage":
        require_full_coverage(work, state)
    elif group_step:
        require_group_judged(work, int(group_step.group(1)))
    if arguments.step not in state["steps"]:
        state["steps"].append(arguments.step)
    save_state(work, state)
    print(f"steps done: {', '.join(state['steps'])}")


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
    newer = []
    for name in list_working_files(state):
        path = root / name
        if is_check_neutral(name):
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
    for folder in list_work_folders(work.parent):
        for check in load_state(folder).get("checks", []):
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


def require_git_state(state):
    if state["root_kind"] != "git":
        raise ReviewError("worktrees, patches and history need a git repository")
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


def add_detached_worktree(work, root, commit, prefix):
    path = Path(tempfile.mkdtemp(prefix=prefix))
    run_git_without_hooks(work, root, "worktree", "add", "--quiet", "--detach", str(path), commit)
    return path


def create_worktrees(work, state, root, with_base):
    if with_base and state["base"] is None:
        raise ReviewError("a whole review has no base; run worktree create without --base")
    worktree = state["worktree"]
    if worktree and Path(worktree["path"]).is_dir():
        print(f"worktree: {worktree['path']} (exists)")
    else:
        baseline = state["head"] if state["mode"] == "mr" else create_snapshot_commit(root)
        path = add_detached_worktree(work, root, baseline, "hey-review-my-code-worktree-")
        state["worktree"] = {"path": str(path), "baseline": baseline}
        save_state(work, state)
        print(f"worktree: {path}")
    if not with_base:
        return
    base_worktree = state.get("worktree_base")
    if base_worktree and Path(base_worktree["path"]).is_dir():
        print(f"base worktree: {base_worktree['path']} (exists)")
        return
    path = add_detached_worktree(work, root, state["base"], "hey-review-my-code-base-")
    base_worktree = {"path": str(path), "commit": state["base"]}
    state["worktree_base"] = base_worktree
    try:
        link_into_worktree(root, base_worktree, state["worktree"].get("links", []))
    finally:
        save_state(work, state)
    print(f"base worktree: {path}")


def run_worktree(arguments):
    work = find_work(arguments)
    state = load_state(work)
    root = require_git_state(state)
    worktree = state["worktree"]
    if arguments.base and arguments.action != "create":
        raise ReviewError("--base goes with worktree create only")
    if arguments.action == "create":
        create_worktrees(work, state, root, arguments.base)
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
    remove_worktree(root, worktree)
    state["worktree"] = None
    base_worktree = state.get("worktree_base")
    if base_worktree:
        remove_worktree(root, base_worktree)
        state["worktree_base"] = None
    save_state(work, state)
    print("worktree removed" + (", base worktree removed" if base_worktree else ""))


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


def read_head_text(state, path):
    """Returns the file's text at the reviewed state, or None when it is deleted there or not text."""
    root = Path(state["root"])
    if state["mode"] == "mr":
        result = run_git(root, "show", f"{state['head']}:{path}", check=False)
        if result.returncode:
            return None
        content = result.stdout
    elif (root / path).is_file():
        content = (root / path).read_bytes()
    else:
        return None
    return content.decode("utf-8", "replace") if is_text(content) else None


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
        text = None if name in generated else read_head_text(state, name)
        if text is not None:
            tests[name] = text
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
    review = load_triage(work, "test-map")
    coverage_paths = [str(Path(path).resolve()) for path in arguments.coverage]
    state["test_map"] = build_test_map(state, review, coverage_paths)
    save_state(work, state)
    print_test_map(state["test_map"])


def list_diff_lines(diff, sign):
    """Yields (line number, text) of the added ("+") or deleted ("-") lines of a one-file diff made with -U0.

    Added lines carry their head line number, deleted lines their base line number.
    """
    side = 2 if sign == "+" else 1
    line_number = None
    for line in diff.decode("utf-8", "replace").split("\n"):
        header = HUNK_HEADER.match(line)
        if header:
            line_number = int(header.group(side))
        elif line_number is not None and line.startswith(sign):
            yield line_number, line[1:]
            line_number += 1


def list_listing_paths(work, state, group_number):
    """Returns the source and test text files under review, only those of group n when a number is given."""
    paths = [entry["path"] for entry in state["files"] if entry["class"] in GROUPED_CLASSES and not entry["binary"]]
    if group_number is None:
        return paths
    group_files = list_group_files(read_group(load_triage(work, f"--group {group_number}"), group_number))
    return [path for path in paths if path in group_files]


def find_changed_names(state, sign, paths):
    """Returns {name: ["path:line", ...]} of the identifiers on added ("+") or deleted ("-") lines of the files."""
    root = Path(state["root"])
    names = {}
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        for path in paths:
            diff = read_file_diff(root, state["mode"], state["base"], state["head"], path, env, "-U0")
            for line_number, text in list_diff_lines(diff, sign):
                for match in IDENTIFIER.finditer(text):
                    names.setdefault(match.group(), []).append(f"{path}:{line_number}")
    return names


def run_git_grep(root, *arguments, env=None, input_bytes=None):
    """Returns the output lines of git grep; no match gives no lines, a failure raises ReviewError."""
    result = run_git(root, "grep", *arguments, env=env, check=False, input_bytes=input_bytes)
    if result.returncode > 1:
        raise ReviewError(f"git grep failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout.decode("utf-8", "replace").split("\n")


def find_base_names(state, names):
    """Returns the names that occur as whole words anywhere in the base tree."""
    patterns = "".join(f"{name}\n" for name in names).encode("utf-8")
    return set(run_git_grep(
        Path(state["root"]), "-o", "-h", "-w", "-F", "-I", "-f", "-", state["base"], input_bytes=patterns,
    ))


def get_quote_characters(suffix):
    if suffix == ".rs":
        return '"'
    if suffix in SCRIPT_SUFFIXES or suffix == ".go":
        return "\"'`"
    return "" if suffix in MARKUP_SUFFIXES else "\"'"


def scan_source_lines(path, text):
    """Yields (line number, code, holds a comment) for each line of a source file.

    The code drops every comment and the content of string literals; a Python docstring counts as a comment.
    """
    suffix = os.path.splitext(path)[1].lower()
    markers, blocks = COMMENT_SYNTAX.get(suffix, UNKNOWN_COMMENTS)
    quotes = get_quote_characters(suffix)
    closing, closing_is_comment = None, False
    for number, line in enumerate(text.split("\n"), 1):
        code, holds_comment, position, quote = [], False, 0, None
        while position < len(line):
            if closing:
                holds_comment = holds_comment or closing_is_comment
                end = line.find(closing, position)
                if end < 0:
                    break
                position, closing = end + len(closing), None
                code.append(" ")
                continue
            character = line[position]
            if quote:
                if character == quote:
                    code.append(character)
                    quote = None
                position += 2 if character == "\\" else 1
                continue
            if markers and line.startswith(markers, position):
                holds_comment = True
                break
            block = next((pair for pair in blocks if line.startswith(pair[0], position)), None)
            if suffix == ".py" and line.startswith(TRIPLE_QUOTES, position):
                closing, closing_is_comment = line[position:position + 3], not "".join(code).strip()
                position += 3
            elif block:
                closing, closing_is_comment = block[1], True
                position += len(block[0])
            else:
                if character in quotes:
                    quote = character
                code.append(character)
                position += 1
        yield number, "".join(code), holds_comment


def find_matching_parenthesis(tokens, start, step):
    """Returns the index of the parenthesis that closes (step 1) or opens (step -1) the one at start, else the end."""
    depth = 0
    position = start
    while 0 <= position < len(tokens):
        depth += {"(": step, ")": -step}.get(tokens[position], 0)
        if depth == 0:
            return position
        position += step
    return position


def list_parameter_names(tokens):
    """Returns the parameter names in the parentheses after a defining word or before "=>"."""
    names = []
    for index, token in enumerate(tokens):
        if token in DEFINING_WORDS and "(" in tokens[index:]:
            opening = tokens.index("(", index)
            closing = find_matching_parenthesis(tokens, opening, 1)
        elif token == "=>" and index and tokens[index - 1] == ")":
            closing = index - 1
            opening = find_matching_parenthesis(tokens, closing, -1)
        else:
            continue
        depth = 0
        for position in range(max(opening + 1, 1), min(closing, len(tokens) - 1)):
            name = tokens[position]
            depth += {"(": 1, ")": -1}.get(name, 0)
            is_name = WORD_TOKEN.fullmatch(name) and name not in LANGUAGE_WORDS
            if depth == 0 and is_name and tokens[position - 1] in PARAMETER_OPENERS \
                    and tokens[position + 1] in PARAMETER_ENDS:
                names.append(name)
    return names


def is_declared_at(tokens, index, code):
    """Tells whether the name token at index sits where a declaration puts the name it declares."""
    name = tokens[index]
    before = tokens[index - 1] if index else None
    earlier = tokens[index - 2] if index > 1 else None
    after = tokens[index + 1] if index + 1 < len(tokens) else None
    if before in (None, ";", "{"):
        return after in ("=", ":=") or (before is None and after == ":")
    if after == "=" and (before == "." and earlier in ("self", "this") or before == ">" and earlier == "-"
                         and index > 2 and tokens[index - 3] == "$this"):
        return True
    if before == "as":
        return name.startswith("$")
    if WORD_TOKEN.fullmatch(before) and not before.startswith("$"):
        return before in DECLARING_WORDS or before not in LANGUAGE_WORDS
    if after == "=>":
        return before != "."
    if after not in DECLARATION_ENDS:
        return False
    if before == ">":
        return re.search(r"\w<", code) is not None
    if before == "]":
        return earlier == "["
    return before == "?" and re.search(rf"\w\?\s+{re.escape(name)}\b", code) is not None


def list_declared_names(code):
    """Returns the names a line of code likely declares; the code holds no comments and no string contents."""
    if code.lstrip().startswith("#"):
        return []
    tokens = CODE_TOKEN.findall(code)
    declared = [
        token for index, token in enumerate(tokens)
        if WORD_TOKEN.fullmatch(token) and token not in LANGUAGE_WORDS and is_declared_at(tokens, index, code)
    ]
    return list(dict.fromkeys(declared + list_parameter_names(tokens)))


def find_declared_names(state, paths):
    """Returns {name: ["path:line", ...]} of the declarations in the files at the reviewed state."""
    names = {}
    for path in paths:
        text = read_head_text(state, path)
        for number, code, _holds_comment in scan_source_lines(path, text or ""):
            for name in list_declared_names(code):
                names.setdefault(name, []).append(f"{path}:{number}")
    return names


def run_new_names(arguments):
    work = find_work(arguments)
    state = load_state(work)
    paths = list_listing_paths(work, state, arguments.group)
    if state["mode"] == "whole":
        declared = find_declared_names(state, paths)
        print(f"declared names: {len(declared)} in {len(paths)} files")
        for name, places in declared.items():
            print(f"  {name}  {format_places(places)}")
        return
    names = find_changed_names(state, "+", paths)
    known = find_base_names(state, names) if names else set()
    new_names = {name: places for name, places in names.items() if name not in known}
    print(f"new names: {len(new_names)} of {len(names)} names on added lines")
    for name, places in new_names.items():
        print(f"  {name}  {format_places(places)}")


def find_comment_lines(state, paths):
    """Returns (path, line number, line text) of each comment line; outside a whole review only on added lines."""
    root = Path(state["root"])
    found = []
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        for path in paths:
            text = read_head_text(state, path) or ""
            added = None
            if state["mode"] != "whole":
                diff = read_file_diff(root, state["mode"], state["base"], state["head"], path, env, "-U0")
                added = {number for number, _line in list_diff_lines(diff, "+")}
            lines = text.split("\n")
            for number, _code, holds_comment in scan_source_lines(path, text):
                if holds_comment and (added is None or number in added):
                    found.append((path, number, lines[number - 1].strip()))
    return found


def run_comments(arguments):
    work = find_work(arguments)
    state = load_state(work)
    paths = list_listing_paths(work, state, arguments.group)
    found = find_comment_lines(state, paths)
    scope = "" if state["mode"] == "whole" else " on added lines"
    print(f"comment lines{scope}: {len(found)} in {len({path for path, *_rest in found})} of {len(paths)} files")
    for path, number, text in found:
        print(f"  {path}:{number}  {text}")


def format_places(places):
    more = f" (+{len(places) - 1} more)" if len(places) > 1 else ""
    return places[0] + more


def find_head_name_places(state, names):
    """Returns {name: ["path:line", ...]} of the whole-word occurrences of the names in the reviewed head."""
    root = Path(state["root"])
    patterns = "".join(f"{name}\n" for name in names).encode("utf-8")
    arguments = ["-o", "-n", "--null", "-w", "-F", "-I", "-f", "-"]
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        if state["mode"] == "diff":
            lines = run_git_grep(root, *arguments, "--cached", env=env, input_bytes=patterns)
        else:
            lines = run_git_grep(root, *arguments, state["head"], input_bytes=patterns)
    places = {}
    for line in lines:
        parts = line.split("\0", 2)
        if len(parts) == 3:
            path = parts[0].removeprefix(f"{state['head']}:")
            places.setdefault(parts[2], []).append(f"{path}:{parts[1]}")
    return places


def run_removed_names(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if state["mode"] == "whole":
        raise ReviewError("a whole review has no base; no name is removed")
    names = find_changed_names(state, "-", list_listing_paths(work, state, None))
    head_places = find_head_name_places(state, names) if names else {}
    removed = {}
    for name, places in names.items():
        classes = {}
        for place in head_places.get(name, []):
            path = place.rsplit(":", 1)[0]
            classes.setdefault(classify_file(path, False, set()), []).append(place)
        if not classes.keys() & GROUPED_CLASSES:
            removed[name] = (places, classes.get("docs", []) + classes.get("data", []))
    print(f"removed names: {len(removed)} of {len(names)} names on deleted lines")
    for name, (places, references) in removed.items():
        still_named = f"  still in docs or data: {format_places(references)}" if references else ""
        print(f"  {name}  {format_places(places)}{still_named}")


def get_folder(path):
    return posixpath.dirname(path) or "."


def mark_external(name):
    return f"{name} (external)"


def is_external(module):
    return module.endswith(" (external)")


def is_path_suffix(path, tail):
    return path == tail or path.endswith("/" + tail)


def group_by_lowercase_name(paths):
    groups = {}
    for path in sorted(paths):
        groups.setdefault(posixpath.basename(path).lower(), []).append(path)
    return groups


class DependencyLayout:
    """Files, folders and declared namespaces of one tree, used to map a dependency target to its module folder."""

    def __init__(self, paths, declarations):
        self.files = set(paths)
        self.folders = {"."}
        for path in self.files:
            folder = get_folder(path)
            while folder not in self.folders:
                self.folders.add(folder)
                folder = get_folder(folder)
        self.files_by_name = group_by_lowercase_name(self.files)
        self.folders_by_name = group_by_lowercase_name(self.folders - {"."})
        self.namespace_folders = {}
        self.go_modules = {}
        for (kind, name, folder), _count in collections.Counter(sorted(declarations)).most_common():
            owners = self.go_modules if kind == "go" else self.namespace_folders
            owners.setdefault(name, folder)

    def find_exact(self, path):
        path = posixpath.normpath(path)
        if path == ".." or path.startswith("../"):
            return None
        for extension in RESOLVED_EXTENSIONS:
            if path + extension in self.files:
                return get_folder(path + extension)
        return path if path in self.folders else None

    def find_by_suffix(self, path):
        tail = posixpath.normpath(re.sub(r"^(\.\.?/)+", "", path)).lower()
        name = posixpath.basename(tail)
        for extension in RESOLVED_EXTENSIONS:
            for candidate in self.files_by_name.get(name + extension, []):
                if is_path_suffix(candidate.lower(), tail + extension):
                    return get_folder(candidate)
        for candidate in self.folders_by_name.get(name, []):
            if is_path_suffix(candidate.lower(), tail):
                return candidate
        return None

    def find_nearest_folder(self, path):
        path = posixpath.normpath(path)
        while path not in self.folders:
            path = get_folder(path)
        return path


def find_longest_prefix(segments, find):
    """Returns the module of the longest leading run of segments that find resolves, or None."""
    for count in range(len(segments), 0, -1):
        module = find("/".join(segments[:count]))
        if module:
            return module
    return None


def find_crate_source(layout, folder):
    crate = folder
    while crate != "." and posixpath.join(crate, "Cargo.toml") not in layout.files:
        crate = get_folder(crate)
    source = posixpath.normpath(posixpath.join(crate, "src"))
    return source if source in layout.folders else crate


def resolve_rust_target(layout, target, source_path):
    segments = [segment for segment in target.split("::") if segment]
    folder = get_folder(source_path)
    if segments[0] == "crate":
        start = find_crate_source(layout, folder)
    elif segments[0] in ("self", "super"):
        stem = posixpath.splitext(posixpath.basename(source_path))[0]
        own = folder if stem in ("mod", "lib", "main") else posixpath.join(folder, stem)
        start = own if segments[0] == "self" else get_folder(own)
    else:
        return mark_external(segments[0])
    module = find_longest_prefix(segments[1:], lambda part: layout.find_exact(posixpath.join(start, part)))
    return module or layout.find_nearest_folder(start)


def resolve_python_target(layout, target, source_path):
    rest = target.lstrip(".")
    dots = len(target) - len(rest)
    segments = [segment for segment in rest.split(".") if segment]
    if not dots:
        found = find_longest_prefix(segments, lambda part: layout.find_exact(part) or layout.find_by_suffix(part))
        return found or mark_external(segments[0])
    start = get_folder(source_path)
    for _level in range(dots - 1):
        start = get_folder(start)
    module = find_longest_prefix(segments, lambda part: layout.find_exact(posixpath.join(start, part)))
    return module or start


def resolve_go_target(layout, target):
    for module_path, folder in sorted(layout.go_modules.items(), key=lambda item: -len(item[0])):
        if target == module_path or target.startswith(module_path + "/"):
            return posixpath.normpath(posixpath.join(folder, target[len(module_path):].lstrip("/")))
    return mark_external(target)


def resolve_dependency(layout, rule, target, source_path):
    """Returns the module of a dependency target: a folder of the tree, or "<name> (external)"."""
    folder = get_folder(source_path)
    if rule.kind == "namespace":
        segments = [segment for segment in target.split(rule.option) if segment]
        for count in range(len(segments), 0, -1):
            module = layout.namespace_folders.get(".".join(segments[:count]))
            if module:
                return module
        return mark_external(rule.option.join(segments))
    if rule.kind == "path":
        target = target.lstrip("/")
        found = layout.find_exact(posixpath.join(folder, target)) or layout.find_exact(target)
        return found or layout.find_by_suffix(target) or mark_external(target)
    if rule.kind == "loader":
        prefix, suffix = rule.option
        return layout.find_by_suffix(prefix + target + suffix) or mark_external(target)
    if rule.kind == "script":
        if target.startswith("."):
            return layout.find_exact(posixpath.join(folder, target)) or mark_external(target)
        parts = target.split("/")
        return mark_external("/".join(parts[:2]) if target.startswith("@") else parts[0])
    if rule.kind == "python":
        return resolve_python_target(layout, target, source_path)
    if rule.kind == "go":
        return resolve_go_target(layout, target)
    return resolve_rust_target(layout, target, source_path)


def has_dependency_rules(path):
    name = posixpath.basename(path)
    return any(name.endswith(rule.suffixes) for rule in DEPENDENCY_RULES + DECLARATION_RULES)


def read_declarations(path, text):
    name = posixpath.basename(path)
    for rule in DECLARATION_RULES:
        match = rule.pattern.match(text) if name.endswith(rule.suffixes) else None
        if not match:
            continue
        if rule.separator is None:
            yield "go", match.group(1), get_folder(path)
        else:
            yield "namespace", match.group(1).replace(rule.separator, ".").strip("."), get_folder(path)


def read_dependency_targets(path, text):
    name = posixpath.basename(path)
    for rule in DEPENDENCY_RULES:
        if not name.endswith(rule.suffixes):
            continue
        for match in rule.pattern.finditer(text):
            for target in match.group(1).split(","):
                if target.strip():
                    yield rule, target.strip()


def build_dependency_layout(paths, lines):
    declarations = [found for path, _number, text in lines for found in read_declarations(path, text)]
    return DependencyLayout(paths, declarations)


def collect_dependency_edges(layout, lines):
    """Returns {(source module, target module): ["path:line", ...]} and the count of lines inside one module."""
    edges = {}
    inside = 0
    for path, line_number, text in lines:
        source = get_folder(path)
        for rule, target in read_dependency_targets(path, text):
            module = resolve_dependency(layout, rule, target, path)
            if module == source:
                inside += 1
            else:
                edges.setdefault((source, module), []).append(f"{path}:{line_number}")
    return edges, inside


def count_dependency_edges(edges):
    return collections.Counter({edge: len(places) for edge, places in edges.items()})


def read_base_dependency_lines(root, commit):
    """Returns every file path of the commit tree and the (path, line, text) lines that may hold a dependency."""
    listing = run_git(root, "ls-tree", "-r", "-z", "--name-only", commit).stdout.decode("utf-8", "replace")
    suffixes = sorted({suffix for rule in DEPENDENCY_RULES + DECLARATION_RULES for suffix in rule.suffixes})
    found = run_git_grep(
        root, "-I", "-n", "--null", "-E", "-e", DEPENDENCY_LINE_FILTER, commit, "--",
        *(f"*{suffix}" for suffix in suffixes),
    )
    lines = []
    for line in found:
        parts = line.split("\0", 2)
        if len(parts) == 3:
            lines.append((parts[0].removeprefix(f"{commit}:"), int(parts[1]), parts[2]))
    return [path for path in listing.split("\0") if path], lines


def read_changed_dependency_lines(state, paths):
    """Returns the added and the deleted (path, line, text) lines of the given changed files."""
    root = Path(state["root"])
    added, deleted = [], []
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        for path in paths:
            diff = read_file_diff(root, state["mode"], state["base"], state["head"], path, env, "-U0")
            added.extend((path, number, text) for number, text in list_diff_lines(diff, "+"))
            deleted.extend((path, number, text) for number, text in list_diff_lines(diff, "-"))
    return added, deleted


def read_whole_dependency_lines(root, entries):
    lines = []
    for entry in entries:
        if entry["binary"] or not has_dependency_rules(entry["path"]):
            continue
        text = (root / entry["path"]).read_text(encoding="utf-8", errors="replace")
        lines.extend((entry["path"], number, line) for number, line in enumerate(text.split("\n"), 1))
    return lines


def compute_instability(counts):
    """Returns {module: outgoing / (incoming + outgoing)} over the distinct module edges inside the tree."""
    outgoing = collections.defaultdict(set)
    incoming = collections.defaultdict(set)
    for (source, target), count in counts.items():
        if count > 0 and not is_external(target):
            outgoing[source].add(target)
            incoming[target].add(source)
    modules = set(outgoing) | set(incoming)
    return {module: len(outgoing[module]) / (len(incoming[module]) + len(outgoing[module])) for module in modules}


def find_module_path(following, start, goal):
    """Returns the modules of a shortest path from start to goal, both included, or None."""
    previous = {start: None}
    queue = collections.deque([start])
    while queue:
        module = queue.popleft()
        if module == goal:
            path = []
            while module is not None:
                path.append(module)
                module = previous[module]
            return path[::-1]
        for target in sorted(following.get(module, ())):
            if target not in previous:
                previous[target] = module
                queue.append(target)
    return None


def find_module_cycles(edges, base_counts, head_counts):
    """Returns the cycles through the listed edges that the base did not have, each as a closed module list."""
    following = collections.defaultdict(set)
    for (source, target), count in head_counts.items():
        if count > 0 and not is_external(target):
            following[source].add(target)
    cycles = {}
    for source, target in edges:
        if is_external(target) or base_counts[(source, target)]:
            continue
        path = find_module_path(following, target, source)
        if path:
            cycles.setdefault(frozenset(path), [source, *path])
    return list(cycles.values())


def print_dependency_edges(edges, counts, instability, label):
    def format_instability(module):
        value = instability.get(module)
        return "-" if value is None else f"{value:.2f}"

    for (source, target), places in edges.items():
        text = f"{label}: {counts[(source, target)]} forward"
        if not is_external(target):
            text += (f", {counts[(target, source)]} back; "
                     f"I {format_instability(source)} -> {format_instability(target)}")
        print(f"  {source} -> {target}  {text}  {format_places(places)}")


DependencyScan = collections.namedtuple("DependencyScan", "edges inside counts base_counts head_counts")


def scan_whole_dependencies(root, state, grouped_paths):
    """Lists the dependency lines of the grouped files, counted against every file of the review."""
    lines = read_whole_dependency_lines(root, state["files"])
    layout = build_dependency_layout([entry["path"] for entry in state["files"]], lines)
    counts = count_dependency_edges(collect_dependency_edges(layout, lines)[0])
    edges, inside = collect_dependency_edges(layout, [line for line in lines if line[0] in grouped_paths])
    return DependencyScan(edges, inside, counts, collections.Counter(), counts)


def scan_new_dependencies(root, state, grouped_paths):
    """Lists the dependency lines the change adds to the grouped files, counted against the base tree."""
    base_paths, base_lines = read_base_dependency_lines(root, state["base"])
    added, deleted = read_changed_dependency_lines(state, grouped_paths)
    changed_paths = [entry["path"] for entry in state["files"]]
    layout = build_dependency_layout(base_paths + changed_paths, base_lines + added)
    base_counts = count_dependency_edges(collect_dependency_edges(layout, base_lines)[0])
    edges, inside = collect_dependency_edges(layout, added)
    deleted_counts = count_dependency_edges(collect_dependency_edges(layout, deleted)[0])
    head_counts = base_counts + count_dependency_edges(edges) - deleted_counts
    return DependencyScan(edges, inside, base_counts, base_counts, head_counts)


def run_new_imports(arguments):
    state = load_state(find_work(arguments))
    root = Path(state["root"])
    grouped_paths = [
        entry["path"] for entry in state["files"] if entry["class"] in GROUPED_CLASSES and not entry["binary"]
    ]
    is_whole = state["mode"] == "whole"
    if is_whole:
        scan = scan_whole_dependencies(root, state, set(grouped_paths))
    else:
        scan = scan_new_dependencies(root, state, grouped_paths)
    scope = "" if is_whole else "new "
    dependency_count = scan.inside + sum(len(places) for places in scan.edges.values())
    print(f"{scope}dependencies: {dependency_count} ({scan.inside} inside one module, not listed), "
          f"in {len(scan.edges)} module edges")
    print_dependency_edges(scan.edges, scan.counts, compute_instability(scan.counts), "lines" if is_whole else "base")
    cycles = find_module_cycles(scan.edges, scan.base_counts, scan.head_counts)
    print(f"{scope}module cycles: {len(cycles)}")
    for cycle in cycles:
        print("  " + " -> ".join(cycle))


def read_commit_file_lists(root, commit, since):
    """Returns the changed paths of each non-merge commit reachable from commit since the given date."""
    output = run_git(
        root, "log", "-z", "--no-merges", "--no-renames", "--name-only", "--format=%x01", f"--since={since}",
        commit,
    ).stdout.decode("utf-8", "replace")
    commits = []
    for token in output.split("\0"):
        token = token.strip("\n")
        if token == "\x01":
            commits.append([])
        elif token and commits:
            commits[-1].append(token)
    return commits


def find_co_change_partners(commits, targets, existing_paths):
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
            if count < CO_CHANGE_MIN_SHARED:
                break
            degree = count * 200 / (revisions[target] + revisions[partner])
            if degree >= CO_CHANGE_MIN_DEGREE and partner in existing_paths:
                partners.append((target, partner, count, degree))
    return partners


def run_co_change(arguments):
    state = load_state(find_work(arguments))
    root = require_git_state(state)
    commit = state["base"] or state["head"]
    if commit is None:
        raise ReviewError("co-change needs a commit history")
    is_whole = state["mode"] == "whole"
    if is_whole:
        targets = [entry["path"] for entry in state["files"] if entry["class"] in GROUPED_CLASSES]
    else:
        targets = [entry["path"] for entry in state["files"]]
    commits = read_commit_file_lists(root, commit, arguments.since)
    listing = run_git(root, "ls-tree", "-r", "-z", "--name-only", commit).stdout.decode("utf-8", "replace")
    partners = find_co_change_partners(commits, targets, set(listing.split("\0")))
    used = sum(1 for files in commits if len(files) <= CO_CHANGE_MAX_FILES)
    with_partners = len({target for target, _partner, _count, _degree in partners})
    print(f"co-change partners: {len(partners)} for {with_partners} of {len(targets)} files; "
          f"{used} of {len(commits)} commits since {arguments.since} used")
    changed = {entry["path"] for entry in state["files"]}
    for target, partner, count, degree in partners:
        mark = "" if is_whole else ("  touched" if partner in changed else "  untouched")
        print(f"  {target} -> {partner}  shared {count}, degree {degree:.0f} %{mark}")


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

    worktree = commands.add_parser("worktree", help="manage the snapshot worktree and the base worktree")
    worktree.add_argument("action", choices=["create", "reset", "link", "remove"])
    worktree.add_argument("paths", nargs="*", help="link: repo-relative paths to symlink from the user's repo")
    worktree.add_argument(
        "--base", action="store_true",
        help="create: also a worktree at the base commit, for checks on both sides; remove clears both",
    )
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

    new_names = commands.add_parser(
        "new-names", help="list identifiers on added lines that the base tree does not contain; "
        "in a whole review, the names the files declare",
    )
    new_names.add_argument("--group", type=int, help="only the files of reading group N")
    new_names.set_defaults(handler=run_new_names)
    comments = commands.add_parser(
        "comments", help="list comment lines: on added lines, or every one in a whole review",
    )
    comments.add_argument("--group", type=int, help="only the files of reading group N")
    comments.set_defaults(handler=run_comments)
    commands.add_parser(
        "new-imports", help="list dependency lines the change adds, with module edge counts and new cycles",
    ).set_defaults(handler=run_new_imports)
    commands.add_parser(
        "removed-names", help="list identifiers on deleted lines that the head code no longer contains",
    ).set_defaults(handler=run_removed_names)
    co_change = commands.add_parser(
        "co-change", help="list files that changed together with each changed file in the history",
    )
    co_change.add_argument("--since", default="2 years ago", help="history window (default: 2 years ago)")
    co_change.set_defaults(handler=run_co_change)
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
