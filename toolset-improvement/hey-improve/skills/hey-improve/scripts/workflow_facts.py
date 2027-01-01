"""Deterministic workflow signals over the session transcripts of a window, written to facts.json, and the
candidates Claude judges by meaning, written to candidates.json.

Usage: workflow_facts.py [--days N] [--project TEXT] [--output PATH] [--candidates PATH] [--reports PATH]
"""
import argparse
import collections
import datetime
import json
import os
import re
import statistics
from pathlib import Path

from rewrite_rate import classify
from session_stats import FILE_TOOLS, LARGE_RESULT, get_context, get_prompt
from shell_edits import get_kind, get_target_class
from transcripts import (estimate_tokens, get_claude_dir, get_since, get_text, list_parts, list_transcripts,
                         make_evidence, make_excerpt, measure_result, read_records)
from until import describe_call

DEFAULT_DAYS = 14
TOP_COUNT = 10
EVIDENCE_COUNT = 3
REFUSAL_KINDS = (
    ("auto mode denied", "Permission for this action was denied by the Claude Code auto mode classifier"),
    ("safety check denied", "Permission for this command was denied by a built-in"),
    ("auto mode no verdict", "The server-side auto mode classifier gave no verdict"),
    ("user rejected", "The user doesn't want to proceed"),
)
PERMISSION_DENIED = re.compile(r"^Permission\b.*\bdenied\b")
HOOK_BLOCKED = re.compile(r"^\w+(:\w+)? hook error:")
INTERRUPT = "[Request interrupted by user"
ERROR_TAG = re.compile(r"</?tool_use_error>")
COMMAND_SEPARATOR = re.compile(r"&&|\|\||;|\||\n")
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
START_COST_NAMES = ("skills", "session start hooks", "instructions")
COMMAND_NAME = re.compile(r"<command-name>(/[^<]+)</command-name>")
COMMAND_ARGUMENTS = re.compile(r"<command-args>([^<]*)</command-args>")
LIST_ITEM = re.compile(r"^\s*([-*+]|\d+[.)])\s+\S")
CONTINUATION_LINE = re.compile(r"^\s+\S")
HEADING_LINE = re.compile(r"^\s*(#{1,6}\s+(?P<hash>.+?)|\*\*(?P<bold>[^*]+)\*\*:?|__(?P<under>[^_]+)__:?"
                          r"|(?P<colon>[^\s#*_-][^:]{0,58}):)\s*$")
HEADING_LIMIT = 60
FOLLOW_UP_SECONDS = 120
FOLLOW_UP_CHARACTERS = 300
FOLLOW_UP_SESSIONS = 40
CLOSING_HEADING_COUNT = 30
CANDIDATE_PROMPT_LIMIT = 160
PREVIOUS_REPLY_LIMIT = 120
REPEAT_MIN_SESSIONS = 3
SEQUENCE_LENGTH = 3
FACTS_CAP_CHARACTERS = 33000
JSON_CHARACTERS_PER_TOKEN = 2.2
SESSION_ID_LENGTH = 8
LIST_LIMITS = (None, 10, 5, 3, 2, 1)


def get_command_words(command):
    for segment in COMMAND_SEPARATOR.split(command):
        words = [word for word in segment.split() if not ASSIGNMENT.match(word)]
        if words and words[0] != "cd":
            return words
    return []


def get_program(command):
    words = get_command_words(command)
    return os.path.basename(words[0]) if words else ""


def get_command_step(command):
    words = get_command_words(command)
    if not words:
        return ""
    step = os.path.basename(words[0])
    if len(words) > 1 and not words[1].startswith("-"):
        step += " " + words[1]
    return step[:60]


def get_prompt_kind(text):
    if text.startswith(INTERRUPT):
        return "interrupt"
    if COMMAND_NAME.search(text):
        return "command"
    if text.startswith("<"):
        return "system"
    return "plain"


def normalize_prompt(text):
    command = COMMAND_NAME.search(text)
    if command:
        arguments = COMMAND_ARGUMENTS.search(text)
        text = command.group(1) + " " + (arguments.group(1) if arguments else "")
    return re.sub(r"\d+", "N", " ".join(text.lower().split()))[:80]


