"""The steps of a review in their order, and the mark command."""
import hashlib
import os
import re
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.patches import require_patches_apart
from review_tool.record import (
    find_unjudged_files, list_group_files, list_judging_areas, read_file_classes, read_file_lenses,
    require_triage_record,
)
from review_tool.scope import estimate_tokens, format_tokens
from review_tool.sessions import GROUP_STEP, count_lens_tokens, get_next_group_position, read_session_context_tokens
from review_tool.work_folder import (
    find_work, get_criteria_root, list_problem_paths, load_review, load_state, load_triage, read_group, save_state,
)

SECOND_PASS = re.compile(r"^(Ran|Not run):\s*\S")

# The steps of a review in order, with the reading groups between the two lists. overview belongs only to a review
# whose triage planned it, and tests only to one whose tests area applies. A review without code-lens files marks
# baseline without running one.
STEPS_BEFORE_GROUPS = ("triage", "baseline", "overview")
STEPS_AFTER_GROUPS = ("seams", "tests", "fixes", "report")

# The review's notes of candidates and leads, kept across sessions (SKILL.md § 3).
CANDIDATES_FILE = "candidates.md"
SKILL_FOLDER = Path(__file__).resolve().parents[1]


def require_group_judged(work, state, number):
    review = load_triage(work, f"mark group-{number}")
    if not isinstance(review.get("areas"), list) or not review["areas"]:
        raise ReviewError(f"record \"areas\" in review.json before mark group-{number}")
    group = read_group(review, number)
    second_pass = group.get("secondPass")
    if group.get("risk") == "high" and not (isinstance(second_pass, str) and SECOND_PASS.match(second_pass)):
        raise ReviewError(f"group {number} is high-risk; record groups[{number - 1}].secondPass "
                          f"('Ran: ...' or 'Not run: <reason>') before mark group-{number}")
    lenses, _ = read_file_lenses(state["files"], review)
    unjudged = find_unjudged_files(group, list_judging_areas(review), lenses)
    if unjudged:
        problems = []
        for area, paths in unjudged.items():
            list_problem_paths(problems, area, paths)
        raise ReviewError(
            f"group {number} is not judged by every area; list the files each area judged in "
            f"groups[{number - 1}].judged.<area>. Files not judged:\n" + "\n".join(problems)
        )


def has_test_pass(review):
    """Returns True when the tests area applies: recorded in areas, not skipped, and its section not marked as
    not applying."""
    areas = review.get("areas") if isinstance(review.get("areas"), list) else []
    skipped = review.get("areasSkipped") if isinstance(review.get("areasSkipped"), dict) else {}
    sections = review.get("sections") if isinstance(review.get("sections"), dict) else {}
    section = sections.get("tests")
    is_marked_not_applying = isinstance(section, dict) and section.get("applies") is False
    return "tests" in areas and "tests" not in skipped and not is_marked_not_applying


def list_steps_before_groups(review):
    return [name for name in STEPS_BEFORE_GROUPS if name != "overview" or review.get("overview") is True]


def require_earlier_steps(work, state, step):
    """Raises ReviewError for an unknown step, or naming the steps that must be marked before it: triage, baseline,
    overview when the triage planned it, then every reading group in any order, seams, tests when the tests area
    applies, fixes and report."""
    if GROUP_STEP.match(step):
        needed = list_steps_before_groups(load_triage(work, f"mark {step}"))
    elif step in STEPS_BEFORE_GROUPS:
        needed = list(STEPS_BEFORE_GROUPS[:STEPS_BEFORE_GROUPS.index(step)])
    elif step in STEPS_AFTER_GROUPS:
        review = load_triage(work, f"mark {step}")
        group_count = len(review["groups"]) if isinstance(review["groups"], list) else 0
        groups = [f"group-{number}" for number in range(1, group_count + 1)]
        closing = [name for name in STEPS_AFTER_GROUPS[:STEPS_AFTER_GROUPS.index(step)]
                   if name != "tests" or has_test_pass(review)]
        needed = [*list_steps_before_groups(review), *groups, *closing]
    else:
        raise ReviewError(f"unknown step {step}; steps: {', '.join(STEPS_BEFORE_GROUPS)}, group-N, "
                          f"{', '.join(STEPS_AFTER_GROUPS)}")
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
    root = get_criteria_root(Path(state["root"]), state["root_kind"])
    files = review.get("criteriaFiles") if isinstance(review.get("criteriaFiles"), dict) else {}
    total = 0
    for path in files.values():
        if isinstance(path, str) and (root / path).is_file():
            total += estimate_tokens((root / path).stat().st_size)
    return total


