"""The review areas and the triage record in review.json: its checks, coverage and findings."""
import os
import re
from pathlib import Path

from review_tool.criteria import find_criteria_problems
from review_tool.errors import ReviewError
from review_tool.file_classes import LENS_NAMES, get_file_lens, read_class_moves, save_class_rules
from review_tool.work_folder import (
    FIELD_AREA_PREFIX, find_work, format_earlier, get_criteria_root, list_problem_paths, load_review, load_state,
    lock_state, read_auto, save_state, write_json_file,
)

# Review areas in report order; a finding id is the area's letter and a number. lenses: the file lenses whose files
# the area judges in every group. cross: the area may also judge files of the other lens that meet its trigger.
# group: the filing and proof group of a code area, A behaviour, B quality, C maintainability; None for a work
# area. optional: may be left out with a reason. depth: an applied area records what ran and what was only read.
# specialist: a part that only was read calls for a qualified reviewer. codeExceptions: the code-reference proofs a
# group A or B area accepts. maxSeverity: the highest severity a finding of the area may take. Each field the work
# belongs to adds one area after these, with two or three letters.
AREAS = [
    {"id": "task", "letter": "T", "title": "Task fit", "lenses": ["code", "work"], "cross": False, "group": "A",
     "optional": False, "depth": False, "specialist": False, "codeExceptions": ["missing-requirement"],
     "maxSeverity": "blocker"},
    {"id": "research", "letter": "A", "title": "Research adequacy", "lenses": ["work"], "cross": False,
     "group": None, "optional": True, "depth": False, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "correctness", "letter": "B", "title": "Correctness", "lenses": ["code"], "cross": False, "group": "A",
     "optional": False, "depth": False, "specialist": True, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "robustness", "letter": "R", "title": "Robustness", "lenses": ["work"], "cross": False, "group": None,
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "evidence", "letter": "E", "title": "Evidence", "lenses": ["work"], "cross": False, "group": None,
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "security", "letter": "X", "title": "Security", "lenses": ["code"], "cross": False, "group": "B",
     "optional": True, "depth": True, "specialist": True, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "performance", "letter": "P", "title": "Performance and resources", "lenses": ["code"], "cross": False,
     "group": "B", "optional": True, "depth": True, "specialist": False, "codeExceptions": ["missing-release"],
     "maxSeverity": "blocker"},
    {"id": "compatibility", "letter": "K", "title": "Compatibility", "lenses": ["code"], "cross": True,
     "group": "B", "optional": True, "depth": True, "specialist": False, "codeExceptions": ["persisted-rename"],
     "maxSeverity": "blocker"},
    {"id": "fit", "letter": "F", "title": "Fit with surroundings", "lenses": ["work"], "cross": False,
     "group": None, "optional": False, "depth": False, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "ux", "letter": "U", "title": "User experience", "lenses": ["code"], "cross": True, "group": "B",
     "optional": True, "depth": True, "specialist": True, "codeExceptions": ["shown-text"],
     "maxSeverity": "blocker"},
    {"id": "design", "letter": "D", "title": "Design and architecture", "lenses": ["code"], "cross": False,
     "group": "C", "optional": False, "depth": True, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "simplicity", "letter": "S", "title": "Reuse and simplicity", "lenses": ["code", "work"],
     "cross": False, "group": "C", "optional": False, "depth": True, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "conventions", "letter": "V", "title": "Conventions and docs", "lenses": ["code"], "cross": True,
     "group": "C", "optional": False, "depth": True, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "clarity", "letter": "L", "title": "Clarity", "lenses": ["work"], "cross": True, "group": None,
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "tests", "letter": "Q", "title": "Tests", "lenses": ["code"], "cross": False, "group": "C",
     "optional": True, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "should-fix"},
    {"id": "comments", "letter": "C", "title": "Comments", "lenses": ["code"], "cross": False, "group": "C",
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "should-fix"},
    {"id": "naming", "letter": "N", "title": "Naming", "lenses": ["code"], "cross": False, "group": "C",
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "should-fix"},
]
AREA_BY_ID = {area["id"]: area for area in AREAS}

# Area ids and finding letters of code reviews recorded with the nine areas used before the twelve code areas.
LEGACY_AREA_IDS = ["task", "bugs", "security", "tests", "design", "integration", "simplicity", "comments", "naming"]
LEGACY_AREAS = {"bugs": "correctness", "integration": "conventions"}
LEGACY_LETTERS = {"I": "V"}
LEGACY_FINDING_ID = re.compile(f"^([{''.join(LEGACY_LETTERS)}])([0-9]+)$")
ADDED_AREA_REASON = "added after this review's triage"
PASS_AREAS = {"tests"}