def get_closing_heading(text):
    """Heading of the list that ends [text], normalized, or None when the reply ends otherwise."""
    lines = [line for line in text.rstrip().splitlines() if line.strip()]
    items = 0
    while lines and (LIST_ITEM.match(lines[-1]) or CONTINUATION_LINE.match(lines[-1])):
        items += 1 if LIST_ITEM.match(lines.pop()) else 0
    heading = HEADING_LINE.match(lines[-1]) if lines and items else None
    if not heading:
        return None
    words = next(group for group in heading.group("hash", "bold", "under", "colon") if group)
    return re.sub(r"\d+", "N", " ".join(words.strip(" *_:").lower().split()))[:HEADING_LIMIT]


def parse_time(record):
    stamp = record.get("timestamp")
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None


def get_shape(call):
    if not call:
        return "unknown"
    if call.get("name") != "Bash":
        return call.get("name") or "unknown"
    command = (call.get("input") or {}).get("command", "")
    return f"Bash {get_program(command)} {classify(command)}"


def get_recent(items, count=EVIDENCE_COUNT):
    return items[::-1][:count]


def get_refusal_kind(text):
    for kind, start in REFUSAL_KINDS:
        if text.startswith(start):
            return kind
    if HOOK_BLOCKED.match(text):
        return "hook blocked"
    if PERMISSION_DENIED.match(text):
        return "permission denied"
    return None


def get_error_key(call, text):
    lines = [line.strip() for line in ERROR_TAG.sub("", text).splitlines() if line.strip()]
    first_line = re.sub(r"\d+", "N", lines[0] if lines else "")[:100]
    if not call:
        return f"unknown: {first_line}"
    if call.get("name") == "Bash":
        command = (call.get("input") or {}).get("command", "")
        return f"Bash {get_program(command)}: {first_line}"
    return f"{call.get('name')}: {first_line}"


