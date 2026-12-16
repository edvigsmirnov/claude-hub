#!/usr/bin/env python3
"""Validates review data and renders it into the report page.

Usage: build_report.py <review.json> <output.html>
       build_report.py --check <review.json>
       build_report.py --labels
Exits 1 with a list of problems when the data breaks the report contract.
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

from review import (
    SECOND_PASS, SECTION_BY_ID, SECTIONS, ReviewError, get_area_coverage, get_coverage, has_legacy_ids,
    list_group_files, list_problem_paths, load_state,
)

SEVERITIES = {"blocker": "Blocker", "should-fix": "Should fix", "nit": "Minor"}
VERDICTS = {"ship": "Ready to merge", "fix-first": "Fix before merge", "rework": "Needs rework"}
PROOF_METHODS = {
    "test": "existing test",
    "script": "throwaway script",
    "run": "program run",
    "build": "build or lint",
    "code": "code reference",
    "mutation": "mutation run",
    "exploit": "exploit run",
}
PROOF_EXCEPTIONS = {
    "missing-requirement": "missing requirement",
    "shown-text": "shown text",
    "missing-release": "missing release",
    "persisted-rename": "persisted rename",
}
EXCEPTION_MAX_SEVERITY = {"missing-release": "should-fix", "persisted-rename": "should-fix"}
ORIGINS = {"change": "From this change", "pre-existing": "Pre-existing"}
STATUSES = {"open": "Open", "fixed": "Fixed", "skipped": "Skipped"}
SKIP_KINDS = ("wrong", "declined")
PROFILE_KINDS = ("feature", "fix", "refactor", "dependency", "configuration")
PROFILE_STAGES = ("released", "unreleased")
PROFILE_FIELDS = ("brownfield", "greenfield")
REVIEW_MODES = ("diff", "mr", "whole")
# Words of the profile line: the kinds, "emergency", stage, field and the review mode from state.json.
PROFILE_TEXTS = {
    "feature": "feature",
    "fix": "bug fix",
    "refactor": "refactoring",
    "dependency": "dependency update",
    "configuration": "configuration change",
    "emergency": "emergency",
    "released": "released code",
    "unreleased": "unreleased code",
    "brownfield": "brownfield",
    "greenfield": "greenfield",
    "greenfieldPaths": "greenfield in {paths}",
    "diff": "diff review",
    "mr": "merge request review",
    "whole": "whole-project review",
}
PAGE_TEXTS = {
    "eyebrow": "Code review",
    "coverage": "read {read} of {total} source and test files",
    "task": "Task",
    "notRead": "Not read",
    "judged": "Files judged per area",
    "judgedArea": "{area}: {judged} of {total}",
    "openFindings": "Open findings",
    "section": "Section",
    "show": "Show",
    "chatNumber": "Number in the chat summary",
    "also": "Also: {location}",
    "problem": "Problem",
    "impact": "Why it matters",
    "evidence": "Evidence",
    "proof": "Proof · {method}",
    "fix": "Fix",
    "fixOptions": "Fix options",
    "reason": "Why this fix",
    "patch": "Patch: {file}",
    "verified": "Verified: {text}",
    "notRun": "Not run: {reason}",
    "doesNotApply": "Does not apply: {reason}",
    "noFindingsIn": "No findings in: {areas}",
    "hiddenByFilter": "Findings here are hidden by the filter.",
    "checked": "Checked",
    "checkedAll": "What was checked",
    "mutations": "Mutations: {count} run against {tests} tests, {caught} caught, {survived} survived, {notRun} not run",
    "caught": "caught",
    "survived": "survived",
    "testMap": "Test map: {tested} tested, {untested} untested, {noTestKind} without tests of their kind",
    "tested": "tested",
    "untested": "untested",
    "noTestKind": "no tests of this kind",
    "criteria": "Test standards",
    "questions": "Needs your decision",
    "commands": "Commands run",
    "next": "Next:",
    "nextFix": "Fix: {command} all or {command} {ids}",
    "nextQuestions": "Questions: {count} open, listed above",
    "nothingOpen": "Nothing open",
    "profile": "Review profile",
    "followUp": "Follow-up review",
    "highRisk": "High-risk groups and their second pass",
    "depthRun": "Ran: {text}",
    "depthRead": "Only read, not run: {text}",
    "qualifiedReviewer": "A qualified reviewer is advised.",
    "skippedWrong": "Skipped as wrong: {reason}",
    "skippedDeclined": "Skipped: {reason}",
}
DEFAULT_LABELS = {
    "page": PAGE_TEXTS,
    "sections": {section["id"]: section["title"] for section in SECTIONS},
    "severities": SEVERITIES,
    "verdicts": VERDICTS,
    "proofLabels": PROOF_METHODS,
    "proofExceptions": PROOF_EXCEPTIONS,
    "origins": ORIGINS,
    "statuses": STATUSES,
    "profile": PROFILE_TEXTS,
}
PLACEHOLDER = re.compile(r"\{([A-Za-z]+)\}")
LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]+)*$")
LOCATION = re.compile(r"^.+:[0-9]+(-[0-9]+)?$")
NOT_RUN = re.compile(r"^not run", re.IGNORECASE)
NOT_RUN_WITH_REASON = re.compile(r"^Not run:\s*\S")
SENTENCE_END = re.compile(r"[.?!;](?:\s+|$)")
TITLE_MAX_WORDS = 12
SENTENCE_MAX_WORDS = 25
SUMMARY_MAX_SENTENCES = 2
MUTATION_RESULTS = ("caught", "survived")
TEST_MAP_STATUSES = ("tested", "untested", "no-test-kind")
SEVERITY_ORDER = list(SEVERITIES)
OPTIONAL_IDS = ", ".join(section["id"] for section in SECTIONS if section["optional"])
# Correctness records depth only when its concurrency model applies, so it may but need not.
DEPTH_OPTIONAL_IDS = {"correctness"}
DEPTH_IDS = [section["id"] for section in SECTIONS if section["depth"] or section["id"] in DEPTH_OPTIONAL_IDS]
LEGACY_HINT = "recorded with old area ids; run `review.py status` to upgrade"
FIX_COMMAND = "/hey-review-my-code-fix"


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def require_text(problems, value, where):
    if not has_text(value):
        problems.append(f"{where}: missing text")


def check_title(problems, value, where):
    """Requires a title of at most TITLE_MAX_WORDS words, counted at whitespace."""
    require_text(problems, value, where)
    if has_text(value) and len(value.split()) > TITLE_MAX_WORDS:
        problems.append(f"{where}: {len(value.split())} words, at most {TITLE_MAX_WORDS}")


def check_sentences(problems, value, where, max_sentences=None):
    """Requires text whose sentences have at most SENTENCE_MAX_WORDS words each; scripts without spaces pass."""
    require_text(problems, value, where)
    if not has_text(value):
        return
    sentences = [sentence for sentence in SENTENCE_END.split(value) if sentence.strip()]
    for sentence in sentences:
        words = sentence.split()
        if len(words) > SENTENCE_MAX_WORDS:
            opening = " ".join(words[:6])
            problems.append(f"{where}: sentence of {len(words)} words, at most {SENTENCE_MAX_WORDS}: '{opening} ...'")
    if max_sentences is not None and len(sentences) > max_sentences:
        problems.append(f"{where}: {len(sentences)} sentences, at most {max_sentences}")


def check_location(problems, value, where):
    if not has_text(value):
        problems.append(f"{where}: missing text")
    elif not LOCATION.match(value):
        problems.append(f"{where}: '{value}' must be path:line or path:line-line")


def is_inside_fixes(patch):
    parts = Path(patch).parts
    return not Path(patch).is_absolute() and len(parts) > 1 and parts[0] == "fixes" and ".." not in parts


def check_solution(problems, solution, where, base_folder):
    if not isinstance(solution, dict):
        problems.append(f"{where}: must be an object")
        return
    check_title(problems, solution.get("title"), f"{where}.title")
    check_sentences(problems, solution.get("reason"), f"{where}.reason")
    if "detail" in solution:
        problems.append(f"{where}.detail: replaced by reason, which says why this fix was chosen")
    verified = solution.get("verified")
    require_text(problems, verified, f"{where}.verified")
    if has_text(verified) and NOT_RUN.match(verified) and not NOT_RUN_WITH_REASON.match(verified):
        problems.append(f"{where}.verified: write 'Not run: <reason>'")
    patch = solution.get("patch")
    if patch is not None:
        if not has_text(patch):
            problems.append(f"{where}.patch: missing text")
        elif not is_inside_fixes(patch):
            problems.append(f"{where}.patch: give a path inside fixes/, relative to the review data")
        elif base_folder is not None and not (base_folder / patch).is_file():
            problems.append(f"{where}.patch: no file {patch} next to the review data")


def check_proof(problems, proof, where, section):
    """Checks a finding's proof: groups A and B take a code reference only with their own exception."""
    if not isinstance(proof, dict):
        problems.append(f"{where}: must be an object with method, command and output")
        return
    method = proof.get("method")
    exception = proof.get("exception")
    exceptions = section["codeExceptions"]
    if method not in PROOF_METHODS:
        problems.append(f"{where}.method: must be one of {', '.join(PROOF_METHODS)}")
    elif method == "code" and section["group"] in ("A", "B") and exception is None:
        allowed = f", except with proof.exception {', '.join(exceptions)}" if exceptions else ""
        problems.append(f"{where}.method: a {section['id']} finding needs a run proof, not code{allowed}")
    if exception is not None:
        if exception not in PROOF_EXCEPTIONS:
            problems.append(f"{where}.exception: must be one of {', '.join(PROOF_EXCEPTIONS)}")
        elif method != "code":
            problems.append(f"{where}.exception: only with method code")
        elif not exceptions:
            problems.append(f"{where}.exception: {section['id']} takes no exception")
        elif exception not in exceptions:
            problems.append(f"{where}.exception: {section['id']} takes only {', '.join(exceptions)}")
    require_text(problems, proof.get("command"), f"{where}.command")
    require_text(problems, proof.get("output"), f"{where}.output")


