"""What a review covers: its base and files, their reading units and sizes."""
import collections
import contextlib
import json
import os
import re
import shutil
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import (
    CONVERTED_EVIDENCE, CONVERTED_SUFFIXES, DATA_SUFFIXES, LENS_NAMES, NO_CONVERTER_EVIDENCE, find_converter,
)
from review_tool.git import (
    BASE_CANDIDATES, LARGEST_COUNTED_FILE, LARGE_FILE_NOTE, UTF16_MARKS, create_snapshot_commit, decode_source,
    describe_missing_base, find_default_base, find_merge_base, get_current_branch, is_binary_content,
    list_changed_files, open_snapshot_index, read_file_diff, read_git_text, read_line_diff, resolve_commit, run_git,
    to_relative_paths, walk_folder_files,
)
from review_tool.processes import run_child

# Control characters and the lone surrogates that stand for bytes that are not UTF-8.
PATH_CHARACTERS_TO_ESCAPE = re.compile("[\x00-\x1f\x7f\udc80-\udcff]")
C_ESCAPES = {"\a": "\\a", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\v": "\\v", "\f": "\\f", "\r": "\\r",
             '"': '\\"', "\\": "\\\\"}
BYTES_PER_TOKEN = 4

# No measured source; a code group of this size fits one session by the group context model of sessions.py.
SESSION_READ_TOKENS = 80_000
TABLE_SUFFIXES = {".csv", ".tsv"}
DATA_CONTEXT_LINES = 10
NEW_SIDE_HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s")

# Per heading format, the line that opens or closes a block whose lines are never headings: a Markdown code fence,
# an AsciiDoc listing or literal block.
BLOCK_DELIMITERS = {".md": re.compile(r"^ {0,3}(`{3,}|~{3,})"), ".adoc": re.compile(r"^(-{4,}|\.{4,})\s*$")}


def describe_conversion(entry, file_class):
    """Sets how an office or PDF file whose FileClass comes from its conversion is read: its converter command, or
    a note naming what to install. Files the tests own and generated files are never read, so they get neither."""
    suffix = os.path.splitext(entry["path"].lower())[1]
    if suffix not in CONVERTED_SUFFIXES or file_class.evidence not in (CONVERTED_EVIDENCE, NO_CONVERTER_EVIDENCE):
        return
    converter = find_converter(suffix)
    if converter:
        entry["converter"] = converter
    elif not entry.get("note"):
        entry["note"] = f"no converter; install {' or '.join(CONVERTED_SUFFIXES[suffix][1])} to read it"


def count_file_lines(file_path):
    """Returns (line count, binary); large files count as binary without being read."""
    if file_path.stat().st_size > LARGEST_COUNTED_FILE:
        return None, True
    content = file_path.read_bytes()
    if is_binary_content(content):
        return None, True
    if content.startswith(UTF16_MARKS):
        content = decode_source(content).encode("utf-8")
    lines = content.count(b"\n")
    if content and not content.endswith(b"\n"):
        lines += 1
    return lines, False


def list_whole_files(base_folder, relative_paths):
    files = []
    for relative in relative_paths:
        file_path = base_folder / relative
        if file_path.is_symlink():
            files.append({"path": relative, "added": None, "deleted": None, "binary": True, "kind": "link"})
            continue
        lines, binary = count_file_lines(file_path)
        entry = {"path": relative, "added": lines, "deleted": 0 if lines is not None else None, "binary": binary}
        if file_path.stat().st_size > LARGEST_COUNTED_FILE:
            entry["note"] = LARGE_FILE_NOTE
        files.append(entry)
    return files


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
        result = run_child(command, cwd=root)
        if result.returncode != 0:
            continue
        with contextlib.suppress(ValueError):
            branch = json.loads(result.stdout).get(key)
            if branch:
                return branch
    return None


def require_no_unmerged_files(root):
    """Stops while a merge or rebase has conflicts: their markers would be read as code."""
    listed = run_git(root, "ls-files", "--unmerged", "-z").stdout.decode("utf-8", "surrogateescape")
    paths = sorted({record.split("\t", 1)[1] for record in listed.split("\0") if record})
    if paths:
        raise ReviewError(f"unmerged files: {', '.join(map(format_path, paths))}; finish the merge or rebase first")


