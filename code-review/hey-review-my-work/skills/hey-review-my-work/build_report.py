#!/usr/bin/env python3
"""Validates review data and renders it into the report page.

Usage: build_report.py <review.json> <output.html>
       build_report.py --check <review.json>
       build_report.py --labels
Exits 1 with a list of problems when the data breaks the report contract. After writing the page it prints the
number of each finding in the chat summary, as the page shows it.
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

from review_tool.criteria import get_field_area_id, get_field_letters
from review_tool.errors import ReviewError
from review_tool.file_classes import LENS_NAMES
from review_tool.record import (
    AREAS, get_area_coverage, get_coverage, has_legacy_ids, list_group_files, list_read_lenses, read_file_lenses,
)
from review_tool.steps import SECOND_PASS
from review_tool.work_folder import FIELD_AREA_PREFIX, list_problem_paths, load_state

SEVERITIES = {"blocker": "Blocker", "should-fix": "Should fix", "nit": "Minor"}
VERDICTS = {"ship": "Ready to merge", "fix-first": "Fix before merge", "rework": "Needs rework"}
# The verdict wording of a review that reads no code: nothing is merged.
VERDICTS_WITHOUT_CODE = {"ship": "Ready to use", "fix-first": "Fix before use", "rework": "Needs rework"}
PROOF_METHODS = {
    "test": "existing test",
    "script": "throwaway script",
    "run": "command run",
    "build": "build or lint",
    "code": "code reference",
    "mutation": "mutation run",
    "exploit": "exploit run",
    "calculation": "calculation from the work",
    "quote": "quote or capture",
}
# The proofs of an area that judges code files, and of one that judges other work: a command run on the work, a
# calculation from the work's numbers, a quote or capture of the work with its position.
CODE_PROOF_METHODS = ("test", "script", "run", "build", "code", "mutation", "exploit")
WORK_PROOF_METHODS = ("run", "calculation", "quote")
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
# The page reads one "eyebrow"; the builder sets it from the eyebrow text of the lenses the review reads.
PAGE_TEXTS = {
    "eyebrowCode": "Code review",
    "eyebrowWork": "Work review",
    "eyebrowMixed": "Code and work review",
    "coverage": "read {read} of {total} files ({parts})",
    "coverageLens": "{lens} {read} of {total}",
    "lensCode": "code",
    "lensWork": "other work",
    "task": "Task",
    "notRead": "Not read",
    "notReadFiles": "{count} files: {reason}",
    "judged": "Files judged per area",
    "judgedArea": "{area}: {judged} of {total}",
    "openFindings": "Open findings",
    "section": "Section",
    "show": "Show",
    "chatNumber": "Number in the chat summary",
    "also": "Also: {location}",
    "problem": "Problem",
    "impact": "Why it matters",
    "criterion": "Criterion: {name} (source: {source})",
    "evidence": "Evidence",
    "proof": "Proof · {method}",
    "fix": "Fix",
    "fixOptions": "Fix options",
    "reason": "Why this fix",
    "patch": "Patch: {file}",
    "verified": "Verified: {text}",
    "fixCheck": "Also checked: {text}",
    "fixNotChecked": "Not checked further: {reason}",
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
    "fieldCriteria": "Field criteria",
    "questions": "Needs your decision",
    "judgement": "Needs your judgement",
    "judgementItem": "{location}: {title}. Criterion: {name} (source: {source})",
    "commands": "Commands run",
    "next": "Next:",
    "nextFix": "Fix: {command} all or {command} {ids}",
    "nextQuestions": "Questions: {count} open, listed above",
    "nextJudgement": "Judgement: {count} open, listed above",
    "nothingOpen": "Nothing open",
    "profile": "Review profile",
    "followUp": "Follow-up review",
    "highRisk": "High-risk groups and their second pass",
    "depthRun": "Ran: {text}",
    "depthRead": "Only read, not run: {text}",
    "qualifiedReviewer": "A qualified reviewer is advised.",
    "skippedWrong": "Skipped as wrong: {reason}",
    "skippedDeclined": "Skipped: {reason}",
    "structure": "How the project is built",
    "structureNeeds": "What it needs most",
    "structureAsItIs": "As it is",
    "structureFromScratch": "Designed from scratch",
    "structureOptions": "What three likely changes would touch",
    "structureOption": "Structure",
    "structureNames": "Names of files and folders",
    "structureVerdicts": "What to do with each part",
    "verdictKeep": "Keep",
    "verdictChangeNow": "Change now",
    "verdictChangeWhen": "Change when {event}",
    "verdictTradeOff": "Trade-off, leave",
    "structureFirstStep": "Files to move or edit: {files}. First step: {step}",
    "largeClasses": "Large classes",
    "misplacedMethods": "Methods that belong in another class",
    "circles": "Folders or files that use each other in a circle",
    "coupling": "Parts that depend strongly on each other",
    "earlierMisses": "Bugs fixed since the last review that it had missed",
    "faultTracing": "Whether a log or message shows the cause of a failure",
    "realUse": "Main tasks tried in the running app",
    "severalSolutions": "Tasks solved in several ways",
    "unneededParts": "Parts the goal does not need",
    "freshStart": "Start from a clean copy with the documented steps",
    "wholeSuite": "The test suite as a whole",
    "causes": "Shared causes",
    "causePrevention": "Prevents them all: {prevention}",
    "causeFindings": "Findings: {ids}",
}
DEFAULT_LABELS = {
    "page": PAGE_TEXTS,
    "sections": {area["id"]: area["title"] for area in AREAS},
    "severities": SEVERITIES,
    "verdicts": VERDICTS,
    "verdictsWithoutCode": VERDICTS_WITHOUT_CODE,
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
FIELD_LETTERS = re.compile(r"^[A-Z]{2,3}$")
# Labels that name the kind of a finding's basis, such as `Project rule (<source>):`. An impact states its effect
# first and its basis in plain words last (areas/common.md § Rule sources), so it never opens with one of them.
BASIS_LABEL = re.compile(
    r"^\s*(Task|Project rule|Field criterion|Counted consistency|Best practice|Field practice)\s*\(")
TITLE_MAX_WORDS = 12
SENTENCE_MAX_WORDS = 25
SUMMARY_MAX_SENTENCES = 2
MUTATION_RESULTS = ("caught", "survived")
TEST_MAP_STATUSES = ("tested", "untested", "no-test-kind")
SEVERITY_ORDER = list(SEVERITIES)
# The parts of the structure overview that are lists of texts, in page order around the options table.
STRUCTURE_TEXT_KEYS = ("needs", "asItIs", "fromScratch", "names")
STRUCTURE_CHANGES = 3
# The present structure and two or more others.
STRUCTURE_MIN_OPTIONS = 3
STRUCTURE_VERDICTS = ("keep", "change-now", "change-when", "trade-off")
# What a section records in a review that reads code, also when nothing was found: "code" in every such review,
# "overview" in one that holds the structure overview, "whole" in a whole review.
SECTION_RESULTS = {
    "correctness": {"code": ("earlierMisses",), "whole": ("faultTracing",)},
    "ux": {"whole": ("realUse",)},
    "design": {"code": ("largeClasses", "misplacedMethods", "circles", "coupling")},
    "simplicity": {"overview": ("severalSolutions", "unneededParts")},
    "conventions": {"whole": ("freshStart",)},
    "tests": {"whole": ("wholeSuite",)},
}
CAUSE_MIN_FINDINGS = 2
# Correctness records depth only when its concurrency model applies, so it may but need not.
DEPTH_OPTIONAL_IDS = {"correctness"}
DEPTH_IDS = [area["id"] for area in AREAS if area["depth"] or area["id"] in DEPTH_OPTIONAL_IDS]
LEGACY_HINT = "recorded with old area ids; run `review.py status` to upgrade"
FIX_COMMAND = "/hey-review-my-work-fix"
EYEBROW_KEYS = {("code",): "eyebrowCode", ("work",): "eyebrowWork", ("code", "work"): "eyebrowMixed"}
LENS_LABEL_KEYS = {"code": "lensCode", "work": "lensWork"}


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


def is_field_section(section):
    return section["id"].startswith(FIELD_AREA_PREFIX)


def list_review_lenses(data, state):
    """Returns the lenses the review reads, in LENS_NAMES order. With a work folder: the lenses of the grouped files
    after the triage's class moves, or of every file with a lens while no group is recorded; an excluded file adds
    no lens. Without a work folder, from the data: other work when it names fields, code when it records a profile
    or names no fields."""
    if "files" in state:
        present = list_read_lenses(state["files"], data)
    else:
        present = set()
        if "fields" in data:
            present.add("work")
        if "profile" in data or "fields" not in data:
            present.add("code")
    return [lens for lens in LENS_NAMES if lens in present]


def list_triage_area_ids(data):
    """Returns the area ids the triage named in areas and areasSkipped."""
    areas = data.get("areas") if isinstance(data.get("areas"), list) else []
    skipped = data.get("areasSkipped") if isinstance(data.get("areasSkipped"), dict) else {}
    return {area for area in areas if isinstance(area, str)} | set(skipped)


def make_field_section(field, area_id, letters):
    # A field whose criteria the user dropped is named but not reviewed, so its section may say applies false.
    return {"id": area_id, "letter": letters, "title": field, "lenses": ["work"], "cross": False, "group": None,
            "optional": True, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "blocker"}


def get_sections(data, lenses, problems):
    """Returns the shown sections in report order, each a registry area or a field area: every area of a lens the
    review reads, every cross area the triage names in areas or areasSkipped, then one area per field when the
    review reads other work. Adds a problem for a field list that is missing or not text, for fields in a review
    without other work, and for a field without usable letters or with an id or letters another area has."""
    named = list_triage_area_ids(data)
    sections = [dict(area) for area in AREAS
                if set(area["lenses"]) & set(lenses) or (area["cross"] and area["id"] in named)]
    fields = data.get("fields")
    if "work" not in lenses:
        if fields is not None:
            problems.append("fields: only for a review of other work; no file of the review is other work")
        return sections
    if not isinstance(fields, list) or not all(has_text(field) for field in fields):
        problems.append("fields: must be a list of field names, empty when the work belongs to no field")
        return sections
    contents = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    taken_ids = {area["id"] for area in AREAS}
    taken_letters = {area["letter"] for area in AREAS}
    for field in fields:
        area_id = get_field_area_id(field)
        content = contents.get(area_id) if isinstance(contents.get(area_id), dict) else {}
        letters = content.get("letter", get_field_letters(field))
        where = f"fields: '{field}'"
        if area_id == FIELD_AREA_PREFIX or area_id in taken_ids:
            problems.append(f"{where}: area id {area_id} is empty or taken; rename the field")
            continue
        if not isinstance(letters, str) or not FIELD_LETTERS.match(letters):
            problems.append(f"{where}: no two or three letters A-Z for its finding ids; set sections.{area_id}.letter")
        elif letters in taken_letters:
            problems.append(f"{where}: letters {letters} are taken; set sections.{area_id}.letter")
        taken_ids.add(area_id)
        taken_letters.add(letters)
        sections.append(make_field_section(field, area_id, letters))
    return sections


def describe_optional_areas(sections, lenses):
    """Returns the areas of the review that may be left out: "security, tests", or "research and field areas"."""
    text = ", ".join(section["id"] for section in sections if section["optional"] and not is_field_section(section))
    if "work" not in lenses:
        return text
    return f"{text} and field areas" if text else "field areas"


def list_proof_methods(section):
    """Returns the proof methods of a section: code proofs for an area that judges code, work proofs for one that
    judges other work, both for an area that judges both."""
    methods = list(CODE_PROOF_METHODS) if "code" in section["lenses"] else []
    if "work" in section["lenses"]:
        methods += [method for method in WORK_PROOF_METHODS if method not in methods]
    return methods


def check_run_record(problems, record, where):
    """Checks a text that says what ran, or 'Not run:' with the reason."""
    require_text(problems, record, where)
    if has_text(record) and NOT_RUN.match(record) and not NOT_RUN_WITH_REASON.match(record):
        problems.append(f"{where}: write 'Not run: <reason>'")


def check_solution(problems, solution, where, base_folder):
    if not isinstance(solution, dict):
        problems.append(f"{where}: must be an object")
        return
    check_title(problems, solution.get("title"), f"{where}.title")
    check_sentences(problems, solution.get("reason"), f"{where}.reason")
    if "detail" in solution:
        problems.append(f"{where}.detail: replaced by reason, which says why this fix was chosen")
    check_run_record(problems, solution.get("verified"), f"{where}.verified")
    patch = solution.get("patch")
    if "fixCheck" in solution:
        check_run_record(problems, solution["fixCheck"], f"{where}.fixCheck")
    elif patch is not None:
        problems.append(f"{where}.fixCheck: a solution with a patch says which cases next to the reported one were "
                        "tried and what they showed, or 'Not run: <reason>'")
    if patch is not None:
        if not has_text(patch):
            problems.append(f"{where}.patch: missing text")
        elif not is_inside_fixes(patch):
            problems.append(f"{where}.patch: give a path inside fixes/, relative to the review data")
        elif base_folder is not None and not (base_folder / patch).is_file():
            problems.append(f"{where}.patch: no file {patch} next to the review data")


def check_proof(problems, proof, where, section):
    """Checks a finding's proof against its section's methods: code groups A and B take a code reference only with
    their own exception."""
    if not isinstance(proof, dict):
        judgement_hint = "; a finding with only its criterion goes to the judgement list"
        problems.append(f"{where}: must be an object with method, command and output"
                        + (judgement_hint if "work" in section["lenses"] else ""))
        return
    method = proof.get("method")
    exception = proof.get("exception")
    exceptions = section["codeExceptions"]
    methods = list_proof_methods(section)
    if method not in methods:
        problems.append(f"{where}.method: must be one of {', '.join(methods)}")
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


def check_criterion(problems, criterion, where):
    """A finding and a judgement item name the criterion they apply and the source opened for it."""
    if not isinstance(criterion, dict):
        problems.append(f"{where}: must be an object of name and source, the opened source of the criterion")
        return
    require_text(problems, criterion.get("name"), f"{where}.name")
    require_text(problems, criterion.get("source"), f"{where}.source")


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


def is_work_location(location, section, context):
    """Returns whether a location of an area that judges both lenses points at other work: it starts with the path
    of a work-lens file, or, without the review's files, the review reads other work."""
    if "work" not in section["lenses"] or not has_text(location):
        return False
    file_lenses = context["fileLenses"]
    if file_lenses is None:
        return "work" in context["lenses"]
    return any(lens == "work" and (location == path or location.startswith((f"{path}:", f"{path} ")))
               for path, lens in file_lenses.items())