# The setup's Sessions question: each next session started by the user, or automatically.
SESSIONS_ANSWERS = ("manual", "auto")
EARLIER_ANSWERS = ("fresh", "recheck")


def list_keyed_areas(review):
    """Returns the area-keyed objects of review.json: sections, areasSkipped, labels.sections, each group's judged."""
    labels = review.get("labels") if isinstance(review.get("labels"), dict) else {}
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    keyed = [review.get("sections"), review.get("areasSkipped"), labels.get("sections")]
    keyed += [group.get("judged") for group in groups if isinstance(group, dict)]
    return [container for container in keyed if isinstance(container, dict)]


def list_area_ids(review):
    """Returns every area id review.json uses, as a key or in "areas", repeats kept."""
    ids = [area for container in list_keyed_areas(review) for area in container]
    if isinstance(review.get("areas"), list):
        ids += [area for area in review["areas"] if isinstance(area, str)]
    return ids


def list_findings(review):
    sections = review.get("sections") if isinstance(review.get("sections"), dict) else {}
    findings = []
    for content in sections.values():
        listed = content.get("findings") if isinstance(content, dict) else None
        if isinstance(listed, list):
            findings += [finding for finding in listed if isinstance(finding, dict)]
    return findings


def list_open_finding_ids(review):
    findings = list_findings(review) if isinstance(review, dict) else []
    return [finding.get("id") for finding in findings if finding.get("status", "open") == "open"]


def list_picked_fixes(state, review):
    """Returns the ids of the findings the user asked to fix whose finding is still open; `handoff --fixes` records
    them for the sessions after it."""
    picked_ids = state.get("picked_fixes") or []
    return [finding_id for finding_id in list_open_finding_ids(review) if finding_id in picked_ids]


def has_unreviewed_fixes(state, review):
    """Returns whether fixes of this review are in the user's files and no review has covered them. A review of
    applied fixes never needs another one for its own fixes, since reviews of reviews would not end."""
    return not state.get("fixes_of") and count_applied_fixes(state, review) > 0


def count_applied_fixes(state, review):
    """Returns how many findings have their fix in the user's files, applied from a patch or made by hand."""
    findings = list_findings(review) if isinstance(review, dict) else []
    return len({*state["applied"], *(finding.get("id") for finding in findings if finding.get("status") == "fixed")})


def has_legacy_ids(review):
    """Returns whether review.json holds an area id or finding letter of the nine areas before the code areas."""
    if not isinstance(review, dict):
        return False
    if any(area in LEGACY_AREAS for area in list_area_ids(review)):
        return True
    return any(isinstance(finding.get("id"), str) and LEGACY_FINDING_ID.match(finding["id"])
               for finding in list_findings(review))


def rename_legacy_areas(review):
    """Renames old area ids in place, keeping key order; returns the old ids that were used."""
    used = set(list_area_ids(review))
    for container in list_keyed_areas(review):
        renamed = {LEGACY_AREAS.get(area, area): value for area, value in container.items()}
        container.clear()
        container.update(renamed)
    if isinstance(review.get("areas"), list):
        review["areas"] = [LEGACY_AREAS.get(area, area) for area in review["areas"]]
    return [old for old in LEGACY_AREAS if old in used]


def rename_legacy_findings(review):
    """Gives findings with an old letter the new letter, with their patch paths; returns {old id: new id}."""
    renamed = {}
    for finding in list_findings(review):
        old_id = finding.get("id")
        match = LEGACY_FINDING_ID.match(old_id) if isinstance(old_id, str) else None
        if not match:
            continue
        new_id = LEGACY_LETTERS[match.group(1)] + match.group(2)
        renamed[old_id] = new_id
        finding["id"] = new_id
        for solution in finding.get("solutions") or []:
            if isinstance(solution, dict) and solution.get("patch") == f"fixes/{old_id}.patch":
                solution["patch"] = f"fixes/{new_id}.patch"
    return renamed