def describe_changes(root, arguments):
    """Returns mode, base ref, base commit, head commit and changed files of the target."""
    pathspec = [f":(literal){path}" for path in to_relative_paths(root, arguments.path)]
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
            base_ref, base, _tried = find_default_base(root, head, None)
        if base is None:
            raise ReviewError("no base found for the merge request; pass --base")
        return "mr", base_ref, base, head, list_changed_files(root, "mr", base, head, pathspec)

    require_no_unmerged_files(root)
    since = arguments.since
    if arguments.whole or (arguments.path and not (arguments.base or since)) or head is None:
        listed = run_git(
            root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *pathspec,
        ).stdout.decode("utf-8", "surrogateescape").split("\0")
        existing = sorted({path for path in listed if path and (root / path).is_file()})
        return "whole", None, None, head, list_whole_files(root, existing)

    if since:
        base_ref, base = since, resolve_exact_base(root, since)
    elif arguments.base:
        base_commit = resolve_commit(root, arguments.base)
        if base_commit is None:
            raise ReviewError(f"unknown base ref: {arguments.base}")
        base_ref, base = arguments.base, find_merge_base(root, head, base_commit)
        if base is None:
            raise ReviewError(describe_missing_base(root, f"no merge base with {arguments.base}"))
    else:
        base_ref, base, tried = find_default_base(root, head, get_current_branch(root))
        if base is None:
            problem = f"no merge base with {', '.join(tried)}" if tried else (
                f"no base branch found among {', '.join(BASE_CANDIDATES)}"
            )
            raise ReviewError(describe_missing_base(root, problem))
    with open_snapshot_index(root) as env:
        files = list_changed_files(root, "diff", base, head, pathspec, env)
    return "diff", base_ref, base, head, files


def resolve_exact_base(root, treeish):
    """Returns the commit to review from: the commit itself, or for a tree a snapshot commit on HEAD holding it.

    The base worktree and the co-change history need a commit, so a tree such as a recorded tree key is wrapped.
    """
    commit = resolve_commit(root, treeish)
    if commit:
        return commit
    tree = run_git(root, "rev-parse", "--verify", "--quiet", f"{treeish}^{{tree}}", check=False)
    if tree.returncode != 0:
        raise ReviewError(f"unknown commit or tree for --since: {treeish}")
    return create_snapshot_commit(root, tree.stdout.decode().strip())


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


def get_rename_sources(state):
    """Returns {path: old path} of the renamed files under review."""
    return {entry["path"]: entry["renamed_from"] for entry in state["files"] if entry.get("renamed_from")}


def add_reading_sizes(root, mode, base, head, files):
    """Sets each read text file's size in tokens. A whole review reads whole files. In a change, a code-lens file
    reads its diff with whole changed functions; a work-lens file and a data file in a test folder read their diff
    and, in the file as it is now, the line ranges in their "units": the section around each changed prose line,
    the record and ten lines around each changed data line, the header row and changed rows of a table. Images and
    converted files get no size."""
    for entry in files:
        entry["tokens"] = None
    readable = [
        entry for entry in files
        if entry["lens"] and entry["class"] != "image" and not entry["binary"] and not entry.get("converter")
    ]
    if mode == "whole":
        for entry in readable:
            entry["tokens"] = estimate_tokens((root / entry["path"]).stat().st_size)
        return
    index = open_snapshot_index(root) if mode == "diff" else contextlib.nullcontext()
    with index as env:
        for entry in readable:
            renamed_from = entry.get("renamed_from")
            if entry["lens"] == "code" and not is_test_data(entry):
                diff = read_file_diff(root, mode, base, head, entry["path"], env, renamed_from=renamed_from)
                entry["tokens"] = estimate_tokens(len(diff))
            else:
                add_reading_units(root, mode, base, head, entry, env)


def is_test_data(entry):
    """Returns True for a data file in a test folder, such as a JSON fixture. Data has no functions, so its
    function-context diff can span the whole file; its changed records are read instead."""
    return entry["class"] == "test" and os.path.splitext(entry["path"].lower())[1] in DATA_SUFFIXES


