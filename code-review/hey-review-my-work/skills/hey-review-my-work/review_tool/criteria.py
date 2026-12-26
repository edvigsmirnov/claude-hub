"""The project's saved field criteria: their files, their check and the criteria command."""
import re
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.work_folder import CRITERIA_FOLDER, FIELD_AREA_PREFIX, get_criteria_root, locate_root

# The files in the criteria folder that hold no field criteria: the structure overview (areas/structure.md § Saved
# overview) and the checks that would have shown the bugs earlier reviews missed (areas/correctness.md § Results).
OTHER_CRITERIA_FILES = {"structure.md": "saved overview", "earlier-misses.md": "checks from earlier misses"}
CRITERIA_HEADER_KEYS = ("Field", "Built", "Approved", "Topics from", "Decisions applied", "Sources")
CRITERIA_DATE_KEYS = ("Built", "Approved")
CRITERION_KEYS = ("Check", "Sources", "Proof", "Added")
CRITERION_UNDERSTOOD = "named only"
CRITERIA_HEADER_LINE = re.compile(r"^([A-Z][a-z]*(?: [a-z]+)*): (.*)$")
CRITERION_HEADING = re.compile(r"^## (\d+)\. (\S.*)$")
CRITERION_LINE = re.compile(r"^- ([A-Z][a-z]*): (.*)$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def get_field_area_id(field):
    """Returns the area id of a field name: "field-" and the name in lower case, each run of other characters a
    hyphen ("Level design" gives field-level-design). Report anchors use it, so it holds no spaces."""
    return FIELD_AREA_PREFIX + re.sub(r"[\W_]+", "-", field.lower()).strip("-")


def get_field_letters(field):
    """Returns the finding letters of a field: the initials of its first three words, or the first two letters of a
    one-word name, in upper case; only Latin letters count, so a name without any gives an empty string."""
    words = re.findall(r"[A-Za-z]+", field)
    if len(words) > 1:
        return "".join(word[0] for word in words[:3]).upper()
    return words[0][:2].upper() if words else ""


def get_criteria_path(field):
    """Returns the project-relative path of a field's saved criteria: the area id without its prefix, as .md."""
    return f"{CRITERIA_FOLDER}/{get_field_area_id(field)[len(FIELD_AREA_PREFIX):]}.md"


def parse_criteria(text):
    """Returns (header, criteria) of a criteria file: header keys before the first criterion heading, and per
    criterion its number, name and entries. A line indented by spaces continues the line before it."""
    header = {}
    criteria = []
    target = None
    key = None
    for line in text.splitlines():
        heading = CRITERION_HEADING.match(line)
        if heading:
            criteria.append({"number": int(heading.group(1)), "name": heading.group(2).strip(), "entries": {}})
            target, key = criteria[-1]["entries"], None
            continue
        if line.startswith(" ") and key is not None:
            target[key] += " " + line.strip()
            continue
        match = (CRITERION_LINE if criteria else CRITERIA_HEADER_LINE).match(line)
        if match:
            target = criteria[-1]["entries"] if criteria else header
            key = match.group(1)
            target[key] = match.group(2).strip()
        else:
            key = None
    return header, criteria


def check_criteria(text, is_draft=False):
    """Returns (header, criteria, problems) of a criteria file; a draft may lack its Approved date."""
    header, criteria = parse_criteria(text)
    problems = []
    for key in CRITERIA_HEADER_KEYS:
        value = header.get(key, "")
        if key == "Approved" and is_draft and not value:
            continue
        if not value:
            problems.append(f"header {key}: missing")
        elif key in CRITERIA_DATE_KEYS and not ISO_DATE.match(value):
            problems.append(f"header {key}: {value} is not a date like 2026-12-20")
    if not criteria:
        problems.append("no criteria: each is a heading like '## 1. <name>'")
    previous = 0
    for criterion in criteria:
        where = f"criterion {criterion['number']}"
        if criterion["number"] <= previous:
            problems.append(f"{where}: numbers must rise in the order the criteria were added")
        previous = max(previous, criterion["number"])
        entries = criterion["entries"]
        for key in CRITERION_KEYS:
            if not entries.get(key):
                problems.append(f"{where}: '- {key}:' missing")
        if entries.get("Added") and not ISO_DATE.match(entries["Added"]):
            problems.append(f"{where}: Added {entries['Added']} is not a date like 2026-12-20")
        unknown = sorted(set(entries) - set(CRITERION_KEYS) - {"Understood"})
        if unknown:
            problems.append(f"{where}: unknown entries {', '.join(unknown)}")
        if "Understood" in entries and entries["Understood"] != CRITERION_UNDERSTOOD:
            problems.append(f"{where}: Understood may only say '{CRITERION_UNDERSTOOD}'")
    return header, criteria, problems


def find_criteria_problems(root, review):
    """Returns the problems of the triage record's field areas: each names a field and an approved, valid
    criteria file at that field's saved path."""
    fields = [field for field in review.get("fields") or [] if isinstance(field, str)]
    areas = [area for area in review.get("areas") or [] if isinstance(area, str)]
    files = review.get("criteriaFiles") if isinstance(review.get("criteriaFiles"), dict) else {}
    fields_by_area = {get_field_area_id(field): field for field in fields}
    problems = []
    has_wrong_shape = "criteriaFiles" in review and not isinstance(review["criteriaFiles"], dict)
    if has_wrong_shape:
        problems.append('"criteriaFiles": must be an object of {"<field>": "<saved criteria path>"}')
    for area in areas:
        if not area.startswith(FIELD_AREA_PREFIX):
            continue
        field = fields_by_area.get(area)
        if field is None:
            problems.append(f"\"areas\": {area} names no field of \"fields\"")
            continue
        expected = get_criteria_path(field)
        where = f"\"criteriaFiles\": \"{field}\""
        path = files.get(field)
        if path != expected and has_wrong_shape:
            continue
        if path != expected:
            problems.append(f'"criteriaFiles": must hold {{"{field}": "{expected}"}}, the approved criteria the area '
                            "applies")
            continue
        if not (root / path).is_file():
            problems.append(f"{where}: {path} does not exist; save the approved criteria there first")
            continue
        header, _, file_problems = check_criteria((root / path).read_text(encoding="utf-8", errors="replace"))
        problems += [f"{where}: {path}: {problem}" for problem in file_problems]
        if header.get("Field") and header["Field"].casefold() != field.casefold():
            problems.append(f"{where}: {path} is for the field '{header['Field']}'")
    return problems


def describe_criteria(header, criteria):
    approved = f"approved {header['Approved']}" if header.get("Approved") else "not approved"
    count = f"{len(criteria)} criteri{'on' if len(criteria) == 1 else 'a'}"
    return f"{header.get('Field', '?')}, {approved}, {count}"


def run_criteria(arguments):
    """Checks one criteria file (a draft with --draft) or lists the project's saved criteria with their state."""
    if arguments.file:
        path = Path(arguments.file)
        if not path.is_file():
            raise ReviewError(f"{path} does not exist")
        header, criteria, problems = check_criteria(path.read_text(encoding="utf-8", errors="replace"),
                                                    arguments.draft)
        if problems:
            raise ReviewError(f"{path} is not valid criteria:\n" + "\n".join(problems))
        print(f"criteria ok: {describe_criteria(header, criteria)}")
        return
    root, root_kind = locate_root()
    criteria_root = get_criteria_root(root, root_kind)
    if criteria_root != root:
        print(f"saved criteria live in the main worktree: {criteria_root}")
    folder = criteria_root / CRITERIA_FOLDER
    paths = sorted(folder.glob("*.md")) if folder.is_dir() else []
    if not paths:
        print(f"no saved criteria in {CRITERIA_FOLDER}/")
        return
    for path in paths:
        # From another worktree the full path, so that "criteria <path>" opens the saved file.
        relative = f"{CRITERIA_FOLDER}/{path.name}" if criteria_root == root else str(path)
        if path.name in OTHER_CRITERIA_FILES:
            print(f"{OTHER_CRITERIA_FILES[path.name]}: {relative}")
            continue
        header, criteria, problems = check_criteria(path.read_text(encoding="utf-8", errors="replace"))
        line = f"{relative}: {describe_criteria(header, criteria)}"
        if problems:
            count = f"{len(problems)} problem{'s' if len(problems) != 1 else ''}"
            line += f"; {count}, shown by: criteria {relative}"
        print(line)
