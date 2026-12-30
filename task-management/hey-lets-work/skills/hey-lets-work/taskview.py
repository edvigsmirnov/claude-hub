#!/usr/bin/env python3
"""Print the parts of a task folder that a step needs.

Commands: resume, section, status, state, progress, list, switch, split, minutes, growth, check, phase, step, gate, handoff,
hook.
Tasks live in the main worktree's .claude/tasks, which every worktree of the repository shares. The task folder is
the first that exists of: the --task slug, the slug this Claude Code process was pinned to by `switch` or `resume`,
the folder named after the branch, then the slug named in .claude/tasks/ACTIVE.
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple

TASKS = Path(".claude") / "tasks"
PROJECT_RULES = Path(".claude") / "workflow.md"
ACTIONS = Path(__file__).resolve().parent / "actions"
HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
PHASE = re.compile(r"^(\d[0-9A-Za-z]*)\.\s+\[(.)\]")
# Also ids with a letter or a third level, such as "4.2b" and "4.2b.1", which plans may hold against the numbering rule.
STEP_ID_FORM = r"\d[0-9A-Za-z]*(?:\.[0-9A-Za-z]+)+"
STEP = re.compile(
    rf"^\s*-\s+(?:\[(?P<before>.)\]\s+)?(?P<id>{STEP_ID_FORM})(?:\s+\[(?P<after>.)\])?(?:\s|$)"
)
# A step id in running text; the id in a path such as "notes/4.2.md" names a file, not the step.
STEP_MENTION = re.compile(rf"(?<![\w./]){STEP_ID_FORM}")
STEP_KIND = r"(?:research|design|build|review)"
# A tag before a step's name: "[build]", "(done ...)", "research: 14, 15 —", "build (depth: code) —", "review:".
STEP_TAG = re.compile(rf"^(?:\[[^\]]*\]|\([^)]*\)|(?:research|follows):[^—]*—|{STEP_KIND}(?:\s*\([^)]*\))?\s+—|{STEP_KIND}:)\s*")
STEP_NAME_END = re.compile(r" — |:(?:\s|$)")
STEP_NAME_WIDTH = 40
# Where the plan panel ends a name that goes on without a dash or colon: "Observer; closed 2026-01-15", "Key review (~58k)".
PANEL_NAME_END = re.compile(r" \(|[;.](?:\s|$)")
PANEL_NAME_WIDTH = 120
LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+\.)\s")
# The kind a step line names right after its id, such as "- 2.1 [ ] research (depth: code) — ..."; an id or a notes file
# after "research:" names the research a build step rests on, not the step's kind.
LEADING_STEP_KIND = re.compile(
    rf"{STEP.pattern}\s*(?P<kind>{STEP_KIND})(?:\s*\([^)]*\))?(?:\s+—|:(?!\s*(?:\d|notes/)))"
)
# The words by which a step says that the review gate of its phase runs in it. They stand as an item of their own,
# as in "— review gate —" or "README, then the review gate"; within a sentence they only mention a gate.
REVIEW_GATE_TAG = re.compile(
    r"(?:[\]\d—–;:,(-]|\b(?:and|then))\s*(?:the\s+)?(?:review gate|gate review)(?=\s*(?:[—–;:,.)-]|of\b|$))", re.I
)
PER_STEP = re.compile(r"^Approach:\s*per-step\b")
RULE_FILES = {"research": "research.md", "design": "research.md", "review": "review.md"}
PHASE_ID = re.compile(r"\d+")
STEP_ID = re.compile(r"\d+\.\d+")
NUMBERING_IDS_SHOWN = 8
# The step cap of actions/plan.md § Numbering: a default without a measured source.
PHASE_STEP_CAP = 12
UPDATED = re.compile(r"^Updated:\s*(\d{4}-\d{2}-\d{2})")
FIRST_ESTIMATE = re.compile(r"^First estimate:\s*(.*\S)")
# The time field of a LOG.md line: "date | phase.step | <minutes> min | ...".
LOG_MINUTES = re.compile(r"^[^|]*\|[^|]*\|\s*(\d+) min\s*\|")
LOG_ENTRY_ID = re.compile(r"^[^|]*\|([^|]*)\|")
LOG_ENTRY_LIMIT = 160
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
PHASES_FILE = "phases.jsonl"
PHASE_RECORD_FIELDS = ("event", "phase", "kind", "time", "commit", "tree", "steps")
PHASE_KIND = re.compile(r"[a-z]+")
SNAPSHOT_TIMEOUT_SECONDS = 60
ESTIMATE_TIMEOUT_SECONDS = 120
ESTIMATE_SIZES = re.compile(r"^estimate: reading ~\S+ tokens, code ~(\S+), other work ~(\S+); sessions (\d+) ", re.M)
REVIEW_SKILL = "hey-review-my-work"
BUILD_TAG = re.compile(r"(?:^|\s)(?:follows|research):\s*\S")
APPROACH_REVIEW = re.compile(r"^Approach:.*?;\s*review:\s*((?:none|in)\b.*)$")
PINS = ".pins"
IDLE_AFTER_MINUTES = 15
PROC = Path("/proc")
PROC_START_FIELD = 22
PICK_TASKS = 4
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit", "Bash", "Agent", "Task")
DESKTOP_ENTRYPOINT = "claude-desktop"
SESSIONS_LINE = re.compile(r"^Sessions:\s*(auto|manual)\b(?:.*\bmax\s+(\d+))?")
REVIEW_FIXES_LINE = re.compile(r"^Review fixes:\s*(ask|auto)\b")
REVIEW_FIXES_RULES = {
    "ask": "review fixes: ask (apply none before the user names the findings to fix)",
    "auto": "review fixes: auto (apply the saved patches; only an open question waits for the user)",
}
SESSIONS_FILE = "sessions.json"
FOR_USER_FILE = "notes/for-user.md"
SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]+$")
SESSION_RECORD_DAYS = 30
# Background task states that no longer run; any other state, known or not, holds the handoff.
FINISHED_TASK_STATES = {"completed", "failed", "killed", "stopped"}
# Monitors watch for events until they are stopped, such as the live-update monitors the artifacts server arms on
# every publish, so a running monitor never holds the handoff.
WATCHER_TASK_TYPES = {"monitor"}
RUN_NAME_WIDTH = 80
RUN_COMMAND_WIDTH = 300
RUNNING_COMMANDS_QUESTION = """Automatic sessions, not a message from the user: the next session starts only after \
these background commands have ended:
{runs}
Decide for each one:
- Nothing needs its result, as with a hung search or a loop that waits for something finished: stop it with TaskStop.
- It stays open for the next session, as with a build, a server or an Editor: name it in STATUS.md, then run \
`taskview.py handoff --keep` with the ID of every command that stays open.
- This session needs its result: leave it running. When the result arrives, save it and run `taskview.py handoff` again.
Then end the turn with the same one line as before."""
# A plugin that loads this soon after a turn end stands in for the plugin version it replaced, which could not finish
# the handoff; a session that is opened again later never goes on by itself.
RELOAD_AGE_MAX_SECONDS = 60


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


def find_store_root(directory):
    """Return the folder whose .claude/tasks holds the tasks of every worktree of the repository.

    That is the main worktree. A repository without one (bare, submodule, separate git dir) uses find_root.
    """
    worktrees = list_worktrees(directory)
    if worktrees:
        main = worktrees[0]
        if not main.is_bare and (main.path / ".git").is_dir():
            return main.path
    return find_root(directory)


class Worktree(NamedTuple):
    path: Path
    branch: str | None
    is_bare: bool


def list_worktrees(directory):
    """Return the worktrees of the repository, the main worktree first; empty outside git."""
    listing = run_git(directory, "worktree", "list", "--porcelain")
    worktrees = []
    for entry in (listing or "").split("\n\n"):
        lines = entry.splitlines()
        if not lines or not lines[0].startswith("worktree "):
            continue
        branch = next((line.removeprefix("branch refs/heads/") for line in lines
                       if line.startswith("branch refs/heads/")), None)
        worktrees.append(Worktree(Path(lines[0].removeprefix("worktree ")), branch, "bare" in lines))
    return worktrees


class Resolution(NamedTuple):
    """The task a command works on: its folder (None when no rule matched), the rule that matched, and the pins of
    other sessions that run a turn on the same task."""
    folder: Path | None
    source: str | None
    holders: list


def get_session_pid():
    """Return CLAUDE_PID, the Claude Code process that runs this command, or None outside Claude Code."""
    text = os.environ.get("CLAUDE_PID", "")
    return int(text) if text.isdigit() else None


def find_slug_folder(tasks, slug):
    if not slug or slug != Path(slug).name or slug.startswith("."):
        return None
    folder = tasks / slug
    return folder if folder.is_dir() else None


def find_matching_rule(directory, tasks, pins, requested):
    if requested is not None:
        return find_slug_folder(tasks, requested), "argument"
    own_pin = pins.get(get_session_pid())
    if own_pin:
        folder = find_slug_folder(tasks, own_pin["slug"])
        if folder:
            return folder, "pin"
    branch = run_git(directory, "symbolic-ref", "--short", "HEAD")
    if branch:
        folder = find_slug_folder(tasks, branch.replace("/", "-"))
        if folder:
            return folder, "branch"
    active = tasks / "ACTIVE"
    if active.is_file():
        folder = find_slug_folder(tasks, read_active(active))
        if folder:
            return folder, "active"
    return None, None


def resolve_task(directory, requested=None):
    """Resolve the task by the first rule that matches: the requested slug, the live pin of this Claude Code
    process, the folder named after the branch of `directory`, then ACTIVE. A requested slug that has no folder
    resolves to no task."""
    tasks = find_store_root(directory) / TASKS
    pins = read_live_pins(tasks)
    folder, source = find_matching_rule(directory, tasks, pins, requested)
    if folder is None:
        return Resolution(None, None, [])
    own_pid = get_session_pid()
    now = get_utc_now()
    holders = [pin for pid, pin in pins.items()
               if pid != own_pid and pin["slug"] == folder.name and is_pin_busy(pin, now)]
    return Resolution(folder, source, holders)


def describe_holder(pin):
    who = pin.get("title_set") or f"session {pin.get('session_id') or '?'}"
    return (f"Held by: pid {pin['pid']}, {who}, checkout {pin.get('checkout') or '?'},"
            f" since {format_pin_minute(pin.get('time'))} UTC")


def is_desktop_session():
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT") == DESKTOP_ENTRYPOINT


def describe_session_name(slug, recorded_title):
    """The desktop app sends its generated title to the hooks as the session name, so only the model can replace it,
    through the app's session tools, which tell a generated title from one the user set. A title this rule set
    before counts as set by the user in the app, so the line names it."""
    earlier = ""
    if recorded_title and recorded_title != slug:
        earlier = f", or the title is `{recorded_title}`, which this rule set,"
    return (f"Session name: do this first. Run mcp__ccd_session_mgmt__get_session with `self`; when its label marks"
            f" the title as auto-generated{earlier} and the title is not `{slug}`, run"
            f" mcp__ccd_session_mgmt__set_session_title with `self` and `{slug}`.")


def format_utc(moment):
    return f"{moment:%Y-%m-%dT%H:%M:%S}"


def parse_pin_time(text):
    """Return a pin time field as an aware UTC datetime, or None when it is missing or unreadable."""
    try:
        return datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def format_pin_minute(text):
    return text[:16] if text else "?"


def read_transcript_time(pin):
    try:
        modified = Path(pin["transcript"]).stat().st_mtime
    except (KeyError, TypeError, OSError):
        return None
    return datetime.datetime.fromtimestamp(modified, datetime.timezone.utc)


def is_pin_busy(pin, now):
    """Return whether the pinned session runs a turn: a prompt or a take marked it busy and no Stop hook ended the
    turn since. A Stop hook that never came (an interrupted turn, a session started before the hook existed) ends
    the turn once neither the turn start nor the transcript changed for IDLE_AFTER_MINUTES."""
    if not pin.get("busy"):
        return False
    times = [moment for moment in (parse_pin_time(pin.get("turn_start")), read_transcript_time(pin)) if moment]
    if not times:
        return False
    return now - max(times) < datetime.timedelta(minutes=IDLE_AFTER_MINUTES)


def read_active(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[0].strip() if lines else ""


def read_process_start(pid):
    """Return the start time of a running process as text, or None when it does not run.

    The text is only compared with an earlier read on the same machine: clock ticks from /proc, else `ps` output.
    """
    stat_path = PROC / str(pid) / "stat"
    if PROC.is_dir():
        try:
            stat = stat_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        fields_after_name = stat.rsplit(")", 1)[-1].split()
        return fields_after_name[PROC_START_FIELD - 3]
    try:
        result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None


def is_pin_live(pin):
    return read_process_start(pin["pid"]) == pin["start"]


def write_pin(tasks, pin):
    """Write the pin of the Claude Code process `pin["pid"]` with that process's start time; return the written pin,
    or None when the process does not run.

    Each process writes only its own file, through a rename, so concurrent sessions need no lock.
    """
    pid = pin["pid"]
    start = read_process_start(pid)
    if start is None:
        return None
    pin = {**pin, "start": start}
    folder = tasks / PINS
    folder.mkdir(parents=True, exist_ok=True)
    write_json_file(folder / f"{pid}.json", pin)
    return pin


def write_json_file(path, data):
    """Write `data` as JSON through a renamed temporary file, so a reader never sees half a file."""
    partial = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    partial.write_text(json.dumps(data) + "\n", encoding="utf-8")
    os.replace(partial, path)


def take_task(tasks, slug, pid, session_id, checkout, transcript):
    """Pin the Claude Code process `pid` to the task `slug` as busy, since taking a task happens inside a turn.

    Return the pin, or None when the process does not run. The session title the hooks set is kept; a pin already
    on `slug` also keeps its take time.
    """
    own_pin = read_live_pins(tasks).get(pid) or {}
    now = format_utc(get_utc_now())
    taken = own_pin.get("time") if own_pin.get("slug") == slug else None
    return write_pin(tasks, {
        "slug": slug,
        "pid": pid,
        "session_id": session_id,
        "checkout": str(checkout),
        "title_set": own_pin.get("title_set"),
        "time": taken or now,
        "busy": True,
        "turn_start": now,
        "turn_end": own_pin.get("turn_end"),
        "transcript": str(transcript) if transcript else None,
    })


def take_resolved_task(directory, folder):
    """Pin this Claude Code session to the task in `folder`; return the pin, or None outside Claude Code."""
    pid = get_session_pid()
    if pid is None:
        return None
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    transcript = find_transcript(session_id, get_claude_dir())
    return take_task(folder.parent, folder.name, pid, session_id, find_root(directory), transcript)


def read_live_pins(tasks):
    """Return the pins of running processes by pid; delete the files of pins whose process ended."""
    pins = {}
    for path in sorted((tasks / PINS).glob("*.json")):
        try:
            pin = json.loads(path.read_text(encoding="utf-8"))
            live = is_pin_live(pin)
        except (OSError, ValueError, TypeError, KeyError):
            live = False
        if live:
            pins[pin["pid"]] = pin
        else:
            path.unlink(missing_ok=True)
    return pins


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


def find_size_problems(phases):
    """Return a warning per open phase whose step entries, closed and dropped ones included, pass the step cap."""
    return [
        f"! Phase: phase {phase_id} has {len(parse_steps(body))} steps, over the cap of {PHASE_STEP_CAP}; move a group"
        " of steps with its own goal into a new phase (actions/plan.md § Numbering)."
        for phase_id, mark, body in phases
        if not is_closed(mark) and len(parse_steps(body)) > PHASE_STEP_CAP
    ]


def split_step_texts(body):
    """Return the phase's own lines and (id, mark, text) per step, each text joined with its continuation lines."""
    own, steps = [], []
    for line in body:
        match = STEP.match(line)
        mark = (match.group("before") or match.group("after")) if match else None
        if mark:
            steps.append([match.group("id"), mark.lower(), line])
        elif steps:
            steps[-1][2] += " " + line.strip()
        else:
            own.append(line)
    return own, [tuple(step) for step in steps]


