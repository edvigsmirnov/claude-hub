"""Where a review stands: the now, progress and status commands."""
import contextlib
import datetime
import json
import os
from pathlib import Path

from review_tool.checks import get_tree_key
from review_tool.criteria import get_field_area_id
from review_tool.errors import NoWorkFolderError, ReviewError
from review_tool.handoff import format_auto
from review_tool.patches import list_patch_ids, list_ready_fix_ids
from review_tool.record import AREAS, list_findings, print_triage_record, summarize_findings, upgrade_review
from review_tool.sessions import (
    GROUP_STEP, get_session_number, list_done_group_sessions, plan_sessions, print_session_plan, read_context_budget,
    read_session_context_tokens,
)
from review_tool.steps import (
    STEPS_AFTER_GROUPS, has_test_pass, list_steps_before_groups, record_context_point, require_earlier_steps,
)
from review_tool.work_folder import (
    EARLIER_SKILL_NOTE, find_work, format_earlier, get_session_process, is_recorded_by_earlier_skill, load_review,
    load_state, load_triage, locate_root, lock_state, print_held_reviews, read_auto, read_group, read_held_pointer,
    save_state,
)
from review_tool.worktrees import MUTATION_RECORD, check_worktree

# What a session does in a reading group, in the usual order; only a high-risk group gets a second reading.
ACTIVITIES = ("reading", "second-reading", "proving")


def run_now(arguments):
    """Records the step this session works on and what it does there: the activity in a group, the finding in fixes."""
    work = find_work(arguments)
    state = load_state(work)
    step = arguments.step
    if step in state["steps"]:
        raise ReviewError(f"{step} is already marked as finished")
    group_step = GROUP_STEP.match(step)
    if arguments.activity and not group_step:
        raise ReviewError(f"only a group has an activity; run now {step}")
    if arguments.finding and step != "fixes":
        raise ReviewError(f"--finding belongs to now fixes; run now {step}")
    require_earlier_steps(work, state, step)
    if group_step:
        read_group(load_triage(work, f"now {step}"), int(group_step.group(1)))
    if arguments.finding:
        require_finding(load_triage(work, f"now {step}"), arguments.finding)
    now = {"step": step, "activity": arguments.activity, "finding": arguments.finding}
    earlier = state.get("now") or {}
    if now != {name: earlier.get(name) for name in now}:
        moment = datetime.datetime.now()
        step_time = change_step(state, step, moment)
        state["now"] = {**now, "time": moment.isoformat(timespec="seconds"), "step_time": step_time}
        save_state(work, state)
    print(format_now(state))


def require_finding(review, finding_id):
    if finding_id not in [finding.get("id") for finding in list_findings(review)]:
        raise ReviewError(f"review.json has no finding {finding_id}")


def change_step(state, step, moment):
    """Records how long the session worked on the step it leaves; returns the time from which the total time of `step`
    counts, which leaves out the time spent on other steps since then."""
    earlier = state.get("now")
    if earlier and earlier["step"] == step:
        return get_step_time(earlier)
    step_seconds = state.setdefault("step_seconds", {})
    if earlier:
        started = datetime.datetime.fromisoformat(get_step_time(earlier))
        step_seconds[earlier["step"]] = int((moment - started).total_seconds())
    start = moment - datetime.timedelta(seconds=step_seconds.get(step, 0))
    return start.isoformat(timespec="seconds")


def get_step_time(now):
    """Returns the time from which the total time of the recorded step counts; a record without it gives the start of
    the activity."""
    return now.get("step_time", now["time"])


def format_now(state):
    now = state.get("now")
    if not now:
        return "now: not recorded"
    detail = now["activity"] or now.get("finding")
    detail_text = f" {detail}" if detail else ""
    return f"now: {now['step']}{detail_text}, since {now['time']}"


def run_progress(arguments):
    """Prints where the review of this Claude Code session stands as JSON, for the plugin: null without an open
    review whose triage is marked. Writes nothing, unlike status, so it can run at any time."""
    session = get_session_process()
    if arguments.work:
        work = find_work(arguments, allows_earlier_skill=True)
    else:
        work = read_held_pointer(session) if session else None
    print(json.dumps(describe_progress(work) if work else None))