def build_group_record(state, review, number, counts):
    """Returns what the session model fit needs about a reviewed group: its session and place in it, the context
    before and after, the code and other-work tokens it read (also by file class, after the class moves), the
    criteria it loaded, its candidates and proofs, the skill version and the host. The context before is the
    session's latest recorded point (mark triage, an earlier group, or the first status of the session); without a
    session id the session, position and context before are None."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    earlier = [point for point in state.get("contexts", []) if session and point["session"] == session]
    paths = list_group_files(read_group(review, number))
    entries = {entry["path"]: entry for entry in state["files"]}
    classes, _problems = read_file_classes(state["files"], review)
    class_tokens = {}
    for path in paths:
        file_class = classes.get(path, ("unknown", None))[0]
        class_tokens[file_class] = class_tokens.get(file_class, 0) + (entries.get(path, {}).get("tokens") or 0)
    code_tokens, work_tokens = count_lens_tokens(state, review, paths)
    return {
        "session": session,
        "position": get_next_group_position(state) if session else None,
        "context_before": earlier[-1]["context"] if earlier else None,
        "context_after": counts["context"],
        "code_tokens": code_tokens,
        "work_tokens": work_tokens,
        "class_tokens": class_tokens,
        "criteria_tokens": count_criteria_tokens(state, review),
        "candidates": counts["candidates"],
        "proofs": counts["proofs"],
        "skill_version": get_skill_version(),
        "host": os.environ.get("CLAUDE_CODE_ENTRYPOINT"),
    }


def require_overview(work):
    if not isinstance(load_triage(work, "mark overview").get("structure"), dict):
        raise ReviewError("save the overview as \"structure\" in review.json before mark overview")


def run_mark(arguments):
    work = find_work(arguments)
    state = load_state(work)
    step = arguments.step
    group_step = GROUP_STEP.match(step)
    require_earlier_steps(work, state, step)
    if group_step and (arguments.candidates is None or arguments.proofs is None):
        raise ReviewError(f"mark {step} needs --candidates C --proofs P: the candidates noted in the group and the "
                          "proofs run for them")
    if group_step and arguments.candidates and not (work / CANDIDATES_FILE).is_file():
        raise ReviewError(f"mark {step} counts {arguments.candidates} candidates, but {CANDIDATES_FILE} does not "
                          "exist; write the group's candidates there first, so a later session keeps them")
    context = None
    if step == "triage":
        require_triage_record(work, state)
        record_context_point(state, step, read_session_context_tokens())
    elif step == "overview":
        require_overview(work)
    elif step == "fixes":
        require_patches_apart(work)
    elif group_step:
        number = int(group_step.group(1))
        require_group_judged(work, state, number)
        context = read_session_context_tokens()
        # A group marked again keeps the record of its first mark, which measured the group's review.
        if step not in state.get("groups", {}):
            counts = {"context": context, "candidates": arguments.candidates, "proofs": arguments.proofs}
            state.setdefault("groups", {})[step] = build_group_record(state, load_review(work), number, counts)
            record_context_point(state, step, context)
    if step not in state["steps"]:
        state["steps"].append(step)
    if (state.get("now") or {}).get("step") == step:
        del state["now"]
    save_state(work, state)
    print(f"steps done: {', '.join(state['steps'])}")
    if context is not None:
        print(f"context at {step}: ~{format_tokens(context)} tokens")