def check_one_location(problems, location, where, section, context):
    if section["group"] is None or is_work_location(location, section, context):
        require_text(problems, location, where)
    else:
        check_location(problems, location, where)


def check_finding_locations(problems, finding, where, section, context):
    """A finding on code points at path:line; a finding on other work names any place: a scene object, a record, a
    capture."""
    check_one_location(problems, finding.get("location"), f"{where}.location", section, context)
    also = finding.get("also")
    if also is None:
        return
    if not isinstance(also, list):
        problems.append(f"{where}.also: must be a list of locations")
        return
    for index, location in enumerate(also):
        check_one_location(problems, location, f"{where}.also[{index}]", section, context)


def check_finding(problems, finding, where, section, seen_ids, base_folder, context):
    if not isinstance(finding, dict):
        problems.append(f"{where}: must be an object")
        return
    check_title(problems, finding.get("title"), f"{where}.title")
    for key in ("problem", "impact"):
        check_sentences(problems, finding.get(key), f"{where}.{key}")
    impact = finding.get("impact")
    label = BASIS_LABEL.match(impact) if has_text(impact) else None
    if label:
        problems.append(f"{where}.impact: opens with the label '{label.group(1)} (...)'; state the effect first and "
                        "end with the basis in plain words (areas/common.md § Rule sources)")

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
    check_finding_locations(problems, finding, where, section, context)
    origin = finding.get("origin", "change")
    if origin not in ORIGINS:
        problems.append(f"{where}.origin: must be one of {', '.join(sorted(ORIGINS))}")
    elif origin == "pre-existing" and context["mode"] == "whole":
        problems.append(f"{where}.origin: a whole review has no pre-existing findings")
    if finding.get("status", "open") not in STATUSES:
        problems.append(f"{where}.status: must be one of {', '.join(sorted(STATUSES))}")
    check_skip(problems, finding, f"{where}.skip", context)
    check_proof(problems, finding.get("proof"), f"{where}.proof", section)
    # Work areas judge by a criterion from an opened source; an area that judges code may name one.
    if section["group"] is None or "criterion" in finding:
        check_criterion(problems, finding.get("criterion"), f"{where}.criterion")

    solutions = finding.get("solutions")
    if not isinstance(solutions, list) or not solutions:
        problems.append(f"{where}.solutions: at least one solution required")
        return
    for index, solution in enumerate(solutions):
        check_solution(problems, solution, f"{where}.solutions[{index}]", base_folder)