def check_severity_cap(problems, finding, where, section):
    severity = finding.get("severity")
    if severity not in SEVERITIES:
        return
    proof = finding.get("proof") if isinstance(finding.get("proof"), dict) else {}
    exception_cap = EXCEPTION_MAX_SEVERITY.get(proof.get("exception"))
    if SEVERITY_ORDER.index(severity) < SEVERITY_ORDER.index(section["maxSeverity"]):
        problems.append(f"{where}: at most {section['maxSeverity']} in {section['id']}")
    elif exception_cap and SEVERITY_ORDER.index(severity) < SEVERITY_ORDER.index(exception_cap):
        problems.append(f"{where}: at most {exception_cap} with proof.exception {proof['exception']}")


def check_skip(problems, finding, where, context):
    """Requires kind and reason on a skipped finding, so declined and wrong findings can be counted apart."""
    skip = finding.get("skip")
    if finding.get("status", "open") != "skipped":
        if skip is not None:
            problems.append(f"{where}: only for a skipped finding")
        return
    if skip is None:
        if not context["upgraded"]:
            problems.append(f"{where}: give kind and reason for a skipped finding")
        return
    if not isinstance(skip, dict):
        problems.append(f"{where}: must be an object of kind and reason")
        return
    if skip.get("kind") not in SKIP_KINDS:
        problems.append(f"{where}.kind: must be {' or '.join(SKIP_KINDS)}")
    require_text(problems, skip.get("reason"), f"{where}.reason")


