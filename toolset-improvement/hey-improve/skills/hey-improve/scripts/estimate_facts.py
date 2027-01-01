"""Measures Claude's working time per hey-lets-work step and per session, and writes the estimates file.

Usage: estimate_facts.py [--days N] [--output PATH]

Working time runs from a prompt, a Claude message or a tool result to the next Claude message or tool result;
waits for the user (prompts, answers to questions) and background runs between turns do not count. A step's time
is the working time between the session's earlier LOG.md line (or the session start) and the line that names the
step, summed over sessions. Claude writes such a line itself or through `taskview.py step close` of hey-lets-work.
Steps of task folders that no longer exist are left out.
Prints the path of the written file.
"""
import argparse
import math
import re
import shlex
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from transcripts import get_claude_dir, get_since, get_text, list_parts, list_transcripts, read_records

LOG_LINE = re.compile(r"(\d{4}-\d{2}-\d{2}) \| ([^|\n]+?) \|")
STEP_ID = re.compile(r"\d+\.\d+")
PHASE_ID = re.compile(r"\d+")
APPEND_TARGET = re.compile(r">>\s*(\S*LOG\.md)")
CD_PREFIX = re.compile(r"^\s*cd\s+(\S+)\s*&&")
# What `taskview.py step close` prints, with the line it has added to LOG.md.
CLOSED_STEP = re.compile(r"^closed step \S+, logged: (.+)$", re.MULTILINE)
WORKTREE_GIT_FILE = re.compile(r"^gitdir: (.+)/\.git/worktrees/[^/]+$", re.MULTILINE)
PHASE_LINE = re.compile(r"^(\d+)\.\s+\[.\]\s+(\w+)")
PLAN_STEP = re.compile(r"^\s*-\s+(?:\[.\]\s+)?(\d+\.\d+)(?:\s+\[.\])?\s+(.*)$")
CLAUDE_ESTIMATE = re.compile(r"Claude ~(\d+)(?:\s*[-–]\s*(\d+))?\s*min")
OLD_ESTIMATE = re.compile(r"(?:about|~)\s*(\d+)(?:\s*[-–]\s*(\d+))?\s*min")
REPLY_STEP = re.compile(r"^\s*(?:[-*]\s+|\d+\.\s+)?\*\*(\d+\.\d+)\b(.*)$")
KINDS = ("research", "design", "build", "review")
RECENT_ESTIMATES = 10
RECENT_RATIO_STEPS = 30


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def classify_record(record, question_ids):
    if record.get("type") == "assistant":
        return "work"
    if record.get("type") != "user":
        return "other"
    results = list_parts(record, "tool_result")
    if results and not any(part.get("tool_use_id") in question_ids for part in results):
        return "work"
    return "user"


def resolve_path(text, cwd):
    path = Path(text).expanduser()
    return path if path.is_absolute() else Path(cwd or ".") / path


def find_log_appends(call, cwd):
    """(task folder, appended log lines) of one tool call, or None when it does not append to a task LOG.md."""
    tool_input = call.get("input") or {}
    name = call.get("name")
    if name in ("Edit", "Write"):
        path = tool_input.get("file_path") or ""
        if not (path.endswith("/LOG.md") and "/tasks/" in path):
            return None
        if name == "Edit":
            old_lines = set((tool_input.get("old_string") or "").splitlines())
            lines = [line for line in (tool_input.get("new_string") or "").splitlines() if line not in old_lines]
        else:
            lines = [line for line in (tool_input.get("content") or "").splitlines() if LOG_LINE.match(line)][-1:]
        return resolve_path(path, cwd).parent, lines
    if name == "Bash":
        command = tool_input.get("command") or ""
        target = APPEND_TARGET.search(command)
        if not target or "/tasks/" not in target.group(1) and not target.group(1).startswith(".claude/tasks/"):
            return None
        cd = CD_PREFIX.match(command)
        base = resolve_path(cd.group(1), cwd) if cd else Path(cwd or ".")
        path = shlex.split(target.group(1))[0] if target.group(1)[0] in "'\"" else target.group(1)
        return resolve_path(path, base).parent, command.replace("\\n", "\n").splitlines()
    return None


def find_tasks_folder(cwd):
    """The `.claude/tasks` folder of the repository around cwd; a linked worktree uses that of the main worktree."""
    for folder in (Path(cwd), *Path(cwd).parents):
        git_file = folder / ".git"
        worktree = WORKTREE_GIT_FILE.search(git_file.read_text(encoding="utf-8")) if git_file.is_file() else None
        tasks = (Path(worktree.group(1)) if worktree else folder) / ".claude" / "tasks"
        if tasks.is_dir():
            return tasks
    return None


