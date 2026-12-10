#!/usr/bin/env python3
"""Print the parts of a task folder that a step needs.

Commands: resume, section, status, state, list, split, minutes, check. The task folder resolves like the
SessionStart hook: the branch slug folder under the git root, else the slug
named in .claude/tasks/ACTIVE.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

TASKS = Path(".claude") / "tasks"
HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
PHASE = re.compile(r"^(\d[0-9A-Za-z]*)\.\s+\[(.)\]")
STEP = re.compile(
    r"^\s*-\s+(?:\[(?P<before>.)\]\s+)?(?P<id>\d[0-9A-Za-z]*(?:\.[0-9A-Za-z]+)+)(?:\s+\[(?P<after>.)\])?(?:\s|$)"
)
PHASE_ID = re.compile(r"\d+")
STEP_ID = re.compile(r"\d+\.\d+")
NUMBERING_IDS_SHOWN = 8
UPDATED = re.compile(r"^Updated:\s*(\d{4}-\d{2}-\d{2})")
STATE_LINE = re.compile(r"^State:\s*([a-z-]+)")
SPLIT_TARGET = re.compile(r"^(NOTES\.md|notes/[^/]+\.md|drop)$")
PLAN_SECTIONS_SHOWN = ("Verify", "Decide by", "Decisions")
PLAN_SECTIONS_SUMMARIZED = ("Phases", "Inbox")
SAVED_STATES = ("halted", "awaiting-approval", "mid-step")
DECISION_HEADS_LIMIT = 3000
DECISION_HEAD_WIDTH = 120
DECISIONS_LIMIT = 6000
PLAN_LIMIT_KB = 30
NOTES_LIMIT_KB = 60
STALE_DAYS = 5
STATUS_LINES = 40
LOG_LINES = 5
CHECKS_FILE = "checks.jsonl"
CHECK_FIELDS = ("time", "check", "result", "head", "scope", "files")
CHANGED_FILES_SHOWN = 8


def run_git(directory, *args, strip=True):
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), *args],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() if strip else result.stdout


def find_root(directory):
    top = run_git(directory, "rev-parse", "--show-toplevel")
    if top:
        return Path(top)
    directory = Path(directory)
    for folder in (directory, *directory.parents):
        if (folder / TASKS).is_dir():
            return folder
    return directory


def find_task(directory):
    tasks = find_root(directory) / TASKS
    branch = run_git(directory, "symbolic-ref", "--short", "HEAD")
    if branch:
        folder = tasks / branch.replace("/", "-")
        if folder.is_dir():
            return folder
    active = tasks / "ACTIVE"
    if active.is_file():
        slug = read_active(active)
        if slug and (tasks / slug).is_dir():
            return tasks / slug
    return None


def read_active(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[0].strip() if lines else ""


def read_lines(path):
    if not path.is_file():
        return []
    return path.read_text(encoding="utf-8").splitlines()


def format_size(characters):
    return f"{characters / 1000:.1f}k"


def format_kilobytes(path):
    return f"{math.ceil(path.stat().st_size / 1024)} KB"


def measure(lines):
    return sum(len(line) + 1 for line in lines)


def find_headings(lines):
    """Return (level, title, start, end) per heading; lines[start:end] is the section."""
    marks = []
    in_fence = False
    for index, line in enumerate(lines):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        match = None if in_fence else HEADING.match(line)
        if match:
            marks.append((len(match.group(1)), match.group(2), index))
    headings = []
    for position, (level, title, start) in enumerate(marks):
        end = len(lines)
        for later_level, _, later_start in marks[position + 1:]:
            if later_level <= level:
                end = later_start
                break
        headings.append((level, title, start, end))
    return headings


def strip_blank_tail(lines):
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    return lines[:end]


def is_comment(line):
    return line.lstrip().startswith("<!--")


def split_plan(lines):
    """Return the header lines and a dict of level-2 title to (start, end)."""
    sections = {}
    header_end = len(lines)
    for level, title, start, end in find_headings(lines):
        if level != 2:
            continue
        header_end = min(header_end, start)
        sections.setdefault(title, (start, end))
    return lines[:header_end], sections


def parse_phases(lines):
    """Return (id, mark, lines) per phase of a Phases section body."""
    phases = []
    for line in lines:
        match = PHASE.match(line)
        if match:
            phases.append((match.group(1), match.group(2).lower(), [line]))
        elif phases and not is_comment(line):
            phases[-1][2].append(line)
    return [(phase_id, mark, strip_blank_tail(body)) for phase_id, mark, body in phases]


def is_closed(mark):
    return mark in ("x", "-")


def find_current_phase(phases):
    for index, (_, mark, _) in enumerate(phases):
        if not is_closed(mark):
            return index
    return None


def parse_steps(body):
    """Return (id, mark) per step line of one phase body."""
    steps = []
    for line in body[1:]:
        match = STEP.match(line)
        if not match:
            continue
        mark = match.group("before") or match.group("after")
        if mark is not None:
            steps.append((match.group("id"), mark.lower()))
    return steps


def find_numbering_problems(phases):
    """Return warnings for open ids outside `<n>` and `<n>.<m>` and for jumps in the phase numbers."""
    problems = []
    open_ids = [phase_id for phase_id, mark, _ in phases if not is_closed(mark) and not PHASE_ID.fullmatch(phase_id)]
    for _, _, body in phases:
        open_ids += [step_id for step_id, mark in parse_steps(body)
                     if not is_closed(mark) and not STEP_ID.fullmatch(step_id)]
    if open_ids:
        shown = ", ".join(open_ids[:NUMBERING_IDS_SHOWN])
        more = f" and {len(open_ids) - NUMBERING_IDS_SHOWN} more" if len(open_ids) > NUMBERING_IDS_SHOWN else ""
        problems.append(f"! Numbering: open entries {shown}{more} break the phase `<n>` and step `<n>.<m>` format;"
                        " renumber them at the next phase planning.")
    numbers = [int(phase_id) for phase_id, _, _ in phases if PHASE_ID.fullmatch(phase_id)]
    for previous, current in zip(numbers, numbers[1:]):
        if current != previous + 1:
            problems.append(f"! Numbering: phase numbers jump from {previous} to {current}.")
    return problems


def describe_position(phases, current):
    phase_id, _, body = phases[current]
    title = body[0].split("]", 1)[1].strip() if "]" in body[0] else body[0]
    last_id = phases[-1][0]
    total = last_id if PHASE_ID.fullmatch(last_id) else str(len(phases))
    position = f"Position: phase {phase_id} of {total}: {shorten(title, 80)}"
    steps = parse_steps(body)
    open_steps = [index for index, (_, mark) in enumerate(steps) if not is_closed(mark)]
    if open_steps:
        index = open_steps[0]
        position += f"; next step {steps[index][0]} ({index + 1} of {len(steps)})"
    return position


def parse_inbox(lines):
    entries = []
    for line in lines:
        if not line.strip() or is_comment(line):
            continue
        if line.startswith("- "):
            entries.append(line[2:].strip())
        elif entries:
            entries[-1] += " " + line.strip()
    return entries


def shorten(text, width):
    return text if len(text) <= width else text[:width - 3] + "..."


def build_decision_heads(section):
    heads = [line[2:].strip() for line in section[1:] if line.startswith("- ")]
    return [
        f"## Decisions: {len(heads)} entries, {format_size(measure(section))}, first lines only;"
        " full text: taskview.py section PLAN.md Decisions",
        *(f"- {shorten(head, DECISION_HEAD_WIDTH)}" for head in heads),
    ]


def describe_git(directory):
    branch = run_git(directory, "symbolic-ref", "--short", "HEAD")
    if branch is None and run_git(directory, "rev-parse", "--git-dir") is None:
        return f"Git: not a git repo ({directory})"
    sha = run_git(directory, "rev-parse", "--short", "HEAD") or "no commits"
    changes = run_git(directory, "status", "--porcelain") or ""
    count = len([line for line in changes.splitlines() if line.strip()])
    return f"Git: {branch or 'detached'} @ {sha}, {count} changed files"


def list_phase_notes(folder, phase_id):
    notes = folder / "notes"
    if not notes.is_dir():
        return [], 0
    files = sorted(notes.glob("*.md"), key=lambda path: get_natural_key(path.stem))
    own = [path for path in files if path.stem == phase_id or path.stem.startswith(phase_id + ".")]
    return own, len(files) - len(own)


def get_natural_key(text):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text)]


def describe_notes_file(path):
    lines = read_lines(path)
    headings = find_headings(lines)
    title = headings[0][1] if headings else "(no heading)"
    return f"  notes/{path.name}  {format_size(measure(lines))}  {title}"


def build_resume(folder, directory, with_status):
    out = [f"Task: {folder}", describe_git(directory)]
    if with_status:
        out += ["", "# STATUS.md", *read_lines(folder / "STATUS.md")[:STATUS_LINES]]

    plan = read_lines(folder / "PLAN.md")
    header, sections = split_plan(plan)
    out += ["", "# PLAN.md", *strip_blank_tail(header)]
    for title in PLAN_SECTIONS_SHOWN:
        if title not in sections:
            continue
        start, end = sections[title]
        if title == "Decisions" and measure(plan[start:end]) > DECISION_HEADS_LIMIT:
            out += ["", *build_decision_heads(plan[start:end])]
        else:
            out += ["", *strip_blank_tail(plan[start:end])]
    if "Decisions" in sections:
        start, end = sections["Decisions"]
        size = measure(plan[start:end])
        if size > DECISIONS_LIMIT:
            out.append(f"! Decisions are {format_size(size)}: move step-level decisions to their notes at sync.")

    skipped = [
        f"{title} {start + 1}-{end}"
        for title, (start, end) in sections.items()
        if title not in PLAN_SECTIONS_SHOWN + PLAN_SECTIONS_SUMMARIZED
    ]
    if skipped:
        out += ["", "Not printed (PLAN.md lines): " + "; ".join(skipped)]

    out += ["", "## Phases"]
    phase_id = None
    if "Phases" in sections:
        start, end = sections["Phases"]
        phases = parse_phases(plan[start + 1:end])
        current = find_current_phase(phases)
        for index, (each_id, _, body) in enumerate(phases):
            if current is not None and index == current:
                out += body
                phase_id = each_id
            elif current is None or index < current or index == current + 1:
                out.append(body[0])
        if current is None:
            out.append("All phases closed.")
        else:
            later = len(phases) - current - 2
            if later > 0:
                out.append(f"... {later} more phases")
            out.append(describe_position(phases, current))
        out += find_numbering_problems(phases)

    if "Inbox" in sections:
        start, end = sections["Inbox"]
        entries = parse_inbox(plan[start + 1:end])
        out += ["", f"## Inbox: {len(entries)} entries"]
        out += [f"- {entry}" for entry in entries]
        if entries:
            out.append("! Inbox not empty: place each item before the next step (SKILL.md § Inbox).")

    log = [line for line in read_lines(folder / "LOG.md")
           if line.strip() and not line.startswith("#") and not is_comment(line)]
    out += ["", f"# LOG.md, last {LOG_LINES}", *log[-LOG_LINES:]]

    out += ["", "# Notes"]
    if phase_id is not None:
        own, other = list_phase_notes(folder, phase_id)
        out += [describe_notes_file(path) for path in own]
        if other:
            out.append(f"  notes/: {other} files of other phases")
    notes = read_lines(folder / "NOTES.md")
    if notes:
        out.append(f"  NOTES.md  {format_size(measure(notes))}")
        for level, title, start, end in find_headings(notes):
            if level == 2:
                out.append(f"    {start + 1:>5}  {format_size(measure(notes[start:end])):>6}  {title}")
    out += ["", "Read more with: taskview.py section <file> <heading text>"]
    return out


def build_outline(lines):
    return [
        f"{start + 1:>5}  {format_size(measure(lines[start:end])):>6}  {'#' * level} {title}"
        for level, title, start, end in find_headings(lines)
    ]


def build_sections(lines, name, text):
    out = []
    covered_until = -1
    for level, title, start, end in find_headings(lines):
        if start < covered_until or text.lower() not in title.lower():
            continue
        out += [f"== {name}:{start + 1}-{end}", *strip_blank_tail(lines[start:end]), ""]
        covered_until = end
    return out


def build_status(folder):
    lines = read_lines(folder / "STATUS.md")
    if not lines:
        return []
    slug = folder.name
    return [f"Active task `{slug}`. Status from .claude/tasks/{slug}/STATUS.md:", *lines[:STATUS_LINES]]


def read_saved_state(status_path):
    for line in read_lines(status_path):
        match = STATE_LINE.match(line)
        if match and match.group(1) in SAVED_STATES:
            return match.group(1)
    return "halted"


def parse_changed_paths(porcelain):
    """Return the paths of `git status --porcelain -z` output; renames give their new path."""
    tokens = porcelain.split("\0")
    paths = []
    index = 0
    while index < len(tokens):
        entry = tokens[index]
        index += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if entry[0] in "RC":
            index += 1
    return paths


def find_newest_change(folder, directory):
    """Return the newest time of the task files, the changed repository files and the HEAD commit."""
    paths = [folder / "PLAN.md", folder / "LOG.md", folder / "NOTES.md", *(folder / "notes").glob("*")]
    times = []
    top = run_git(directory, "rev-parse", "--show-toplevel")
    if top:
        porcelain = run_git(directory, "status", "--porcelain", "-z", "--untracked-files=all", strip=False)
        changed = [Path(top) / path for path in parse_changed_paths(porcelain or "")]
        paths += [path for path in changed if not path.is_relative_to(folder.parent)]
        head_time = run_git(directory, "log", "-1", "--format=%ct")
        if head_time:
            times.append(int(head_time))
    times += [path.stat().st_mtime for path in paths if path.is_file()]
    return max(times, default=0)


def build_state(folder, directory):
    if folder is None:
        return ["state: none", "stale: no"]
    plan = read_lines(folder / "PLAN.md")
    _, sections = split_plan(plan)
    phases = []
    if "Phases" in sections:
        start, end = sections["Phases"]
        phases = parse_phases(plan[start + 1:end])
    status_path = folder / "STATUS.md"
    if phases and find_current_phase(phases) is None:
        state = "all-done"
    else:
        state = read_saved_state(status_path)
    stale = not status_path.is_file() or status_path.stat().st_mtime < find_newest_change(folder, directory)
    return [f"state: {state}", f"stale: {'yes' if stale else 'no'}"]


def read_exact_lines(path):
    """Split on newline only, so joining the lines with newline restores the file."""
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def check_split_map(ranges, line_count):
    problems = []
    covered = [0] * line_count
    for first, last, target in ranges:
        if not SPLIT_TARGET.match(target):
            problems.append(f"target is not NOTES.md, notes/<id>.md or drop: {target}")
        if not 1 <= first <= last <= line_count:
            problems.append(f"range {first}-{last} is outside lines 1-{line_count}")
            continue
        for index in range(first - 1, last):
            covered[index] += 1
    wrong = [index + 1 for index, count in enumerate(covered) if count != 1]
    if wrong:
        problems.append(f"lines not covered exactly once: {wrong[:20]} ({len(wrong)} in all)")
    return problems


def build_split(folder, source, map_path, write):
    source_path = folder / source
    if not source_path.is_file():
        sys.exit(f"No such file: {source_path}")
    lines = read_exact_lines(source_path)
    ranges = json.loads(map_path.read_text(encoding="utf-8"))
    problems = check_split_map(ranges, len(lines))
    if problems:
        sys.exit("\n".join(problems))
    targets = {}
    for first, last, target in ranges:
        targets.setdefault(target, []).extend(lines[first - 1:last])
    dropped = targets.pop("drop", [])
    existing = [name for name in targets if name != source and (folder / name).exists()]
    if existing:
        sys.exit(f"Targets exist: {existing}")

    out = [f"{source}: {len(lines)} lines, {format_size(measure(lines))}"]
    out += [
        f"  {name:<16} {len(body):>5} lines {format_size(measure(body)):>7}  {body[0][:60]}"
        for name, body in targets.items()
    ]
    if dropped:
        out.append(f"  drop {len(dropped)} lines: {[line for line in dropped if line.strip()]}")
    if not write:
        return out + ["Plan only; add --write to write the files."]

    backup = folder / "scratch" / f"{source.replace('/', '-')}.orig"
    if backup.exists():
        sys.exit(f"Backup exists: {backup}")
    backup.parent.mkdir(exist_ok=True)
    shutil.copy2(source_path, backup)
    (folder / "notes").mkdir(exist_ok=True)
    for name, body in targets.items():
        (folder / name).write_text("\n".join(body) + "\n", encoding="utf-8")
    if source not in targets:
        source_path.unlink()
    written = [line for name in targets for line in read_exact_lines(folder / name)]
    if Counter(written + dropped) != Counter(lines):
        sys.exit(f"Written files differ from {source} in lines; original at {backup}")
    return out + [f"Written; original kept at {backup}"]


def read_updated(status_path):
    for line in read_lines(status_path)[:10]:
        match = UPDATED.match(line)
        if match:
            try:
                return datetime.date.fromisoformat(match.group(1))
            except ValueError:
                break
    return datetime.date.fromtimestamp(status_path.stat().st_mtime)


def find_task_flags(folder, today):
    flags = []
    plan_path = folder / "PLAN.md"
    status_path = folder / "STATUS.md"
    if plan_path.is_file():
        plan = read_lines(plan_path)
        _, sections = split_plan(plan)
        if "Phases" in sections:
            start, end = sections["Phases"]
            phases = parse_phases(plan[start + 1:end])
            if phases and all(is_closed(mark) for _, mark, _ in phases):
                flags.append("all phases ticked, task not closed")
        if plan_path.stat().st_size > PLAN_LIMIT_KB * 1024:
            flags.append(f"PLAN.md {format_kilobytes(plan_path)}, over {PLAN_LIMIT_KB} KB")
    if status_path.is_file():
        age = (today - read_updated(status_path)).days
        if age > STALE_DAYS:
            flags.append(f"STATUS.md {age} days old")
    else:
        flags.append("no STATUS.md")
    notes = [folder / "NOTES.md", *sorted((folder / "notes").glob("*.md"))]
    for path in notes:
        if path.is_file() and path.stat().st_size > NOTES_LIMIT_KB * 1024:
            name = path.relative_to(folder)
            flags.append(f"{name} {format_kilobytes(path)}, over {NOTES_LIMIT_KB} KB")
    return flags


def describe_status_line(status_path, prefix):
    for line in read_lines(status_path):
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return "?"


def build_list(root, today):
    tasks = root / TASKS
    if not tasks.is_dir():
        return [f"No task folder: {tasks}"]
    active_path = tasks / "ACTIVE"
    active = read_active(active_path) if active_path.is_file() else None
    out = [f"Tasks in {tasks}"]
    if active == "":
        out.append("! ACTIVE is empty")
    elif active and not (tasks / active).is_dir():
        out.append(f"! ACTIVE names missing folder `{active}`")
    folders = sorted(
        path for path in tasks.iterdir()
        if path.is_dir() and path.name != "_done"
        and ((path / "PLAN.md").is_file() or (path / "STATUS.md").is_file())
    )
    for folder in folders:
        status = folder / "STATUS.md"
        marker = " (active)" if folder.name == active else ""
        out.append(f"- {folder.name}{marker} | updated {describe_status_line(status, 'Updated:')}"
                   f" | phase {describe_status_line(status, 'Phase:')}")
        out += [f"  ! {flag}" for flag in find_task_flags(folder, today)]
    return out


def get_claude_dir():
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured) if configured else Path.home() / ".claude"


def find_transcript(session_id, claude_dir):
    if not session_id:
        return None
    matches = sorted((claude_dir / "projects").glob(f"*/{session_id}.jsonl"))
    return matches[0] if matches else None


def parse_time(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def list_parts(record):
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []


def classify_record(record, question_ids):
    if record.get("type") == "assistant":
        return "work"
    if record.get("type") != "user":
        return "other"
    results = [part for part in list_parts(record) if part.get("type") == "tool_result"]
    if results and not any(part.get("tool_use_id") in question_ids for part in results):
        return "work"
    return "user"


def list_work_spans(lines):
    spans = []
    question_ids = set()
    work_start = None
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or record.get("isSidechain") or "timestamp" not in record:
            continue
        stamp = parse_time(record["timestamp"])
        for part in list_parts(record):
            if part.get("type") == "tool_use" and part.get("name") == "AskUserQuestion":
                question_ids.add(part.get("id"))
        kind = classify_record(record, question_ids)
        if kind == "work" and work_start is not None and stamp > work_start:
            spans.append((work_start, stamp))
        if kind != "other" and (work_start is None or stamp > work_start):
            work_start = stamp
    return spans


def count_minutes(spans, since):
    total = datetime.timedelta()
    for start, end in spans:
        overlap = end - max(start, since)
        if overlap > datetime.timedelta():
            total += overlap
    return math.ceil(total.total_seconds() / 60)


def read_log_time(folder):
    log_path = folder / "LOG.md"
    if not log_path.is_file():
        return datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    return datetime.datetime.fromtimestamp(log_path.stat().st_mtime, datetime.timezone.utc)


def build_minutes(transcript, since):
    if transcript is None or not transcript.is_file():
        return ["? min (no transcript found for this session)"]
    lines = transcript.read_text(encoding="utf-8", errors="replace").splitlines()
    minutes = count_minutes(list_work_spans(lines), since)
    return [f"{minutes} min (Claude working time since {since:%Y-%m-%d %H:%M} UTC)"]


def get_utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def normalize_scope(root, directory, paths):
    """Return the scope paths relative to the repository root; exit when one is missing or outside it."""
    scope = []
    for entry in paths:
        path = (directory / entry).resolve()
        if not path.exists():
            sys.exit(f"Scope path not found: {entry}")
        if not path.is_relative_to(root):
            sys.exit(f"Scope path outside the repository {root}: {entry}")
        scope.append(path.relative_to(root).as_posix())
    return scope


def list_scope_files(root, scope):
    """Return the root-relative files under the scope paths; inside git, ignored files are left out."""
    listed = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *scope, strip=False)
    if listed is not None:
        return sorted({name for name in listed.split("\0") if name})
    names = set()
    for entry in scope:
        path = root / entry
        if path.is_file():
            names.add(path.relative_to(root).as_posix())
        for folder, _, files in os.walk(path):
            names.update(Path(folder, name).relative_to(root).as_posix() for name in files)
    return sorted(names)


def hash_scope(root, scope):
    """Return a SHA-1 of the content of every existing file under the scope, keyed by root-relative path.

    Task folders are left out, so writing the ledger or task notes never changes a scope.
    """
    hashes = {}
    tasks_prefix = TASKS.as_posix() + "/"
    for name in list_scope_files(root, scope):
        path = root / name
        if path.is_file() and not name.startswith(tasks_prefix):
            hashes[name] = hashlib.sha1(path.read_bytes()).hexdigest()
    return hashes


def record_check(folder, root, name, result, scope):
    files = hash_scope(root, scope)
    if not files:
        sys.exit(f"No files under the scope: {' '.join(scope)}")
    entry = {
        "time": f"{get_utc_now():%Y-%m-%dT%H:%M}",
        "check": name,
        "result": result,
        "head": run_git(root, "rev-parse", "--short", "HEAD") or "",
        "scope": scope,
        "files": files,
    }
    with (folder / CHECKS_FILE).open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(entry) + "\n")
    return [f"recorded {name}: {result}; {len(files)} files under {' '.join(scope)}"]


def read_checks(folder):
    """Return the newest recorded run of each check, in the order the checks were first recorded."""
    newest = {}
    for number, line in enumerate(read_lines(folder / CHECKS_FILE), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            sys.exit(f"{CHECKS_FILE}:{number} is not JSON")
        missing = [field for field in CHECK_FIELDS if field not in entry]
        if missing:
            sys.exit(f"{CHECKS_FILE}:{number} lacks {', '.join(missing)}")
        newest[entry["check"]] = entry
    return newest


def describe_changes(recorded, current):
    changes = []
    for name in sorted(recorded.keys() | current.keys()):
        if name not in recorded:
            changes.append(f"{name} (added)")
        elif name not in current:
            changes.append(f"{name} (removed)")
        elif recorded[name] != current[name]:
            changes.append(name)
    if not changes:
        return "unchanged"
    shown = ", ".join(changes[:CHANGED_FILES_SHOWN])
    hidden = len(changes) - CHANGED_FILES_SHOWN
    more = f" and {hidden} more" if hidden > 0 else ""
    return f"changed: {shown}{more}"


def build_check_list(folder, root, name):
    checks = read_checks(folder)
    if not checks:
        return [f"no recorded checks in {folder / CHECKS_FILE}"]
    if name:
        if name not in checks:
            return [f"no recorded run of {name}; recorded: {', '.join(checks)}"]
        checks = {name: checks[name]}
    out = []
    for check, entry in checks.items():
        state = describe_changes(entry["files"], hash_scope(root, entry["scope"]))
        head = entry["head"] or "no commit"
        out.append(f"{check}: {entry['result']} at {entry['time']} UTC on {head}, scope {' '.join(entry['scope'])}; {state}")
    return out


def resolve_or_exit(directory):
    folder = find_task(directory)
    if folder is None:
        root = find_root(directory)
        sys.exit(f"No task: no branch folder and no ACTIVE under {root / TASKS}")
    return folder


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dir", type=Path, default=Path.cwd(), help="directory to resolve the task from")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    resume = commands.add_parser("resume", parents=[common], help="plan header, current phase, log tail, notes index")
    resume.add_argument("--status", action="store_true", help="print STATUS.md first")
    section = commands.add_parser("section", parents=[common], help="print sections whose heading contains text")
    section.add_argument("file", help="file relative to the task folder, e.g. NOTES.md or notes/4.13.md")
    section.add_argument("text", nargs="?", help="text the heading contains, case ignored")
    section.add_argument("--outline", action="store_true", help="print headings with line and size instead")
    commands.add_parser("status", parents=[common], help="STATUS.md block for the SessionStart hook")
    commands.add_parser("state", parents=[common], help="state class and staleness for the menu")
    listing = commands.add_parser("list", parents=[common], help="tasks of the repo with their flags")
    listing.add_argument("--root", type=Path, help="repo root holding .claude/tasks")
    split = commands.add_parser("split", parents=[common], help="split a notes file into notes/<id>.md by line ranges")
    split.add_argument("map", type=Path, help="JSON list of [first line, last line, target], 1-based and inclusive")
    split.add_argument("--source", default="NOTES.md", help="file to split, relative to the task folder")
    split.add_argument("--write", action="store_true", help="write the files; without it only print the plan")
    minutes = commands.add_parser("minutes", parents=[common], help="Claude time of this session since the last LOG.md write")
    minutes.add_argument("--transcript", type=Path, help="session transcript; default from CLAUDE_CODE_SESSION_ID")
    minutes.add_argument("--since", type=parse_time, help="ISO time to count from; default LOG.md change time")
    check = commands.add_parser("check", help="record slow check runs and show whether their scope changed since")
    check_commands = check.add_subparsers(dest="check_command", required=True)
    check_record = check_commands.add_parser("record", parents=[common], help=f"append a run to {CHECKS_FILE}")
    check_record.add_argument("name", help="check name, e.g. 'Windows suite'")
    check_record.add_argument("result", help="result line, e.g. '1160 passed, 70 skipped'")
    check_record.add_argument("paths", nargs="+", help="scope: files and folders whose change can alter the result")
    check_list = check_commands.add_parser("list", parents=[common], help="newest run per check and the files changed since")
    check_list.add_argument("name", nargs="?", help="only this check")
    args = parser.parse_args(argv)
    directory = args.dir.resolve()

    if args.command == "status":
        folder = find_task(directory)
        out = build_status(folder) if folder else []
    elif args.command == "state":
        out = build_state(find_task(directory), directory)
    elif args.command == "list":
        out = build_list(args.root or find_root(directory), datetime.date.today())
    elif args.command == "resume":
        out = build_resume(resolve_or_exit(directory), directory, args.status)
    elif args.command == "split":
        out = build_split(resolve_or_exit(directory), args.source, args.map.resolve(), args.write)
    elif args.command == "minutes":
        since = args.since or read_log_time(resolve_or_exit(directory))
        transcript = args.transcript or find_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID"), get_claude_dir())
        out = build_minutes(transcript, since)
    elif args.command == "check":
        folder = resolve_or_exit(directory)
        root = find_root(directory).resolve()
        if args.check_command == "record":
            scope = normalize_scope(root, directory, args.paths)
            out = record_check(folder, root, args.name, args.result, scope)
        else:
            out = build_check_list(folder, root, args.name)
    else:
        if not args.outline and not args.text:
            parser.error("section needs heading text or --outline")
        path = resolve_or_exit(directory) / args.file
        lines = read_lines(path)
        if not lines:
            sys.exit(f"No such file or empty: {path}")
        if args.outline:
            out = build_outline(lines)
        else:
            out = build_sections(lines, args.file, args.text)
            if not out:
                print(f"No heading in {args.file} contains '{args.text}'. Headings:", file=sys.stderr)
                print("\n".join(build_outline(lines)), file=sys.stderr)
                return 1
    if out:
        print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
