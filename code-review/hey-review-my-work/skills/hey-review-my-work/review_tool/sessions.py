"""How many sessions a review takes and what fits into the current one."""
import json
import os
import re

from review_tool.errors import ReviewError
from review_tool.record import (
    format_area_coverage, format_coverage, get_area_coverage, get_coverage, list_group_files, read_file_lenses,
)
from review_tool.scope import format_tokens
from review_tool.work_folder import find_session_transcript, read_group

GROUP_STEP = re.compile(r"^group-([0-9]+)$")

# The context-guard plugin's first note comes at this setting, with the same default, so a review session stops
# where the guard would ask to save.
CONTEXT_BUDGET_SETTING = "CONTEXT_GUARD_FIRST_WARNING"
DEFAULT_CONTEXT_BUDGET_TOKENS = 350_000

# Fit over 20 single-group review sessions: reading a group, its callers, proofs and notes grows the context by
# about 136k tokens plus half the group's code size; the code size alone predicts the growth poorly.
GROUP_CONTEXT_BASE_TOKENS = 136_000
GROUP_CONTEXT_TOKENS_PER_CODE_TOKEN = 0.52

# Median context at the start of those 20 sessions.
REVIEW_SESSION_START_TOKENS = 53_000

# Context growth of one reviewed group of other work only, by its place in the session ("first" after a session
# start, else "later"): the median growth of the work groups recorded by `mark group-N`, fitted offline over
# WORK_MODEL_RUNS reviews. Groups whose files the session had opened before the review are not in the fit.
WORK_GROUP_GROWTH_TOKENS = {"first": 43_300, "later": 16_100}
WORK_MODEL_RUNS = 5
CODE_MODEL_LABEL = "from code reviews"

# The context size is in the last assistant entry's usage; the tail holds it even for a long session.
TRANSCRIPT_TAIL_BYTES = 400_000


def list_done_group_sessions(state, done):
    """Returns ({group number: session number} for the done groups, the session ids in that numbering): sessions are
    numbered in the order their first group was marked, and groups marked outside a session, or without a group
    record, share one."""
    records = state.get("groups") or {}
    marking_order = list(records)
    marked = [number for number in done if f"group-{number}" in records]
    marked.sort(key=lambda number: marking_order.index(f"group-{number}"))
    marked += [number for number in done if number not in marked]
    session_ids = []
    sessions = {}
    for number in marked:
        session_id = (records.get(f"group-{number}") or {}).get("session")
        if session_id not in session_ids:
            session_ids.append(session_id)
        sessions[number] = session_ids.index(session_id) + 1
    return sessions, session_ids


def get_session_number(session_ids):
    """Returns this session's number in the numbering of list_done_group_sessions: a session that has marked no group
    comes after those that have."""
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return session_ids.index(session_id) + 1 if session_id in session_ids else len(session_ids) + 1


def read_planning_context(state):
    """Returns the context size the next group starts from: the session's context now, else its latest recorded
    point, else the median context at a review session's start."""
    context = read_session_context_tokens()
    if context is not None:
        return context
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    points = [point["context"] for point in state.get("contexts", [])
              if session_id and point["session"] == session_id and point["context"] is not None]
    return points[-1] if points else REVIEW_SESSION_START_TOKENS


def plan_sessions(state, review, groups, budget):
    """Places the reading groups in sessions with the stop rule's model: done groups keep the session they were
    marked in; the open groups follow in this session from its context now, and a group whose expected growth
    would pass the budget moves to a new session that starts at the median start context, unless the session it
    would leave holds no more than that. Returns (number, name, reading tokens, session) per group."""
    file_tokens = {entry["path"]: entry.get("tokens") for entry in state["files"]}
    done = [number for number in range(1, len(groups) + 1) if f"group-{number}" in state["steps"]]
    done_sessions, session_ids = list_done_group_sessions(state, done)
    session = get_session_number(session_ids)
    context = read_planning_context(state)
    position = get_next_group_position(state)
    planned = []
    for number, group in enumerate(groups, 1):
        tokens = sum(file_tokens.get(path) or 0 for path in group.get("files") or [])
        if number in done_sessions:
            planned.append((number, group.get("name", ""), tokens, done_sessions[number]))
            continue
        code_tokens, work_tokens = count_lens_tokens(state, review, list_group_files(group))
        growth, _label = estimate_group_growth(code_tokens, work_tokens, position)
        if context + growth > budget and context > REVIEW_SESSION_START_TOKENS:
            session, context, position = session + 1, REVIEW_SESSION_START_TOKENS, 1
            growth, _label = estimate_group_growth(code_tokens, work_tokens, position)
        planned.append((number, group.get("name", ""), tokens, session))
        context += growth
        position += 1
    return planned