def find_build_problems(phases):
    """Return a warning naming open build phases and their open steps that carry neither follows: nor research:."""
    untagged = []
    for phase_id, mark, body in phases:
        if is_closed(mark) or read_phase_kind(body) != "build":
            continue
        own, steps = split_step_texts(body)
        if not BUILD_TAG.search(" ".join(own)):
            untagged.append(phase_id)
        untagged += [step_id for step_id, step_mark, text in steps
                     if not is_closed(step_mark) and not BUILD_TAG.search(text) and not is_review_step(text)]
    if not untagged:
        return []
    shown = ", ".join(untagged[:NUMBERING_IDS_SHOWN])
    more = f" and {len(untagged) - NUMBERING_IDS_SHOWN} more" if len(untagged) > NUMBERING_IDS_SHOWN else ""
    return [f"! Build: {shown}{more} name neither follows: nor research:; add the pattern or a research step first"
            " (actions/plan.md § Pattern or research)."]


def is_review_step(text):
    """Return whether the review gate of the phase runs in the step with this plan text."""
    kind = LEADING_STEP_KIND.match(text)
    return bool(REVIEW_GATE_TAG.search(text)) or (kind is not None and kind.group("kind") == "review")


def find_unplanned_reviews(folder, phases):
    """Return a warning per open build phase with steps of which none says that the phase's review runs in it."""
    if read_review_placement(folder):
        return []
    return [
        f"! Review: no step of phase {phase_id} names its review, so the plan and its panel do not show it; add"
        " \"— review gate —\" to the closing step or write a step for it (actions/plan.md § Review in the plan)."
        for phase_id, mark, body in phases
        if not is_closed(mark) and read_phase_kind(body) == "build" and parse_steps(body)
        and not any(step_mark != "-" and is_review_step(text) for _, step_mark, text in split_step_texts(body)[1])
    ]


def find_gate_problems(folder, phases):
    """Return a warning per closed build phase that recorded its start but no review gate."""
    if read_review_placement(folder):
        return []
    started = {entry["phase"] for entry in read_phase_records(folder) if entry["event"] == "start"}
    gated = read_checks(folder)
    return [
        f"! Gate: phase {phase_id} closed without a review gate; run it and record it with taskview.py gate record."
        for phase_id, mark, body in phases
        if mark == "x" and read_phase_kind(body) == "build" and phase_id in started
        and get_gate_check_name(phase_id) not in gated
    ]


def find_rule_files(folder, body):
    """Return the names of the rule files in actions/ that the current phase or its next step needs."""
    _, steps = split_step_texts(body)
    texts = [text for _, mark, text in steps if not is_closed(mark)]
    step_kind = LEADING_STEP_KIND.match(texts[0]) if texts else None
    kinds = {read_phase_kind(body), step_kind.group("kind") if step_kind else ""}
    if texts and is_review_step(texts[0]):
        kinds.add("review")
    names = {RULE_FILES[kind] for kind in kinds if kind in RULE_FILES}
    header, _ = split_plan(read_lines(folder / "PLAN.md"))
    if "build" in kinds and any(PER_STEP.match(line) for line in header):
        names.add(RULE_FILES["research"])
    return sorted(names)