def check_finding(problems, finding, where, section, seen_ids, base_folder, context):
    if not isinstance(finding, dict):
        problems.append(f"{where}: must be an object")
        return
    check_title(problems, finding.get("title"), f"{where}.title")
    for key in ("problem", "impact"):
        check_sentences(problems, finding.get(key), f"{where}.{key}")

    finding_id = finding.get("id")
    if not has_text(finding_id):
        problems.append(f"{where}.id: missing text")
    elif not re.fullmatch(section["letter"] + "[0-9]+", finding_id):
        problems.append(f"{where}.id: '{finding_id}' must be {section['letter']} and a number in {section['id']}")
    elif finding_id in seen_ids:
        problems.append(f"{where}.id: duplicate id {finding_id}")
    seen_ids.add(finding_id)

    if finding.get("severity") not in SEVERITIES:
        problems.append(f"{where}.severity: must be one of {', '.join(SEVERITIES)}")
    check_severity_cap(problems, finding, f"{where}.severity", section)
    check_location(problems, finding.get("location"), f"{where}.location")
    also = finding.get("also")
    if also is not None:
        if not isinstance(also, list):
            problems.append(f"{where}.also: must be a list of locations")
        else:
            for index, location in enumerate(also):
                check_location(problems, location, f"{where}.also[{index}]")
    origin = finding.get("origin", "change")
    if origin not in ORIGINS:
        problems.append(f"{where}.origin: must be one of {', '.join(sorted(ORIGINS))}")
    elif origin == "pre-existing" and context["mode"] == "whole":
        problems.append(f"{where}.origin: a whole review has no pre-existing findings")
    if finding.get("status", "open") not in STATUSES:
        problems.append(f"{where}.status: must be one of {', '.join(sorted(STATUSES))}")
    check_skip(problems, finding, f"{where}.skip", context)
    check_proof(problems, finding.get("proof"), f"{where}.proof", section)

    solutions = finding.get("solutions")
    if not isinstance(solutions, list) or not solutions:
        problems.append(f"{where}.solutions: at least one solution required")
        return
    for index, solution in enumerate(solutions):
        check_solution(problems, solution, f"{where}.solutions[{index}]", base_folder)