def read_context_budget():
    """Returns the context size in tokens a review session stops before; raises ReviewError on a bad setting."""
    value = os.environ.get(CONTEXT_BUDGET_SETTING, str(DEFAULT_CONTEXT_BUDGET_TOKENS)).strip()
    if not value.isdigit() or int(value) == 0:
        raise ReviewError(f"{CONTEXT_BUDGET_SETTING} must be a positive whole number of tokens, not {value!r}")
    return int(value)


def estimate_group_context(code_tokens):
    """Returns the context growth in tokens expected from reviewing a group with this much code."""
    return round(GROUP_CONTEXT_BASE_TOKENS + GROUP_CONTEXT_TOKENS_PER_CODE_TOKEN * code_tokens)


def estimate_group_growth(code_tokens, work_tokens, position=1):
    """Returns (growth in tokens, model label) expected from reviewing one group with these reading sizes at this
    place in its session (1 for the first group after a session start). A group with code uses the code model over
    all its tokens: the work model is a flat median that cannot size the larger part. A group of other work only
    uses the work model's median for its place, and at least its reading size, which the median ignores."""
    if code_tokens:
        return estimate_group_context(code_tokens + work_tokens), CODE_MODEL_LABEL
    median = WORK_GROUP_GROWTH_TOKENS["first" if position <= 1 else "later"]
    return max(median, work_tokens), f"provisional, from {WORK_MODEL_RUNS} runs"


def read_session_context_tokens():
    """Returns the session's current context size in tokens, or None without a transcript or a usage entry."""
    transcript_path = find_session_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID"))
    if transcript_path is None:
        return None
    with open(transcript_path, "rb") as transcript:
        transcript.seek(0, os.SEEK_END)
        transcript.seek(max(0, transcript.tell() - TRANSCRIPT_TAIL_BYTES))
        lines = transcript.read().decode("utf-8", errors="ignore").splitlines()
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        usage = (entry.get("message") or {}).get("usage")
        if usage:
            return (usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                    + usage.get("cache_creation_input_tokens", 0))
    return None


def count_lens_tokens(state, review, paths):
    """Returns (code tokens, other-work tokens) of these files, each counted by its lens after the triage's class
    moves; a file without a lens counts in neither."""
    lenses, _ = read_file_lenses(state["files"], review)
    file_tokens = {entry["path"]: entry.get("tokens") or 0 for entry in state["files"]}
    sizes = {"code": 0, "work": 0}
    for path in paths:
        if path in lenses:
            sizes[lenses[path]] += file_tokens.get(path, 0)
    return sizes["code"], sizes["work"]


def get_next_group_position(state):
    """Returns the place the next group takes in this session: 1 + the groups marked in it, 1 outside a session."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        return 1
    points = state.get("contexts", [])
    return 1 + sum(1 for point in points if point["session"] == session and GROUP_STEP.match(point["step"]))


def print_next_group_fit(code_tokens, work_tokens, position, budget):
    growth, label = estimate_group_growth(code_tokens, work_tokens, position)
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
    groups = review.get("groups") if isinstance(review, dict) and isinstance(review.get("groups"), list) else None
    if not groups:
        return
    budget = read_context_budget()
    planned = plan_sessions(state, review, groups, budget)
    sessions = max(entry[3] for entry in planned)
    done = [number for number, *_rest in planned if f"group-{number}" in state["steps"]]
    print(f"groups: {len(done)} of {len(planned)} done; sessions planned: {sessions}")
    print(f"context budget per session: ~{format_tokens(budget)} tokens ({CONTEXT_BUDGET_SETTING})")
    print(format_coverage(get_coverage(state["files"], review)))
    area_coverage = get_area_coverage(state["files"], review)
    if area_coverage:
        print(format_area_coverage(area_coverage))
    for number, name, tokens, session in planned:
        mark = " done" if number in done else ""
        print(f"  group-{number} ~{format_tokens(tokens)} session {session}{mark}  {name}")
    pending = [entry for entry in planned if entry[0] not in done]
    if pending:
        number, name, _tokens, session = pending[0]
        print(f"next: group-{number} {name} (session {session} of {sessions})")
        code_tokens, work_tokens = count_lens_tokens(state, review, list_group_files(read_group(review, number)))
        print_next_group_fit(code_tokens, work_tokens, get_next_group_position(state), budget)
