#!/usr/bin/env python3
"""Keeps the state of a review of non-code work in a work folder, so the review survives a new session.

Commands:
  init        create a work folder and list the work's files with their class, reading units and size
  list        list the files of the newest review again
  status      show the review's state, triage record, session plan and the next group's fit
  mark STEP   record a finished step; mark triage checks the triage record in review.json first
  worktree create|reset|remove   the git worktree, or outside git the folder copy, that fixes are made in
  patch save ID                  save the edits of the worktree or copy as fixes/ID.patch and reset it
  apply ID...|all                apply saved patches to the user's files
  artifact SLUG VERSION          record the published report page
  finish                         archive the review without its worktree, copies and scratch files
"""
import argparse
import datetime
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

SKILL_FOLDER = Path(__file__).resolve().parent
REVIEW_SKILL_NAME = "hey-review-my-code"


def find_review_skill_folder():
    """Returns the folder of hey-review-my-code: the installed sibling skill, else its place in the hub."""
    installed = SKILL_FOLDER.parent / REVIEW_SKILL_NAME
    hub = SKILL_FOLDER.parents[2] / REVIEW_SKILL_NAME / "skills" / REVIEW_SKILL_NAME
    for folder in (installed, hub):
        if (folder / "review.py").is_file():
            return folder
    return None


REVIEW_SKILL_FOLDER = find_review_skill_folder()
if REVIEW_SKILL_FOLDER is None:
    sys.exit("error: hey-review-my-work needs hey-review-my-code installed beside it (code-review/hey-review-my-code)")
sys.path.insert(0, str(REVIEW_SKILL_FOLDER))

# Every name this script takes from review.py; tests import work.py, so a rename there fails the hub test run.
from review import (  # noqa: E402
    ARCHIVE_FOLDER,
    DATA_SUFFIXES,
    DOC_SUFFIXES,
    GROUP_STEP,
    SESSION_READ_TOKENS,
    SKIPPED_FOLDERS,
    ReviewError,
    apply_patch,
    archive_earlier_reviews,
    archive_review,
    classify_file,
    count_sessions,
    create_work_folder,
    create_worktrees,
    decode_source,
    describe_changes,
    describe_folder,
    estimate_group_context,
    estimate_tokens,
    find_unjudged_files,
    format_count,
    format_file_totals,
    format_path,
    format_tokens,
    get_area_coverage,
    get_cache_folder,
    get_review_state,
    get_tree_key,
    hash_root,
    is_patch_applied,
    list_group_files,
    list_judging_areas,
    list_problem_paths,
    list_work_folders,
    load_review,
    load_state,
    load_triage,
    locate_root,
    open_snapshot_index,
    plan_sessions,
    read_context_budget,
    read_file_diff,
    read_generated_attributes,
    read_git_text,
    read_group,
    read_line_diff,
    read_session_context_tokens,
    remove_path,
    remove_worktrees,
    require_worktree,
    reset_worktree,
    run_child,
    run_git_without_hooks,
    save_state,
)