class SessionScan:
    """Signals of one session transcript."""

    def __init__(self, session):
        self.session = session
        self.start = None
        self.prompt = ""
        self.first = None
        self.peak = 0
        self.turns = 0
        self.prompts = 0
        self.result_chars = 0
        self.chars_before_edit = None
        self.compactions = []
        self.start_chars = collections.Counter()
        self.calls = {}
        self.reads = set()
        self.large_results = []
        self.pictures = collections.Counter()
        self.rereads = []
        self.refusals = []
        self.errors = []
        self.shell_edits = collections.Counter()
        self.shell_edit_evidence = []
        self.prompt_hooks = []
        self.last_reply = ""
        self.last_reply_time = None
        self.stop_before_prompt = None
        self.open_closing_reply = None
        self.closing_replies = []
        self.follow_ups = []
        self.interrupts = []
        self.prompt_texts = []
        self.steps = []

    def add(self, record):
        if self.start is None and record.get("timestamp"):
            self.start = record["timestamp"]
        kind = record.get("type")
        if kind == "assistant":
            self.add_assistant(record)
        elif kind == "user" and not record.get("isMeta"):
            self.add_user(record)
        elif kind == "attachment":
            self.add_attachment(record, record.get("attachment") or {})
        elif kind == "system" and record.get("subtype") == "compact_boundary":
            self.add_compaction(record)

    def add_assistant(self, record):
        usage = record.get("message", {}).get("usage")
        if usage:
            context = get_context(usage)
            if self.first is None:
                self.first = context
            self.peak = max(self.peak, context)
            self.turns += 1
        for part in list_parts(record, "text"):
            self.add_reply(record, part.get("text") or "")
        for call in list_parts(record, "tool_use"):
            self.calls[call.get("id")] = call
            self.add_call(record, call)

    def add_reply(self, record, text):
        if not text.strip():
            return
        self.last_reply = text
        self.last_reply_time = parse_time(record)
        heading = get_closing_heading(text)
        self.open_closing_reply = None
        if heading:
            self.open_closing_reply = {
                "heading": heading,
                "evidence": make_evidence(self.session, record, text[-CANDIDATE_PROMPT_LIMIT:]),
                "has_question": "?" in text,
                "next_prompt": "",
            }

    def close_turn(self, next_prompt):
        if self.open_closing_reply:
            self.open_closing_reply["next_prompt"] = make_excerpt(next_prompt)
            self.closing_replies.append(self.open_closing_reply)
            self.open_closing_reply = None

    def add_prompt(self, record, text):
        kind = get_prompt_kind(text.lstrip())
        if kind == "interrupt":
            self.interrupts.append(make_evidence(self.session, record, self.last_reply))
            self.stop_before_prompt = "interrupt"
            self.open_closing_reply = None
            return
        if kind == "system":
            return
        self.prompts += 1
        self.prompt_texts.append((normalize_prompt(text), make_evidence(self.session, record, text)))
        self.close_turn(text)
        if kind == "plain" and self.last_reply:
            self.add_follow_up(record, text)
        self.stop_before_prompt = None

    def add_follow_up(self, record, text):
        """Keeps a prompt that may correct the reply before it: after a stop, or short and soon after the reply."""
        reason = self.stop_before_prompt
        prompt_time = parse_time(record)
        if not reason and prompt_time and self.last_reply_time and len(text.strip()) <= FOLLOW_UP_CHARACTERS:
            if (prompt_time - self.last_reply_time).total_seconds() <= FOLLOW_UP_SECONDS:
                reason = "quick"
        if reason:
            follow_up = make_evidence(self.session, record, text)
            follow_up["after"] = reason
            follow_up["previous_reply"] = make_excerpt(self.last_reply)[:PREVIOUS_REPLY_LIMIT]
            self.follow_ups.append(follow_up)

    def add_call(self, record, call):
        self.open_closing_reply = None
        name = call.get("name")
        arguments = call.get("input") or {}
        if name in FILE_TOOLS:
            self.shell_edits["file tool"] += 1
            if self.chars_before_edit is None:
                self.chars_before_edit = self.result_chars
            path = arguments.get("file_path") or arguments.get("notebook_path")
            self.reads = {read for read in self.reads if read[0] != path}
        elif name == "Read":
            read = (arguments.get("file_path"), arguments.get("offset"), arguments.get("limit"))
            if read in self.reads:
                self.rereads.append((read[0], make_evidence(self.session, record, f"Read {read[0]}")))
            self.reads.add(read)
        elif name == "Bash":
            command = arguments.get("command", "")
            self.add_shell_edit(record, command)
            self.steps.append((get_command_step(command), (record.get("timestamp") or "")[:16]))

    def add_shell_edit(self, record, command):
        kind = get_kind(command)
        if not kind:
            return
        target = get_target_class(command)
        self.shell_edits[target] += 1
        if target == "source":
            self.shell_edits[kind] += 1
            self.shell_edit_evidence.append(make_evidence(self.session, record, command))

    def add_user(self, record):
        results = list_parts(record, "tool_result")
        if not results and not record.get("isCompactSummary"):
            if not self.prompt:
                self.prompt = get_prompt(record)
            self.add_prompt(record, get_text(record.get("message", {}).get("content")))
        for result in results:
            size, picture_count = measure_result(result.get("content"))
            self.result_chars += size
            call = self.calls.get(result.get("tool_use_id"))
            if picture_count:
                self.pictures[call.get("name") if call else "unknown"] += picture_count
            if size > LARGE_RESULT:
                name, target = describe_call(call) if call else ("unknown", "")
                evidence = make_evidence(self.session, record, f"{name} {target}")
                self.large_results.append((size, evidence))
            if result.get("is_error"):
                self.add_error(record, call, get_text(result.get("content")))

    def add_error(self, record, call, text):
        if text.startswith(INTERRUPT):
            self.interrupts.append(make_evidence(self.session, record, f"{get_shape(call)}: {self.last_reply}"))
            self.stop_before_prompt = "interrupt"
            return
        kind = get_refusal_kind(text)
        if kind == "user rejected":
            self.stop_before_prompt = "rejected"
        if kind:
            shape = get_shape(call)
            self.refusals.append((kind, shape, make_evidence(self.session, record, f"{shape}: {text}")))
        else:
            self.errors.append((get_error_key(call, text), make_evidence(self.session, record, text)))

    def add_attachment(self, record, attachment):
        kind = attachment.get("type")
        if kind == "hook_additional_context":
            text = get_text(attachment.get("content"))
            event = attachment.get("hookEvent")
            if event == "UserPromptSubmit":
                self.prompt_hooks.append(text)
            elif event == "SessionStart" and not self.turns:
                self.start_chars["session start hooks"] += len(text)
        elif self.turns:
            return
        elif kind == "skill_listing":
            self.start_chars["skills"] += len(attachment.get("content") or "")
        elif kind == "instructions":
            files = [item for item in attachment.get("files") or [] if isinstance(item, dict)]
            self.start_chars["instructions"] += sum(len(item.get("content") or "") for item in files)

    def add_compaction(self, record):
        metadata = record.get("compactMetadata") or {}
        tokens = metadata.get("preTokens") or 0
        text = f"{metadata.get('trigger', 'unknown')} compaction at {tokens} tokens"
        self.compactions.append((tokens, make_evidence(self.session, record, text)))