def find_closed_steps(result, cwd):
    """(task folder, log line) of each step that the command with this result closed with `taskview.py step close`."""
    steps = []
    for line in CLOSED_STEP.findall(get_text(result.get("content"))):
        tasks = find_tasks_folder(cwd) if cwd else None
        # The output does not name the task, but its log holds the same line.
        for log in (*tasks.glob("*/LOG.md"), *tasks.glob("_done/*/LOG.md")) if tasks else ():
            if line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                steps.append((tasks / log.parent.name, line))
                break
    return steps


def read_step_ids(lines):
    ids = []
    for line in lines:
        for match in LOG_LINE.finditer(line):
            ids.append(match.group(2).strip())
    return ids


def find_estimate(text, patterns):
    for pattern, label in patterns:
        found = pattern.search(text)
        if found:
            low = int(found.group(1))
            return (low + int(found.group(2) or low)) / 2, label
    return None


def read_reply_estimates(record):
    """Step estimates a planning gate reply gives on step lines such as `- **3.1 Name** (about 20 min)`."""
    estimates = {}
    for part in list_parts(record, "text"):
        for line in (part.get("text") or "").splitlines():
            step = REPLY_STEP.match(line)
            estimate = step and find_estimate(step.group(2), ((CLAUDE_ESTIMATE, "reply"), (OLD_ESTIMATE, "reply")))
            if estimate:
                estimates[step.group(1)] = estimate
    return estimates


def read_session(path):
    """Work spans, LOG.md append events (time, task folder, logged ids) and reply step estimates of a transcript."""
    spans = []
    events = []
    reply_estimates = {}
    question_ids = set()
    work_start = None
    for record in read_records(path):
        if record.get("isSidechain") or "timestamp" not in record:
            continue
        stamp = parse_time(record["timestamp"])
        if record.get("type") == "assistant":
            reply_estimates.update(read_reply_estimates(record))
        for call in list_parts(record, "tool_use"):
            if call.get("name") == "AskUserQuestion":
                question_ids.add(call.get("id"))
            append = find_log_appends(call, record.get("cwd"))
            if append:
                ids = read_step_ids(append[1])
                if ids:
                    events.append((stamp, append[0], ids))
        for result in list_parts(record, "tool_result"):
            for folder, line in find_closed_steps(result, record.get("cwd")):
                events.append((stamp, folder, read_step_ids([line])))
        kind = classify_record(record, question_ids)
        if kind == "work" and work_start is not None and stamp > work_start:
            spans.append((work_start, stamp))
        if kind != "other" and (work_start is None or stamp > work_start):
            work_start = stamp
    return spans, events, reply_estimates


def count_minutes(spans, begin, end):
    total = timedelta()
    for start, stop in spans:
        overlap = min(stop, end) - max(start, begin)
        if overlap > timedelta():
            total += overlap
    return total.total_seconds() / 60


def find_task_folder(folder):
    if (folder / "PLAN.md").is_file():
        return folder
    done = folder.parent / "_done" / folder.name
    return done if (done / "PLAN.md").is_file() else None


def read_plan_facts(folder):
    """Phase kinds and step estimates (minutes, format) of a task folder, from PLAN.md and notes/*.md."""
    kinds = {}
    estimates = {}
    files = [folder / "PLAN.md", *sorted((folder / "notes").glob("*.md"))]
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            phase = PHASE_LINE.match(line)
            if phase and path.name == "PLAN.md":
                kinds[phase.group(1)] = phase.group(2) if phase.group(2) in KINDS else "other"
            step = PLAN_STEP.match(line)
            if not step or step.group(1) in estimates:
                continue
            estimate = find_estimate(step.group(2), ((CLAUDE_ESTIMATE, "Claude"), (OLD_ESTIMATE, "about")))
            if estimate:
                estimates[step.group(1)] = estimate
    return kinds, estimates