def check_depth(problems, section, content, where, context):
    """Checks the stated depth: "run" says what ran or tools proved, the optional "read" what was only read."""
    depth = content.get("depth")
    if depth is None:
        if section["depth"] and not context["upgraded"]:
            problems.append(f"{where}: record what ran in run and what was only read in read")
        return
    if section["id"] not in DEPTH_IDS:
        problems.append(f"{where}: only {', '.join(DEPTH_IDS)} record depth")
        return
    if not isinstance(depth, dict):
        problems.append(f"{where}: must be an object of run and read")
        return
    require_text(problems, depth.get("run"), f"{where}.run")
    if "read" in depth:
        require_text(problems, depth["read"], f"{where}.read")


def check_section(problems, section, content, seen_ids, base_folder, context):
    where = f"sections.{section['id']}"
    if not isinstance(content, dict):
        problems.append(f"{where}: missing")
        return
    findings = content.get("findings", [])
    if not isinstance(findings, list):
        problems.append(f"{where}.findings: must be a list")
        findings = []
    if content.get("applies", True) is False:
        if not section["optional"]:
            problems.append(f"{where}.applies: only {OPTIONAL_IDS} may be left out")
        require_text(problems, content.get("reason"), f"{where}.reason")
        if findings:
            problems.append(f"{where}.findings: a section that does not apply has no findings")
        return
    checked = content.get("checked")
    if not isinstance(checked, list) or not any(has_text(item) for item in checked):
        problems.append(f"{where}.checked: list what was checked")
    check_depth(problems, section, content, f"{where}.depth", context)
    for index, finding in enumerate(findings):
        check_finding(problems, finding, f"{where}.findings[{index}]", section, seen_ids, base_folder, context)


def check_judged(problems, group, where):
    """Checks a group's optional "judged" record: area id to the files of the group that area judged."""
    judged = group.get("judged")
    if judged is None:
        return
    if not isinstance(judged, dict):
        problems.append(f"{where}: must be an object of area id and the group files it judged")
        return
    group_files = set(list_group_files(group))
    for area, paths in judged.items():
        if area not in SECTION_BY_ID:
            problems.append(f"{where}.{area}: unknown area; known: {', '.join(SECTION_BY_ID)}")
        elif not isinstance(paths, list) or not all(has_text(path) for path in paths):
            problems.append(f"{where}.{area}: must be a list of paths")
        else:
            list_problem_paths(problems, f"{where}.{area}: paths not in the group",
                               sorted(set(paths) - group_files))


def check_group_risk(problems, group, where):
    """A high-risk group records its second pass: "Ran: ..." or "Not run: <reason>"."""
    risk = group.get("risk")
    second_pass = group.get("secondPass")
    if risk is not None and risk != "high":
        problems.append(f"{where}.risk: must be high or absent")
    elif risk == "high" and not (isinstance(second_pass, str) and SECOND_PASS.match(second_pass)):
        problems.append(f"{where}.secondPass: required for a high-risk group; write 'Ran: ...' or 'Not run: <reason>'")
    elif risk is None and second_pass is not None:
        problems.append(f"{where}.secondPass: only for a high-risk group")


def check_profile(problems, data):
    """Checks the review profile; it is required once triage has recorded the areas, except in upgraded reviews."""
    profile = data.get("profile")
    if profile is None:
        if data.get("areas") is not None and not data.get("upgradedTriage"):
            problems.append("profile: record the review profile once areas are recorded")
        return
    if not isinstance(profile, dict):
        problems.append("profile: must be an object of kinds, emergency, stage and field")
        return
    kinds = profile.get("kinds")
    if not isinstance(kinds, list) or not kinds or not all(kind in PROFILE_KINDS for kind in kinds):
        problems.append(f"profile.kinds: must be a non-empty list of {', '.join(PROFILE_KINDS)}")
        kinds = []
    emergency = profile.get("emergency", False)
    if not isinstance(emergency, bool):
        problems.append("profile.emergency: must be true or false")
    elif emergency and "fix" not in kinds:
        problems.append("profile.emergency: only with kind fix")
    if profile.get("stage") not in PROFILE_STAGES:
        problems.append(f"profile.stage: must be {' or '.join(PROFILE_STAGES)}")
    field = profile.get("field")
    if field not in PROFILE_FIELDS:
        problems.append(f"profile.field: must be {' or '.join(PROFILE_FIELDS)}")
    paths = profile.get("greenfieldPaths")
    if paths is None:
        return
    if not isinstance(paths, list) or not paths or not all(has_text(path) for path in paths):
        problems.append("profile.greenfieldPaths: must be a non-empty list of paths")
    elif field != "brownfield":
        problems.append("profile.greenfieldPaths: only with field brownfield")