def check_depth(problems, section, content, where, context):
    """Checks the stated depth: "run" says what ran or tools proved, the optional "read" what was only read. It is
    required for a depth area when the review reads code."""
    depth = content.get("depth")
    if depth is None:
        if section["depth"] and "code" in context["lenses"] and not context["upgraded"]:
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


def check_text_list(problems, texts, where):
    if not isinstance(texts, list) or not texts:
        problems.append(f"{where}: must be a non-empty list of texts")
        return
    for index, text in enumerate(texts):
        check_sentences(problems, text, f"{where}[{index}]")


def list_needed_results(section_id, context):
    """Returns the keys of SECTION_RESULTS this review has to record in the section."""
    if "code" not in context["lenses"] or context["upgraded"]:
        return []
    applies = {"code": True, "overview": context["hasOverview"], "whole": context["mode"] == "whole"}
    return [key for reviews, keys in SECTION_RESULTS.get(section_id, {}).items() if applies[reviews] for key in keys]


def check_results(problems, section_id, results, where, context):
    """Checks that a section says what it found for each result this review needs, also when it found nothing."""
    needed = list_needed_results(section_id, context)
    if results is None:
        if needed:
            problems.append(f"{where}: record {', '.join(needed)}")
        return
    known = [key for keys in SECTION_RESULTS.get(section_id, {}).values() for key in keys]
    if not isinstance(results, dict) or not known:
        problems.append(f"{where}: " + (f"must be an object of {', '.join(known)}" if known else "not in this section"))
        return
    for key in known:
        if key in results or key in needed:
            check_text_list(problems, results.get(key), f"{where}.{key}")
    for extra in sorted(set(results) - set(known)):
        problems.append(f"{where}.{extra}: unknown result; known: {', '.join(known)}")