def describe_progress(work):
    """Returns the review's steps in order with their states (done, begun, now, ahead), or None before the triage is
    marked. "begun" is an open group ahead of the one the session works on. "sessionsAhead" of an open group is the
    forecast distance to its session: 0 for this one. "fixes" has "fixesReady" and "fixesTotal", the findings with a
    ready fix and all findings; while the session works on a fix that is not ready, also its finding as "finding"."""
    state, review = load_state(work), load_review(work)
    groups = review.get("groups") if isinstance(review, dict) else None
    if is_recorded_by_earlier_skill(state) or "triage" not in state["steps"] or not isinstance(groups, list) or not groups:
        return None
    planned = plan_sessions(state, review, groups, read_context_budget())
    done_groups = [number for number, *_rest in planned if f"group-{number}" in state["steps"]]
    session = get_session_number(list_done_group_sessions(state, done_groups)[1])
    records = state.get("groups") or {}
    steps = [{"id": name} for name in list_steps_before_groups(review)]
    for number, name, _tokens, group_session in planned:
        step = {"id": f"group-{number}", "number": number, "name": name}
        if number in done_groups:
            step["candidates"] = (records.get(step["id"]) or {}).get("candidates")
        else:
            step["sessionsAhead"] = group_session - session
        steps.append(step)
    steps += [{"id": name} for name in STEPS_AFTER_GROUPS if name != "tests" or has_test_pass(review)]
    set_step_states(steps, state)
    describe_fixes(next(step for step in steps if step["id"] == "fixes"), work, state, review)
    session_ids = {point["session"] for point in state.get("contexts", []) if point["session"]}
    sections = count_findings_per_section(review)
    return {
        "work": str(work),
        "root": Path(state["root"]).name,
        "hasSeveralSessions": len(session_ids) > 1 or max(entry[3] for entry in planned) > 1,
        "groupsDone": len(done_groups),
        "groups": len(planned),
        "findings": sum(section["count"] for section in sections),
        "findingsPerSection": sections,
        "steps": steps,
    }


def count_findings_per_section(review):
    """Returns the report sections that have findings with their titles and counts, largest first; sections with the
    same count stay in report order."""
    titles = {area["id"]: area["title"] for area in AREAS}
    titles.update({get_field_area_id(field): field for field in review.get("fields") or []})
    order = list(titles)
    counts = [(section_id, len(section.get("findings") or []))
              for section_id, section in (review.get("sections") or {}).items()]
    counts.sort(key=lambda entry: (-entry[1], order.index(entry[0]) if entry[0] in titles else len(order)))
    return [{"name": titles.get(section_id, section_id), "count": count} for section_id, count in counts if count]


def set_step_states(steps, state):
    """Gives each step its state; the current one, the recorded one or else the first open one, also gets what the
    session does there, since when, and since when it works on the step."""
    now = state.get("now") or {}
    open_ids = [step["id"] for step in steps if step["id"] not in state["steps"]]
    current = now["step"] if now.get("step") in open_ids else next(iter(open_ids), None)
    is_before_current = True
    for step in steps:
        if step["id"] == current:
            is_before_current = False
            step["state"] = "now"
            if now.get("step") == current:
                step["activity"] = now["activity"]
                step["since"] = datetime.datetime.fromisoformat(now["time"]).timestamp()
                step["stepSince"] = datetime.datetime.fromisoformat(get_step_time(now)).timestamp()
        elif step["id"] in state["steps"]:
            step["state"] = "done"
        else:
            step["state"] = "begun" if is_before_current else "ahead"


def describe_fixes(step, work, state, review):
    """Gives the fixes step its counts and, while it is the current step, the finding whose fix is in work. A recorded
    finding whose fix is ready is left out with its start: the session has not recorded the next one yet."""
    findings = list_findings(review)
    ready_ids = list_ready_fix_ids(work, review, findings)
    step["fixesReady"] = len(ready_ids)
    step["fixesTotal"] = len(findings)
    if "since" not in step:
        return
    finding_id = state["now"].get("finding")
    titles = {finding.get("id"): finding.get("title") or "" for finding in findings}
    if finding_id in titles and finding_id not in ready_ids:
        step["finding"] = {"id": finding_id, "title": titles[finding_id]}
    else:
        step["since"] = step["stepSince"]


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


def has_unreviewed_fixes(state, review):
    """Returns whether fixes of this review are in the user's files and no review has covered them. A review of
    applied fixes never needs another one for its own fixes, since reviews of reviews would not end."""
    return not state.get("fixes_of") and count_applied_fixes(state, review) > 0