def describe_rule_files(folder, body):
    """Return a line naming the rule files to read before the next step, or nothing for a plain build step."""
    paths = [str(ACTIONS / name) for name in find_rule_files(folder, body)]
    return [f"! Rules: read {' and '.join(paths)} before the next step."] if paths else []


def describe_due_gate(folder, root, phase_id, body):
    """Return a warning when the current build phase's change since its last gate makes a gate due."""
    if read_phase_kind(body) != "build" or find_gate_base(folder, phase_id) is None:
        return []
    verdict = build_gate(folder, root, phase_id)[0]
    if not verdict.startswith("gate: due"):
        return []
    return [f"! Gate: phase {phase_id} {verdict.removeprefix('gate: ')}; run the review gate at this step end, by"
            f" {ACTIONS / RULE_FILES['review']}."]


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
        step_id = steps[index][0]
        name = get_step_name(body, step_id)
        label = f"{step_id}, {name}" if name else step_id
        position += f"; next step {label} ({index + 1} of {len(steps)})"
    return position


def get_step_name(body, step_id):
    """Return the start of a step's text, without the tags before it, up to the first " — " or colon: the name a
    report gives beside the step id, since a bare id means nothing to a reader who did not write the plan. Empty for
    a step without text."""
    for line in body[1:]:
        match = STEP.match(line)
        if match and match.group("id") == step_id:
            return shorten(read_entry_name(line[match.end():]), STEP_NAME_WIDTH)
    return ""


def read_entry_name(text):
    """Return the name in a phase's or step's text: without the tags before it, up to the first " — " or colon."""
    text = text.strip()
    while tag := STEP_TAG.match(text):
        text = text[tag.end():]
    return STEP_NAME_END.split(text, maxsplit=1)[0].strip()


def get_panel_name(text):
    """Return an entry's name as the plan panel shows it: also without the remarks after it, and with a capital first
    letter unless the first word holds more than letters, as code, a path or a name such as `done-when` does."""
    name = PANEL_NAME_END.split(read_entry_name(text), maxsplit=1)[0]
    first_word = name.split(" ", 1)[0].rstrip(",")
    name = name[:1].upper() + name[1:] if first_word.isalpha() else name
    return shorten(name, PANEL_NAME_WIDTH)


def join_entry_text(lines, index, offset):
    """Return the text of the phase or step that starts on lines[index], from the offset on, with the lines it wraps
    onto, as one line."""
    parts = [lines[index][offset:].strip()]
    for line in lines[index + 1:]:
        if not line.strip() or LIST_ITEM.match(line):
            break
        parts.append(line.strip())
    return " ".join(parts)


def describe_progress(folder, directory, transcript):
    """Return the task's phases in order and the steps of the current one with their states (done, dropped, now,
    ahead), or None for a plan without phases. The first open entry is the current one."""
    phases = read_phases(folder)
    if not phases:
        return None
    current = find_current_phase(phases)
    steps = []
    if current is not None:
        body = phases[current][2]
        marks = dict(parse_steps(body))
        texts = {match.group("id"): join_entry_text(body, index, match.end())
                 for index, line in enumerate(body) if (match := STEP.match(line))}
        steps = describe_entries([(step_id, mark, texts[step_id]) for step_id, mark in marks.items()])
    entries = describe_entries([(phase_id, mark, join_entry_text(body, 0, body[0].index("]") + 1))
                                for phase_id, mark, body in phases])
    is_waiting = read_task_state(folder) == "awaiting-approval" and not is_status_stale(folder, directory, transcript)
    return {"slug": folder.name, "phases": entries, "steps": steps, "isWaitingForApproval": is_waiting}


def describe_entries(entries):
    """Return id, name and state per (id, mark, text) of the phases of a plan or the steps of a phase."""
    described = []
    has_current = False
    for entry_id, mark, text in entries:
        if is_closed(mark):
            state = "done" if mark == "x" else "dropped"
        else:
            state = "ahead" if has_current else "now"
            has_current = True
        described.append({"id": entry_id, "name": get_panel_name(text), "state": state})
    return described


def build_progress(directory):
    """Return the progress of the task this Claude Code session took, as one line of JSON for the plugin, with the
    files whose change can alter it; `null` for a session without a task. A task found only by the branch or ACTIVE
    does not count, since other work in the repository would show it too."""
    tasks = find_store_root(directory) / TASKS
    pid = get_session_pid()
    pin = read_live_pins(tasks).get(pid)
    folder = find_slug_folder(tasks, pin["slug"]) if pin else None
    if folder is None:
        return ["null"]
    transcript = find_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID"), get_claude_dir())
    progress = describe_progress(folder, directory, transcript)
    if progress is not None:
        progress["files"] = [str(folder / "PLAN.md"), str(folder / "STATUS.md"), str(tasks / PINS / f"{pid}.json")]
    return [json.dumps(progress)]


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


def count_items_for_user(folder):
    return sum(line.startswith("- ") for line in read_lines(folder / FOR_USER_FILE))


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


def describe_project_rules(directory):
    """Return the line that names the repository's workflow.md, or says that it has none, so nobody looks for it."""
    for root in (find_root(directory), find_store_root(directory)):
        path = root / PROJECT_RULES
        if path.is_file():
            return f"Project rules: read {path} first"
    return f"Project rules: none (no {PROJECT_RULES.as_posix()})"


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


def build_resume(folder, holders, directory, with_status, session_name_line=None):
    out = [f"Task: {folder}", *(describe_holder(pin) for pin in holders), describe_git(directory)]
    if session_name_line:
        out.append(session_name_line)
    out.append(describe_project_rules(directory))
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
            out += describe_phase_start(folder, phase_id, phases[current][2])
            out += describe_rule_files(folder, phases[current][2])
        out += find_numbering_problems(phases)
        out += find_size_problems(phases)
        out += find_build_problems(phases)
        out += find_unplanned_reviews(folder, phases)
        out += find_gate_problems(folder, phases)
        out += find_unticked_steps(folder, phases)
        if current is not None:
            out += describe_due_gate(folder, find_root(directory).resolve(), phase_id, phases[current][2])

    if "Inbox" in sections:
        start, end = sections["Inbox"]
        entries = parse_inbox(plan[start + 1:end])
        out += ["", f"## Inbox: {len(entries)} entries"]
        out += [f"- {entry}" for entry in entries]
        if entries:
            out.append("! Inbox not empty: place each item before the next step (SKILL.md § Inbox).")

    open_items = count_items_for_user(folder)
    if open_items:
        out += ["", f"For the user: {open_items} open item(s) in {FOR_USER_FILE}; show them at the next halt"
                    " (SKILL.md § For the user)."]

    log = read_log_entries(folder)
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


def read_log_entries(folder):
    return [line for line in read_lines(folder / "LOG.md")
            if line.strip() and not line.startswith("#") and not is_comment(line)]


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


def list_task_files(folder):
    return [folder / "PLAN.md", folder / "LOG.md", folder / "NOTES.md", *(folder / "notes").glob("*")]


def find_newest_task_file_change(folder):
    return max((path.stat().st_mtime for path in list_task_files(folder) if path.is_file()), default=0)


def is_session_edit(part):
    """Return whether a tool call can change repository files; taskview.py calls write task files only."""
    if part.get("type") != "tool_use" or part.get("name") not in EDIT_TOOLS:
        return False
    tool_input = part.get("input")
    command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
    return not (part.get("name") == "Bash" and "taskview.py" in str(command))


def find_last_session_edit(lines):
    """Return the epoch time of the last tool call in a session transcript that can change files, or 0."""
    newest = 0
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or record.get("type") != "assistant" or "timestamp" not in record:
            continue
        if any(is_session_edit(part) for part in list_parts(record)):
            newest = max(newest, parse_time(record["timestamp"]).timestamp())
    return newest


def find_newest_change(folder, directory, transcript=None):
    """Return the newest time of the task files and of the work they must describe.

    With this session's transcript, the work is this session's file-changing tool calls, so other sessions on the
    same checkout do not count. Without it, the work is the changed repository files and the HEAD commit.
    """
    if transcript is not None and transcript.is_file():
        lines = transcript.read_text(encoding="utf-8", errors="replace").splitlines()
        return max(find_newest_task_file_change(folder), find_last_session_edit(lines))
    paths = list_task_files(folder)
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


def read_phases(folder):
    plan = read_lines(folder / "PLAN.md")
    _, sections = split_plan(plan)
    if "Phases" not in sections:
        return []
    start, end = sections["Phases"]
    return parse_phases(plan[start + 1:end])


def are_all_phases_closed(folder):
    phases = read_phases(folder)
    return bool(phases) and find_current_phase(phases) is None


def read_task_state(folder):
    if are_all_phases_closed(folder):
        return "all-done"
    return read_saved_state(folder / "STATUS.md")


def is_status_stale(folder, directory, transcript):
    status_path = folder / "STATUS.md"
    return not status_path.is_file() or status_path.stat().st_mtime < find_newest_change(folder, directory, transcript)


def build_state(folder, directory, transcript=None):
    if folder is None:
        return ["state: none", "stale: no"]
    stale = is_status_stale(folder, directory, transcript)
    phases = read_phases(folder)
    return [f"state: {read_task_state(folder)}", f"stale: {'yes' if stale else 'no'}",
            *find_size_problems(phases), *find_build_problems(phases),
            *find_unplanned_reviews(folder, phases), *find_gate_problems(folder, phases),
            *find_unticked_steps(folder, phases)]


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
        if are_all_phases_closed(folder):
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


def read_status_worktree(folder):
    """Return the checkout path the `Worktree:` line of the task's STATUS.md names, or None without one."""
    worktree = describe_status_line(folder / "STATUS.md", "Worktree:").split(" (", 1)[0].strip()
    return None if worktree in ("", "?") else worktree


