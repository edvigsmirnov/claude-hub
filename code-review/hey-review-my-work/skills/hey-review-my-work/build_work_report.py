#!/usr/bin/env python3
"""Validates work review data and renders it into hey-review-my-code's report page.

Usage: build_work_report.py <review.json> <output.html>
       build_work_report.py --check <review.json>
       build_work_report.py --labels
Exits 1 with a list of problems when the data breaks the report contract. After writing the page it prints the
number of each finding in the chat summary, as the page shows it.
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

# Importing work.py puts hey-review-my-code's folder on the import path, or stops when it is missing.
import work
import build_report  # noqa: E402
from build_report import (  # noqa: E402
    LANGUAGE,
    ORIGINS,
    PAGE_TEXTS,
    PLACEHOLDER,
    SEVERITIES,
    SEVERITY_ORDER,
    STATUSES,
    SUMMARY_MAX_SENTENCES,
    check_sentences,
    check_skip,
    check_solution,
    check_title,
    embed_json,
    fill_text,
    has_text,
    is_open_blocking_finding,
    load_data,
    read_state,
    require_text,
    sort_findings,
)

VERDICTS = {"ship": "Ready to use", "fix-first": "Fix before use", "rework": "Needs rework"}
# Proof kinds besides the criterion's opened source: a command run on the work, a calculation from the work's
# numbers, a quote or capture of the work with its position.
PROOF_KINDS = {"run": "command run on the work", "calculation": "calculation from the work", "quote": "quote or capture"}
# Page texts of the code report that only its code sections use.
CODE_ONLY_TEXTS = ("mutations", "caught", "survived", "testMap", "tested", "untested", "noTestKind", "profile",
                   "followUp", "highRisk", "depthRun", "depthRead", "qualifiedReviewer")
WORK_PAGE_TEXTS = {
    **{key: text for key, text in PAGE_TEXTS.items() if key not in CODE_ONLY_TEXTS},
    "eyebrow": "Work review",
    "coverage": "read {read} of {total} prose, data and image files; {code} code files for hey-review-my-code",
    "criteria": "Field criteria",
    "questions": "Needs your judgement",
    "nextQuestions": "Judgement: {count} open, listed above",
    "criterion": "Criterion: {name} (source: {source})",
    "judgementItem": "{location}: {title}. Criterion: {name} (source: {source})",
}
DEFAULT_LABELS = {
    "page": WORK_PAGE_TEXTS,
    "sections": {area["id"]: area["title"] for area in work.GENERAL_AREAS},
    "severities": SEVERITIES,
    "verdicts": VERDICTS,
    "proofLabels": PROOF_KINDS,
    "origins": ORIGINS,
    "statuses": STATUSES,
}
FIELD_LETTERS = re.compile(r"^[A-Z]{2,3}$")
OPTIONAL_AREAS_TEXT = " and ".join(
    [", ".join(area["id"] for area in work.GENERAL_AREAS if area["optional"]), "field areas"])
FIX_COMMAND = "/hey-review-my-work-fix"


def get_sections(data, problems):
    """Returns the report sections in order, the general areas then one per field, each {id, letter, title,
    optional}; adds a problem for a field list that is missing or not text, and for a field without usable
    letters or with an id or letters another field already has."""
    sections = [dict(area) for area in work.GENERAL_AREAS]
    fields = data.get("fields")
    if not isinstance(fields, list) or not all(has_text(field) for field in fields):
        problems.append("fields: must be a list of field names, empty when the work belongs to no field")
        return sections
    contents = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    taken_ids = {area["id"] for area in sections}
    taken_letters = {area["letter"] for area in sections}
    for field in fields:
        area_id = work.get_field_area_id(field)
        content = contents.get(area_id) if isinstance(contents.get(area_id), dict) else {}
        letters = content.get("letter", work.get_field_letters(field))
        where = f"fields: '{field}'"
        if area_id == work.FIELD_AREA_PREFIX or area_id in taken_ids:
            problems.append(f"{where}: area id {area_id} is empty or taken; rename the field")
            continue
        if not isinstance(letters, str) or not FIELD_LETTERS.match(letters):
            problems.append(f"{where}: no two or three letters A-Z for its finding ids; set sections.{area_id}.letter")
        elif letters in taken_letters:
            problems.append(f"{where}: letters {letters} are taken; set sections.{area_id}.letter")
        taken_ids.add(area_id)
        taken_letters.add(letters)
        # A field whose criteria the user dropped is named but not reviewed, so its section may say applies false.
        sections.append({"id": area_id, "letter": letters, "title": field, "optional": True})
    return sections


def check_criterion(problems, criterion, where):
    """A finding and a judgement item name the criterion they apply and the source opened for it."""
    if not isinstance(criterion, dict):
        problems.append(f"{where}: must be an object of name and source, the opened source of the criterion")
        return
    require_text(problems, criterion.get("name"), f"{where}.name")
    require_text(problems, criterion.get("source"), f"{where}.source")


def check_proof(problems, proof, where):
    if not isinstance(proof, dict):
        problems.append(f"{where}: must be an object of method, command and output; "
                        "a finding with only its criterion goes to the judgement list")
        return
    if proof.get("method") not in PROOF_KINDS:
        problems.append(f"{where}.method: must be one of {', '.join(PROOF_KINDS)}")
    require_text(problems, proof.get("command"), f"{where}.command")
    require_text(problems, proof.get("output"), f"{where}.output")


def check_finding(problems, finding, where, section, seen_ids, base_folder, mode):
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
    require_text(problems, finding.get("location"), f"{where}.location")
    also = finding.get("also")
    if also is not None and (not isinstance(also, list) or not all(has_text(location) for location in also)):
        problems.append(f"{where}.also: must be a list of locations")
    origin = finding.get("origin", "change")
    if origin not in ORIGINS:
        problems.append(f"{where}.origin: must be one of {', '.join(sorted(ORIGINS))}")
    elif origin == "pre-existing" and mode == "whole":
        problems.append(f"{where}.origin: a whole review has no pre-existing findings")
    if finding.get("status", "open") not in STATUSES:
        problems.append(f"{where}.status: must be one of {', '.join(sorted(STATUSES))}")
    check_skip(problems, finding, f"{where}.skip", {"upgraded": False})
    check_proof(problems, finding.get("proof"), f"{where}.proof")
    check_criterion(problems, finding.get("criterion"), f"{where}.criterion")

    solutions = finding.get("solutions")
    if not isinstance(solutions, list) or not solutions:
        problems.append(f"{where}.solutions: at least one solution required")
        return
    for index, solution in enumerate(solutions):
        check_solution(problems, solution, f"{where}.solutions[{index}]", base_folder)


def check_field_criteria(problems, criteria, where):
    """Checks a field section's optional list of its criteria, each with the result of applying it."""
    if not isinstance(criteria, list) or not criteria:
        problems.append(f"{where}: must be a non-empty list of name and result")
        return
    for index, criterion in enumerate(criteria):
        criterion = criterion if isinstance(criterion, dict) else {}
        require_text(problems, criterion.get("name"), f"{where}[{index}].name")
        require_text(problems, criterion.get("result"), f"{where}[{index}].result")