def count_applied_fixes(state, review):
    """Returns how many findings have their fix in the user's files, applied from a patch or made by hand."""
    findings = list_findings(review) if isinstance(review, dict) else []
    return len({*state["applied"], *(finding.get("id") for finding in findings if finding.get("status") == "fixed")})


def is_unfinished_fix_review(state):
    """Returns whether this is a review of applied fixes without its report, so those fixes are still unreviewed."""
    return bool(state.get("fixes_of")) and "report" not in state["steps"]


def format_artifact(artifact, review):
    """Returns the status line of the published report page: "none" before a page is published, and "none (chat only)"
    when the setup's Report page answer is Chat only."""
    if artifact:
        return f"artifact: {artifact['slug']} version {artifact['version']}"
    is_chat_only = isinstance(review, dict) and review.get("reportPage") is False
    return "artifact: none (chat only)" if is_chat_only else "artifact: none"


def run_status(arguments):
    try:
        work = find_work(arguments, allows_earlier_skill=True)
    except NoWorkFolderError:
        print("state: none")
        print_held_reviews()
        return
    if is_recorded_by_earlier_skill(load_state(work)):
        print("state: outdated")
        print(f"work dir: {work}")
        print(f"review: {EARLIER_SKILL_NOTE}")
        return
    upgrade_review(work)
    record_session_start(work)
    state = load_state(work)
    review = load_review(work)
    print(f"state: {get_review_state(state, review)}")
    print(f"work dir: {work}")
    if Path(state["root"]) != locate_root()[0]:
        print(f"reviewed folder: {state['root']} (not the current folder)")
    print_held_reviews()
    base_text = f"{state['base_ref']} ({state['base'][:7]})" if state["base"] else "none"
    print(f"mode: {state['mode']}; base: {base_text}; created: {state['created']}")
    if state["mode"] == "mr":
        print("code since init: not compared (merge request; run init --mr again after new pushes)")
    elif state["tree_key"]:
        same = get_tree_key(state) == state["tree_key"]
        print(f"code since init: {'unchanged' if same else 'changed'}")
    print(f"steps done: {', '.join(state['steps']) or 'none'}")
    if state.get("now"):
        print(format_now(state))
    print(format_auto(read_auto(state)))
    earlier = state.get("earlier")
    if earlier:
        answer = review.get("earlier") if isinstance(review, dict) else None
        print(format_earlier(earlier, len(state["files"])) + (f"; answer: {answer}" if answer else ""))
    print_triage_record(review)
    print(f"findings: {summarize_findings(review)}")
    print_session_plan(state, review)
    patches = list_patch_ids(work)
    print(f"patches: {', '.join(patches) or 'none'}; applied: {', '.join(state['applied']) or 'none'}")
    if state.get("fixes_of"):
        print(f"reviews the applied fixes of: {state['fixes_of']}")
    elif has_unreviewed_fixes(state, review):
        print("applied fixes: not reviewed yet; init --fixes starts their review")
    print(format_artifact(state["artifact"], review))
    worktree = state["worktree"]
    if worktree:
        print(f"worktree: {describe_worktree(state, worktree['path'], worktree['baseline'])}")
    else:
        print("worktree: none")
    base_worktree = state.get("worktree_base")
    if base_worktree:
        print(f"base worktree: {describe_worktree(state, base_worktree['path'], base_worktree['commit'])}")
    record_path = work / MUTATION_RECORD
    if record_path.is_file():
        with contextlib.suppress(ValueError, KeyError, TypeError):
            print(f"unfinished mutation: {json.loads(record_path.read_text(encoding='utf-8'))['path']}")


def record_session_start(work):
    """Records the context size at the first status of a Claude Code session: its first group's growth is measured
    from there. Does nothing outside a session or when the session has a point already."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        return
    with lock_state(work):
        state = load_state(work)
        if any(point["session"] == session for point in state.get("contexts", [])):
            return
        record_context_point(state, "status", read_session_context_tokens())
        save_state(work, state)


def describe_worktree(state, path, commit):
    """Returns the worktree path, followed by its condition when it cannot be used."""
    condition = check_worktree(Path(state["root"]), path, commit)
    return path if condition == "ok" else f"{path} ({condition})"