def scan_transcript(path):
    scan = SessionScan(Path(path).stem[:SESSION_ID_LENGTH])
    for record in read_records(path):
        scan.add(record)
    scan.close_turn("")
    return scan


def summarize(values):
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "median": int(statistics.median(ordered)),
        "p90": ordered[int(0.9 * (len(ordered) - 1))],
        "max": ordered[-1],
    }


def make_session_row(scan):
    return {
        "session": scan.session,
        "time": scan.start[:16],
        "first": scan.first,
        "peak": scan.peak,
        "turns": scan.turns,
        "compactions": len(scan.compactions),
        "excerpt": make_excerpt(scan.prompt),
    }


def build_context(scans):
    start_cost = {}
    for name in START_COST_NAMES:
        tokens = [estimate_tokens(scan.start_chars[name]) for scan in scans if scan.start_chars[name]]
        start_cost[name] = summarize(tokens)
    compactions = [item for scan in scans for item in scan.compactions]
    compactions.sort(key=lambda item: item[0], reverse=True)
    largest = sorted(scans, key=lambda scan: scan.peak, reverse=True)[:TOP_COUNT]
    return {
        "first_turn_tokens": summarize([scan.first for scan in scans]),
        "peak_tokens": summarize([scan.peak for scan in scans]),
        "start_cost_tokens": start_cost,
        "compactions": len(compactions),
        "sessions_with_compaction": sum(1 for scan in scans if scan.compactions),
        "compaction_evidence": [evidence for _, evidence in compactions[:EVIDENCE_COUNT]],
        "largest_sessions": [make_session_row(scan) for scan in largest],
    }


def build_pictures(scans):
    tools = sum((scan.pictures for scan in scans), collections.Counter())
    return {
        "count": sum(tools.values()),
        "sessions": sum(1 for scan in scans if scan.pictures),
        "tools": dict(tools.most_common(5)),
    }


def build_results(scans):
    large = sorted((item for scan in scans for item in scan.large_results), key=lambda item: item[0], reverse=True)
    rereads = collections.defaultdict(list)
    for scan in scans:
        for path, evidence in scan.rereads:
            rereads[path].append(evidence)
    top_rereads = sorted(rereads.items(), key=lambda item: len(item[1]), reverse=True)[:TOP_COUNT]
    before_edit = [estimate_tokens(scan.chars_before_edit) for scan in scans if scan.chars_before_edit is not None]
    return {
        "large_results": len(large),
        "large_result_evidence": [dict(evidence, characters=size) for size, evidence in large[:TOP_COUNT]],
        "pictures": build_pictures(scans),
        "rereads": sum(len(items) for items in rereads.values()),
        "top_rereads": [
            {"path": path, "count": len(items), "evidence": get_recent(items)} for path, items in top_rereads
        ],
        "tokens_read_before_first_edit": summarize(before_edit),
    }


