"""Automatic sessions: the auto, handoff and hook commands."""
import contextlib
import datetime
import json
import os
import re
import sys
import time
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.git import SKILL_NAME
from review_tool.patches import list_ready_fix_ids
from review_tool.record import has_unreviewed_fixes, list_findings, list_open_finding_ids, list_picked_fixes
from review_tool.work_folder import (
    find_work, get_cache_folder, load_review, load_state, lock_state, read_auto, save_state, write_json_file,
)


def format_auto(auto):
    if not auto.get("on"):
        return "automatic sessions: off"
    if auto["max"] is None:
        return f"automatic sessions: on, {auto['sessions']} in a row, no limit"
    return f"automatic sessions: on, {auto['sessions']} of {auto['max']} in a row"


def run_auto(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if arguments.action == "on":
        if arguments.max is not None and arguments.max < 1:
            raise ReviewError(f"--max must be at least 1, not {arguments.max}")
        state["auto"] = {"on": True, "max": arguments.max, "sessions": 0,
                         "saved_at_handoff": count_saved_work(work, state)}
        save_state(work, state)
    elif arguments.action == "off":
        state["auto"] = {**read_auto(state), "on": False}
        save_state(work, state)
    print(format_auto(read_auto(state)))


SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]+$")


def get_handoff_path(session_id):
    """Returns the handoff marker of a Claude Code session; raises ReviewError for an id that is no file name."""
    if not SESSION_ID_PATTERN.match(session_id or ""):
        raise ReviewError(f"not a Claude Code session id: {session_id!r}")
    return get_cache_folder() / "handoff" / f"{session_id}.json"


def count_saved_work(work, state):
    """Returns how much of each kind of result the review has saved, so that a session that ends inside a long step
    still shows progress."""
    review = load_review(work)
    if not isinstance(review, dict):
        review = {}
    sections = [section for section in (review.get("sections") or {}).values() if isinstance(section, dict)]
    judged = [group.get("judged") or {} for group in review.get("groups") or [] if isinstance(group, dict)]
    return {
        "steps": len(state["steps"]),
        "fixes": len(list_ready_fix_ids(work, review, list_findings(review))),
        "findings": sum(len(section.get("findings") or []) for section in sections),
        "judged files": sum(len(paths) for areas in judged for paths in areas.values()),
        "test checks": sum(len(section.get("mutations") or []) for section in sections),
        "applied fixes": len(state["applied"]),
        "closed findings": len(list_findings(review)) - len(list_open_finding_ids(review)),
    }


def get_handoff_refusal(work, state):
    """Returns why the review may not go on in an automatic session, or None when it may."""
    auto = read_auto(state)
    if not auto.get("on"):
        return "automatic sessions are off"
    if "report" in state["steps"]:
        review = load_review(work)
        if not list_picked_fixes(state, review) and not has_unreviewed_fixes(state, review):
            return "the review is finished; to go on with fixes the user asked for, name them with --fixes"
    saved_before = auto.get("saved_at_handoff") or {}
    if all(count <= saved_before.get(kind, 0) for kind, count in count_saved_work(work, state).items()):
        return ("no step, fix, finding, judged file or test check saved since the last automatic session started; "
                "auto mode stops without progress")
    if auto["max"] is not None and auto["sessions"] >= auto["max"]:
        return f"{auto['max']} automatic sessions in a row; run auto on to go on"
    return None


def record_picked_fixes(work, ids):
    """Records which findings the user asked to fix, so that the next session goes on with those still open."""
    with lock_state(work):
        state = load_state(work)
        open_ids = list_open_finding_ids(load_review(work))
        unknown = [] if ids == ["all"] else [finding_id for finding_id in ids if finding_id not in open_ids]
        if unknown:
            raise ReviewError(f"--fixes: no open finding {', '.join(unknown)}")
        state["picked_fixes"] = open_ids if ids == ["all"] else ids
        save_state(work, state)


def run_handoff(arguments):
    if arguments.action == "take":
        take_handoff(arguments)
        return
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session_id:
        raise ReviewError("handoff runs only inside a Claude Code session (no CLAUDE_CODE_SESSION_ID)")
    work = find_work(arguments)
    if arguments.fixes:
        record_picked_fixes(work, arguments.fixes)
    refusal = get_handoff_refusal(work, load_state(work))
    if refusal:
        raise ReviewError(f"no handoff: {refusal}")
    path = get_handoff_path(session_id)
    marker = {"work": str(work), "created": datetime.datetime.now().isoformat(timespec="seconds"), "stop": None,
              "kept": arguments.keep, "asked": read_handoff_marker(path).get("asked") or []}
    path.parent.mkdir(parents=True, exist_ok=True)
    oldest = time.time() - HANDOFF_MARKER_DAYS * 24 * 3600
    for old_marker in path.parent.glob("*.json"):
        with contextlib.suppress(OSError):
            if old_marker.stat().st_mtime < oldest:
                old_marker.unlink()
    write_json_file(path, marker)
    print(f"handoff: set; when this turn ends, the plugin clears the context and runs /{SKILL_NAME} continue")


def is_recent_stop(stop):
    try:
        stopped = datetime.datetime.fromisoformat(stop.get("time")).astimezone()
    except (TypeError, ValueError):
        return False
    return (datetime.datetime.now().astimezone() - stopped).total_seconds() <= RELOAD_AGE_MAX_SECONDS