WORK_FOLDER_NAME = "hey-review-my-work"
# Image files the Read tool shows as images; other image formats count as binary.
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
# Suffix: (class after conversion, converter commands in order of preference).
CONVERTED_SUFFIXES = {
    ".docx": ("prose", ("pandoc",)),
    ".odt": ("prose", ("pandoc",)),
    ".rtf": ("prose", ("pandoc",)),
    ".epub": ("prose", ("pandoc",)),
    ".pdf": ("prose", ("pdftotext",)),
    ".doc": ("prose", ("soffice", "libreoffice")),
    ".pptx": ("prose", ("soffice", "libreoffice")),
    ".odp": ("prose", ("soffice", "libreoffice")),
    ".xlsx": ("data", ("soffice", "libreoffice")),
    ".xls": ("data", ("soffice", "libreoffice")),
    ".ods": ("data", ("soffice", "libreoffice")),
}
TABLE_SUFFIXES = {".csv", ".tsv"}
DATA_CONTEXT_LINES = 10
# Classes the triage puts into reading groups; code goes to hey-review-my-code, generated and binary files are
# never read.
GROUPED_CLASSES = {"prose", "data", "image"}
FINDING_ID = re.compile(r"^([A-Z]{1,3})([0-9]+)$")
COPY_FOLDER = "copies"
# Path parts git diff --no-index puts before a file of a folder copy: a/<copy name>/ and b/<copy name>/.
COPY_PATCH_STRIP = 2
# Steps after the groups, in order: where code and data meet, fixes, report, then the code hand-off (started or not
# needed), so the user reads the work report before hey-review-my-code starts its own setup.
CLOSING_STEPS = ("seams", "fixes", "report", "code")
# Context growth of one reviewed group by its place in the session ("first" after a session start, else "later"):
# the median growth of the groups `mark group-N` recorded in earlier work reviews, fitted offline. None while no
# group at that place is recorded; hey-review-my-code's code model stands in, labelled as such.
WORK_GROUP_GROWTH_TOKENS = {"first": None, "later": None}
WORK_MODEL_RUNS = 0
CODE_MODEL_LABEL = "provisional, from code reviews"
HUNK_HEADER = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s")
# Per heading format, the line that opens or closes a block whose lines are never headings: a Markdown code fence,
# an AsciiDoc listing or literal block.
BLOCK_DELIMITERS = {".md": re.compile(r"^ {0,3}(`{3,}|~{3,})"), ".adoc": re.compile(r"^(-{4,}|\.{4,})\s*$")}
# The general areas of every work review, in report order; a finding id is the area letter and a number. Research
# adequacy applies only to research and decision records. Each field the work belongs to adds one area after these.
GENERAL_AREAS = [
    {"id": "task", "letter": "T", "title": "Task fit", "optional": False},
    {"id": "research", "letter": "Q", "title": "Research adequacy", "optional": True},
    {"id": "robustness", "letter": "R", "title": "Robustness", "optional": False},
    {"id": "evidence", "letter": "E", "title": "Evidence", "optional": False},
    {"id": "fit", "letter": "F", "title": "Fit with surroundings", "optional": False},
    {"id": "clarity", "letter": "C", "title": "Clarity", "optional": False},
    {"id": "simplicity", "letter": "S", "title": "Simplicity", "optional": False},
]
FIELD_AREA_PREFIX = "field-"
# Saved field criteria, one file per field in the reviewed project (areas/criteria.md § Saved criteria).
CRITERIA_FOLDER = ".claude/review-criteria"
CRITERIA_HEADER_KEYS = ("Field", "Built", "Approved", "Topics from", "Decisions applied", "Sources")
CRITERIA_DATE_KEYS = ("Built", "Approved")
CRITERION_KEYS = ("Check", "Sources", "Proof", "Added")
CRITERION_UNDERSTOOD = "named only"
CRITERIA_HEADER_LINE = re.compile(r"^([A-Z][a-z]*(?: [a-z]+)*): (.*)$")
CRITERION_HEADING = re.compile(r"^## (\d+)\. (\S.*)$")
CRITERION_LINE = re.compile(r"^- ([A-Z][a-z]*): (.*)$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def get_field_area_id(field):
    """Returns the area id of a field name: "field-" and the name in lower case, each run of other characters a
    hyphen ("Level design" gives field-level-design). Report anchors use it, so it holds no spaces."""
    return FIELD_AREA_PREFIX + re.sub(r"[\W_]+", "-", field.lower()).strip("-")


def get_field_letters(field):
    """Returns the finding letters of a field: the initials of its first three words, or the first two letters of a
    one-word name, in upper case; only Latin letters count, so a name without any gives an empty string."""
    words = re.findall(r"[A-Za-z]+", field)
    if len(words) > 1:
        return "".join(word[0] for word in words[:3]).upper()
    return words[0][:2].upper() if words else ""


def get_criteria_path(field):
    """Returns the project-relative path of a field's saved criteria: the area id without its prefix, as .md."""
    return f"{CRITERIA_FOLDER}/{get_field_area_id(field)[len(FIELD_AREA_PREFIX):]}.md"


def parse_criteria(text):
    """Returns (header, criteria) of a criteria file: header keys before the first criterion heading, and per
    criterion its number, name and entries. A line indented by spaces continues the line before it."""
    header = {}
    criteria = []
    target = None
    key = None
    for line in text.splitlines():
        heading = CRITERION_HEADING.match(line)
        if heading:
            criteria.append({"number": int(heading.group(1)), "name": heading.group(2).strip(), "entries": {}})
            target, key = criteria[-1]["entries"], None
            continue
        if line.startswith(" ") and key is not None:
            target[key] += " " + line.strip()
            continue
        match = (CRITERION_LINE if criteria else CRITERIA_HEADER_LINE).match(line)
        if match:
            target = criteria[-1]["entries"] if criteria else header
            key = match.group(1)
            target[key] = match.group(2).strip()
        else:
            key = None
    return header, criteria


def check_criteria(text, is_draft=False):
    """Returns (header, criteria, problems) of a criteria file; a draft may lack its Approved date."""
    header, criteria = parse_criteria(text)
    problems = []
    for key in CRITERIA_HEADER_KEYS:
        value = header.get(key, "")
        if key == "Approved" and is_draft and not value:
            continue
        if not value:
            problems.append(f"header {key}: missing")
        elif key in CRITERIA_DATE_KEYS and not ISO_DATE.match(value):
            problems.append(f"header {key}: {value} is not a date like 2026-12-20")
    if not criteria:
        problems.append("no criteria: each is a heading like '## 1. <name>'")
    previous = 0
    for criterion in criteria:
        where = f"criterion {criterion['number']}"
        if criterion["number"] <= previous:
            problems.append(f"{where}: numbers must rise in the order the criteria were added")
        previous = max(previous, criterion["number"])
        entries = criterion["entries"]
        for key in CRITERION_KEYS:
            if not entries.get(key):
                problems.append(f"{where}: '- {key}:' missing")
        if entries.get("Added") and not ISO_DATE.match(entries["Added"]):
            problems.append(f"{where}: Added {entries['Added']} is not a date like 2026-12-20")
        unknown = sorted(set(entries) - set(CRITERION_KEYS) - {"Understood"})
        if unknown:
            problems.append(f"{where}: unknown entries {', '.join(unknown)}")
        if "Understood" in entries and entries["Understood"] != CRITERION_UNDERSTOOD:
            problems.append(f"{where}: Understood may only say '{CRITERION_UNDERSTOOD}'")
    return header, criteria, problems


def find_criteria_problems(root, review):
    """Returns the problems of the triage record's field areas: each names a field and an approved, valid
    criteria file at that field's saved path."""
    fields = [field for field in review.get("fields") or [] if isinstance(field, str)]
    areas = [area for area in review.get("areas") or [] if isinstance(area, str)]
    files = review.get("criteriaFiles") if isinstance(review.get("criteriaFiles"), dict) else {}
    fields_by_area = {get_field_area_id(field): field for field in fields}
    problems = []
    for area in areas:
        if not area.startswith(FIELD_AREA_PREFIX):
            continue
        field = fields_by_area.get(area)
        if field is None:
            problems.append(f"\"areas\": {area} names no field of \"fields\"")
            continue
        expected = get_criteria_path(field)
        where = f"\"criteriaFiles\": \"{field}\""
        path = files.get(field)
        if path != expected:
            problems.append(f"{where}: must be {expected}, the approved criteria the area applies")
            continue
        if not (root / path).is_file():
            problems.append(f"{where}: {path} does not exist; save the approved criteria there first")
            continue
        header, _, file_problems = check_criteria((root / path).read_text(encoding="utf-8", errors="replace"))
        problems += [f"{where}: {path}: {problem}" for problem in file_problems]
        if header.get("Field") and header["Field"].casefold() != field.casefold():
            problems.append(f"{where}: {path} is for the field '{header['Field']}'")
    return problems


def get_work_base(root, root_kind):
    """Returns the folder of all work folders: in the common git dir, else in the user's cache folder."""
    if root_kind == "git":
        common_dir = read_git_text(root, "rev-parse", "--git-common-dir")
        return (root / common_dir).resolve() / WORK_FOLDER_NAME
    return get_cache_folder().parent / WORK_FOLDER_NAME / f"{root.name}-{hash_root(root)}"


def find_work(arguments):
    """Returns the work folder named by --work, else the newest open review of this repository or folder."""
    if arguments.work:
        work = Path(arguments.work)
        if not (work / "state.json").is_file():
            raise ReviewError(f"no state.json in {work}")
        return work
    root, root_kind = locate_root()
    for folder in reversed(list_work_folders(get_work_base(root, root_kind))):
        if load_state(folder)["root"] == str(root):
            return folder
    raise ReviewError("no work review here; run init first")


def read_work_target(root, root_kind, arguments):
    """Returns mode, base ref, base commit, head commit and the target's files."""
    if root_kind == "git":
        mode, base_ref, base, head, files = describe_changes(root, arguments)
    else:
        if arguments.base or arguments.since:
            raise ReviewError("--base and --since need a git repository")
        mode, base_ref, base, head, files = describe_folder(root, arguments)
    generated = read_generated_attributes(root, [entry["path"] for entry in files]) if root_kind == "git" else set()
    for entry in files:
        classify_work_file(entry, generated)
    add_reading_units(root, mode, base, head, files)
    return mode, base_ref, base, head, files


def classify_work_file(entry, generated_paths):
    """Sets the entry's class: prose, data, image, code, generated or binary; a converted file names its
    converter, and a file that is not read says why in its note."""
    path = entry["path"]
    suffix = os.path.splitext(path.lower())[1]
    code_class = classify_file(path, entry["binary"], generated_paths, entry.get("kind"))
    if code_class in ("link", "submodule"):
        entry.update({"class": "binary", "note": f"{code_class}, not read"})
    elif code_class == "generated":
        entry["class"] = "generated"
    elif suffix in IMAGE_SUFFIXES:
        entry["class"] = "image"
    elif suffix in CONVERTED_SUFFIXES:
        converted_class, commands = CONVERTED_SUFFIXES[suffix]
        converter = next((command for command in commands if shutil.which(command)), None)
        if converter:
            entry.update({"class": converted_class, "converter": converter})
        else:
            entry.update({"class": "binary", "note": f"no converter; install {' or '.join(commands)} to read it"})
    elif entry["binary"]:
        entry["class"] = "binary"
    elif suffix in DOC_SUFFIXES:
        entry["class"] = "prose"
    elif suffix in DATA_SUFFIXES:
        entry["class"] = "data"
    else:
        entry["class"] = "code"


def add_reading_units(root, mode, base, head, files):
    """Sets each read text file's size in tokens and, for a change, the line ranges to read in the file as it is
    now: the section around each changed prose line, the record and ten lines around each changed data line,
    and the header row and changed rows of a table. Images and converted files get no size."""
    for entry in files:
        entry["tokens"] = None
    readable = [
        entry for entry in files
        if entry["class"] in ("prose", "data", "code") and not entry["binary"] and not entry.get("converter")
    ]
    if mode == "whole":
        for entry in readable:
            entry["tokens"] = estimate_tokens((root / entry["path"]).stat().st_size)
        return
    with open_snapshot_index(root) as env:
        for entry in readable:
            renamed_from = entry.get("renamed_from")
            if entry["class"] == "code":
                diff = read_file_diff(root, mode, base, head, entry["path"], env, renamed_from=renamed_from)
                entry["tokens"] = estimate_tokens(len(diff))
                continue
            patch = read_line_diff(root, mode, base, head, entry["path"], env, renamed_from)
            file_path = root / entry["path"]
            changed = list_changed_lines(patch)
            if not file_path.is_file() or not changed:
                entry["tokens"] = estimate_tokens(len(patch))
                continue
            lines = decode_source(file_path.read_bytes()).split("\n")
            if len(lines) > 1 and lines[-1] == "":
                lines.pop()
            units = find_reading_units(entry, lines, changed)
            entry["units"] = units
            unit_bytes = sum(len("\n".join(lines[first - 1:last]).encode("utf-8")) for first, last in units)
            entry["tokens"] = estimate_tokens(unit_bytes + len(patch))


def list_changed_lines(patch):
    """Returns the line numbers on the new side of a -U0 patch; a pure deletion gives the line after which it
    happened, so the unit around it is still read."""
    changed = set()
    for match in HUNK_HEADER.finditer(patch):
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
    the top level, or directly inside the bracket that opens the whole document, is its own record. `known`
    is a dict kept across the calls for one file ({} at first), so many changed lines stay linear."""
    openers = known.setdefault("openers", {})
    block_ends = known.setdefault("block_ends", {})
    indent = get_indent(lines[index])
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
    if first not in block_ends:
        last = index
        while last + 1 < len(lines) and (not lines[last + 1].strip() or get_indent(lines[last + 1]) > opener_indent):
            last += 1
        if last + 1 < len(lines) and lines[last + 1].strip()[:1] in ("}", "]"):
            last += 1
        block_ends[first] = last
    return first, block_ends[first]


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


def print_files(files):
    print(f"files: {format_file_totals(files)}")
    reading = sum(entry.get("tokens") or 0 for entry in files)
    print(f"reading: ~{format_tokens(reading)} tokens, images and converted files not counted")
    for entry in files:
        details = []
        if entry.get("units"):
            details.append(f"lines {format_units(entry['units'])}")
        if entry.get("converter"):
            details.append(f"read through {entry['converter']}")
        if entry.get("note"):
            details.append(entry["note"])
        print(f"  {entry['class']:<9} +{format_count(entry['added'])} -{format_count(entry['deleted'])}  "
              f"~{format_tokens(entry['tokens'])}  {format_path(entry['path'])}"
              + (f"  ({'; '.join(details)})" if details else ""))


def run_init(arguments):
    root, root_kind = locate_root()
    mode, base_ref, base, head, files = read_work_target(root, root_kind, arguments)
    work_base = get_work_base(root, root_kind)
    # "work-" keeps the folder name, and so the worktree path review.py derives from it, apart from a code review's.
    work = create_work_folder(work_base, f"work-{head[:7]}" if head else "work-nohead")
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
        "worktree": None,
        "worktree_base": None,
        "copy": None,
        "applied": [],
        "artifact": None,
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
        print("no changes found; pass --base REF, --since TREEISH, --whole or --path")
    print_files(files)
    archive_earlier_reviews(work_base, root, work)


def run_list(arguments):
    print_files(load_state(find_work(arguments))["files"])


def run_estimate(arguments):
    """Sizes a work review of the target without starting one: the prose, data and images it reads and the sessions
    the triage packs them into. Code is left out: hey-review-my-code's own estimate sizes it."""
    root, root_kind = locate_root()
    _mode, base_ref, base, _head, files = read_work_target(root, root_kind, arguments)
    base_text = f"{base_ref} ({base[:7]})" if base else "none, whole files"
    print(f"estimate: base {base_text}; files {format_file_totals(files)}")
    reading = sum(entry.get("tokens") or 0 for entry in files)
    work_tokens = sum(entry.get("tokens") or 0 for entry in files if entry["class"] in GROUPED_CLASSES)
    sessions = count_sessions(work_tokens) if work_tokens else 0
    print(f"estimate: reading ~{format_tokens(reading)} tokens, work ~{format_tokens(work_tokens)}; sessions "
          f"{sessions} ({format_tokens(SESSION_READ_TOKENS)} tokens of prose, data and images each, the triage's "
          "packing)")
    growth, label = estimate_work_group_context(work_tokens, 1)
    print(f"estimate: one group of this size grows the context ~{format_tokens(growth)} tokens ({label})")


def describe_criteria(header, criteria):
    approved = f"approved {header['Approved']}" if header.get("Approved") else "not approved"
    count = f"{len(criteria)} criteri{'on' if len(criteria) == 1 else 'a'}"
    return f"{header.get('Field', '?')}, {approved}, {count}"


def run_criteria(arguments):
    """Checks one criteria file (a draft with --draft) or lists the project's saved criteria with their state."""
    if arguments.file:
        path = Path(arguments.file)
        if not path.is_file():
            raise ReviewError(f"{path} does not exist")
        header, criteria, problems = check_criteria(path.read_text(encoding="utf-8", errors="replace"),
                                                    arguments.draft)
        if problems:
            raise ReviewError(f"{path} is not valid criteria:\n" + "\n".join(problems))
        print(f"criteria ok: {describe_criteria(header, criteria)}")
        return
    folder = locate_root()[0] / CRITERIA_FOLDER
    paths = sorted(folder.glob("*.md")) if folder.is_dir() else []
    if not paths:
        print(f"no saved criteria in {CRITERIA_FOLDER}/")
        return
    for path in paths:
        relative = f"{CRITERIA_FOLDER}/{path.name}"
        header, criteria, problems = check_criteria(path.read_text(encoding="utf-8", errors="replace"))
        line = f"{relative}: {describe_criteria(header, criteria)}"
        if problems:
            line += f"; {len(problems)} problems, shown by: criteria {relative}"
        print(line)


def get_work_coverage(files, review):
    """Returns how many prose, data and image files the groups read, the code files handed on, the excluded files
    and the triage problems."""
    review = review if isinstance(review, dict) else {}
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    excluded = review.get("excluded") if isinstance(review.get("excluded"), dict) else {}
    grouped = {path for group in groups for path in list_group_files(group)}
    classes = {entry["path"]: entry["class"] for entry in files}
    required = [path for path, file_class in classes.items() if file_class in GROUPED_CLASSES]
    code = [path for path, file_class in classes.items() if file_class == "code"]

    problems = ["no reading groups recorded in review.json"] if required and not groups else []
    list_problem_paths(problems, "prose, data and image files in no group and not excluded",
                       [path for path in required if path not in grouped and path not in excluded])
    list_problem_paths(problems, "code files in a group; exclude them as reviewed by hey-review-my-code",
                       sorted(set(code) & grouped))
    list_problem_paths(problems, "code files not excluded; exclude them as reviewed by hey-review-my-code",
                       [path for path in code if path not in grouped and path not in excluded])
    list_problem_paths(problems, "excluded without a reason",
                       sorted(path for path, reason in excluded.items() if not str(reason or "").strip()))
    list_problem_paths(problems, "both in a group and excluded", sorted(grouped & set(excluded)))
    list_problem_paths(problems, "paths in groups or excluded that are not under review",
                       sorted((grouped | set(excluded)) - set(classes)))
    return {
        "read": sum(path in grouped for path in required),
        "total": len(required),
        "code": len(code),
        "excluded": {path: excluded[path] for path in sorted(excluded)},
        "problems": problems,
    }


def format_work_coverage(coverage):
    return (f"files read: {coverage['read']} of {coverage['total']} prose, data and image; "
            f"code for hey-review-my-code: {coverage['code']}; excluded: {len(coverage['excluded'])}")


def count_planned_sessions(state, groups):
    """Returns how many review sessions the groups are packed into, as status plans them; 0 without groups."""
    file_tokens = {entry["path"]: entry.get("tokens") for entry in state["files"]}
    planned = plan_sessions([{"files": list_group_files(group)} for group in groups], file_tokens)
    return planned[-1][3] if planned else 0


def require_triage_record(work, state):
    """Returns review.json as a dict; raises ReviewError naming every part of the triage record that is missing or
    leaves a file out."""
    review = load_review(work)
    if review is None:
        raise ReviewError("record the triage in review.json before mark triage")
    if isinstance(review, str):
        raise ReviewError(review)
    problems = []
    if not isinstance(review.get("task"), str) or not review["task"].strip():
        problems.append("\"task\": the goal the work is checked against, from the task or the Goal question")
    fields = review.get("fields")
    if not isinstance(fields, list) or not all(isinstance(field, str) and field.strip() for field in fields):
        problems.append("\"fields\": the list of fields the work belongs to, such as [\"level design\"]")
    if not isinstance(review.get("areas"), list) or not review["areas"]:
        problems.append("\"areas\": the ids of the areas that judge every group")
    problems += find_criteria_problems(Path(state["root"]), review)
    groups =review["groups"] if isinstance(review.get("groups"), list) else []
    session_count = count_planned_sessions(state, groups)
    if session_count > 1 and review.get("sessions") != "manual":
        problems.append(f"\"sessions\": \"manual\", the answer to the Sessions question for {session_count} sessions")
    coverage = get_work_coverage(state["files"], review)
    problems += coverage["problems"]
    if problems:
        raise ReviewError("the triage record in review.json is not complete:\n" + "\n".join(problems))
    print(format_work_coverage(coverage))
    return review


def require_group_judged(work, number):
    review = load_triage(work, f"mark group-{number}")
    group = read_group(review, number)
    unjudged = find_unjudged_files(group, list_judging_areas(review))
    if unjudged:
        problems = []
        for area, paths in unjudged.items():
            list_problem_paths(problems, area, paths)
        raise ReviewError(
            f"group {number} is not judged by every area; list the files each area judged in "
            f"groups[{number - 1}].judged.<area>. Files not judged:\n" + "\n".join(problems)
        )


def require_earlier_steps(work, state, step):
    """Raises ReviewError naming the steps that must be marked before this one: triage before a group; triage and
    every group before seams; then fixes, report and code in that order."""
    if step == "triage":
        return
    if GROUP_STEP.match(step):
        needed = ["triage"]
    else:
        review = load_triage(work, f"mark {step}")
        groups = [f"group-{number}" for number in range(1, len(review["groups"]) + 1)]
        needed = ["triage", *groups, *CLOSING_STEPS[:CLOSING_STEPS.index(step)]]
    missing = [name for name in needed if name not in state["steps"]]
    if missing:
        raise ReviewError(f"mark {step} comes after {', '.join(missing)}; finish and mark them first")


def get_skill_version():
    """Returns the start of SKILL.md's SHA-256: the hub file and its installed copy give the same value."""
    return hashlib.sha256((SKILL_FOLDER / "SKILL.md").read_bytes()).hexdigest()[:12]


def record_context_point(state, step, context):
    """Appends the session's context size at a step to state["contexts"]; group records measure growth from it."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    state.setdefault("contexts", []).append({"session": session, "step": step, "context": context})


def count_criteria_tokens(state, review):
    """Returns the size in tokens of the saved criteria files the review's field areas load."""
    root = Path(state["root"])
    files = review.get("criteriaFiles") if isinstance(review.get("criteriaFiles"), dict) else {}
    total = 0
    for path in files.values():
        if isinstance(path, str) and (root / path).is_file():
            total += estimate_tokens((root / path).stat().st_size)
    return total


def build_group_record(state, review, number, counts):
    """Returns what the model fit needs about a reviewed group: its session and place in it, the context before
    and after, the work and criteria it read, its candidates and proofs, the skill version and the host. The
    context before is the session's latest recorded point (mark triage, an earlier group, or the first status of
    the session); without a session id the session, position and context before are None."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    earlier = [point for point in state.get("contexts", []) if session and point["session"] == session]
    classes = {entry["path"]: entry for entry in state["files"]}
    work_tokens = {}
    for path in list_group_files(read_group(review, number)):
        entry = classes.get(path, {})
        file_class = entry.get("class", "unknown")
        work_tokens[file_class] = work_tokens.get(file_class, 0) + (entry.get("tokens") or 0)
    return {
        "session": session,
        "position": 1 + sum(1 for point in earlier if GROUP_STEP.match(point["step"])) if session else None,
        "context_before": earlier[-1]["context"] if earlier else None,
        "context_after": counts["context"],
        "work_tokens": work_tokens,
        "criteria_tokens": count_criteria_tokens(state, review),
        "candidates": counts["candidates"],
        "proofs": counts["proofs"],
        "skill_version": get_skill_version(),
        "host": os.environ.get("CLAUDE_CODE_ENTRYPOINT"),
    }


def run_mark(arguments):
    work = find_work(arguments)
    state = load_state(work)
    step = arguments.step
    group_step = GROUP_STEP.match(step)
    if step not in ("triage", *CLOSING_STEPS) and not group_step:
        raise ReviewError(f"unknown step {step}; steps: triage, group-N, {', '.join(CLOSING_STEPS)}")
    if group_step and (arguments.candidates is None or arguments.proofs is None):
        raise ReviewError(f"mark {step} needs --candidates C --proofs P: the candidates noted in the group and the "
                          "proofs run for them")
    require_earlier_steps(work, state, step)
    if step == "triage":
        require_triage_record(work, state)
        record_context_point(state, step, read_session_context_tokens())
    elif group_step:
        number = int(group_step.group(1))
        require_group_judged(work, number)
        counts = {"context": read_session_context_tokens(), "candidates": arguments.candidates,
                  "proofs": arguments.proofs}
        record = build_group_record(state, load_review(work), number, counts)
        state.setdefault("groups", {})[step] = record
        record_context_point(state, step, counts["context"])
    if arguments.step not in state["steps"]:
        state["steps"].append(arguments.step)
    save_state(work, state)
    print(f"steps done: {', '.join(state['steps'])}")


def estimate_work_group_context(tokens, position):
    """Returns (growth in tokens, label) expected from reviewing a group of this size at this place in its session
    (1 for the first group after a session start): the work model's median for the place when one is recorded,
    else hey-review-my-code's code model."""
    median = WORK_GROUP_GROWTH_TOKENS["first" if position <= 1 else "later"]
    if median is None:
        return estimate_group_context(tokens), CODE_MODEL_LABEL
    return median, f"provisional, from {WORK_MODEL_RUNS} run{'s' if WORK_MODEL_RUNS != 1 else ''}"


def get_next_group_position(state):
    """Returns the place the next group takes in this session: 1 + the groups marked in it, 1 outside a session."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        return 1
    points = state.get("contexts", [])
    return 1 + sum(1 for point in points if point["session"] == session and GROUP_STEP.match(point["step"]))


def print_next_group_fit(tokens, position, budget):
    growth, label = estimate_work_group_context(tokens, position)
    context = read_session_context_tokens()
    if context is None:
        print(f"next group expected context growth: ~{format_tokens(growth)} tokens ({label}); "
              "context now: unknown")
        return
    verdict = "fits" if context + growth <= budget else "stop before it"
    print(f"next group expected context growth: ~{format_tokens(growth)} tokens ({label}); context now: "
          f"~{format_tokens(context)}; together ~{format_tokens(context + growth)} of ~{format_tokens(budget)}: "
          f"{verdict}")


def print_session_plan(state, review):
    groups = review.get("groups") if isinstance(review, dict) and isinstance(review.get("groups"), list) else []
    if not groups:
        return
    file_tokens = {entry["path"]: entry.get("tokens") for entry in state["files"]}
    planned = plan_sessions(groups, file_tokens)
    sessions = planned[-1][3]
    done = [number for number, *_rest in planned if f"group-{number}" in state["steps"]]
    print(f"groups: {len(done)} of {len(planned)} done; sessions planned: {sessions}")
    print(format_work_coverage(get_work_coverage(state["files"], review)))
    for number, name, tokens, session in planned:
        mark = " done" if number in done else ""
        print(f"  group-{number} ~{format_tokens(tokens)} session {session}{mark}  {name}")
    pending = [entry for entry in planned if entry[0] not in done]
    if pending:
        number, name, tokens, session = pending[0]
        print(f"next: group-{number} {name} (session {session} of {sessions})")
        print_next_group_fit(tokens or 0, get_next_group_position(state), read_context_budget())


def print_triage_record(review):
    if not isinstance(review, dict):
        return
    if review.get("task"):
        source = review.get("taskSource")
        print(f"task: {review['task']}" + (f" (source: {source})" if source else ""))
    for key in ("fields", "areas"):
        if isinstance(review.get(key), list) and review[key]:
            print(f"{key}: {', '.join(map(str, review[key]))}")


def run_status(arguments):
    try:
        work = find_work(arguments)
    except ReviewError:
        print("state: none")
        return
    state = load_state(work)
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if session and not any(point["session"] == session for point in state.get("contexts", [])):
        # The first status of a session is where its first group starts, so its growth is measured from here.
        record_context_point(state, "status", read_session_context_tokens())
        save_state(work, state)
    review = load_review(work)
    print(f"state: {get_review_state(state, review)}")
    print(f"work dir: {work}")
    base_text = f"{state['base_ref']} ({state['base'][:7]})" if state["base"] else "none"
    print(f"mode: {state['mode']}; base: {base_text}; created: {state['created']}")
    if state["tree_key"]:
        print(f"work since init: {'unchanged' if get_tree_key(state) == state['tree_key'] else 'changed'}")
    print(f"steps done: {', '.join(state['steps']) or 'none'}")
    artifact = state.get("artifact")
    print(f"artifact: {artifact['slug']} version {artifact['version']}" if artifact else "artifact: none")
    if isinstance(review, str):
        print(f"review.json: {review}")
        return
    print_triage_record(review)
    print_session_plan(state, review)


def validate_finding_id(finding_id):
    if not FINDING_ID.match(finding_id):
        raise ReviewError(f"bad finding id {finding_id}; expected area letters and a number, such as C1 or LD2")


def sort_finding_ids(ids):
    def get_order(finding_id):
        letters, number = FINDING_ID.match(finding_id).groups()
        return letters, int(number)
    return sorted(ids, key=get_order)


def list_patch_ids(work):
    fixes = work / "fixes"
    if not fixes.is_dir():
        return []
    return sort_finding_ids([path.stem for path in fixes.glob("*.patch") if FINDING_ID.match(path.stem)])


def require_git_tool():
    if not shutil.which("git"):
        raise ReviewError("fix patches outside a git repository need git installed")


def get_copy_paths(work, state):
    """Returns the folder copy a fix is made in and the untouched copy it is compared with."""
    copy = get_cache_folder().parent / WORK_FOLDER_NAME / COPY_FOLDER / f"{work.name}-{hash_root(Path(state['root']))}"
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


def run_worktree(arguments):
    """Manages the place fixes are made in: a git worktree of the current work, or outside git a folder copy."""
    work = find_work(arguments)
    state = load_state(work)
    root = Path(state["root"])
    if state["root_kind"] == "git":
        if arguments.action == "create":
            create_worktrees(work, state, root, False)
        elif arguments.action == "reset":
            reset_worktree(work, require_worktree(work, state))
            print("worktree reset")
        else:
            remove_worktrees(root, state)
            save_state(work, state)
            print("worktree removed")
        return
    if arguments.action == "create":
        require_git_tool()
        remove_folder_copy(state)
        copy, baseline = get_copy_paths(work, state)
        copy_folder(root, baseline)
        copy_folder(root, copy)
        state["copy"] = {"path": str(copy), "baseline": str(baseline)}
        print(f"copy: {copy}")
    elif arguments.action == "reset":
        reset_folder_copy(require_folder_copy(state))
        print("copy reset")
    else:
        remove_folder_copy(state)
        print("copy removed")
    save_state(work, state)


def run_patch(arguments):
    """Saves the edits made in the worktree or folder copy as fixes/<ID>.patch and resets it."""
    validate_finding_id(arguments.id)
    work = find_work(arguments)
    state = load_state(work)
    is_git = state["root_kind"] == "git"
    if is_git:
        worktree = require_worktree(work, state)
        path = Path(worktree["path"])
        excludes = [f":(exclude,literal){link}" for link in worktree.get("links", [])]
        run_git_without_hooks(work, path, "add", "-A", "--", ".", *excludes)
        diff = run_git_without_hooks(
            work, path, "diff-index", "--cached", "-p", "--binary", "--no-renames", worktree["baseline"],
        ).stdout
    else:
        require_git_tool()
        folder_copy = require_folder_copy(state)
        diff = diff_folder_copy(folder_copy, "--binary").stdout
    if not diff:
        raise ReviewError("no changes in the worktree or copy")
    fixes = work / "fixes"
    fixes.mkdir(exist_ok=True)
    patch_path = fixes / f"{arguments.id}.patch"
    patch_path.write_bytes(diff)
    if is_git:
        reset_worktree(work, worktree)
    else:
        reset_folder_copy(folder_copy)
    print(f"saved {patch_path}; the worktree or copy is reset")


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
    if arguments.ids == ["all"]:
        ids = list_patch_ids(work)
    else:
        for finding_id in arguments.ids:
            validate_finding_id(finding_id)
        ids = sort_finding_ids(arguments.ids)
    if not ids:
        raise ReviewError("no patches to apply")
    applied, skipped, failed = [], [], []
    for finding_id in ids:
        patch_path = work / "fixes" / f"{finding_id}.patch"
        if not patch_path.is_file():
            failed.append((finding_id, "no saved patch"))
            continue
        is_applied = is_patch_applied(root, patch_path) if is_git else is_folder_patch_applied(root, patch_path)
        if finding_id in state["applied"] and is_applied:
            skipped.append(finding_id)
            continue
        failure = apply_patch(root, patch_path) if is_git else apply_folder_patch(root, patch_path)
        if failure:
            failed.append((finding_id, failure))
        else:
            applied.append(finding_id)
    state["applied"] = sort_finding_ids(set(state["applied"]) | set(applied))
    save_state(work, state)
    print(f"applied: {' '.join(applied) or 'none'}")
    if skipped:
        print(f"already applied: {' '.join(skipped)}")
    for finding_id, reason in failed:
        print(f"failed: {finding_id}: {reason}")
    if failed:
        sys.exit(1)


def run_artifact(arguments):
    work = find_work(arguments)
    state = load_state(work)
    state["artifact"] = {"slug": arguments.slug, "version": arguments.version}
    save_state(work, state)
    print(f"artifact: {arguments.slug} version {arguments.version}")


def run_finish(arguments):
    work = find_work(arguments)
    if work.parent.name == ARCHIVE_FOLDER:
        raise ReviewError(f"{work} is already archived")
    state = load_state(work)
    folder_copy = state.get("copy")
    if folder_copy and Path(folder_copy["path"]).is_dir() and has_copy_edits(folder_copy):
        raise ReviewError("the folder copy has unsaved edits; patch save or worktree reset first")
    remove_folder_copy(state)
    save_state(work, state)
    root = Path(state["root"])
    if not root.exists():
        root, _ = locate_root()
    archived = archive_review(root, work)
    if archived is None:
        raise ReviewError("the worktree has unsaved edits; patch save or worktree reset first")
    archived_folder, review_state = archived
    print(f"archived: {archived_folder} ({review_state})")


def count_argument(text):
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"{text} is not a count (0 or more)")
    return int(text)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", help="work folder; default: newest of this repository or folder")
    commands = parser.add_subparsers(dest="command_name", required=True)

    init = commands.add_parser("init", help="create a work folder and list the work's files")
    target = init.add_mutually_exclusive_group()
    target.add_argument("--base", help="review changes since the merge base with REF")
    target.add_argument("--since", metavar="TREEISH", help="review changes since exactly this commit or tree")
    target.add_argument("--whole", action="store_true", help="review every file as new work")
    init.add_argument("--path", nargs="+", default=[], help="limit the review to these paths")
    # describe_changes reads these merge request options; this skill reviews no merge request.
    init.set_defaults(handler=run_init, mr=None, remote="origin")

    commands.add_parser("list", help="list the files of the newest review again").set_defaults(handler=run_list)
    estimate = commands.add_parser("estimate", help="size a work review of the target without starting one")
    estimate_target = estimate.add_mutually_exclusive_group()
    estimate_target.add_argument("--base", help="size the changes since the merge base with REF")
    estimate_target.add_argument("--since", metavar="TREEISH", help="size the changes since exactly this commit or "
                                                                    "tree")
    estimate_target.add_argument("--whole", action="store_true", help="size every file as new work")
    estimate.add_argument("--path", nargs="+", default=[], help="limit the estimate to these paths")
    estimate.set_defaults(handler=run_estimate, mr=None, remote="origin")
    criteria = commands.add_parser("criteria", help="list the project's saved field criteria, or check one file")
    criteria.add_argument("file", nargs="?", help="a criteria file to check")
    criteria.add_argument("--draft", action="store_true", help="the file is a draft, not approved yet")
    criteria.set_defaults(handler=run_criteria)
    commands.add_parser("status", help="show the state of the newest review").set_defaults(handler=run_status)
    mark = commands.add_parser("mark", help="record a finished step")
    mark.add_argument("step", help="triage, group-N, seams, fixes, report or code")
    mark.add_argument("--candidates", type=count_argument, help="group-N: candidates noted in the group")
    mark.add_argument("--proofs", type=count_argument, help="group-N: proofs run for them")
    mark.set_defaults(handler=run_mark)

    worktree = commands.add_parser("worktree", help="manage the git worktree, or outside git the folder copy, "
                                                    "that fixes are made in")
    worktree.add_argument("action", choices=["create", "reset", "remove"])
    worktree.set_defaults(handler=run_worktree)
    patch = commands.add_parser("patch", help="save the worktree or copy edits as a fix patch")
    patch.add_argument("action", choices=["save"])
    patch.add_argument("id")
    patch.set_defaults(handler=run_patch)
    apply = commands.add_parser("apply", help="apply saved fix patches to the user's files")
    apply.add_argument("ids", nargs="+", metavar="ID")
    apply.set_defaults(handler=run_apply)
    artifact = commands.add_parser("artifact", help="record the published report page")
    artifact.add_argument("slug")
    artifact.add_argument("version")
    artifact.set_defaults(handler=run_artifact)
    commands.add_parser(
        "finish", help="archive the review to _done/ without its worktree, copies and scratch files"
    ).set_defaults(handler=run_finish)
    return parser


def main():
    try:
        arguments = build_parser().parse_args()
        arguments.handler(arguments)
    except ReviewError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