def check_triage(problems, data):
    """Checks the optional triage record: groups, areas and areasSkipped."""
    groups = data.get("groups")
    if groups is not None:
        if not isinstance(groups, list) or not groups:
            problems.append("groups: must be a non-empty list of {name, files}")
        else:
            for index, group in enumerate(groups):
                group = group if isinstance(group, dict) else {}
                require_text(problems, group.get("name"), f"groups[{index}].name")
                files = group.get("files")
                if not isinstance(files, list) or not files or not all(has_text(path) for path in files):
                    problems.append(f"groups[{index}].files: must be a non-empty list of paths")
                check_judged(problems, group, f"groups[{index}].judged")
                check_group_risk(problems, group, f"groups[{index}]")

    excluded = data.get("excluded")
    if excluded is not None and not isinstance(excluded, dict):
        problems.append("excluded: must be an object of path and reason")

    areas = data.get("areas")
    if areas is not None:
        if not isinstance(areas, list) or not areas:
            problems.append("areas: must be a non-empty list of section ids")
            areas = []
        for area in areas:
            if not isinstance(area, str) or area not in SECTION_BY_ID:
                problems.append(f"areas: unknown area '{area}'; known: {', '.join(SECTION_BY_ID)}")

    skipped = data.get("areasSkipped")
    if skipped is None:
        return
    if not isinstance(skipped, dict):
        problems.append("areasSkipped: must be an object of area id and reason")
        return
    sections = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    for area, reason in skipped.items():
        where = f"areasSkipped.{area}"
        if not SECTION_BY_ID.get(area, {}).get("optional"):
            problems.append(f"{where}: only {OPTIONAL_IDS} may be skipped")
            continue
        require_text(problems, reason, where)
        if area in (areas or []):
            problems.append(f"{where}: also listed in areas")
        content = sections.get(area)
        if isinstance(content, dict) and content.get("applies", True) is not False:
            problems.append(f"{where}: sections.{area} must say applies false")


def check_labels(problems, data):
    """Checks the optional page language and the label overrides against the English defaults."""
    language = data.get("language")
    if language is not None and not (isinstance(language, str) and LANGUAGE.match(language)):
        problems.append("language: must be a language code such as de or pt-BR")
    labels = data.get("labels")
    if labels is None:
        return
    if not isinstance(labels, dict):
        problems.append("labels: must be an object of label groups")
        return
    for group, texts in labels.items():
        defaults = DEFAULT_LABELS.get(group)
        if defaults is None:
            problems.append(f"labels.{group}: unknown group; known: {', '.join(DEFAULT_LABELS)}")
            continue
        if not isinstance(texts, dict):
            problems.append(f"labels.{group}: must be an object of key and text")
            continue
        for key, text in texts.items():
            where = f"labels.{group}.{key}"
            if key not in defaults:
                problems.append(f"{where}: unknown key; known: {', '.join(defaults)}")
            elif not has_text(text):
                problems.append(f"{where}: missing text")
            else:
                expected = set(PLACEHOLDER.findall(defaults[key]))
                if set(PLACEHOLDER.findall(text)) != expected:
                    names = ", ".join("{" + name + "}" for name in sorted(expected)) or "none"
                    problems.append(f"{where}: placeholders must be {names}")


def is_open_blocking_finding(finding):
    """Returns whether a finding is an open blocker or should-fix that this change brought in."""
    return (
        isinstance(finding, dict)
        and finding.get("severity") in ("blocker", "should-fix")
        and finding.get("status", "open") == "open"
        and finding.get("origin", "change") == "change"
    )


def is_emergency(data):
    profile = data.get("profile")
    return isinstance(profile, dict) and profile.get("emergency") is True


def is_ship_blocker(finding, section, emergency):
    """An emergency fix ships with open group C findings; they go to the follow-up review."""
    return is_open_blocking_finding(finding) and not (emergency and section["group"] == "C")