def list_task_folders(tasks):
    return sorted(
        path for path in tasks.iterdir()
        if path.is_dir() and path.name != "_done"
        and ((path / "PLAN.md").is_file() or (path / "STATUS.md").is_file())
    )


def describe_holder_column(slug, pins, own_pid):
    """Name another session that runs a turn on the task first, since that is what a user picking a task must see;
    then this session; then sessions pinned to the task that wait for a prompt."""
    now = get_utc_now()
    pins_on_task = sorted((pid, pin) for pid, pin in pins.items() if pin["slug"] == slug)
    other_pins = [(pid, pin) for pid, pin in pins_on_task if pid != own_pid]
    busy_pids = [pid for pid, pin in other_pins if is_pin_busy(pin, now)]
    if busy_pids:
        return "held by " + ", ".join(f"pid {pid}" for pid in busy_pids)
    if len(other_pins) < len(pins_on_task):
        return "this session"
    if other_pins:
        return "idle: " + ", ".join(f"pid {pid} since {format_pin_minute(describe_idle_time(pin))}"
                                    for pid, pin in other_pins)
    return "free"


def describe_idle_time(pin):
    return pin.get("turn_end") or pin.get("turn_start") or pin.get("time")


def get_save_time(folder):
    for name in ("STATUS.md", "PLAN.md"):
        path = folder / name
        if path.is_file():
            return path.stat().st_mtime
    return 0


def build_pick(tasks):
    """Return the open tasks the picker offers: the most recently saved first, at most PICK_TASKS of them."""
    if not tasks.is_dir():
        return ["no open tasks"]
    open_folders = [folder for folder in list_task_folders(tasks) if not are_all_phases_closed(folder)]
    newest = sorted(open_folders, key=get_save_time, reverse=True)[:PICK_TASKS]
    pins = read_live_pins(tasks)
    own_pid = get_session_pid()
    out = [
        f"- {folder.name} | phase {describe_status_line(folder / 'STATUS.md', 'Phase:')}"
        f" | {describe_holder_column(folder.name, pins, own_pid)}"
        for folder in newest
    ]
    return out or ["no open tasks"]


def describe_worktree_column(folder, pins, worktrees):
    """Name the checkout the task's STATUS.md records, else the checkout of a session pinned to the task, else the
    worktree on the task's branch."""
    recorded = read_status_worktree(folder)
    if recorded:
        return recorded
    slug = folder.name
    checkouts = [pin.get("checkout") for _, pin in sorted(pins.items()) if pin["slug"] == slug]
    if checkouts and checkouts[0]:
        return checkouts[0]
    for worktree in worktrees:
        if worktree.branch and worktree.branch.replace("/", "-") == slug:
            return str(worktree.path)
    return "-"


def list_move_hints(tasks, worktrees):
    """Return a hint per task folder kept in a linked worktree's own .claude/tasks instead of the shared store."""
    hints = []
    for worktree in worktrees[1:]:
        own_tasks = worktree.path / TASKS
        if worktree.path.resolve() == tasks.parent.parent.resolve() or not own_tasks.is_dir():
            continue
        for folder in list_task_folders(own_tasks):
            target = tasks / folder.name
            if target.exists():
                hints.append(f"! duplicate: {folder} and {target} both hold `{folder.name}`; keep one")
            else:
                hints.append(f"! move: mv {folder} {target}")
    return hints


def build_list(root, today):
    tasks = root / TASKS
    worktrees = list_worktrees(root)
    hints = list_move_hints(tasks, worktrees)
    if not tasks.is_dir():
        return [f"No task folder: {tasks}", *hints]
    active_path = tasks / "ACTIVE"
    active = read_active(active_path) if active_path.is_file() else None
    out = [f"Tasks in {tasks}"]
    if active == "":
        out.append("! ACTIVE is empty")
    elif active and not (tasks / active).is_dir():
        out.append(f"! ACTIVE names missing folder `{active}`")
    pins = read_live_pins(tasks)
    own_pid = get_session_pid()
    for folder in list_task_folders(tasks):
        status = folder / "STATUS.md"
        marker = " (active)" if folder.name == active else ""
        out.append(f"- {folder.name}{marker} | {describe_holder_column(folder.name, pins, own_pid)}"
                   f" | worktree {describe_worktree_column(folder, pins, worktrees)}"
                   f" | updated {describe_status_line(status, 'Updated:')}"
                   f" | phase {describe_status_line(status, 'Phase:')}")
        out += [f"  ! {flag}" for flag in find_task_flags(folder, today)]
    return out + hints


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


def describe_minutes(transcript, since):
    """Return Claude's working time since then as LOG.md holds it: "6 min", or "? min" without a transcript."""
    if transcript is None or not transcript.is_file():
        return "? min"
    lines = transcript.read_text(encoding="utf-8", errors="replace").splitlines()
    return f"{count_minutes(list_work_spans(lines), since)} min"


def build_minutes(transcript, since):
    minutes = describe_minutes(transcript, since)
    if minutes == "? min":
        return [f"{minutes} (no transcript found for this session)"]
    return [f"{minutes} (Claude working time since {since:%Y-%m-%d %H:%M} UTC)"]


def build_growth(folder):
    """Return the plan's first estimate, the minutes logged so far and the phase count."""
    header, _ = split_plan(read_lines(folder / "PLAN.md"))
    estimates = [match.group(1) for match in map(FIRST_ESTIMATE.match, header) if match]
    entries = read_log_entries(folder)
    times = [int(match.group(1)) for match in map(LOG_MINUTES.match, entries) if match]
    untimed = len(entries) - len(times)
    spent = f"spent: {sum(times)} min in {len(entries)} log entries"
    marks = [mark for _, mark, _ in read_phases(folder)]
    dropped = marks.count("-")
    open_count = sum(not is_closed(mark) for mark in marks)
    phases = f"phases: {len(marks) - dropped}, {open_count} open"
    return [
        f"first estimate: {estimates[0] if estimates else 'none in PLAN.md'}",
        f"{spent}, {untimed} without a time" if untimed else spent,
        f"{phases} ({dropped} dropped)" if dropped else phases,
    ]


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


def record_check(folder, root, name, result, scope, extra=None):
    """Append a run to checks.jsonl; extra holds fields beside the standard ones, such as a gate's tree."""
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
        **(extra or {}),
    }
    with (folder / CHECKS_FILE).open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(entry) + "\n")
    return [f"recorded {name}: {result}; {len(files)} files under {' '.join(scope)}"]


def read_checks(folder):
    """Return the newest recorded run of each check, in the order the checks were first recorded."""
    newest = {}
    for entry in read_check_runs(folder):
        newest[entry["check"]] = entry
    return newest


def count_check_runs(folder, name):
    return sum(1 for entry in read_check_runs(folder) if entry["check"] == name)


def read_check_runs(folder):
    """Return every recorded run in order; exit on a row that is not a complete record."""
    runs = []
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
        runs.append(entry)
    return runs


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


def write_working_tree(root):
    """Return the id of a git tree holding the working state, ignored files left out; None outside git.

    It adds the working files to a copy of the index, as hey-review-my-work's `tree-key` does, so both give the same
    id for one working state, and the real index stays untouched.
    """
    index_path = run_git(root, "rev-parse", "--git-path", "index")
    if index_path is None:
        return None
    real_index = Path(index_path) if Path(index_path).is_absolute() else root / index_path
    with tempfile.TemporaryDirectory() as scratch:
        index_copy = Path(scratch) / "index"
        if real_index.exists():
            shutil.copy2(real_index, index_copy)
        environment = {**os.environ, "GIT_INDEX_FILE": str(index_copy)}
        for arguments in (("add", "-A"), ("write-tree",)):
            try:
                result = subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, text=True,
                                        env=environment, timeout=SNAPSHOT_TIMEOUT_SECONDS)
            except (OSError, subprocess.TimeoutExpired):
                return None
            if result.returncode != 0:
                return None
    return result.stdout.strip()


def keep_tree(root, slug, name, tree):
    """Point refs/hey-lets-work/<slug>/<name> at the tree, so git gc keeps it while the ref exists."""
    run_git(root, "update-ref", f"refs/hey-lets-work/{slug}/{name}", tree)