def add_reading_units(root, mode, base, head, entry, env):
    """Sets a changed text file's reading units and its size: the units plus the deleted lines of the diff, whose
    added lines are inside the units. Without units, the diff."""
    patch = read_line_diff(root, mode, base, head, entry["path"], env, entry.get("renamed_from"))
    changed = list_changed_lines(patch)
    lines = read_reviewed_lines(root, mode, head, entry["path"], env) if changed else None
    if not lines:
        entry["tokens"] = estimate_tokens(len(patch))
        return
    units = find_reading_units(entry, lines, changed)
    entry["units"] = units
    unit_bytes = sum(len("\n".join(lines[first - 1:last]).encode("utf-8")) for first, last in units)
    entry["tokens"] = estimate_tokens(unit_bytes + count_deleted_bytes(patch))


def count_deleted_bytes(patch):
    """Returns the bytes of the deleted lines of a one-file patch, each with its "-" mark."""
    deleted = 0
    in_hunks = False
    for line in patch.split(b"\n"):
        if line.startswith(b"@@"):
            in_hunks = True
        elif in_hunks and line.startswith(b"-"):
            deleted += len(line)
    return deleted


def read_reviewed_bytes(root, mode, head, path, env=None):
    """Returns the file's bytes at the reviewed state: the head blob in a merge-request review, else the working
    tree file; None when the change deletes it."""
    if mode == "mr":
        result = run_git(root, "cat-file", "blob", f"{head}:{path}", env=env, check=False)
        return result.stdout if result.returncode == 0 else None
    if (root / path).is_file():
        return (root / path).read_bytes()
    return None


def is_text(content):
    return len(content) <= LARGEST_COUNTED_FILE and not is_binary_content(content)


def read_head_text(state, path):
    """Returns the file's text at the reviewed state, or None when it is deleted there or not text."""
    content = read_reviewed_bytes(Path(state["root"]), state["mode"], state["head"], path)
    return decode_source(content) if content is not None and is_text(content) else None


def read_reviewed_lines(root, mode, head, path, env):
    """Returns the lines of the file at the reviewed state, None when the change deletes it."""
    content = read_reviewed_bytes(root, mode, head, path, env)
    if content is None:
        return None
    lines = decode_source(content).split("\n")
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    return lines


def list_changed_lines(patch):
    """Returns the line numbers on the new side of a -U0 patch; a pure deletion gives the line after which it
    happened, so the unit around it is still read."""
    changed = set()
    for match in NEW_SIDE_HUNK.finditer(patch):
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        changed.update(range(start, start + count) if count else [max(start, 1)])
    return sorted(changed)


def find_reading_units(entry, lines, changed):
    """Returns the merged 1-based line ranges to read for the changed lines of one prose or data file."""
    suffix = os.path.splitext(entry["path"].lower())[1]
    last_index = len(lines) - 1
    sections = list_sections(lines, suffix) if entry["class"] == "prose" else None
    known_records = {}
    ranges = []
    for line_number in changed:
        index = min(line_number, last_index + 1) - 1
        if sections is not None:
            ranges.append(sections[index])
        elif suffix in TABLE_SUFFIXES:
            ranges += [(0, 0), (index, index)]
        else:
            first, last = find_record(lines, index, known_records)
            ranges.append((min(first, max(index - DATA_CONTEXT_LINES, 0)),
                           max(last, min(index + DATA_CONTEXT_LINES, last_index))))
    return merge_ranges([(first + 1, last + 1) for first, last in ranges])


def get_heading_level(line, suffix):
    """Returns the heading level of a Markdown or AsciiDoc heading line, else None."""
    if suffix == ".adoc":
        match = re.match(r"^(=+)\s", line)
    elif suffix == ".md":
        match = MARKDOWN_HEADING.match(line)
    else:
        return None
    return len(match.group(1)) if match else None


def list_heading_levels(lines, suffix):
    """Returns the heading level of each line, None for a line that is no heading; a line inside a Markdown code
    fence or an AsciiDoc listing or literal block is no heading, so a shell comment there does not end a section."""
    block_delimiter = BLOCK_DELIMITERS[suffix]
    levels = []
    open_block = None
    for line in lines:
        delimiter = block_delimiter.match(line)
        if open_block:
            if delimiter and delimiter.group(1)[0] == open_block[0] and len(delimiter.group(1)) >= len(open_block):
                open_block = None
            levels.append(None)
        elif delimiter:
            open_block = delimiter.group(1)
            levels.append(None)
        else:
            levels.append(get_heading_level(line, suffix))
    return levels