def check_section(problems, section, content, seen_ids, base_folder, mode):
    where = f"sections.{section['id']}"
    if not isinstance(content, dict):
        problems.append(f"{where}: missing")
        return
    findings = content.get("findings", [])
    if not isinstance(findings, list):
        problems.append(f"{where}.findings: must be a list")
        findings = []
    if "criteria" in content:
        if section["id"].startswith(work.FIELD_AREA_PREFIX):
            check_field_criteria(problems, content["criteria"], f"{where}.criteria")
        else:
            problems.append(f"{where}.criteria: only field sections list criteria")
    if content.get("applies", True) is False:
        if not section["optional"]:
            problems.append(f"{where}.applies: only {OPTIONAL_AREAS_TEXT} may be left out")
        require_text(problems, content.get("reason"), f"{where}.reason")
        if findings:
            problems.append(f"{where}.findings: a section that does not apply has no findings")
        return
    checked = content.get("checked")
    if not isinstance(checked, list) or not any(has_text(item) for item in checked):
        problems.append(f"{where}.checked: list what was checked")
    if section["id"].startswith(work.FIELD_AREA_PREFIX) and "criteria" not in content:
        problems.append(f"{where}.criteria: list each criterion of the field's saved file with its result")
    for index, finding in enumerate(findings):
        check_finding(problems, finding, f"{where}.findings[{index}]", section, seen_ids, base_folder, mode)