def read_phase_records(folder):
    """Return the rows of phases.jsonl in order; exit on a row that is not a complete record."""
    records = []
    for number, line in enumerate(read_lines(folder / PHASES_FILE), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            sys.exit(f"{PHASES_FILE}:{number} is not JSON")
        missing = [field for field in PHASE_RECORD_FIELDS if field not in entry]
        if missing:
            sys.exit(f"{PHASES_FILE}:{number} lacks {', '.join(missing)}")
        records.append(entry)
    return records


def find_phase_record(folder, phase_id, event):
    """Return the newest phases.jsonl row of this event ("start" or "close") for the phase, or None."""
    matches = [entry for entry in read_phase_records(folder) if entry["phase"] == phase_id and entry["event"] == event]
    return matches[-1] if matches else None


def find_plan_phase(folder, phase_id):
    """Return the body of the PLAN.md phase with this id; exit when the plan has none."""
    phases = read_phases(folder)
    for each_id, _, body in phases:
        if each_id == phase_id:
            return body
    sys.exit(f"No phase {phase_id} in {folder / 'PLAN.md'}; phases: {', '.join(each for each, _, _ in phases)}")


def read_phase_kind(body):
    title = body[0].split("]", 1)[1] if "]" in body[0] else ""
    match = PHASE_KIND.search(title)
    return match.group(0) if match else ""


def resolve_snapshot(root, at):
    """Return (commit, tree) of the working state now, or of the commit or tree `at` names; None parts outside git."""
    if at is None:
        return run_git(root, "rev-parse", "--verify", "--quiet", "HEAD"), write_working_tree(root)
    tree = run_git(root, "rev-parse", "--verify", "--quiet", f"{at}^{{tree}}")
    if tree is None:
        sys.exit(f"Unknown commit or tree: {at}")
    return run_git(root, "rev-parse", "--verify", "--quiet", f"{at}^{{commit}}"), tree


def record_phase(folder, root, phase_id, event, at=None, step_count=None):
    """Append a phase start or close to phases.jsonl; a start keeps its tree reachable by a ref.

    `step_count` replaces the count of the phase's steps in PLAN.md. Exits when a close would record 0 steps for a
    phase that planned some.
    """
    body = find_plan_phase(folder, phase_id)
    planned = find_phase_record(folder, phase_id, "start") if event == "close" else None
    if step_count is None:
        step_count = len(parse_steps(body))
        if step_count == 0 and planned and planned["steps"]:
            sys.exit(f"Phase {phase_id} has no steps in PLAN.md but {planned['steps']} were planned: close a phase before"
                     " its steps move to the notes, or give their final count with --steps")
    commit, tree = resolve_snapshot(root, at)
    entry = {
        "event": event,
        "phase": phase_id,
        "kind": read_phase_kind(body),
        "time": f"{get_utc_now():%Y-%m-%dT%H:%M}",
        "commit": commit,
        "tree": tree,
        "steps": step_count,
    }
    if event == "start" and tree:
        keep_tree(root, folder.name, f"phase-{phase_id}-start", tree)
    with (folder / PHASES_FILE).open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(entry) + "\n")
    where = f"commit {commit[:7] if commit else 'none'}, tree {tree[:7]}" if tree else "no git snapshot"
    if event == "start":
        out = [f"recorded phase {phase_id} start: {entry['kind']}, {entry['steps']} planned steps, {where}"]
        untracked = run_git(root, "ls-files", "--others", "--exclude-standard") if at else None
        if untracked:
            count = len(untracked.splitlines())
            out.append(f"{count} untracked file{'s' if count != 1 else ''} count as changes of this phase: the tree of"
                       f" {at} holds no untracked files; leave out those older than the phase at its review gate")
        return out + find_unplanned_reviews(folder, [phase for phase in read_phases(folder) if phase[0] == phase_id])
    counted = f"{planned['steps']} planned" if planned else "no start recorded"
    return [f"recorded phase {phase_id} close: {entry['steps']} steps, {counted}, {where}"]


def tick_step(plan_lines, step_id):
    """Return the lines of PLAN.md with the open step ticked; exit when the plan has no such open step."""
    _, sections = split_plan(plan_lines)
    start, end = sections.get("Phases", (0, 0))
    marks = {}
    for index in range(start, end):
        match = STEP.match(plan_lines[index])
        place = match and next((name for name in ("before", "after") if match.group(name)), None)
        if not place:
            continue
        marks[match.group("id")] = match.group(place)
        if match.group("id") == step_id and not is_closed(match.group(place).lower()):
            line = plan_lines[index]
            ticked = f"{line[:match.start(place)]}x{line[match.end(place):]}"
            return [*plan_lines[:index], ticked, *plan_lines[index + 1:]]
    if step_id in marks:
        sys.exit(f"Step {step_id} is already closed in PLAN.md; nothing was changed")
    open_ids = [each_id for each_id, mark in marks.items() if not is_closed(mark.lower())]
    sys.exit(f"No step {step_id} in PLAN.md; open steps: {', '.join(open_ids) or 'none'}")


def close_step(folder, step_id, what, result, commit, transcript):
    """Tick the step in PLAN.md and append its line to LOG.md; exits before changing either when one is refused."""
    plan_path, log_path = folder / "PLAN.md", folder / "LOG.md"
    if not plan_path.is_file():
        sys.exit(f"No such file: {plan_path}")
    ticked = tick_step(read_exact_lines(plan_path), step_id)
    minutes = describe_minutes(transcript, read_log_time(folder))
    today = get_utc_now().astimezone().date()
    entry = " | ".join(" ".join(field.split()) for field in (str(today), step_id, minutes, what, result, commit))
    if len(entry) > LOG_ENTRY_LIMIT:
        sys.exit(f"The LOG.md line has {len(entry)} characters, {len(entry) - LOG_ENTRY_LIMIT} over the limit;"
                 " shorten what was done or the result; nothing was changed")
    earlier = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    line_end = "\n" if earlier and not earlier.endswith("\n") else ""
    # The log comes first: a step that is ticked without its line could not be closed again.
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"{line_end}{entry}\n")
    plan_path.write_text("\n".join(ticked) + "\n", encoding="utf-8")
    out = [f"closed step {step_id}, logged: {entry}"]
    phases = read_phases(folder)
    current = find_current_phase(phases)
    return out if current is None else [*out, describe_position(phases, current)]


def find_logged_steps(entries):
    """Return the set of step ids that these LOG.md lines name in their second field."""
    ids = [LOG_ENTRY_ID.match(entry) for entry in entries]
    return {step_id for match in ids if match for step_id in STEP_MENTION.findall(match.group(1))}


def find_next_steps(status_path):
    """Return the set of step ids that the `Next step` section of STATUS.md names."""
    lines = read_lines(status_path)
    _, sections = split_plan(lines)
    start, end = sections.get("Next step", (0, 0))
    return set(STEP_MENTION.findall("\n".join(lines[start:end])))


def find_unticked_steps(folder, phases):
    """Return a warning naming the open steps that LOG.md shows as done.

    A line alone does not mean done, since planning a step and a save in the middle of it write one too. The step counts
    as done when a later step is ticked or logged, or when the save after its line left no step half done, but never
    while that save names it as a next step.
    """
    entries = read_log_entries(folder)
    logged = find_logged_steps(entries)
    if not logged:
        return []
    saved_as_done, next_steps = set(), set()
    status_path = folder / "STATUS.md"
    if status_path.is_file() and status_path.stat().st_mtime >= (folder / "LOG.md").stat().st_mtime:
        next_steps = find_next_steps(status_path)
        if read_saved_state(status_path) == "halted":
            saved_as_done = find_logged_steps(entries[-1:])
    steps = [step for _, _, body in phases for step in parse_steps(body)]
    unticked = [
        step_id for index, (step_id, mark) in enumerate(steps)
        if not is_closed(mark) and step_id in logged and step_id not in next_steps
        and (step_id in saved_as_done
             or any(later_mark == "x" or later_id in logged for later_id, later_mark in steps[index + 1:]))
    ]
    if not unticked:
        return []
    return [f"! Steps: done in LOG.md but open in PLAN.md: {', '.join(unticked)}; tick each one whose check passed."]


def describe_phase_start(folder, phase_id, body):
    """Return the `Phase start:` line, or a warning for a phase without steps or a build phase without a start record."""
    if not parse_steps(body):
        return [f"! Plan: phase {phase_id} has no steps; read {ACTIONS / 'plan.md'} and apply its planning gate."]
    start = find_phase_record(folder, phase_id, "start")
    if start is None:
        if read_phase_kind(body) != "build":
            return []
        return [f"! Phase: phase {phase_id} has no start record, so its review gate has no base; run taskview.py"
                f" phase start {phase_id} (with --at <commit> when its work began earlier)."]
    if not start["tree"]:
        return []
    commit = start["commit"][:7] if start["commit"] else "no commit"
    return [f"Phase start: {commit} (tree {start['tree'][:7]}) at {start['time']} UTC"]


def get_gate_check_name(phase_id):
    return f"review gate {phase_id}"


def find_gate_phase(folder, phase_id):
    """Return (id, mark, body) of the named phase, or of the current one when phase_id is None; exit when none."""
    phases = read_phases(folder)
    if phase_id is None:
        current = find_current_phase(phases)
        if current is None:
            sys.exit("All phases are closed; name the phase with --phase")
        return phases[current]
    find_plan_phase(folder, phase_id)
    return next(phase for phase in phases if phase[0] == phase_id)


def read_review_placement(folder):
    """Return the `review: none (...)` or `review: in ...` text of the plan's Approach line, or None."""
    header, _ = split_plan(read_lines(folder / "PLAN.md"))
    for line in header:
        match = APPROACH_REVIEW.match(line)
        if match:
            return match.group(1).strip()
    return None


def find_gate_base(folder, phase_id):
    """Return the tree of the phase's newest review gate, else of its start; None when neither has one."""
    gate = read_checks(folder).get(get_gate_check_name(phase_id))
    if gate and gate.get("tree"):
        return gate["tree"]
    start = find_phase_record(folder, phase_id, "start")
    return start["tree"] if start else None


def find_review_script(root):
    """Return the installed review.py of hey-review-my-work, user scope first, else None."""
    for claude_dir in (get_claude_dir(), root / ".claude"):
        script = claude_dir / "skills" / REVIEW_SKILL / "review.py"
        if script.is_file():
            return script
    return None


def describe_sessions(sessions, sizes, base):
    """Words for the review size since the base; a kind the estimate sizes at ~0.0k tokens is left out."""
    if sessions == 0:
        return f"no code or other work since {base[:7]}"
    size = f"{sessions} review session{'s' if sessions != 1 else ''} since {base[:7]}"
    kinds = [f"{kind} ~{tokens}" for kind, tokens in sizes.items() if tokens != "0.0k"]
    return f"{size}: {', '.join(kinds)} tokens" if kinds else size