def list_ship_blockers(data, sections):
    emergency = is_emergency(data)
    blocking = []
    for section in SECTIONS:
        content = sections.get(section["id"])
        if not isinstance(content, dict):
            continue
        for finding in content.get("findings") or []:
            if is_ship_blocker(finding, section, emergency):
                blocking.append(finding.get("id", "?"))
    return blocking


def get_follow_up(data):
    """Returns [{id, title}] of the group C findings an emergency fix leaves to a follow-up review."""
    if not is_emergency(data):
        return []
    sections = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    follow_up = []
    for section in SECTIONS:
        content = sections.get(section["id"])
        if section["group"] != "C" or not isinstance(content, dict):
            continue
        for finding in content.get("findings") or []:
            if is_open_blocking_finding(finding):
                follow_up.append({"id": finding.get("id"), "title": finding.get("title")})
    return follow_up


def read_state(base_folder):
    """Returns the work folder's state.json, or an empty dict without one; raises ReviewError when it is damaged."""
    if base_folder is None or not (base_folder / "state.json").is_file():
        return {}
    return load_state(base_folder)


def check_mutation(problems, mutation, where):
    mutation = mutation if isinstance(mutation, dict) else {}
    for key in ("group", "change", "command"):
        require_text(problems, mutation.get(key), f"{where}.{key}")
    result = mutation.get("result")
    if result not in MUTATION_RESULTS and not (isinstance(result, str) and NOT_RUN_WITH_REASON.match(result)):
        problems.append(f"{where}.result: must be caught, survived or 'Not run: <reason>'")


def get_mutated_path(mutation):
    """Returns the file path at the start of a mutation's change text ("src/a.py:12 drops ...")."""
    change = mutation.get("change") if isinstance(mutation.get("change"), str) else ""
    location = change.split(" ", 1)[0]
    return location.rsplit(":", 1)[0] if LOCATION.match(location) else location


def get_finding_paths(findings):
    paths = set()
    for finding in findings:
        locations = [finding.get("location")] + list(finding.get("also") or [])
        paths.update(location.rsplit(":", 1)[0] for location in locations if isinstance(location, str))
    return paths


def check_test_map(problems, tests, test_map, mutations, findings):
    """Checks the confirmed test map against test-map's files: mutations of tested files, findings of untested."""
    where = "sections.tests"
    entries = tests.get("testMap")
    if not isinstance(entries, list):
        problems.append(f"{where}.testMap: list each mapped source file with its status and tests")
        entries = []
    listed = {}
    for index, entry in enumerate(entries):
        entry = entry if isinstance(entry, dict) else {}
        require_text(problems, entry.get("path"), f"{where}.testMap[{index}].path")
        if entry.get("status") not in TEST_MAP_STATUSES:
            problems.append(f"{where}.testMap[{index}].status: must be {', '.join(TEST_MAP_STATUSES)}")
        elif entry.get("status") == "tested" and not entry.get("tests"):
            problems.append(f"{where}.testMap[{index}].tests: name the tests that run {entry.get('path')}")
        listed[entry.get("path")] = entry.get("status")
    mapped = [entry["path"] for entry in test_map.get("files", [])]
    list_problem_paths(problems, f"{where}.testMap: mapped source files missing",
                       [path for path in mapped if path not in listed])
    mutated = {get_mutated_path(mutation) for mutation in mutations}
    list_problem_paths(problems, f"{where}.mutations: tested files without a mutation run",
                       [path for path, status in listed.items() if status == "tested" and path not in mutated])
    reported = get_finding_paths(findings)
    list_problem_paths(problems, f"{where}.findings: untested files without a finding",
                       [path for path, status in listed.items() if status == "untested" and path not in reported])

    criteria = tests.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        problems.append(f"{where}.criteria: list each test standard with its result")
        criteria = []
    for index, criterion in enumerate(criteria):
        criterion = criterion if isinstance(criterion, dict) else {}
        require_text(problems, criterion.get("name"), f"{where}.criteria[{index}].name")
        require_text(problems, criterion.get("result"), f"{where}.criteria[{index}].result")


def check_group_mutations(problems, groups, mutations):
    mutated_groups = {mutation.get("group") for mutation in mutations if isinstance(mutation.get("group"), str)}
    for group in groups:
        if isinstance(group, dict) and group.get("name") not in mutated_groups:
            problems.append(f"sections.tests.mutations: no mutation run for group '{group.get('name')}'")