def build_refusals(scans):
    groups = collections.defaultdict(list)
    for scan in scans:
        for kind, shape, evidence in scan.refusals:
            groups[kind].append((shape, evidence))
    refusals = {}
    for kind, items in sorted(groups.items(), key=lambda item: len(item[1]), reverse=True):
        shapes = collections.Counter(shape for shape, _ in items)
        refusals[kind] = {
            "count": len(items),
            "shapes": dict(shapes.most_common(5)),
            "evidence": [evidence for _, evidence in get_recent(items)],
        }
    return refusals


def build_shell_edits(scans):
    counts = collections.Counter()
    evidence = []
    for scan in scans:
        counts.update(scan.shell_edits)
        evidence.extend(scan.shell_edit_evidence)
    source = counts["source"]
    file_tools = counts["file tool"]
    share = round(100.0 * source / (source + file_tools), 1) if source + file_tools else 0.0
    return {
        "source": source,
        "kinds": {kind: counts[kind] for kind in ("in-place", "redirect", "tee", "python")},
        "task_state": counts["task state"],
        "temporary": counts["temporary"],
        "file_tools": file_tools,
        "source_share_percent": share,
        "evidence": get_recent(evidence),
    }


def build_tool_errors(scans):
    groups = collections.defaultdict(list)
    for scan in scans:
        for key, evidence in scan.errors:
            groups[key].append(evidence)
    ordered = sorted(groups.items(), key=lambda item: len(item[1]), reverse=True)[:TOP_COUNT]
    return {
        "count": sum(len(items) for items in groups.values()),
        "top": [
            {
                "error": key,
                "count": len(items),
                "sessions": len({evidence["session"] for evidence in items}),
                "evidence": get_recent(items),
            }
            for key, items in ordered
        ],
    }


def build_prompt_hooks(scans):
    groups = collections.defaultdict(list)
    for scan in scans:
        for text in scan.prompt_hooks:
            groups[make_excerpt(text)[:80]].append(len(text))
    ordered = sorted(groups.items(), key=lambda item: sum(item[1]), reverse=True)[:TOP_COUNT]
    return {
        "prompts": sum(scan.prompts for scan in scans),
        "hooks": [
            {
                "text": text,
                "count": len(sizes),
                "tokens_each": estimate_tokens(int(statistics.median(sizes))),
                "tokens_total": estimate_tokens(sum(sizes)),
            }
            for text, sizes in ordered
        ],
    }


def build_follow_ups(scans):
    follow_ups = [follow_up for scan in scans for follow_up in scan.follow_ups]
    interrupts = [interrupt for scan in scans for interrupt in scan.interrupts]
    return {
        "prompts": len(follow_ups),
        "sessions": len({follow_up["session"] for follow_up in follow_ups}),
        "after": dict(collections.Counter(follow_up["after"] for follow_up in follow_ups)),
        "interrupts": len(interrupts),
        "interrupt_sessions": len({interrupt["session"] for interrupt in interrupts}),
        "interrupt_evidence": get_recent(interrupts),
    }


def build_repeated_prompts(scans):
    groups = collections.defaultdict(list)
    for scan in scans:
        for text, evidence in scan.prompt_texts:
            groups[text].append(evidence)
    repeated = []
    for text, items in groups.items():
        sessions = len({evidence["session"] for evidence in items})
        if sessions >= REPEAT_MIN_SESSIONS:
            repeated.append({"prompt": text, "count": len(items), "sessions": sessions,
                             "evidence": get_recent(items)})
    repeated.sort(key=lambda item: item["sessions"], reverse=True)
    return repeated[:TOP_COUNT]


def build_repeated_sequences(scans):
    groups = collections.defaultdict(list)
    for scan in scans:
        seen = set()
        for index in range(len(scan.steps) - SEQUENCE_LENGTH + 1):
            window = scan.steps[index:index + SEQUENCE_LENGTH]
            steps = tuple(step for step, _ in window)
            if steps in seen or len(set(steps)) < 2 or not all(steps):
                continue
            seen.add(steps)
            groups[steps].append({"session": scan.session, "time": window[0][1], "excerpt": " ; ".join(steps)})
    repeated = [
        {"steps": " ; ".join(steps), "sessions": len(items), "evidence": get_recent(items)}
        for steps, items in groups.items()
        if len(items) >= REPEAT_MIN_SESSIONS
    ]
    repeated.sort(key=lambda item: item["sessions"], reverse=True)
    return repeated[:TOP_COUNT]