def estimate_gate_sessions(root, base):
    """Return (sessions, {"code": tokens, "other work": tokens}, None) from hey-review-my-work's estimate since the
    base tree, the tokens as it prints them ("1.2k"), or (None, None, reason)."""
    script = find_review_script(root)
    if script is None:
        return None, None, f"{REVIEW_SKILL} is not installed"
    try:
        result = subprocess.run([sys.executable, "-I", str(script), "estimate", "--since", base], cwd=root,
                                capture_output=True, text=True, timeout=ESTIMATE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return None, None, f"{REVIEW_SKILL} estimate took over {ESTIMATE_TIMEOUT_SECONDS} s"
    except OSError as error:
        return None, None, f"{REVIEW_SKILL} estimate did not start: {error}"
    match = ESTIMATE_SIZES.search(result.stdout)
    if result.returncode != 0 or not match:
        problem = (result.stderr.strip().splitlines() or ["no sessions line"])[-1]
        return None, None, f"{REVIEW_SKILL} estimate failed: {problem}"
    return int(match.group(3)), {"code": match.group(1), "other work": match.group(2)}, None


def build_gate(folder, root, phase_id):
    """Say whether a review gate is due: not due before the step that names it is next, or before the last step closes
    when none does, or with nothing changed; due; or none."""
    phase_id, phase_mark, body = find_gate_phase(folder, phase_id)
    kind = read_phase_kind(body)
    if kind != "build":
        return [f"gate: none (phase {phase_id} is {kind or 'without a kind'}; gates run in build phases)"]
    placement = read_review_placement(folder)
    if placement:
        return [f"gate: none (Approach says review: {placement})"]
    steps = parse_steps(body)
    if not steps and not is_closed(phase_mark):
        return [f"gate: not due (phase {phase_id} has no steps yet)"]
    open_steps = [(step_id, text) for step_id, mark, text in split_step_texts(body)[1] if not is_closed(mark)]
    review_step = next((step_id for step_id, text in open_steps if is_review_step(text)), None)
    if open_steps and open_steps[0][0] != review_step:
        place = f"in step {review_step}" if review_step else "after the last step"
        return [f"gate: not due (open steps: {', '.join(step_id for step_id, _ in open_steps)}; the review runs {place})"]
    due = f"gate: due in step {review_step}" if review_step else "gate: due at phase end"
    base = find_gate_base(folder, phase_id)
    if base is None:
        return [f"{due} (no start or gate recorded for phase {phase_id};"
                f" run taskview.py phase start {phase_id})"]
    sessions, sizes, reason = estimate_gate_sessions(root, base)
    if sessions is None:
        return [f"{due} ({reason})"]
    size = describe_sessions(sessions, sizes, base)
    if sessions == 0:
        return [f"gate: not due ({size})"]
    return [f"{due} ({size})"]


def record_gate(folder, root, phase_id, verdict, scope):
    """Record a review gate as check `review gate <phase>` with the working tree it reviewed, kept by a ref."""
    phase_id = find_gate_phase(folder, phase_id)[0]
    name = get_gate_check_name(phase_id)
    tree = write_working_tree(root)
    out = record_check(folder, root, name, verdict, scope, {"tree": tree})
    if tree is None:
        return out + ["no git snapshot: the next gate has no base"]
    count = count_check_runs(folder, name)
    keep_tree(root, folder.name, f"gate-{phase_id}-{count}", tree)
    return out + [f"gate tree {tree[:7]}, kept as refs/hey-lets-work/{folder.name}/gate-{phase_id}-{count}"]


def read_automatic_sessions_max(folder):
    """Return how many automatic sessions may follow each other when the PLAN.md header says `Sessions: auto`
    (`max <n>` on the line sets it, without it math.inf), or None when sessions start only by hand."""
    header, _ = split_plan(read_lines(folder / "PLAN.md"))
    for line in header:
        match = SESSIONS_LINE.match(line)
        if match:
            if match.group(1) != "auto":
                return None
            return int(match.group(2)) if match.group(2) else math.inf
    return None


def read_review_fixes(folder):
    """Return the `Review fixes:` value of the PLAN.md header: `auto` when the task's reviews apply their fixes without
    a question, else `ask`, also when the line is missing."""
    header, _ = split_plan(read_lines(folder / "PLAN.md"))
    matches = [match for match in map(REVIEW_FIXES_LINE.match, header) if match]
    return matches[0].group(1) if matches else "ask"


def read_session_row(folder):
    """Return the automatic sessions in a row and the LOG.md entry count when the last one started."""
    try:
        row = json.loads((folder / SESSIONS_FILE).read_text(encoding="utf-8"))
        return {"sessions": int(row["sessions"]), "log_entries": int(row["log_entries"])}
    except (OSError, ValueError, TypeError, KeyError):
        return {"sessions": 0, "log_entries": 0}


def end_session_row(folder):
    """A refused or dropped handoff leaves the session to the user, so the next automatic session starts a new row."""
    row = read_session_row(folder)
    if row["sessions"]:
        write_json_file(folder / SESSIONS_FILE, {**row, "sessions": 0})


def get_handoff_refusal(folder, directory, transcript):
    """Return why the task may not go on in an automatic session, or None when it may."""
    limit = read_automatic_sessions_max(folder)
    if limit is None:
        return "automatic sessions are off: the PLAN.md header has no `Sessions: auto`"
    state = read_task_state(folder)
    if state == "all-done":
        return "all phases are closed"
    if state == "awaiting-approval":
        return "the task waits for the user's approval"
    if is_status_stale(folder, directory, transcript):
        return "the task files are behind the work; save first"
    row = read_session_row(folder)
    if len(read_log_entries(folder)) <= row["log_entries"]:
        return "no LOG.md line since the last automatic session started; auto mode stops without progress"
    if row["sessions"] >= limit:
        return f"{limit} automatic sessions in a row; the next row starts when the user continues the task"
    return None


def get_cache_folder():
    return Path.home() / ".cache" / "hey-lets-work"


def delete_old_records(folder):
    """Delete the per-session records of `folder` older than SESSION_RECORD_DAYS."""
    oldest = (get_utc_now() - datetime.timedelta(days=SESSION_RECORD_DAYS)).timestamp()
    for record in folder.glob("*.json"):
        with contextlib.suppress(OSError):
            if record.stat().st_mtime < oldest:
                record.unlink()


def get_handoff_path(session_id):
    """Return the handoff marker of a Claude Code session; exit for an id that is no file name."""
    if not SESSION_ID_PATTERN.match(session_id or ""):
        sys.exit(f"not a Claude Code session id: {session_id!r}")
    return get_cache_folder() / "handoff" / f"{session_id}.json"


def build_handoff(directory, requested, kept_task_ids):
    """Leave a marker that tells the plugin to clear the context and continue the task when this turn ends.

    `kept_task_ids` are the background runs that stay open across the clear, such as a server or an emulator; every
    other running one holds the handoff until it ends.
    """
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session_id:
        sys.exit("handoff runs only inside a Claude Code session (no CLAUDE_CODE_SESSION_ID)")
    folder = resolve_or_exit(directory, requested).folder
    refusal = get_handoff_refusal(folder, directory, find_transcript(session_id, get_claude_dir()))
    if refusal:
        end_session_row(folder)
        sys.exit(f"no handoff: {refusal}")
    path = get_handoff_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    delete_old_records(path.parent)
    write_json_file(path, {"task": str(folder), "created": format_utc(get_utc_now()), "stop": None,
                           "kept": kept_task_ids, "asked": read_handoff_marker(path).get("asked") or []})
    return ["handoff: set; when this turn ends, the plugin clears the context and runs /hey-lets-work continue"]


def is_recent_stop(stop):
    stopped = parse_pin_time(stop.get("time"))
    return stopped is not None and (get_utc_now() - stopped).total_seconds() <= RELOAD_AGE_MAX_SECONDS


def take_handoff(session_id, reason, is_answer_empty):
    """Return the plugin's verdict on a session's handoff marker: none, go, held or dropped.

    `go` counts the automatic session and marks the marker as taken; `held` keeps it for a later turn end; `dropped`
    removes it and leaves the session waiting for the user. The reason `reload` means that the plugin was loaded, not
    that a turn ended: right after a turn end it counts as an answer and gets `go` also for a taken marker, since the
    plugin version that took it may have been unloaded before it acted. It leaves a held marker as it is.
    """
    path = get_handoff_path(session_id)
    if not path.is_file():
        return ["handoff: none"]
    marker = read_handoff_marker(path)
    if marker.get("taken"):
        return take_used_handoff(path, marker, reason)
    if reason == "reload" and marker.get("held") and marker.get("stop") is None:
        return ["handoff: none"]
    folder = Path(marker.get("task") or "")
    has_task = (folder / "PLAN.md").is_file()
    refusal = get_marker_refusal(marker, reason, is_answer_empty)
    if refusal is None and marker["stop"].get("running"):
        write_json_file(path, {**marker, "stop": None, "held": True})
        return [f"handoff: held (waits for: {'; '.join(marker['stop']['running'])})"]
    if refusal is None and not has_task:
        refusal = f"no task folder {folder}"
    if refusal is None:
        refusal = get_handoff_refusal(folder, folder, find_transcript(session_id, get_claude_dir()))
        # The other plugin version can take the marker during the check, and its counted session is then the refusal.
        latest_marker = read_handoff_marker(path)
        if latest_marker.get("taken"):
            return take_used_handoff(path, latest_marker, reason)
    if refusal:
        path.unlink(missing_ok=True)
        if has_task:
            end_session_row(folder)
        return [f"handoff: dropped ({refusal})"]
    # Before the row, so that a plugin version refused by the counted session finds the marker taken.
    write_json_file(path, {**marker, "taken": True})
    row = read_session_row(folder)
    write_json_file(folder / SESSIONS_FILE,
                    {"sessions": row["sessions"] + 1, "log_entries": len(read_log_entries(folder))})
    return ["handoff: go"]


def read_handoff_marker(path):
    """Return a handoff marker, empty when the file is missing or damaged."""
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return marker if isinstance(marker, dict) else {}


def take_used_handoff(path, marker, reason):
    """Return the verdict on a marker that is already taken; delete it once no plugin version can need it."""
    if reason == "reload" and is_recent_stop(marker.get("stop") or {}):
        return ["handoff: go"]
    path.unlink(missing_ok=True)
    return ["handoff: none"]


def get_marker_refusal(marker, reason, is_answer_empty):
    """Return why the way the turn ended rules out an automatic session, or None."""
    stop = marker.get("stop")
    if reason not in ("answer", "reload"):
        return f"the turn ended: {reason}"
    if is_answer_empty:
        return "the turn ended without an answer"
    if not isinstance(stop, dict):
        return "no Stop hook record for the turn"
    if stop.get("failed"):
        return "the turn ended: error"
    if reason == "reload" and not is_recent_stop(stop):
        return "the turn ended too long before the plugin loaded"
    return None


def get_run_name(run):
    return shorten(" ".join((run.get("description") or run.get("command") or run["id"]).split()), RUN_NAME_WIDTH)


def describe_run(run):
    command = shorten(" ".join((run.get("command") or "").split()), RUN_COMMAND_WIDTH)
    return f"- {run['id']}: {get_run_name(run)}" + (f" | {command}" if command else "")


def record_handoff_stop(hook_input):
    """Record in this session's handoff marker which background runs still go at the turn end and whether the turn
    failed; delete a marker that an earlier turn used.

    Return the question to Claude about the runs that hold the handoff, or None when there is none to ask about. Each
    run is asked about once, so that a run Claude leaves running cannot prolong the turn again. Silent on any bad
    input, so a session without a marker is never disturbed.
    """
    with contextlib.suppress(OSError, ValueError, UnicodeDecodeError, TypeError, AttributeError, KeyError):
        session_id = hook_input.get("session_id")
        if not isinstance(session_id, str) or not SESSION_ID_PATTERN.match(session_id):
            return None
        path = get_handoff_path(session_id)
        if not path.is_file():
            return None
        marker = json.loads(path.read_text(encoding="utf-8"))
        if marker.get("taken"):
            path.unlink()
            return None
        tasks = hook_input.get("background_tasks") or []
        kept = marker.get("kept") or []
        running = [task for task in tasks
                   if task.get("status") not in FINISHED_TASK_STATES and task.get("type") not in WATCHER_TASK_TYPES
                   and task.get("id") not in kept]
        has_failed = hook_input.get("hook_event_name") == "StopFailure"
        asked = marker.get("asked") or []
        # Claude Code reads no answer of a hook after a failed turn.
        unasked = [] if has_failed else [run for run in running if run["id"] not in asked]
        write_json_file(path, {**marker, "asked": asked + [run["id"] for run in unasked],
                               "stop": {"time": format_utc(get_utc_now()), "failed": has_failed,
                                        "running": [get_run_name(run) for run in running]}})
        if unasked:
            return RUNNING_COMMANDS_QUESTION.format(runs="\n".join(map(describe_run, unasked)))
    return None


def build_switch(directory, slug):
    pid = get_session_pid()
    if pid is None:
        sys.exit("switch needs CLAUDE_PID: run it through the Bash tool of a Claude Code session")
    resolution = resolve_or_exit(directory, slug)
    if take_resolved_task(directory, resolution.folder) is None:
        sys.exit(f"CLAUDE_PID {pid} names no running process")
    return [
        f"Session pid {pid} now works on `{slug}`.",
        *(describe_holder(pin) for pin in resolution.holders),
        *build_status(resolution.folder),
    ]


def read_hook_input(stream):
    try:
        hook_input = json.load(stream)
    except ValueError:
        return {}
    return hook_input if isinstance(hook_input, dict) else {}


def get_hook_directory(hook_input):
    """Hooks resolve from the session's cwd, which follows a worktree move; CLAUDE_PROJECT_DIR does not."""
    return Path(hook_input.get("cwd") or os.getcwd()).resolve()


def describe_checkout(folder, directory):
    worktree = read_status_worktree(folder)
    root = find_root(directory).resolve()
    if worktree is None or Path(worktree) == root:
        return []
    return [f"Checkout: this session runs in {root}; task `{folder.name}` works in {worktree}. Edit files there."]


def get_title_path(session_id):
    """Return the file that records the name the hooks or the desktop rule gave a session, or None for an id that is
    no file name. It lives outside the task stores, so a pin of any store or process recognises the name."""
    if not isinstance(session_id, str) or not SESSION_ID_PATTERN.match(session_id):
        return None
    return get_cache_folder() / "titles" / f"{session_id}.json"


def read_recorded_title(session_id):
    path = get_title_path(session_id)
    if path is None:
        return None
    try:
        title = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return title if isinstance(title, str) else None


def record_title(session_id, title):
    """Record `title` as the session's name that a hook or the desktop rule set; delete old records.
    Does nothing for a missing session id or title."""
    path = get_title_path(session_id)
    if path is None or not title:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    delete_old_records(path.parent)
    write_json_file(path, title)


def may_set_title(session_title, hook_titles, slug):
    """A session name that is neither the slug nor one of `hook_titles`, the names a hook or the desktop rule set, is
    the user's choice and is kept."""
    return not session_title or session_title == slug or session_title in hook_titles


def build_session_start_hook(hook_input):
    """Inject the status of the task the session resolves. Only a session already pinned to a task (by `switch` or
    `resume`, before a `/resume` in the same process) gets the slug as its title: starting a session in a folder
    does not take its task."""
    directory = get_hook_directory(hook_input)
    resolution = resolve_task(directory)
    if resolution.folder is None:
        return []
    slug = resolution.folder.name
    output = {"hookEventName": "SessionStart"}
    tasks = resolution.folder.parent
    own_pin = read_live_pins(tasks).get(get_session_pid())
    if own_pin and hook_input.get("source") in ("startup", "resume"):
        session_id = hook_input.get("session_id") or own_pin.get("session_id")
        title_set = own_pin.get("title_set")
        hook_titles = (title_set, read_recorded_title(session_id))
        if may_set_title(hook_input.get("session_title"), hook_titles, slug):
            output["sessionTitle"] = slug
            title_set = slug
            record_title(session_id, slug)
        write_pin(tasks, {**own_pin, "title_set": title_set, "session_id": session_id})
    context = [
        *(describe_holder(pin) for pin in resolution.holders),
        *describe_checkout(resolution.folder, directory),
        *build_status(resolution.folder),
    ]
    if context:
        output["additionalContext"] = "\n".join(context)
    return [json.dumps({"hookSpecificOutput": output})]


def read_own_pin(hook_input):
    """Return the store's task folder and this session's live pin, or (None, None) outside Claude Code or unpinned."""
    pid = get_session_pid()
    if pid is None:
        return None, None
    tasks = find_store_root(get_hook_directory(hook_input)) / TASKS
    own_pin = read_live_pins(tasks).get(pid)
    return (tasks, own_pin) if own_pin else (None, None)


def describe_takeovers(own_pin, pins):
    """Name the sessions that took this session's task after its last turn ended: this session's view of the task
    files may be out of date."""
    turn_end = parse_pin_time(own_pin.get("turn_end"))
    if own_pin.get("busy") or turn_end is None:
        return []
    slug = own_pin["slug"]
    lines = []
    for pid, pin in sorted(pins.items()):
        taken = parse_pin_time(pin.get("time"))
        if pid != own_pin["pid"] and pin["slug"] == slug and taken and taken > turn_end:
            lines.append(f"Taken over: pid {pid} took task `{slug}` at {format_pin_minute(pin['time'])} UTC, after"
                         " this session's last turn. Run `taskview.py resume --status` before editing.")
    return lines


def build_prompt_hook(hook_input):
    """Mark this session's pin busy for the turn the prompt starts. Name sessions that took the task while this one
    waited, and set the session title to the task slug once after the session was pinned to it."""
    tasks, own_pin = read_own_pin(hook_input)
    if own_pin is None:
        return []
    slug = own_pin["slug"]
    session_id = hook_input.get("session_id") or own_pin.get("session_id")
    output = {"hookEventName": "UserPromptSubmit"}
    title_set = own_pin.get("title_set")
    session_title = hook_input.get("session_title")
    recorded_title = read_recorded_title(session_id)
    if slug != title_set and may_set_title(session_title, (title_set, recorded_title), slug):
        output["sessionTitle"] = slug
        title_set = slug
        record_title(session_id, slug)
    elif session_title and session_title == title_set and session_title != recorded_title:
        # After /clear the session has a new id, so the name the hook set is recorded again under that id.
        record_title(session_id, session_title)
    takeovers = describe_takeovers(own_pin, read_live_pins(tasks))
    if takeovers:
        output["additionalContext"] = "\n".join(takeovers)
    write_pin(tasks, {
        **own_pin,
        "title_set": title_set,
        "busy": True,
        "turn_start": format_utc(get_utc_now()),
        "session_id": session_id,
        "transcript": hook_input.get("transcript_path") or own_pin.get("transcript"),
    })
    if len(output) == 1:
        return []
    return [json.dumps({"hookSpecificOutput": output})]


def build_stop_hook(hook_input):
    """Mark this session's pin idle: its turn ended and it waits for a prompt, so it holds the task for no one.
    When background runs hold the session's handoff, ask Claude about them instead, which prolongs the turn."""
    question = record_handoff_stop(hook_input)
    if question is not None:
        return [json.dumps({"decision": "block", "reason": question})]
    tasks, own_pin = read_own_pin(hook_input)
    if own_pin is not None:
        write_pin(tasks, {**own_pin, "busy": False, "turn_end": format_utc(get_utc_now())})
    return []


def resolve_or_exit(directory, requested):
    resolution = resolve_task(directory, requested)
    if resolution.folder is None:
        tasks = find_store_root(directory) / TASKS
        if requested is not None:
            sys.exit(f"No task `{requested}` under {tasks}")
        sys.exit(f"No task: no pin, no branch folder and no ACTIVE under {tasks}")
    return resolution


def main(argv=None):
    # --dir and --task are read before and after the command; SUPPRESS keeps a command's parser from resetting a value
    # given before it.
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for options in (common, parser):
        options.add_argument("--dir", type=Path, help="directory to resolve the task from; default: the current one")
        options.add_argument("--task", help="task slug; default: this session's pin, the branch folder, then ACTIVE")
    parser.set_defaults(dir=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    resume = commands.add_parser("resume", parents=[common], help="plan header, current phase, log tail, notes index")
    resume.add_argument("--status", action="store_true", help="print STATUS.md first")
    section = commands.add_parser("section", parents=[common], help="print sections whose heading contains text")
    section.add_argument("file", help="file relative to the task folder, e.g. NOTES.md or notes/4.13.md")
    section.add_argument("text", nargs="?", help="text the heading contains, case ignored")
    section.add_argument("--outline", action="store_true", help="print headings with line and size instead")
    commands.add_parser("status", parents=[common], help="STATUS.md block for the SessionStart hook")
    commands.add_parser("state", parents=[common], help="state class and staleness for the menu")
    commands.add_parser("progress", parents=[common], help="phases and steps of this session's task as JSON, for the plugin")
    listing = commands.add_parser("list", parents=[common], help="tasks of the repo with their flags")
    listing.add_argument("--root", type=Path, help="repo root holding .claude/tasks")
    listing.add_argument("--pick", action="store_true",
                         help=f"only the {PICK_TASKS} most recently saved open tasks, for the task picker")
    switch = commands.add_parser("switch", parents=[common], help="pin this Claude Code session to a task")
    switch.add_argument("slug", help="task folder name under .claude/tasks")
    hook = commands.add_parser("hook", help="Claude Code hook: reads the hook input JSON on stdin")
    hook.add_argument("event", choices=("session-start", "prompt", "stop"),
                      help="SessionStart, UserPromptSubmit, or Stop and StopFailure")
    split = commands.add_parser("split", parents=[common], help="split a notes file into notes/<id>.md by line ranges")
    split.add_argument("map", type=Path, help="JSON list of [first line, last line, target], 1-based and inclusive")
    split.add_argument("--source", default="NOTES.md", help="file to split, relative to the task folder")
    split.add_argument("--write", action="store_true", help="write the files; without it only print the plan")
    minutes = commands.add_parser("minutes", parents=[common], help="Claude time of this session since the last LOG.md write")
    minutes.add_argument("--transcript", type=Path, help="session transcript; default from CLAUDE_CODE_SESSION_ID")
    minutes.add_argument("--since", type=parse_time, help="ISO time to count from; default LOG.md change time")
    commands.add_parser("growth", parents=[common], help="first estimate, minutes logged and phase count of the task")
    check = commands.add_parser("check", help="record slow check runs and show whether their scope changed since")
    check_commands = check.add_subparsers(dest="check_command", required=True)
    check_record = check_commands.add_parser("record", parents=[common], help=f"append a run to {CHECKS_FILE}")
    check_record.add_argument("name", help="check name, e.g. 'Windows suite'")
    check_record.add_argument("result", help="result line, e.g. '1160 passed, 70 skipped'")
    check_record.add_argument("paths", nargs="+", help="scope: files and folders whose change can alter the result")
    check_list = check_commands.add_parser("list", parents=[common], help="newest run per check and the files changed since")
    check_list.add_argument("name", nargs="?", help="only this check")
    phase = commands.add_parser("phase", help=f"record a phase's start and close in {PHASES_FILE}")
    phase_commands = phase.add_subparsers(dest="phase_command", required=True)
    phase_start = phase_commands.add_parser("start", parents=[common], help="record the start and planned steps")
    phase_start.add_argument("phase", help="phase id from PLAN.md, e.g. 4")
    phase_start.add_argument("--at", metavar="TREEISH", help="the phase started at this commit or tree, not now")
    phase_close = phase_commands.add_parser("close", parents=[common], help="record the close and final steps")
    phase_close.add_argument("phase", help="phase id from PLAN.md, e.g. 4")
    phase_close.add_argument("--steps", type=int, help="final step count, when the steps already left PLAN.md")
    phase_start.set_defaults(steps=None)
    phase_close.set_defaults(at=None)
    step = commands.add_parser("step", help="close a step: tick it in PLAN.md and write its LOG.md line")
    step_commands = step.add_subparsers(dest="step_command", required=True)
    step_close = step_commands.add_parser("close", parents=[common], help="tick the step and log it")
    step_close.add_argument("step", help="step id from PLAN.md, e.g. 4.2")
    step_close.add_argument("what", help="what was done, a few words")
    step_close.add_argument("result", help="the result of its check, e.g. '41 tests pass'")
    step_close.add_argument("--commit", default="uncommitted", help="short sha of the step's commit; default: %(default)s")
    gate = commands.add_parser("gate", parents=[common], help="say whether a review gate is due, or record one")
    gate.add_argument("action", nargs="?", choices=("show", "record"), default="show")
    gate.add_argument("verdict", nargs="?", help="record: the review's result, e.g. '3 findings fixed'")
    gate.add_argument("paths", nargs="*", help="record: the scope the review covered")
    gate.add_argument("--phase", help="phase id; default the current phase")
    handoff = commands.add_parser("handoff", parents=[common],
                                  help="let the plugin start the next session when this turn ends")
    handoff.add_argument("action", nargs="?", choices=("set", "take"), default="set")
    handoff.add_argument("--session", help="take: the Claude Code session id")
    handoff.add_argument("--reason", help="take: why the turn ended (answer, aborted, refusal, error), or reload"
                                          " when the plugin was loaded")
    handoff.add_argument("--empty-answer", action="store_true", help="take: the turn ended without answer text")
    handoff.add_argument("--keep", nargs="+", default=[], metavar="ID",
                         help="set: background runs that stay open, by the ID the Bash tool gave, such as a server")
    args = parser.parse_args(argv)
    if args.command == "phase" and args.steps is not None and args.steps < 1:
        parser.error("phase close --steps needs a count of at least 1")
    if args.command == "hook":
        hook_input = read_hook_input(sys.stdin)
        builders = {"session-start": build_session_start_hook, "prompt": build_prompt_hook, "stop": build_stop_hook}
        out = builders[args.event](hook_input)
        if out:
            print("\n".join(out))
        return 0
    directory = args.dir.resolve()

    if args.command == "status":
        folder = resolve_task(directory, args.task).folder
        out = build_status(folder) if folder else []
    elif args.command == "state":
        transcript = find_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID"), get_claude_dir())
        out = build_state(resolve_task(directory, args.task).folder, directory, transcript)
    elif args.command == "progress":
        out = build_progress(directory)
    elif args.command == "list":
        root = args.root or find_store_root(directory)
        out = build_pick(root / TASKS) if args.pick else build_list(root, datetime.date.today())
    elif args.command == "switch":
        out = build_switch(directory, args.slug)
    elif args.command == "resume":
        resolution = resolve_or_exit(directory, args.task)
        take_resolved_task(directory, resolution.folder)
        session_name_line = None
        if is_desktop_session():
            slug = resolution.folder.name
            session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
            session_name_line = describe_session_name(slug, read_recorded_title(session_id))
            record_title(session_id, slug)
        out = build_resume(resolution.folder, resolution.holders, directory, args.status, session_name_line)
    elif args.command == "split":
        folder = resolve_or_exit(directory, args.task).folder
        out = build_split(folder, args.source, args.map.resolve(), args.write)
    elif args.command == "minutes":
        since = args.since or read_log_time(resolve_or_exit(directory, args.task).folder)
        transcript = args.transcript or find_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID"), get_claude_dir())
        out = build_minutes(transcript, since)
    elif args.command == "growth":
        out = build_growth(resolve_or_exit(directory, args.task).folder)
    elif args.command == "check":
        folder = resolve_or_exit(directory, args.task).folder
        root = find_root(directory).resolve()
        if args.check_command == "record":
            scope = normalize_scope(root, directory, args.paths)
            out = record_check(folder, root, args.name, args.result, scope)
        else:
            out = build_check_list(folder, root, args.name)
    elif args.command == "phase":
        folder = resolve_or_exit(directory, args.task).folder
        root = find_root(directory).resolve()
        out = record_phase(folder, root, args.phase, args.phase_command, args.at, args.steps)
    elif args.command == "step":
        folder = resolve_or_exit(directory, args.task).folder
        transcript = find_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID"), get_claude_dir())
        out = close_step(folder, args.step, args.what, args.result, args.commit, transcript)
    elif args.command == "gate":
        folder = resolve_or_exit(directory, args.task).folder
        root = find_root(directory).resolve()
        if args.action == "show":
            out = build_gate(folder, root, args.phase)
            if out[0].startswith("gate: due"):
                out.append(f"read {ACTIONS / RULE_FILES['review']} before the review")
                out.append(REVIEW_FIXES_RULES[read_review_fixes(folder)])
            out += find_unticked_steps(folder, read_phases(folder))
        elif not args.verdict or not args.paths:
            parser.error("gate record needs a verdict and at least one scope path")
        else:
            out = record_gate(folder, root, args.phase, args.verdict, normalize_scope(root, directory, args.paths))
    elif args.command == "handoff":
        if args.action == "set":
            out = build_handoff(directory, args.task, args.keep)
        elif not args.session or not args.reason:
            parser.error("handoff take needs --session and --reason")
        else:
            out = take_handoff(args.session, args.reason, args.empty_answer)
    else:
        if not args.outline and not args.text:
            parser.error("section needs heading text or --outline")
        path = resolve_or_exit(directory, args.task).folder / args.file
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