def check_areas(problems, data, sections):
    """Checks that areas names known areas only and every area that must judge each group; an optional area left
    out of areas says applies false in its section, and one in areas applies."""
    areas = data.get("areas")
    if not isinstance(areas, list) or not all(isinstance(area, str) for area in areas):
        problems.append("areas: must be a list of area ids")
        return
    known = [section["id"] for section in sections]
    unknown = [area for area in areas if area not in known]
    if unknown:
        problems.append(f"areas: unknown {', '.join(unknown)}; known: {', '.join(known)}")
    missing = [section["id"] for section in sections if not section["optional"] and section["id"] not in areas]
    if missing:
        problems.append(f"areas: missing {', '.join(missing)}; each judges every group")
    contents = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    for section in sections:
        content = contents.get(section["id"])
        if not section["optional"] or not isinstance(content, dict):
            continue
        applies = content.get("applies", True) is not False
        if applies and section["id"] not in areas:
            problems.append(f"sections.{section['id']}: not in areas, so it must say applies false")
        elif not applies and section["id"] in areas:
            problems.append(f"sections.{section['id']}: says applies false but is in areas")


def check_groups(problems, data, sections):
    """Checks the groups: name, files, and the files each area judged, which must be files of the group."""
    groups = data.get("groups")
    if groups is None:
        return
    if not isinstance(groups, list) or not groups:
        problems.append("groups: must be a non-empty list of {name, files}")
        return
    known = {section["id"] for section in sections}
    for index, group in enumerate(groups):
        where = f"groups[{index}]"
        group = group if isinstance(group, dict) else {}
        require_text(problems, group.get("name"), f"{where}.name")
        files = group.get("files")
        if not isinstance(files, list) or not files or not all(has_text(path) for path in files):
            problems.append(f"{where}.files: must be a non-empty list of paths")
        judged = group.get("judged", {})
        if not isinstance(judged, dict):
            problems.append(f"{where}.judged: must be an object of area id and the group files it judged")
            continue
        group_files = set(work.list_group_files(group))
        for area, paths in judged.items():
            if area not in known:
                problems.append(f"{where}.judged.{area}: unknown area; known: {', '.join(sorted(known))}")
            elif not isinstance(paths, list) or not all(has_text(path) for path in paths):
                problems.append(f"{where}.judged.{area}: must be a list of paths")
            else:
                work.list_problem_paths(problems, f"{where}.judged.{area}: paths not in the group",
                                        sorted(set(paths) - group_files))


def check_judgement(problems, judgement):
    """Checks the judgement list: points with only a criterion and no proof, each with title, location and the
    criterion with its opened source."""
    if judgement is None:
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


def check_verification(problems, verification):
    if not isinstance(verification, list) or not verification:
        problems.append("verification: list the commands run")
        return
    for index, entry in enumerate(verification):
        entry = entry if isinstance(entry, dict) else {}
        require_text(problems, entry.get("command"), f"verification[{index}].command")
        require_text(problems, entry.get("result"), f"verification[{index}].result")


def list_open_blocking_ids(sections, contents):
    return [
        finding.get("id", "?")
        for section in sections
        for finding in (contents.get(section["id"]) or {}).get("findings") or []
        if is_open_blocking_finding(finding)
    ]