def check_tests_section(problems, data, state):
    """Checks test count, mutation runs and the test map; data without a work folder needs one run per group."""
    sections = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    tests = sections.get("tests")
    groups = data.get("groups")
    if not isinstance(tests, dict) or tests.get("applies", True) is False or not isinstance(groups, list):
        return
    where = "sections.tests"
    count = tests.get("testCount")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        problems.append(f"{where}.testCount: give the number of tests the mutation runs ran against")
    mutations = tests.get("mutations")
    if not isinstance(mutations, list):
        problems.append(f"{where}.mutations: list the mutation runs")
        mutations = []
    for index, mutation in enumerate(mutations):
        check_mutation(problems, mutation, f"{where}.mutations[{index}]")
    valid = [mutation for mutation in mutations if isinstance(mutation, dict)]
    findings = [finding for finding in tests.get("findings") or [] if isinstance(finding, dict)]

    if isinstance(state.get("test_map"), dict):
        check_test_map(problems, tests, state["test_map"], valid, findings)
    elif "files" in state:
        problems.append(f"{where}: run review.py test-map before the report")
    else:
        check_group_mutations(problems, groups, valid)

    survived = sum(mutation.get("result") == "survived" for mutation in valid)
    proven = any(isinstance(finding.get("proof"), dict) and finding["proof"].get("method") == "mutation"
                 for finding in findings)
    if survived and not proven:
        problems.append(f"{where}.mutations: {survived} survived, but no finding is proven by mutation")


def validate(data, base_folder=None):
    if not isinstance(data, dict):
        return ["review data must be a JSON object"]
    if has_legacy_ids(data):
        return [LEGACY_HINT]
    problems = []
    state = read_state(base_folder)
    upgraded = data.get("upgradedTriage")
    if upgraded is not None and upgraded is not True:
        problems.append("upgradedTriage: must be true or absent")
    context = {"upgraded": upgraded is True, "mode": state.get("mode")}
    if "files" in state:
        problems.extend(f"triage: {problem}" for problem in get_coverage(state["files"], data)["problems"])
    for key in ("title", "range"):
        require_text(problems, data.get(key), key)
    check_sentences(problems, data.get("summary"), "summary", SUMMARY_MAX_SENTENCES)
    if data.get("verdict") not in VERDICTS:
        problems.append(f"verdict: must be one of {', '.join(VERDICTS)}")

    verification = data.get("verification")
    if not isinstance(verification, list) or not verification:
        problems.append("verification: list the commands run")
    else:
        for index, entry in enumerate(verification):
            entry = entry if isinstance(entry, dict) else {}
            require_text(problems, entry.get("command"), f"verification[{index}].command")
            require_text(problems, entry.get("result"), f"verification[{index}].result")

    questions = data.get("questions", [])
    if not isinstance(questions, list) or not all(has_text(question) for question in questions):
        problems.append("questions: must be a list of texts")
    else:
        for index, question in enumerate(questions):
            check_sentences(problems, question, f"questions[{index}]")
    check_triage(problems, data)
    check_profile(problems, data)
    check_labels(problems, data)

    sections = data.get("sections")
    if not isinstance(sections, dict):
        problems.append("sections: must be an object keyed by section id")
        return problems
    seen_ids = set()
    for section in SECTIONS:
        check_section(problems, section, sections.get(section["id"]), seen_ids, base_folder, context)
    for extra in sorted(set(sections) - set(SECTION_BY_ID)):
        problems.append(f"sections.{extra}: unknown section; known: {', '.join(SECTION_BY_ID)}")
    check_tests_section(problems, data, state)

    if data.get("verdict") == "ship":
        blocking = list_ship_blockers(data, sections)
        if blocking:
            problems.append(f"verdict: ship with open blocker or should-fix findings {', '.join(blocking)}")
    return problems


def sort_findings(data):
    """Returns a copy whose findings run blocker first within each section, ties kept in order."""
    ordered = json.loads(json.dumps(data))
    for content in ordered["sections"].values():
        if isinstance(content.get("findings"), list):
            content["findings"].sort(key=lambda finding: SEVERITY_ORDER.index(finding["severity"]))
    return ordered


def get_open_findings(data):
    """Returns the open findings of sorted data as {section id: {severity: [{id, title}]}}."""
    open_findings = {}
    for section in SECTIONS:
        by_severity = {severity: [] for severity in SEVERITIES}
        for finding in data["sections"][section["id"]].get("findings") or []:
            if finding.get("status", "open") == "open":
                by_severity[finding["severity"]].append({"id": finding["id"], "title": finding["title"]})
        open_findings[section["id"]] = by_severity
    return open_findings