def skip_added_areas(review):
    """Records the areas the nine-area list lacked as skipped, in areasSkipped and sections; returns their ids."""
    known = {LEGACY_AREAS.get(area, area) for area in LEGACY_AREA_IDS}
    skipped = review.setdefault("areasSkipped", {})
    sections = review.get("sections")
    if not isinstance(skipped, dict):
        return []
    added = [area["id"] for area in list_lens_areas("code") if area["id"] not in known and area["id"] not in skipped]
    for area in added:
        skipped[area] = ADDED_AREA_REASON
        if isinstance(sections, dict):
            sections[area] = {"applies": False, "reason": ADDED_AREA_REASON}
    return added


def upgrade_review(work):
    """Rewrites a review.json recorded with the nine old areas to the ids of the code areas and prints each
    change.

    Renames area ids and finding letters, the matching fixes/*.patch files and applied ids in state.json, records
    the added areas as skipped and sets "upgradedTriage". A review without old ids is left untouched.
    """
    review = load_review(work)
    if not has_legacy_ids(review):
        return
    with lock_state(work):
        sections = review.get("sections") if isinstance(review.get("sections"), dict) else {}
        old_integration = sections.get("integration") if isinstance(sections.get("integration"), dict) else {}
        integration_ids = [finding.get("id") for finding in old_integration.get("findings") or []
                           if isinstance(finding, dict) and isinstance(finding.get("id"), str)]
        changes = [f"area {old} is now {LEGACY_AREAS[old]}" for old in rename_legacy_areas(review)]
        renamed_ids = rename_legacy_findings(review)
        changes += [f"finding {old} is now {new}" for old, new in renamed_ids.items()]
        for old, new in renamed_ids.items():
            patch = work / "fixes" / f"{old}.patch"
            if patch.is_file():
                os.replace(patch, patch.with_name(f"{new}.patch"))
                changes.append(f"fixes/{old}.patch is now fixes/{new}.patch")
        added = skip_added_areas(review)
        if added:
            changes.append(f"{', '.join(added)} skipped: {ADDED_AREA_REASON}")
        if integration_ids:
            moved = " ".join(renamed_ids.get(finding_id, finding_id) for finding_id in integration_ids)
            changes.append(f"conventions holds the old integration findings {moved}; "
                           "refile reuse or breaking-change findings by hand")
        state = load_state(work)
        applied = [renamed_ids.get(finding_id, finding_id) for finding_id in state["applied"]]
        if applied != state["applied"]:
            state["applied"] = applied
            save_state(work, state)
        review["upgradedTriage"] = True
        # review.json is written last: a command stopped before this line leaves old ids, and the next status
        # finishes the upgrade.
        write_json_file(work / "review.json", review)
    for change in changes:
        print(f"upgrade: {change}")


def summarize_findings(review):
    if review is None:
        return "none recorded"
    if isinstance(review, str):
        return review
    statuses, severities = {}, {}
    total = 0
    for section in (review.get("sections") or {}).values():
        for finding in section.get("findings") or []:
            total += 1
            status = finding.get("status", "open")
            statuses[status] = statuses.get(status, 0) + 1
            severity = finding.get("severity", "?")
            severities[severity] = severities.get(severity, 0) + 1
    by_status = ", ".join(f"{name} {count}" for name, count in sorted(statuses.items()))
    by_severity = ", ".join(f"{name} {count}" for name, count in sorted(severities.items()))
    return f"{total} ({by_status}; {by_severity})" if total else "0"


def print_triage_record(review):
    """Prints the triage fields a resumed session rebuilds its context from; prints nothing for a missing field."""
    if not isinstance(review, dict):
        return
    task = review.get("task")
    if task:
        source = review.get("taskSource")
        print(f"task: {task}" + (f" (source: {source})" if source else ""))
    profile = review.get("profile")
    if isinstance(profile, dict) and profile:
        parts = []
        for name, value in profile.items():
            shown = ", ".join(map(str, value)) if isinstance(value, list) else value
            parts.append(f"{name} {shown}")
        print(f"profile: {'; '.join(parts)}")
    for key in ("fields", "areas"):
        if isinstance(review.get(key), list) and review[key]:
            print(f"{key}: {', '.join(map(str, review[key]))}")
    if review.get("overview") is True:
        print("overview: planned")
    criteria_files = review.get("criteriaFiles")
    if isinstance(criteria_files, dict) and criteria_files:
        print("criteria files: " + ", ".join(f"{field} {path}" for field, path in criteria_files.items()))
    skipped = review.get("areasSkipped")
    if isinstance(skipped, dict) and skipped:
        print("areas skipped:")
        for area, reason in skipped.items():
            print(f"  {area}: {reason}")