def group_closing_replies(scans):
    groups = collections.defaultdict(list)
    for scan in scans:
        for reply in scan.closing_replies:
            groups[reply["heading"]].append(reply)
    return groups


def build_closing_sections(scans):
    groups = group_closing_replies(scans)
    return {"replies": sum(len(replies) for replies in groups.values()), "headings": len(groups)}


def build_candidates(scans):
    """Prompts and headings that Claude judges by meaning: one recent follow-up per session, the top headings."""
    follow_ups = []
    for scan in sorted(scans, key=lambda scan: scan.start, reverse=True):
        if scan.follow_ups and len(follow_ups) < FOLLOW_UP_SESSIONS:
            follow_up = scan.follow_ups[-1]
            follow_ups.append(dict(follow_up, excerpt=follow_up["excerpt"][:CANDIDATE_PROMPT_LIMIT]))
    ordered = sorted(group_closing_replies(scans).items(), key=lambda item: len(item[1]), reverse=True)
    headings = []
    for heading, replies in ordered[:CLOSING_HEADING_COUNT]:
        latest = replies[-1]
        headings.append({
            "heading": heading,
            "replies": len(replies),
            "sessions": len({reply["evidence"]["session"] for reply in replies}),
            "without_question_mark": sum(1 for reply in replies if not reply["has_question"]),
            "example": dict(latest["evidence"], next_prompt=latest["next_prompt"][:PREVIOUS_REPLY_LIMIT]),
        })
    return {"follow_ups": follow_ups, "closing_headings": headings}


def format_candidates(candidates):
    """JSON text with one candidate per line."""
    groups = []
    for key, items in candidates.items():
        lines = ",\n".join(json.dumps(item, ensure_ascii=False) for item in items)
        groups.append(f'"{key}": [\n{lines}\n]')
    return "{\n" + ",\n".join(groups) + "\n}\n"


def build_facts(scans, since, days, project):
    return {
        "window": {"since": since, "days": days, "project": project},
        "sessions": len(scans),
        "context": build_context(scans),
        "results": build_results(scans),
        "refusals": build_refusals(scans),
        "shell_edits": build_shell_edits(scans),
        "tool_errors": build_tool_errors(scans),
        "prompt_hooks": build_prompt_hooks(scans),
        "follow_ups": build_follow_ups(scans),
        "repeated_prompts": build_repeated_prompts(scans),
        "repeated_command_sequences": build_repeated_sequences(scans),
        "closing_sections": build_closing_sections(scans),
    }


def trim_lists(value, limit):
    if isinstance(value, list):
        return [trim_lists(item, limit) for item in value[:limit]]
    if isinstance(value, dict):
        return {key: trim_lists(item, limit) for key, item in value.items()}
    return value


def format_facts(facts, cap_characters=FACTS_CAP_CHARACTERS):
    """JSON text of the facts, with every list cut to its first entries until the text fits the cap."""
    for limit in LIST_LIMITS:
        trimmed = trim_lists(facts, limit) if limit else facts
        trimmed["window"]["list_limit"] = limit
        text = json.dumps(trimmed, indent=1, ensure_ascii=False)
        if len(text) <= cap_characters:
            break
    return text


def estimate_json_tokens(text):
    return int(len(text) / JSON_CHARACTERS_PER_TOKEN)


def collect_scans(since, project=None, projects_dir=None):
    scans = []
    for path in list_transcripts(since, project, projects_dir):
        scan = scan_transcript(path)
        if scan.start and scan.start >= since and scan.turns:
            scans.append(scan)
    return scans


def get_rate(value, count):
    return round(value / count, 3) if count else 0.0