def fill_text(text, values):
    return PLACEHOLDER.sub(lambda match: str(values.get(match.group(1), match.group(0))), text)


def get_labels(data):
    """Returns the English default labels with the review data's overrides applied."""
    overrides = data.get("labels") or {}
    return {group: {**defaults, **overrides.get(group, {})} for group, defaults in DEFAULT_LABELS.items()}


def get_next_line(open_findings, questions, page_texts=PAGE_TEXTS):
    open_ids = [
        finding["id"]
        for by_severity in open_findings.values()
        for findings in by_severity.values()
        for finding in findings
    ]
    parts = []
    if open_ids:
        parts.append(fill_text(page_texts["nextFix"], {"command": FIX_COMMAND, "ids": " ".join(open_ids)}))
    if questions:
        parts.append(fill_text(page_texts["nextQuestions"], {"count": len(questions)}))
    return "; ".join(parts) or page_texts["nothingOpen"]


def get_schema(labels):
    return {
        "sections": [
            {"id": section["id"], "letter": section["letter"], "title": labels["sections"][section["id"]],
             "specialist": section["specialist"]}
            for section in SECTIONS
        ],
        "severities": labels["severities"],
        "verdicts": labels["verdicts"],
        "proofLabels": labels["proofLabels"],
        "proofExceptions": labels["proofExceptions"],
        "profile": labels["profile"],
        "origins": labels["origins"],
        "statuses": labels["statuses"],
        "page": labels["page"],
    }


def embed_json(value):
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def render_page(data):
    template = Path(__file__).with_name("report-template.html").read_text(encoding="utf-8")
    labels = get_labels(data)
    ordered = sort_findings(data)
    ordered["openFindings"] = get_open_findings(ordered)
    ordered["next"] = get_next_line(ordered["openFindings"], ordered.get("questions"), labels["page"])
    ordered["followUp"] = get_follow_up(ordered)
    values = {
        "LANG": html.escape(data.get("language") or "en"),
        "TITLE": html.escape(data["title"]),
        "SCHEMA": embed_json(get_schema(labels)),
        "DATA": embed_json(ordered),
    }
    return re.sub(r"\{\{(LANG|TITLE|SCHEMA|DATA)\}\}", lambda match: values[match.group(1)], template)


def load_data(path):
    """Returns (data, problems); data is None when the file cannot be read as JSON."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, [f"{path}: no such file"]
    except UnicodeDecodeError as error:
        return None, [f"{path}: not UTF-8 ({error})"]
    try:
        return json.loads(text), []
    except json.JSONDecodeError as error:
        line = text.splitlines()[error.lineno - 1] if text.splitlines() else ""
        pointer = " " * (error.colno - 1) + "^"
        return None, [f"{path}:{error.lineno}:{error.colno}: {error.msg}", f"  {line}", f"  {pointer}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="validate only, write no page")
    parser.add_argument("--labels", action="store_true", help="print the English default labels and exit")
    parser.add_argument("data", type=Path, nargs="?", help="review.json")
    parser.add_argument("output", type=Path, nargs="?", help="report page to write")
    arguments = parser.parse_args()
    if arguments.labels:
        print(json.dumps(DEFAULT_LABELS, indent=2, ensure_ascii=False))
        return
    if arguments.data is None:
        parser.error("give the review data path")
    if not arguments.check and arguments.output is None:
        parser.error("give an output path or --check")

    data, problems = load_data(arguments.data)
    try:
        if not problems:
            problems = validate(data, arguments.data.resolve().parent)
        state = read_state(arguments.data.resolve().parent)
    except ReviewError as error:
        problems = [str(error)]
    if problems:
        print("Review data rejected:\n" + "\n".join(problems), file=sys.stderr)
        sys.exit(1)
    if arguments.check:
        print("review data valid")
        return
    if "files" in state:
        coverage = get_coverage(state["files"], data)
        data["coverage"] = {key: coverage[key] for key in ("read", "total", "excluded")}
    if state.get("mode") in REVIEW_MODES:
        data["reviewMode"] = state["mode"]
    if data.get("groups"):
        data["areaCoverage"] = [
            {"area": area, "judged": judged, "total": total} for area, judged, total in get_area_coverage(data)
        ]
    arguments.output.write_text(render_page(data), encoding="utf-8")
    print(f"wrote {arguments.output}")


if __name__ == "__main__":
    main()