def get_percentile(values, share):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def collect(paths):
    """Measured steps {(folder, step id or "phase"): [minutes, last log time]}, reply estimates
    {(folder, step id): (minutes, label)} and the working minutes of each session."""
    steps = {}
    sessions = []
    sessions_with_estimates = []
    for path in paths:
        spans, events, session_estimates = read_session(path)
        if events and session_estimates:
            sessions_with_estimates.append((events[0][0], events[0][1], session_estimates))
        if not spans:
            continue
        sessions.append(count_minutes(spans, spans[0][0], spans[-1][1]))
        begin = spans[0][0]
        for stamp, folder, ids in events:
            minutes = count_minutes(spans, begin, stamp)
            begin = stamp
            single = {item for item in ids if STEP_ID.fullmatch(item)}
            if len(single) == 1:
                key = (folder, single.pop())
            elif not single and all(PHASE_ID.fullmatch(item) for item in ids):
                key = (folder, "phase")
            else:
                continue
            entry = steps.setdefault(key, [0.0, stamp])
            entry[0] += minutes
            entry[1] = max(entry[1], stamp)
    reply_estimates = {}
    for _, folder, session_estimates in sorted(sessions_with_estimates, key=lambda item: item[0]):
        reply_estimates.update({(folder, step): value for step, value in session_estimates.items()})
    return steps, reply_estimates, sessions


def choose_estimate(plan_estimate, reply_estimate):
    if plan_estimate and plan_estimate[1] == "Claude":
        return plan_estimate
    return reply_estimate or plan_estimate


def build_rows(steps, reply_estimates):
    by_kind = defaultdict(list)
    compared = []
    plan_cache = {}
    for (folder, step), (minutes, stamp) in sorted(steps.items(), key=lambda item: item[1][1]):
        task = find_task_folder(folder)
        if task is None:
            continue
        if task not in plan_cache:
            plan_cache[task] = read_plan_facts(task)
        kinds, estimates = plan_cache[task]
        if step == "phase":
            by_kind["phase lines"].append(minutes)
            continue
        by_kind[kinds.get(step.split(".")[0], "other")].append(minutes)
        estimate = choose_estimate(estimates.get(step), reply_estimates.get((folder, step)))
        if estimate:
            compared.append((task.name, step, estimate[0], estimate[1], minutes))
    return by_kind, compared


def format_minutes(value):
    return f"{max(1, round(value))} min"


def build_report(by_kind, compared, sessions, since, today):
    out = [
        "# Claude working time, measured",
        "",
        f"Updated {today}; transcripts since {since[:10]}. Working time excludes waits for the user and background",
        "runs. Use these numbers for time estimates: they are Claude's own pace, not a human developer's.",
        "",
        "## Per hey-lets-work step, by phase kind",
        "",
        "| Kind | Steps | Median | 80% of steps under | Longest |",
        "|---|---|---|---|---|",
    ]
    for kind in (*KINDS, "other", "phase lines"):
        values = by_kind.get(kind)
        if values:
            out.append(f"| {kind} | {len(values)} | {format_minutes(statistics.median(values))} | "
                       f"{format_minutes(get_percentile(values, 0.8))} | {format_minutes(max(values))} |")
    if not by_kind:
        out.append("| none yet | 0 | - | - | - |")
    out += ["", "`phase lines`: planning gates, approvals and phase closes logged without a step id.", ""]
    out += ["## Per session", ""]
    if sessions:
        out.append(f"{len(sessions)} sessions: median {format_minutes(statistics.median(sessions))}, 80% under "
                   f"{format_minutes(get_percentile(sessions, 0.8))}.")
    else:
        out.append("No sessions with Claude work in the window.")
    out += ["", "## Plan estimates against measured time", ""]
    if compared:
        ratios = [estimate / max(minutes, 1) for _, _, estimate, _, minutes in compared]
        recent = ratios[-RECENT_RATIO_STEPS:]
        out.append(f"Last {len(recent)} steps: the estimate was {statistics.median(recent):.1f} times the measured "
                   f"time (median). All {len(ratios)} steps: {statistics.median(ratios):.1f} times. Divide a new estimate "
                   "that is not taken from the tables above by the first number.")
        out += ["", "The latest steps. Source: `Claude` the plan's current format, `about` its older one, `reply` the "
                    "planning gate reply."]
        out += ["", "| Task | Step | Estimate | Source | Measured |", "|---|---|---|---|---|"]
        for task, step, estimate, label, minutes in compared[-RECENT_ESTIMATES:]:
            out.append(f"| {task} | {step} | {format_minutes(estimate)} | {label} | {format_minutes(minutes)} |")
    else:
        out.append("No step with a plan estimate yet.")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=90, help="days of transcripts to read (default 90)")
    parser.add_argument("--output", type=Path, help="file to write; default <claude dir>/hey-improve/estimates.md")
    args = parser.parse_args(argv)
    since = get_since(args.days)
    steps, reply_estimates, sessions = collect(list_transcripts(since))
    by_kind, compared = build_rows(steps, reply_estimates)
    output = args.output or get_claude_dir() / "hey-improve" / "estimates.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    output.write_text("\n".join(build_report(by_kind, compared, sessions, since, today)) + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