def check_causes(problems, data, finding_ids, context):
    """Checks the causes that several findings share; an empty list says that no two findings share one."""
    causes = data.get("causes")
    if causes is None:
        if len(finding_ids) >= CAUSE_MIN_FINDINGS and not context["upgraded"]:
            problems.append("causes: list the causes several findings share, or [] when there is none")
        return
    if not isinstance(causes, list):
        problems.append("causes: must be a list")
        return
    for index, cause in enumerate(causes):
        cause, where = cause if isinstance(cause, dict) else {}, f"causes[{index}]"
        check_sentences(problems, cause.get("cause"), f"{where}.cause")
        check_sentences(problems, cause.get("prevention"), f"{where}.prevention")
        ids = cause.get("findings")
        if not isinstance(ids, list) or not all(isinstance(finding_id, str) for finding_id in ids) \
                or len(set(ids)) < CAUSE_MIN_FINDINGS:
            problems.append(f"{where}.findings: name {CAUSE_MIN_FINDINGS} or more findings by their ids")
            continue
        unknown = [finding_id for finding_id in ids if finding_id not in finding_ids]
        if unknown:
            problems.append(f"{where}.findings: no finding {', '.join(unknown)}")


def check_structure_options(problems, options, where):
    """Checks the table of structures against likely changes: one cost per change in each row."""
    options = options if isinstance(options, dict) else {}
    changes, rows = options.get("changes"), options.get("rows")
    if not isinstance(changes, list) or len(changes) != STRUCTURE_CHANGES or not all(map(has_text, changes)):
        problems.append(f"{where}.changes: name {STRUCTURE_CHANGES} likely changes")
    else:
        check_text_list(problems, changes, f"{where}.changes")
    if not isinstance(rows, list) or len(rows) < STRUCTURE_MIN_OPTIONS:
        problems.append(f"{where}.rows: compare the present structure with {STRUCTURE_MIN_OPTIONS - 1} or more others")
        return
    for index, row in enumerate(rows):
        row = row if isinstance(row, dict) else {}
        check_sentences(problems, row.get("name"), f"{where}.rows[{index}].name")
        costs = row.get("costs")
        if not isinstance(costs, list) or len(costs) != STRUCTURE_CHANGES or not all(map(has_text, costs)):
            problems.append(f"{where}.rows[{index}].costs: say what each of the {STRUCTURE_CHANGES} changes touches")
        else:
            check_text_list(problems, costs, f"{where}.rows[{index}].costs")