def read_file_classes(files, review):
    """Returns ({path: (class, lens)} of every file under review after the triage's "classMoves", the later move
    winning, problems of the moves). The lens follows from the class, so a move to a never-read class leaves the
    file unread."""
    paths = [entry["path"] for entry in files]
    moves, problems = read_class_moves(review, paths)
    classes = {}
    for entry in files:
        file_class = entry.get("class")
        for pattern, moved_class, _glob in moves:
            if pattern.fullmatch(entry["path"]):
                file_class = moved_class
        classes[entry["path"]] = (file_class, get_file_lens(file_class))
    return classes, problems


def read_file_lenses(files, review):
    """Returns ({path: lens} of the files with a lens after the triage's "classMoves", problems of the moves)."""
    classes, problems = read_file_classes(files, review)
    return {path: lens for path, (_class, lens) in classes.items() if lens}, problems


def find_unconfirmed_guesses(files, review):
    """Returns the problem that lists the class guesses of init no "classMoves" glob covers, one line per class,
    evidence and rule, else None: the triage confirms or corrects every guessed file."""
    moves, _problems = read_class_moves(review, [entry["path"] for entry in files])
    unconfirmed = sorted({
        f"{entry['classRule']} ({entry['class']}, {entry['classEvidence']})"
        for entry in files
        if entry.get("classStep") == "guess"
        and not any(pattern.fullmatch(entry["path"]) for pattern, _class, _glob in moves)
    })
    problems = []
    list_problem_paths(problems, 'class guesses that no "classMoves" glob confirms or corrects; add a move per '
                                 'pattern, with the guessed class to confirm it', unconfirmed)
    return problems[0] if problems else None


def get_coverage(files, review):
    """Returns how many files of each lens the triage groups read, the excluded files and the triage problems:
    every file with a lens, after the class moves, must be in a group or excluded with a reason."""
    review = review if isinstance(review, dict) else {}
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    excluded = review.get("excluded") if isinstance(review.get("excluded"), dict) else {}
    grouped = {path for group in groups for path in list_group_files(group)}
    lenses, move_problems = read_file_lenses(files, review)

    problems = ["no reading groups recorded in review.json"] if lenses and not groups else []
    for lens, name in LENS_NAMES.items():
        list_problem_paths(problems, f"{name} files in no group and not excluded", [
            path for path, file_lens in lenses.items()
            if file_lens == lens and path not in grouped and path not in excluded
        ])
    list_problem_paths(problems, "excluded without a reason",
                       sorted(path for path, reason in excluded.items() if not str(reason or "").strip()))
    list_problem_paths(problems, "both in a group and excluded", sorted(grouped & set(excluded)))
    list_problem_paths(problems, "paths in groups or excluded that are not under review",
                       sorted((grouped | set(excluded)) - {entry["path"] for entry in files}))
    counts = {}
    for path, lens in lenses.items():
        count = counts.setdefault(lens, {"read": 0, "total": 0})
        count["read"] += path in grouped
        count["total"] += 1
    return {
        "read": sum(count["read"] for count in counts.values()),
        "total": len(lenses),
        "lenses": {lens: counts[lens] for lens in LENS_NAMES if lens in counts},
        "excluded": {path: excluded[path] for path in sorted(excluded)},
        "problems": problems + move_problems,
    }


def format_coverage(coverage):
    """Returns "read 3 of 5 files: code 2 of 3, other work 1 of 2; excluded: 2"; a lens without files is left out."""
    by_lens = ", ".join(f"{LENS_NAMES[lens]} {count['read']} of {count['total']}"
                        for lens, count in coverage["lenses"].items())
    return (f"read {coverage['read']} of {coverage['total']} files" + (f": {by_lens}" if by_lens else "")
            + f"; excluded: {len(coverage['excluded'])}")


def list_judging_areas(review):
    """Returns the recorded areas that judge each group's files: areas minus skipped ones and the test pass."""
    areas = review.get("areas") if isinstance(review.get("areas"), list) else []
    skipped = review.get("areasSkipped") if isinstance(review.get("areasSkipped"), dict) else {}
    return [area for area in areas if area not in skipped and area not in PASS_AREAS]


def list_group_files(group):
    files = group.get("files") if isinstance(group, dict) else None
    return [path for path in files if isinstance(path, str)] if isinstance(files, list) else []