def list_sections(lines, suffix):
    """Returns, per line, the 0-based first and last line of the section around it: from the nearest heading above
    to the line before the next heading; in a file without a heading format, the paragraph between blank lines (a
    blank line joins the paragraphs on both sides). One pass each way, so many changed lines stay linear."""
    if suffix in BLOCK_DELIMITERS:
        levels = list_heading_levels(lines, suffix)
        starts_section = [level is not None for level in levels]
    else:
        # A line starts its own range unless the line above is part of the same paragraph.
        starts_section = [index == 0 or not lines[index - 1].strip() for index in range(len(lines))]
    firsts = []
    for index in range(len(lines)):
        firsts.append(index if index == 0 or starts_section[index] else firsts[index - 1])
    lasts = [0] * len(lines)
    for index in reversed(range(len(lines))):
        if suffix in BLOCK_DELIMITERS:
            ends_section = index + 1 == len(lines) or starts_section[index + 1]
        else:
            ends_section = index + 1 == len(lines) or not lines[index + 1].strip()
        lasts[index] = index if ends_section else lasts[index + 1]
    return list(zip(firsts, lasts))


def get_indent(line):
    return len(line) - len(line.lstrip())


def find_record(lines, index, known):
    """Returns the 0-based first and last line of the innermost indented block around a line: its opening line
    with less indentation, the block, and a closing bracket line at the opener's indentation (JSON). A line at
    the top level, or directly inside the bracket that opens the whole document, is its own record. A YAML list
    item line opens its own record: the item and the lines indented deeper. `known` is a dict kept across the calls
    for one file ({} at first), so many changed lines stay linear."""
    openers = known.setdefault("openers", {})
    block_ends = known.setdefault("block_ends", {})
    indent = get_indent(lines[index])
    item_text = lines[index].lstrip()
    if item_text == "-" or item_text.startswith("- "):
        # Unity YAML writes list items at their key's indentation, so walking up from one would take the whole
        # document as its record.
        return index, find_block_end(lines, index, indent, block_ends)
    first = index
    while first > 0 and (not lines[first].strip() or get_indent(lines[first]) >= indent):
        # Every line between a non-blank line and its opener is blank or indented at least as deep as that line,
        # so the walk jumps over them.
        is_jump = lines[first].strip() and openers.get(first, first) < first
        first = openers[first] if is_jump else first - 1
    if lines[index].strip():
        openers[index] = first
    opener_indent = get_indent(lines[first])
    opens_document = first == 0 and lines[first].strip() in ("{", "[")
    if opener_indent >= indent or opens_document:
        return index, index
    return first, find_block_end(lines, first, opener_indent, block_ends)


def find_block_end(lines, first, opener_indent, block_ends):
    """Returns the 0-based last line of the block that line `first` opens: the following blank lines and lines
    indented deeper than `opener_indent`, plus a closing bracket line at that indentation (JSON). `block_ends`
    caches the result per opener for one file."""
    if first not in block_ends:
        last = first
        while last + 1 < len(lines) and (not lines[last + 1].strip() or get_indent(lines[last + 1]) > opener_indent):
            last += 1
        if last + 1 < len(lines) and lines[last + 1].strip()[:1] in ("}", "]"):
            last += 1
        block_ends[first] = last
    return block_ends[first]


def merge_ranges(ranges):
    merged = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return merged


def format_units(units):
    return ", ".join(f"{first}-{last}" if last > first else str(first) for first, last in units)


def format_path(path):
    """Returns the path for one listing line: unchanged, or quoted in git's C style when it holds control
    characters or bytes that are not UTF-8 (decoded as lone surrogates)."""
    if not PATH_CHARACTERS_TO_ESCAPE.search(path):
        return path
    parts = []
    for character in path:
        if character in C_ESCAPES:
            parts.append(C_ESCAPES[character])
        elif "\udc80" <= character <= "\udcff":
            parts.append(f"\\{ord(character) - 0xdc00:03o}")
        elif PATH_CHARACTERS_TO_ESCAPE.match(character):
            parts.append(f"\\{ord(character):03o}")
        else:
            parts.append(character)
    return '"' + "".join(parts) + '"'