def check_structure_verdict(problems, item, where):
    item = item if isinstance(item, dict) else {}
    check_sentences(problems, item.get("part"), f"{where}.part")
    check_sentences(problems, item.get("reason"), f"{where}.reason")
    verdict = item.get("verdict")
    if verdict not in STRUCTURE_VERDICTS:
        problems.append(f"{where}.verdict: must be one of {', '.join(STRUCTURE_VERDICTS)}")
    if verdict in ("change-now", "change-when"):
        check_sentences(problems, item.get("firstStep"), f"{where}.firstStep")
        files = item.get("files")
        if not isinstance(files, int) or isinstance(files, bool) or files < 1:
            problems.append(f"{where}.files: count the files to move or edit")
    if verdict == "change-when":
        check_sentences(problems, item.get("when"), f"{where}.when")


def check_structure(problems, data, context):
    """Checks the structure overview, which a whole review of code, and one whose triage planned it, holds or leaves
    out with a reason."""
    structure = data.get("structure")
    if structure is None:
        if data.get("overview") is True:
            problems.append("structure: the triage planned the overview; add it, or applies false with the reason")
        elif context["mode"] == "whole" and "code" in context["lenses"] and not context["upgraded"]:
            problems.append("structure: a whole review of code holds the overview, or applies false with the reason")
        return
    if not isinstance(structure, dict):
        problems.append("structure: must be an object")
        return
    if structure.get("applies", True) is False:
        require_text(problems, structure.get("reason"), "structure.reason")
        return
    for key in STRUCTURE_TEXT_KEYS:
        check_text_list(problems, structure.get(key), f"structure.{key}")
    check_structure_options(problems, structure.get("options"), "structure.options")
    verdicts = structure.get("verdicts")
    if not isinstance(verdicts, list) or not verdicts:
        problems.append("structure.verdicts: give each part its verdict")
        return
    for index, item in enumerate(verdicts):
        check_structure_verdict(problems, item, f"structure.verdicts[{index}]")


def check_field_criteria(problems, criteria, where):
    """Checks a field section's list of its criteria, each with the result of applying it."""
    if not isinstance(criteria, list) or not criteria:
        problems.append(f"{where}: must be a non-empty list of name and result")
        return
    for index, criterion in enumerate(criteria):
        criterion = criterion if isinstance(criterion, dict) else {}
        require_text(problems, criterion.get("name"), f"{where}[{index}].name")
        require_text(problems, criterion.get("result"), f"{where}[{index}].result")


def check_section(problems, section, content, seen_ids, base_folder, context):
    where = f"sections.{section['id']}"
    if not isinstance(content, dict):
        problems.append(f"{where}: missing")
        return
    findings = content.get("findings", [])
    if not isinstance(findings, list):
        problems.append(f"{where}.findings: must be a list")
        findings = []
    field = is_field_section(section)
    if "criteria" in content:
        if field:
            check_field_criteria(problems, content["criteria"], f"{where}.criteria")
        elif section["id"] != "tests":
            problems.append(f"{where}.criteria: only the tests and field sections list criteria")
    if content.get("applies", True) is False:
        if not section["optional"]:
            problems.append(f"{where}.applies: only {context['optional']} may be left out")
        require_text(problems, content.get("reason"), f"{where}.reason")
        if findings:
            problems.append(f"{where}.findings: a section that does not apply has no findings")
        return
    checked = content.get("checked")
    if not isinstance(checked, list) or not any(has_text(item) for item in checked):
        problems.append(f"{where}.checked: list what was checked")
    else:
        for index, item in enumerate(checked):
            if has_text(item):
                check_sentences(problems, item, f"{where}.checked[{index}]")
    if field and "criteria" not in content:
        problems.append(f"{where}.criteria: list each criterion of the field's saved file with its result")
    check_depth(problems, section, content, f"{where}.depth", context)
    check_results(problems, section["id"], content.get("results"), f"{where}.results", context)
    for index, finding in enumerate(findings):
        check_finding(problems, finding, f"{where}.findings[{index}]", section, seen_ids, base_folder, context)