def list_read_lenses(files, review):
    """Returns the set of lenses the review reads: those of the grouped files after the triage's class moves, or of
    every file with a lens while no group is recorded; an excluded file adds no lens."""
    lenses = read_file_lenses(files, review)[0]
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    grouped = {path for group in groups for path in list_group_files(group)}
    return {lens for path, lens in lenses.items() if lens and (not grouped or path in grouped)}


def list_judged_files(group, area):
    judged = group.get("judged") if isinstance(group, dict) else None
    listed = judged.get(area) if isinstance(judged, dict) else None
    return {path for path in listed if isinstance(path, str)} if isinstance(listed, list) else set()


def list_lens_areas(lens):
    """Returns the registry areas, in report order, that judge every file of the lens ("code" or "work")."""
    return [area for area in AREAS if lens in area["lenses"]]


def is_judged_by(area, lens):
    """Returns whether the area must judge a file of this lens: a registry area its own lenses, a field area the
    work lens; an unknown area every file, and a file without a lens is judged by none."""
    if lens is None:
        return False
    if area in AREA_BY_ID:
        return lens in AREA_BY_ID[area]["lenses"]
    if area.startswith(FIELD_AREA_PREFIX):
        return lens == "work"
    return True


def find_unjudged_files(group, areas, lenses):
    """Returns {area: [paths]} of the group's files that the area's "judged" list of the group leaves out, counting
    only the files whose lens the area judges. lenses: {path: lens} after the triage's class moves."""
    unjudged = {}
    for area in areas:
        judged = list_judged_files(group, area)
        missing = [path for path in list_group_files(group)
                   if is_judged_by(area, lenses.get(path)) and path not in judged]
        if missing:
            unjudged[area] = missing
    return unjudged


def get_area_coverage(files, review):
    """Returns (area, files judged, files to judge) per judging area, over the distinct files of all groups whose
    lens the area judges, and for a cross area also the files of the other lens it judged through its trigger.
    files: the state's file entries; None, when no state was given, counts every grouped file for every area."""
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    lenses = read_file_lenses(files, review)[0] if files is not None else None
    grouped = {path for group in groups for path in list_group_files(group)}
    coverage = []
    for area in list_judging_areas(review):
        to_judge = grouped
        if lenses is not None:
            to_judge = {path for path in grouped if is_judged_by(area, lenses.get(path))}
            if area in AREA_BY_ID and AREA_BY_ID[area]["cross"]:
                to_judge |= grouped & {path for group in groups for path in list_judged_files(group, area)}
        judged = set()
        for group in groups:
            judged |= to_judge & list_judged_files(group, area)
        coverage.append((area, len(judged), len(to_judge)))
    return coverage


def format_area_coverage(area_coverage):
    return "files judged: " + ", ".join(f"{area} {count} of {total}" for area, count, total in area_coverage)


def find_area_problems(review, lenses):
    """Returns the problems of the triage record's "areas", "areasSkipped" and "profile" for a review that reads
    these lenses: areas missing, empty, naming an area that is neither in the registry nor a field area, or leaving
    out a required area of a lens; a required area skipped; no profile while code is read. These are the checks
    the report makes, so a triage they pass is not refused at the report."""
    areas = review.get("areas")
    if not isinstance(areas, list) or not areas:
        return ["\"areas\": the ids of the areas that judge every group"]
    unknown = [str(area) for area in areas
               if not isinstance(area, str) or area not in AREA_BY_ID and not area.startswith(FIELD_AREA_PREFIX)]
    if unknown:
        return [f"\"areas\": unknown {', '.join(unknown)}; known: {', '.join(AREA_BY_ID)}, {FIELD_AREA_PREFIX}<name>"]
    problems = []
    missing = [area["id"] for area in AREAS
               if not area["optional"] and set(area["lenses"]) & lenses and area["id"] not in areas]
    if missing:
        problems.append(f"\"areas\": missing {', '.join(missing)}; each judges every group")
    skipped = review.get("areasSkipped")
    required = [area for area in skipped or {} if area in AREA_BY_ID and not AREA_BY_ID[area]["optional"]]
    if required:
        optional = ", ".join(area["id"] for area in AREAS if area["optional"])
        problems.append(f"\"areasSkipped\": {', '.join(required)} may not be skipped; only {optional} and field "
                        "areas may")
    if "code" in lenses and review.get("profile") is None and not review.get("upgradedTriage"):
        problems.append("\"profile\": the review profile, since the review reads code")
    return problems