def validate(data, base_folder=None):
    """Returns the problems of the review data; none means the page can be built."""
    if not isinstance(data, dict):
        return ["review data must be a JSON object"]
    problems = []
    state = read_state(base_folder)
    if "files" in state:
        coverage = work.get_work_coverage(state["files"], data)
        problems.extend(f"triage: {problem}" for problem in coverage["problems"])
    for key in ("title", "range", "task"):
        require_text(problems, data.get(key), key)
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
    check_judgement(problems, data.get("judgement"))
    sections = get_sections(data, problems)
    check_areas(problems, data, sections)
    check_groups(problems, data, sections)
    check_labels(problems, data)

    contents = data.get("sections")
    if not isinstance(contents, dict):
        problems.append("sections: must be an object keyed by area id")
        return problems
    seen_ids = set()
    for section in sections:
        check_section(problems, section, contents.get(section["id"]), seen_ids, base_folder, state.get("mode"))
    known = {section["id"] for section in sections}
    for extra in sorted(set(contents) - known):
        problems.append(f"sections.{extra}: unknown section; known: {', '.join(section['id'] for section in sections)}")
    if data.get("verdict") == "ship":
        blocking = list_open_blocking_ids(sections, contents)
        if blocking:
            problems.append(f"verdict: ship with open blocker or should-fix findings {', '.join(blocking)}")
    return problems


def get_labels(data):
    """Returns the English default labels with the review data's overrides applied."""
    overrides = data.get("labels") or {}
    return {group: {**defaults, **overrides.get(group, {})} for group, defaults in DEFAULT_LABELS.items()}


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


def get_next_line(open_findings, questions, page_texts):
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


def describe_judgement(item, page_texts):
    return fill_text(page_texts["judgementItem"], {
        "location": item["location"], "title": item["title"],
        "name": item["criterion"]["name"], "source": item["criterion"]["source"],
    })


def prepare_page_data(data, sections, labels):
    """Returns a copy of valid data as the template reads it: findings sorted blocker first with their criterion
    after the impact, the judgement list ahead of the questions, open findings and the next line."""
    ordered = sort_findings(data)
    for content in ordered["sections"].values():
        for finding in content.get("findings") or []:
            criterion = fill_text(labels["page"]["criterion"], finding["criterion"])
            finding["impact"] = f"{finding['impact']} {criterion}"
    judgement = [describe_judgement(item, labels["page"]) for item in data.get("judgement") or []]
    ordered["questions"] = judgement + list(data.get("questions") or [])
    ordered["openFindings"] = get_open_findings(ordered, sections)
    ordered["next"] = get_next_line(ordered["openFindings"], ordered["questions"], labels["page"])
    return ordered


def get_schema(sections, labels):
    return {
        "sections": [
            {"id": section["id"], "letter": section["letter"],
             "title": labels["sections"].get(section["id"], section["title"]), "specialist": False}
            for section in sections
        ],
        "severities": labels["severities"],
        "verdicts": labels["verdicts"],
        "proofLabels": labels["proofLabels"],
        "proofExceptions": {},
        "profile": {},
        "origins": labels["origins"],
        "statuses": labels["statuses"],
        "page": labels["page"],
    }


def render_page(data, page_data, schema):
    template = Path(build_report.__file__).with_name("report-template.html").read_text(encoding="utf-8")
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
    except work.ReviewError as error:
        problems = [str(error)]
    if problems:
        print("Review data rejected:\n" + "\n".join(problems), file=sys.stderr)
        sys.exit(1)
    if arguments.check:
        print("review data valid")
        return
    if "files" in state:
        coverage = work.get_work_coverage(state["files"], data)
        data["coverage"] = {key: coverage[key] for key in ("read", "total", "code", "excluded")}
    if data.get("groups"):
        data["areaCoverage"] = [
            {"area": area, "judged": judged, "total": total}
            for area, judged, total in work.get_area_coverage(data)
        ]
    sections = get_sections(data, [])
    labels = get_labels(data)
    schema = get_schema(sections, labels)
    page_data = prepare_page_data(data, sections, labels)
    arguments.output.write_text(render_page(data, page_data, schema), encoding="utf-8")
    print(f"wrote {arguments.output}")
    print("chat numbers:")
    print("\n".join(list_chat_numbers(page_data, schema)) or "  no findings")


if __name__ == "__main__":
    main()