def check_judged(problems, group, where, known):
    """Checks a group's optional "judged" record: area id to the files of the group that area judged."""
    judged = group.get("judged")
    if judged is None:
        return
    if not isinstance(judged, dict):
        problems.append(f"{where}: must be an object of area id and the group files it judged")
        return
    group_files = set(list_group_files(group))
    for area, paths in judged.items():
        if area not in known:
            problems.append(f"{where}.{area}: unknown area; known: {', '.join(known)}")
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


def check_profile(problems, data, lenses):
    """Checks the review profile of a review that reads code; it is required once triage has recorded the areas,
    except in upgraded reviews. A review without code has none."""
    profile = data.get("profile")
    if "code" not in lenses:
        if profile is not None:
            problems.append("profile: only for a review of code; no file of the review is code")
        return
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
    # An empty list says the same as no list: the repository has no greenfield module.
    if paths is None or paths == []:
        return
    if not isinstance(paths, list) or not all(has_text(path) for path in paths):
        problems.append("profile.greenfieldPaths: must be a list of paths")
    elif field != "brownfield":
        problems.append("profile.greenfieldPaths: only with field brownfield")


def check_groups(problems, data, known):
    """Checks the optional triage record of groups and excluded files."""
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
                check_judged(problems, group, f"groups[{index}].judged", known)
                check_group_risk(problems, group, f"groups[{index}]")

    excluded = data.get("excluded")
    if excluded is not None and not isinstance(excluded, dict):
        problems.append("excluded: must be an object of path and reason")


def check_areas(problems, data, sections, context):
    """Checks the triage's areas and areasSkipped against the shown sections: only areas of the review, every
    area that must judge each group, and an optional area that applies exactly when it is in areas. A review of
    other work records its areas; a code review may leave them out."""
    known = [section["id"] for section in sections]
    areas = data.get("areas")
    if areas is None:
        if "work" in context["lenses"]:
            problems.append("areas: must be a list of area ids")
    elif not isinstance(areas, list) or not areas:
        problems.append("areas: must be a non-empty list of section ids")
        areas = None
    else:
        for area in areas:
            if not isinstance(area, str) or area not in known:
                problems.append(f"areas: unknown area '{area}'; known: {', '.join(known)}")
        missing = [section["id"] for section in sections if not section["optional"] and section["id"] not in areas]
        if missing:
            problems.append(f"areas: missing {', '.join(missing)}; each judges every group")

    skipped = data.get("areasSkipped")
    if skipped is not None and not isinstance(skipped, dict):
        problems.append("areasSkipped: must be an object of area id and reason")
        skipped = None
    contents = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    optional_ids = {section["id"] for section in sections if section["optional"]}
    for area, reason in (skipped or {}).items():
        where = f"areasSkipped.{area}"
        if area not in optional_ids:
            problems.append(f"{where}: only {context['optional']} may be skipped")
            continue
        require_text(problems, reason, where)
        if area in (areas or []):
            problems.append(f"{where}: also listed in areas")
        content = contents.get(area)
        if isinstance(content, dict) and content.get("applies", True) is not False:
            problems.append(f"{where}: sections.{area} must say applies false")

    if areas is None:
        return
    for section in sections:
        content = contents.get(section["id"])
        if not section["optional"] or not isinstance(content, dict) or section["id"] in (skipped or {}):
            continue
        applies = content.get("applies", True) is not False
        if applies and section["id"] not in areas:
            problems.append(f"sections.{section['id']}: not in areas, so it must say applies false")
        elif not applies and section["id"] in areas:
            problems.append(f"sections.{section['id']}: says applies false but is in areas")


def check_judgement(problems, data, lenses):
    """Checks the judgement list of a review of other work: points with only a criterion and no proof, each with
    title, location and the criterion with its opened source."""
    judgement = data.get("judgement")
    if judgement is None:
        return
    if "work" not in lenses:
        problems.append("judgement: only for a review of other work; no file of the review is other work")
        return
    if not isinstance(judgement, list):
        problems.append("judgement: must be a list of title, location and criterion")
        return
    for index, item in enumerate(judgement):
        where = f"judgement[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{where}: must be an object of title, location and criterion")
            continue
        check_title(problems, item.get("title"), f"{where}.title")
        require_text(problems, item.get("location"), f"{where}.location")
        check_criterion(problems, item.get("criterion"), f"{where}.criterion")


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
    """An emergency fix ships with open findings of code group C; they go to the follow-up review."""
    return is_open_blocking_finding(finding) and not (emergency and section["group"] == "C")