def format_place(path, line_number):
    return f"{format_path(path)}:{line_number}"


def format_places(places):
    more = f" (+{len(places) - 1} more)" if len(places) > 1 else ""
    return places[0] + more


def format_count(value):
    return "-" if value is None else str(value)


def format_tokens(value):
    return "-" if value is None else f"{value / 1000:.1f}k"


def format_file_totals(files):
    """Returns the file count by class and the added and deleted lines, such as "3 (docs 1, source 2), +9 -4"."""
    totals = {}
    for entry in files:
        totals[entry["class"]] = totals.get(entry["class"], 0) + 1
    added = sum(entry["added"] or 0 for entry in files)
    deleted = sum(entry["deleted"] or 0 for entry in files)
    breakdown = ", ".join(f"{name} {count}" for name, count in sorted(totals.items()))
    return f"{len(files)} ({breakdown}), +{added} -{deleted}"


def sum_lens_tokens(files):
    """Returns {"code": tokens, "work": tokens}: the reading size of the files of each lens."""
    sizes = dict.fromkeys(LENS_NAMES, 0)
    for entry in files:
        if entry.get("lens"):
            sizes[entry["lens"]] += entry.get("tokens") or 0
    return sizes


def format_lens_tokens(sizes):
    return ", ".join(f"{LENS_NAMES[lens]} ~{format_tokens(tokens)}" for lens, tokens in sizes.items())


def print_files(files):
    print(f"files: {format_file_totals(files)}")
    reading = sum(entry.get("tokens") or 0 for entry in files)
    unsized = " images and converted files not counted;" if any(
        entry["class"] == "image" or entry.get("converter") for entry in files) else ""
    print(f"reading: ~{format_tokens(reading)} tokens, {format_lens_tokens(sum_lens_tokens(files))};{unsized} "
          f"sessions at {format_tokens(SESSION_READ_TOKENS)} each: {count_sessions(reading)}")
    for entry in files:
        details = []
        evidence = describe_class_evidence(entry)
        if evidence:
            details.append(evidence)
        details.extend(entry.get("marks", ()))
        if entry.get("units"):
            details.append(f"lines {format_units(entry['units'])}")
        if entry.get("converter"):
            details.append(f"read through {entry['converter']}")
        if entry.get("note"):
            details.append(entry["note"])
        print(f"  {entry['class']:<9} {entry.get('lens') or '-':<4}  "
              f"+{format_count(entry['added'])} -{format_count(entry['deleted'])}  "
              f"~{format_tokens(entry.get('tokens'))}  {format_path(entry['path'])}"
              + (f"  ({'; '.join(details)})" if details else ""))
    print_class_guesses(files)


def describe_class_evidence(entry):
    """Returns the words that say what decided the file's class: "by <evidence>", "guess: <evidence>", or None when
    a fact or the suffix alone decided it, or the entry comes from a review made before classes kept evidence."""
    step = entry.get("classStep")
    if step in (None, "fact", "default") or not entry.get("classEvidence"):
        return None
    prefix = "guess:" if step == "guess" else "by"
    return f"{prefix} {entry['classEvidence']}"


def print_class_guesses(files):
    """Prints, when any file's class is a guess, one line per class, evidence and rule glob with its file count, for
    the triage to confirm or correct each pattern."""
    counts = collections.Counter(
        (entry["class"], entry["classEvidence"], entry["classRule"])
        for entry in files if entry.get("classStep") == "guess")
    if not counts:
        return
    evidence_width = max(len(evidence) for _class, evidence, _rule in counts)
    rule_width = max(len(rule) for _class, _evidence, rule in counts)
    print("class guesses (triage confirms or corrects each pattern):")
    for (name, evidence, rule), count in sorted(counts.items()):
        print(f"  {name:<9} {evidence:<{evidence_width}}  {rule:<{rule_width}}  "
              f"{count} {'file' if count == 1 else 'files'}")