def find_sessions_problems(review, state):
    """Returns the problem of a review of several reading groups that lacks the setup's Sessions answer, or answers
    `auto` while automatic sessions are off."""
    group_count = len(review["groups"]) if isinstance(review.get("groups"), list) else 0
    if group_count < 2:
        return []
    answer = review.get("sessions")
    if answer not in SESSIONS_ANSWERS:
        return [f"\"sessions\": \"manual\" or \"auto\", the answer to the Sessions question for {group_count} "
                "reading groups"]
    if answer == "auto" and not read_auto(state).get("on"):
        return ["\"sessions\": \"auto\" needs automatic sessions on; run auto on before mark triage"]
    return []


def find_real_use_problems(review, state, read_lenses):
    """Returns the problem of a whole review that judges User experience of code but lacks the setup's Real use
    answer."""
    areas = review.get("areas") if isinstance(review.get("areas"), list) else []
    is_asked = state["mode"] == "whole" and "code" in read_lenses and "ux" in areas and not review.get("upgradedTriage")
    if not is_asked or isinstance(review.get("realUse"), bool):
        return []
    return ["\"realUse\": true or false, the answer to the Real use question"]


def find_report_page_problems(review):
    """Returns the problem of a review that lacks the setup's Report page answer."""
    if review.get("upgradedTriage") or isinstance(review.get("reportPage"), bool):
        return []
    return ["\"reportPage\": true or false, the answer to the Report page question"]


def require_triage_record(work, state):
    """Returns review.json as a dict and prints its coverage; raises ReviewError naming every part of the triage
    record that is missing or leaves a file out: task, fields when a file has the work lens, areas, field criteria
    files, the Sessions, Earlier review, Real use and Report page answers, and a group or exclusion for every file
    with a lens."""
    review = load_review(work)
    if review is None:
        raise ReviewError("record the triage in review.json before mark triage")
    if isinstance(review, str):
        raise ReviewError(review)
    problems = []
    if not isinstance(review.get("task"), str) or not review["task"].strip():
        problems.append("\"task\": the goal the work is checked against, from the task or the Goal question")
    lenses, _ = read_file_lenses(state["files"], review)
    fields = review.get("fields")
    has_fields = isinstance(fields, list) and all(isinstance(field, str) and field.strip() for field in fields)
    if "work" in lenses.values() and not has_fields:
        problems.append("\"fields\": the list of fields the other work belongs to, such as [\"level design\"]")
    read_lenses = list_read_lenses(state["files"], review)
    problems += find_area_problems(review, read_lenses)
    problems += find_criteria_problems(get_criteria_root(Path(state["root"]), state["root_kind"]), review)
    problems += find_sessions_problems(review, state)
    problems += find_real_use_problems(review, state, read_lenses)
    problems += find_report_page_problems(review)
    if not isinstance(review.get("overview", False), bool):
        problems.append("\"overview\": true when the overview of how the project is built runs, else leave it out")
    if state.get("earlier") and review.get("earlier") not in EARLIER_ANSWERS:
        problems.append("\"earlier\": \"fresh\" or \"recheck\", the answer to the Earlier review question; init "
                        "found an earlier review of this code with open findings")
    coverage = get_coverage(state["files"], review)
    problems += coverage["problems"]
    unconfirmed_guesses = find_unconfirmed_guesses(state["files"], review)
    if unconfirmed_guesses:
        problems.append(unconfirmed_guesses)
    if problems:
        raise ReviewError("the triage record in review.json is not complete:\n" + "\n".join(problems))
    save_class_rules(state, review)
    print(format_coverage(coverage))
    return review


def run_earlier(arguments):
    state = load_state(find_work(arguments))
    earlier = state.get("earlier")
    if not earlier:
        raise ReviewError("init found no earlier review of this code with open findings")
    review = load_review(Path(earlier["path"]))
    if not isinstance(review, dict):
        raise ReviewError(f"no readable review.json in {earlier['path']}")
    print(format_earlier(earlier, len(state["files"])))
    for section in (review.get("sections") or {}).values():
        for finding in section.get("findings") or []:
            if finding.get("status", "open") == "open":
                print(f"  {finding.get('id', '?')}  {finding.get('severity', '?')}  {finding.get('location', '?')}"
                      f"  {finding.get('title', '')}")