def list_ship_blockers(data, sections):
    emergency = is_emergency(data)
    contents = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    blocking = []
    for section in sections:
        content = contents.get(section["id"])
        if not isinstance(content, dict):
            continue
        for finding in content.get("findings") or []:
            if is_ship_blocker(finding, section, emergency):
                blocking.append(finding.get("id", "?"))
    return blocking


def get_follow_up(data, sections):
    """Returns [{id, title}] of the code group C findings an emergency fix leaves to a follow-up review."""
    if not is_emergency(data):
        return []
    contents = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    follow_up = []
    for section in sections:
        content = contents.get(section["id"])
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

    has_run = any(mutation.get("result") in MUTATION_RESULTS for mutation in valid)
    if valid and not has_run and isinstance(count, int) and count > 0:
        problems.append(f"{where}.testCount: no mutation ran, so no test ran against one; give 0")
    survived = sum(mutation.get("result") == "survived" for mutation in valid)
    proven = any(isinstance(finding.get("proof"), dict) and finding["proof"].get("method") == "mutation"
                 for finding in findings)
    if survived and not proven:
        problems.append(f"{where}.mutations: {survived} survived, but no finding is proven by mutation")


def check_verification(problems, verification):
    if not isinstance(verification, list) or not verification:
        problems.append("verification: list the commands run")
        return
    for index, entry in enumerate(verification):
        entry = entry if isinstance(entry, dict) else {}
        require_text(problems, entry.get("command"), f"verification[{index}].command")
        require_text(problems, entry.get("result"), f"verification[{index}].result")


def validate(data, base_folder=None):
    """Returns the problems of the review data; none means the page can be built."""
    if not isinstance(data, dict):
        return ["review data must be a JSON object"]
    if has_legacy_ids(data):
        return [LEGACY_HINT]
    problems = []
    state = read_state(base_folder)
    upgraded = data.get("upgradedTriage")
    if upgraded is not None and upgraded is not True:
        problems.append("upgradedTriage: must be true or absent")
    lenses = list_review_lenses(data, state)
    if "files" in state:
        problems.extend(f"triage: {problem}" for problem in get_coverage(state["files"], data)["problems"])
    for key in ("title", "range"):
        require_text(problems, data.get(key), key)
    if "work" in lenses:
        require_text(problems, data.get("task"), "task")
    check_sentences(problems, data.get("summary"), "summary", SUMMARY_MAX_SENTENCES)
    if data.get("verdict") not in VERDICTS:
        problems.append(f"verdict: must be one of {', '.join(VERDICTS)}")
    check_verification(problems, data.get("verification"))

    questions = data.get("questions", [])
    if not isinstance(questions, list) or not all(has_text(question) for question in questions):
        problems.append("questions: must be a list of texts")
    else:
        for index, question in enumerate(questions):
            check_sentences(problems, question, f"questions[{index}]")
    check_judgement(problems, data, lenses)
    sections = get_sections(data, lenses, problems)
    file_lenses = read_file_lenses(state["files"], data)[0] if "files" in state else None
    structure = data.get("structure")
    context = {"upgraded": upgraded is True, "mode": state.get("mode"), "lenses": lenses, "fileLenses": file_lenses,
               "optional": describe_optional_areas(sections, lenses),
               "hasOverview": isinstance(structure, dict) and structure.get("applies", True) is not False}
    known = [section["id"] for section in sections]
    check_structure(problems, data, context)
    check_areas(problems, data, sections, context)
    check_groups(problems, data, known)
    check_profile(problems, data, lenses)
    check_labels(problems, data)

    contents = data.get("sections")
    if not isinstance(contents, dict):
        problems.append("sections: must be an object keyed by section id")
        return problems
    seen_ids = set()
    for section in sections:
        check_section(problems, section, contents.get(section["id"]), seen_ids, base_folder, context)
    check_causes(problems, data, seen_ids, context)
    for extra in sorted(set(contents) - set(known)):
        problems.append(f"sections.{extra}: unknown section; known: {', '.join(known)}")
    if "tests" in known:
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


def get_open_findings(data, sections):
    """Returns the open findings of sorted data as {section id: {severity: [{id, title}]}}."""
    open_findings = {}
    for section in sections:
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


def get_next_line(open_findings, questions, judgement, page_texts=PAGE_TEXTS):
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
    if judgement:
        parts.append(fill_text(page_texts["nextJudgement"], {"count": len(judgement)}))
    return "; ".join(parts) or page_texts["nothingOpen"]


def describe_judgement(item, page_texts):
    return fill_text(page_texts["judgementItem"], {
        "location": item["location"], "title": item["title"],
        "name": item["criterion"]["name"], "source": item["criterion"]["source"],
    })


def describe_coverage_parts(coverage, page_texts):
    """Returns the per-lens part of the coverage line: "code 2 of 3, other work 1 of 1"."""
    return ", ".join(
        fill_text(page_texts["coverageLens"], {"lens": page_texts[LENS_LABEL_KEYS[lens]], **count})
        for lens, count in coverage["lenses"].items()
    )