def build_baseline(facts):
    """Numbers of one run that a later run compares against: medians, and counts per session or per prompt."""
    sessions = facts["sessions"]
    context = facts["context"]
    results = facts["results"]
    hooks = facts["prompt_hooks"]
    metrics = {
        "sessions": sessions,
        "first_turn_tokens_median": context["first_turn_tokens"].get("median", 0),
        "peak_tokens_median": context["peak_tokens"].get("median", 0),
        "compactions_per_session": get_rate(context["compactions"], sessions),
    }
    for name, summary in context["start_cost_tokens"].items():
        metrics[f"start_tokens_median.{name}"] = summary.get("median", 0)
    metrics["large_results_per_session"] = get_rate(results["large_results"], sessions)
    metrics["pictures_per_session"] = get_rate(results["pictures"]["count"], sessions)
    metrics["rereads_per_session"] = get_rate(results["rereads"], sessions)
    metrics["tokens_read_before_first_edit_median"] = results["tokens_read_before_first_edit"].get("median", 0)
    for kind, refusal in facts["refusals"].items():
        metrics[f"refusals_per_session.{kind}"] = get_rate(refusal["count"], sessions)
    metrics["shell_edit_source_share_percent"] = facts["shell_edits"]["source_share_percent"]
    metrics["tool_errors_per_session"] = get_rate(facts["tool_errors"]["count"], sessions)
    hook_tokens = sum(hook["tokens_total"] for hook in hooks["hooks"])
    metrics["prompt_hook_tokens_per_prompt"] = get_rate(hook_tokens, hooks["prompts"])
    metrics["interrupts_per_session"] = get_rate(facts["follow_ups"]["interrupts"], sessions)
    return metrics


def compare_baselines(previous, current):
    compared = {}
    for name, value in current.items():
        if name in previous:
            compared[name] = {"previous": previous[name], "current": value, "change": round(value - previous[name], 3)}
    return compared


def get_report_stem(date, project):
    stem = f"{date}-workflow"
    if project:
        stem += "-" + re.sub(r"[^A-Za-z0-9]+", "-", project).strip("-")
    return stem


def find_previous_baseline(reports_dir, project):
    """Newest baseline of the same project filter; the file names start with their date."""
    for path in sorted(reports_dir.glob("*-workflow*.json"), reverse=True):
        try:
            baseline = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(baseline, dict) and baseline.get("project") == project and "metrics" in baseline:
            return baseline
    return None


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--project", help="text in the project folder name under projects/")
    parser.add_argument("--output", type=Path, default=get_claude_dir() / "hey-improve" / "facts.json")
    parser.add_argument("--candidates", type=Path, default=get_claude_dir() / "hey-improve" / "candidates.json")
    parser.add_argument("--reports", type=Path, default=get_claude_dir() / "hey-improve" / "reports")
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    since = get_since(arguments.days)
    scans = collect_scans(since, arguments.project)
    facts = build_facts(scans, since, arguments.days, arguments.project)
    date = datetime.date.today().isoformat()
    baseline = {"date": date, "project": arguments.project, "days": arguments.days, "metrics": build_baseline(facts)}
    previous = find_previous_baseline(arguments.reports, arguments.project)
    facts["compare"] = None
    if previous:
        metrics = compare_baselines(previous["metrics"], baseline["metrics"])
        facts["compare"] = {"previous_date": previous["date"], "previous_days": previous.get("days"), "metrics": metrics}
    text = format_facts(facts)
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(text, encoding="utf-8")
    candidates = format_candidates(build_candidates(scans))
    arguments.candidates.parent.mkdir(parents=True, exist_ok=True)
    arguments.candidates.write_text(candidates, encoding="utf-8")
    stem = get_report_stem(date, arguments.project)
    arguments.reports.mkdir(parents=True, exist_ok=True)
    baseline_path = arguments.reports / f"{stem}.json"
    baseline_path.write_text(json.dumps(baseline, indent=1), encoding="utf-8")
    print(f"{arguments.output}: {len(text)} characters, about {estimate_json_tokens(text)} tokens, "
          f"{len(scans)} sessions since {since}")
    print(f"{arguments.candidates}: {len(candidates)} characters, about {estimate_json_tokens(candidates)} tokens")
    print(f"baseline: {baseline_path}; compared with: {previous['date'] if previous else 'none'}")
    print(f"report: {arguments.reports / (stem + '.md')}")


if __name__ == "__main__":
    main()