def take_handoff(arguments):
    """Prints the plugin's verdict on this session's handoff marker: none, go, held or dropped.

    `go` counts the automatic session and marks the marker as taken; `held` keeps it for a later turn end; `dropped`
    removes it and leaves the session waiting for the user. The reason `reload` means that the plugin was loaded, not
    that a turn ended: right after a turn end it counts as an answer and gets `go` also for a taken marker, since the
    plugin version that took it may have been unloaded before it acted. It leaves a held marker as it is.
    """
    if not arguments.session or not arguments.reason:
        raise ReviewError("handoff take needs --session and --reason")
    path = get_handoff_path(arguments.session)
    print(f"handoff: {decide_handoff(path, arguments.reason, arguments.empty_answer)}")


def decide_handoff(path, reason, is_answer_empty):
    """Returns the verdict that take_handoff prints and changes the marker and the session count to match."""
    if not path.is_file():
        return "none"
    marker = read_handoff_marker(path)
    if marker.get("taken"):
        return decide_used_handoff(path, marker, reason)
    if reason == "reload" and marker.get("held") and marker.get("stop") is None:
        return "none"
    refusal = get_marker_refusal(marker, reason, is_answer_empty)
    if refusal is None and marker["stop"].get("running"):
        write_json_file(path, {**marker, "stop": None, "held": True})
        return f"held (waits for: {'; '.join(marker['stop']['running'])})"
    work = Path(marker.get("work") or "")
    if refusal is None and not (work / "state.json").is_file():
        refusal = f"no review work folder {work}"
    if refusal is None:
        with lock_state(work):
            # The other plugin version can take the marker while this one waits for the lock.
            latest_marker = read_handoff_marker(path)
            if latest_marker.get("taken"):
                return decide_used_handoff(path, latest_marker, reason)
            state = load_state(work)
            refusal = get_handoff_refusal(work, state)
            if refusal is None:
                write_json_file(path, {**marker, "taken": True})
                auto = read_auto(state)
                state["auto"] = {**auto, "sessions": auto["sessions"] + 1,
                                 "saved_at_handoff": count_saved_work(work, state)}
                save_state(work, state)
    if refusal:
        path.unlink(missing_ok=True)
        return f"dropped ({refusal})"
    return "go"


def read_handoff_marker(path):
    """Returns a handoff marker, empty when the file is missing or damaged."""
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return marker if isinstance(marker, dict) else {}


def decide_used_handoff(path, marker, reason):
    """Returns the verdict on a marker that is already taken; deletes it once no plugin version can need it."""
    if reason == "reload" and is_recent_stop(marker.get("stop") or {}):
        return "go"
    path.unlink(missing_ok=True)
    return "none"


def get_marker_refusal(marker, reason, is_answer_empty):
    """Returns why the way the turn ended rules out an automatic session, or None."""
    stop = marker.get("stop")
    if reason not in ("answer", "reload"):
        return f"the turn ended: {reason}"
    if is_answer_empty:
        return "the turn ended without an answer"
    if not isinstance(stop, dict):
        return "no Stop hook record for the turn"
    if reason == "reload" and not is_recent_stop(stop):
        return "the turn ended too long before the plugin loaded"
    return None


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
- It stays open for the next session, as with a build, a server or an Editor: run `review.py handoff --keep` with the \
ID of every command that stays open.
- This session needs its result: leave it running. When the result arrives, save it and run `review.py handoff` again.
Then end the turn with the same one line as before."""

# A plugin that loads this soon after a turn end stands in for the plugin version it replaced, which could not finish
# the handoff; a session that is opened again later never goes on by itself.
RELOAD_AGE_MAX_SECONDS = 60
HANDOFF_MARKER_DAYS = 30


def shorten(text, width):
    line = " ".join(text.split())
    return line if len(line) <= width else line[:width - 3] + "..."


def get_run_name(run):
    return shorten(run.get("description") or run.get("command") or run["id"], RUN_NAME_WIDTH)


def describe_run(run):
    command = shorten(run.get("command") or "", RUN_COMMAND_WIDTH)
    return f"- {run['id']}: {get_run_name(run)}" + (f" | {command}" if command else "")


def run_hook(arguments):
    """Stop hook: records in this session's handoff marker which background runs are still going, and deletes a
    marker that an earlier turn used.

    Runs that hold the handoff are put to Claude as a question, which prolongs the turn. Each run is asked about once,
    so that a run Claude leaves running cannot prolong the turn again.

    Successful in every case, and silent without a marker or with a bad input, so that no other session is disturbed.
    """
    with contextlib.suppress(OSError, ValueError, UnicodeDecodeError, TypeError, AttributeError, KeyError, ReviewError):
        hook_input = json.load(sys.stdin)
        session_id = hook_input.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            return
        path = get_handoff_path(session_id)
        if not path.is_file():
            return
        marker = json.loads(path.read_text(encoding="utf-8"))
        if marker.get("taken"):
            path.unlink()
            return
        tasks = hook_input.get("background_tasks") or []
        kept = marker.get("kept") or []
        running = [task for task in tasks
                   if task.get("status") not in FINISHED_TASK_STATES and task.get("type") not in WATCHER_TASK_TYPES
                   and task.get("id") not in kept]
        asked = marker.get("asked") or []
        unasked = [run for run in running if run["id"] not in asked]
        stop = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "running": [get_run_name(run) for run in running]}
        write_json_file(path, {**marker, "asked": asked + [run["id"] for run in unasked], "stop": stop})
        if unasked:
            question = RUNNING_COMMANDS_QUESTION.format(runs="\n".join(map(describe_run, unasked)))
            print(json.dumps({"decision": "block", "reason": question}))