def prepare_page_data(data, sections, labels):
    """Returns a copy of valid data as the template reads it: findings sorted blocker first with their criterion
    after the impact, the judgement list as texts, open findings, the follow-up list and the next line."""
    ordered = sort_findings(data)
    for content in ordered["sections"].values():
        for finding in content.get("findings") or []:
            if "criterion" in finding:
                criterion = fill_text(labels["page"]["criterion"], finding["criterion"])
                finding["impact"] = f"{finding['impact']} {criterion}"
    ordered["judgement"] = [describe_judgement(item, labels["page"]) for item in data.get("judgement") or []]
    ordered["openFindings"] = get_open_findings(ordered, sections)
    ordered["next"] = get_next_line(ordered["openFindings"], ordered.get("questions"), ordered["judgement"],
                                    labels["page"])
    ordered["followUp"] = get_follow_up(ordered, sections)
    return ordered


def get_criteria_label(section, page_texts):
    if is_field_section(section):
        return page_texts["fieldCriteria"]
    return page_texts["criteria"] if section["id"] == "tests" else None


def get_schema(sections, labels, lenses):
    """Returns the page schema: the shown sections and the label groups, with the eyebrow and the verdict wording
    picked for the lenses the review reads."""
    page = {**labels["page"], "eyebrow": labels["page"][EYEBROW_KEYS.get(tuple(lenses), "eyebrowCode")]}
    return {
        "sections": [
            {"id": section["id"], "letter": section["letter"],
             "title": labels["sections"].get(section["id"], section["title"]),
             "specialist": section["specialist"], "criteriaLabel": get_criteria_label(section, labels["page"])}
            for section in sections
        ],
        "severities": labels["severities"],
        "verdicts": labels["verdicts"] if "code" in lenses else labels["verdictsWithoutCode"],
        "proofLabels": labels["proofLabels"],
        "proofExceptions": labels["proofExceptions"],
        "profile": labels["profile"],
        "origins": labels["origins"],
        "statuses": labels["statuses"],
        "page": page,
    }


def embed_json(value):
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def render_page(data, page_data, schema):
    template = Path(__file__).with_name("report-template.html").read_text(encoding="utf-8")
    values = {
        "LANG": html.escape(data.get("language") or "en"),
        "TITLE": html.escape(data["title"]),
        "SCHEMA": embed_json(schema),
        "DATA": embed_json(page_data),
    }
    return re.sub(r"\{\{(LANG|TITLE|SCHEMA|DATA)\}\}", lambda match: values[match.group(1)], template)


def list_chat_numbers(page_data, schema):
    """Returns the chat summary lines: each section with findings, numbered as on the page, and each of its
    findings as <section>.<position> in page order."""
    lines = []
    severities = schema["severities"]
    for index, section in enumerate(schema["sections"], start=1):
        content = page_data["sections"][section["id"]]
        findings = content.get("findings") or []
        if content.get("applies", True) is False or not findings:
            continue
        lines.append(f"{index}. {section['title']}")
        for position, finding in enumerate(findings, start=1):
            lines.append(f"  {index}.{position} {finding['id']} {severities[finding['severity']]}: {finding['title']}")
    return lines


def add_review_facts(data, state):
    """Returns a copy of valid data with what the page shows from the work folder's state: file coverage, review
    mode and the files judged per area."""
    data = dict(data)
    if "files" in state:
        coverage = get_coverage(state["files"], data)
        data["coverage"] = {key: coverage[key] for key in ("read", "total", "excluded")}
        data["coverage"]["parts"] = describe_coverage_parts(coverage, get_labels(data)["page"])
    if state.get("mode") in REVIEW_MODES:
        data["reviewMode"] = state["mode"]
    if data.get("groups"):
        data["areaCoverage"] = [
            {"area": area, "judged": judged, "total": total}
            for area, judged, total in get_area_coverage(state.get("files"), data)
        ]
    return data


def build_page(data, state):
    """Returns (page HTML, chat number lines) of valid data; state decides the lenses the review reads."""
    labels = get_labels(data)
    lenses = list_review_lenses(data, state)
    sections = get_sections(data, lenses, [])
    schema = get_schema(sections, labels, lenses)
    page_data = prepare_page_data(data, sections, labels)
    return render_page(data, page_data, schema), list_chat_numbers(page_data, schema)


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
    base_folder = arguments.data.resolve().parent
    try:
        if not problems:
            problems = validate(data, base_folder)
        state = read_state(base_folder)
    except ReviewError as error:
        problems = [str(error)]
    if problems:
        print("Review data rejected:\n" + "\n".join(problems), file=sys.stderr)
        sys.exit(1)
    if arguments.check:
        print("review data valid")
        return
    page, chat_numbers = build_page(add_review_facts(data, state), state)
    arguments.output.write_text(page, encoding="utf-8")
    print(f"wrote {arguments.output}")
    print("chat numbers:")
    print("\n".join(chat_numbers) or "  no findings")


if __name__ == "__main__":
    main()
