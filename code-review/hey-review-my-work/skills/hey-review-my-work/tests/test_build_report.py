import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_FOLDER = Path(__file__).resolve().parent.parent
SCRIPT = SKILL_FOLDER / "build_report.py"
sys.path.insert(0, str(SKILL_FOLDER))
sys.dont_write_bytecode = True

import build_report  # noqa: E402
from review_tool.criteria import get_field_area_id, get_field_letters  # noqa: E402
from review_tool.patches import AREA_LETTERS  # noqa: E402
from review_tool.record import AREA_BY_ID, list_lens_areas  # noqa: E402

CODE_AREAS = list_lens_areas("code")


def make_finding(finding_id, severity="should-fix", **changes):
    finding = {
        "id": finding_id,
        "severity": severity,
        "title": f"Finding {finding_id}",
        "location": "src/app file.py:12-14",
        "problem": "Callers get a stale value.",
        "impact": "The page shows an old balance after a purchase.",
        "proof": {"method": "script", "command": "python3 probe.py", "output": "stale"},
        "solutions": [{"title": "Refresh first", "reason": "It reuses the existing refresh call.",
                       "verified": "Applied in worktree; probe prints fresh."}],
    }
    finding.update(changes)
    return finding


def make_structure():
    return {
        "needs": ["Sixty frames a second on a phone."],
        "asItIs": ["`src/app` holds one folder per system."],
        "fromScratch": ["One folder per system, with content by thing."],
        "options": {"changes": ["Add a prop", "Add a wall", "Add a room"], "rows": [
            {"name": "Now: by system", "costs": ["1 folder", "2 lists", "no home yet"]},
            {"name": "By feature", "costs": ["1 folder", "2 lists", "1 folder"]},
            {"name": "By asset type", "costs": ["4 folders", "3 folders", "5 folders"]},
        ]},
        "names": ["`Game/Game` repeats its name."],
        "verdicts": [
            {"part": "Systems", "verdict": "keep", "reason": "No circle is possible."},
            {"part": "Builders", "verdict": "change-now", "reason": "The compiler never reads them.",
             "firstStep": "Move the sound builder.", "files": 6},
            {"part": "Rooms", "verdict": "change-when", "when": "the second room comes",
             "reason": "A room has no home.", "firstStep": "Make the room folder.", "files": 2},
        ],
    }


def add_whole_review_parts(data):
    """Adds the structure overview and the results only a whole review records."""
    data["structure"] = make_structure()
    results = {"correctness": ["faultTracing"], "ux": ["realUse"], "simplicity": ["severalSolutions", "unneededParts"],
               "conventions": ["freshStart"], "tests": ["wholeSuite"]}
    for section, keys in results.items():
        data["sections"][section].setdefault("results", {}).update({key: ["Not checked: no time."] for key in keys})
    return data


def make_valid_review():
    sections = {
        section["id"]: {"checked": [f"{section['title']} checked."], "findings": []}
        for section in CODE_AREAS
    }
    for section in CODE_AREAS:
        if section["depth"]:
            sections[section["id"]]["depth"] = {"run": "review.py copies ran on every group."}
    sections["design"]["results"] = {
        "largeClasses": ["`Cart` has one job."], "misplacedMethods": ["None found in the changed files."],
        "circles": ["None."], "coupling": ["`Cart` has four users, and none reads its fields."],
    }
    sections["correctness"]["results"] = {"earlierMisses": ["Not checked: no earlier review covered these files."]}
    sections["security"] = {"applies": False, "reason": "No input, network or file handling changed."}
    sections["tests"].update(testCount=12, mutations=[
        {"group": "Session cache", "change": "src/app.py:3 returns early", "command": "make test",
         "result": "caught"},
    ])
    sections["correctness"]["findings"] = [make_finding("B1", "nit"), make_finding("B2", "blocker", status="fixed")]
    sections["design"]["findings"] = [make_finding("D1", "should-fix", origin="pre-existing",
                                                   proof={"method": "code", "command": "rg x", "output": "a:1"})]
    return {
        "title": "repo feature review </script><!--",
        "summary": "One fixed blocker.",
        "range": "origin/main...feature",
        "verdict": "ship",
        "causes": [],
        "sections": sections,
        "questions": ["Keep the old endpoint?"],
        "verification": [{"command": "make test", "result": "12 passed"}],
        "groups": [{"name": "Session cache", "files": ["src/app.py", "tests/test_app.py"],
                    "judged": {"correctness": ["src/app.py", "tests/test_app.py"], "naming": ["src/app.py"]}}],
        "areas": ["task", "correctness", "performance", "compatibility", "ux", "design", "simplicity", "conventions",
                  "tests", "comments", "naming"],
        "areasSkipped": {"security": "No input, network or file handling changed."},
        "profile": {"kinds": ["fix"], "emergency": False, "stage": "released", "field": "brownfield"},
    }


def render_page(data, state=None):
    """Returns the page of valid data as main writes it, with the work folder's state when given."""
    return build_report.build_page(data, state or {})[0]


GERMAN = {
    "language": "de",
    "labels": {
        "page": {
            "commands": "Ausgeführte Befehle",
            "mutations": "Mutationen: {count} gegen {tests} Tests, {caught} erkannt, {survived} überlebt, "
                         "{notRun} nicht ausgeführt",
            "caught": "erkannt",
            "notRun": "Nicht ausgeführt: {reason}",
            "fixNotChecked": "Nicht weiter geprüft: {reason}",
            "depthRun": "Ausgeführt: {text}",
            "next": "Weiter:",
            "nextFix": "Beheben: {command} all oder {command} {ids}",
            "nextQuestions": "Fragen: {count} offen, oben aufgeführt",
            "nothingOpen": "Nichts offen",
        },
        "sections": {"correctness": "Fehler und Versäumnisse"},
        "severities": {"should-fix": "Beheben"},
        "verdicts": {"fix-first": "Vor dem Merge beheben"},
    },
}


CODE_FILES = [
    {"path": "src/app.py", "class": "source", "lens": "code"},
    {"path": "src/cli.py", "class": "source", "lens": "code"},
    {"path": "tests/test_app.py", "class": "test", "lens": "code"},
]
README_FILE = {"path": "README.md", "class": "prose", "lens": "work"}


WORK_ONLY_AREAS = [area for area in list_lens_areas("work") if "code" not in area["lenses"]]


def add_work_parts(data):
    """Turns a code review into a mixed one: the task, an empty field list, the work areas in areas with their
    sections, Research adequacy left out."""
    data["task"] = "Sessions refresh their token, and the README says how."
    data["fields"] = []
    for area in WORK_ONLY_AREAS:
        if area["optional"]:
            data["sections"][area["id"]] = {"applies": False, "reason": "No research or decision record."}
        else:
            data["areas"].append(area["id"])
            data["sections"][area["id"]] = {"checked": [f"{area['title']} checked."], "findings": []}
    return data


def write_state(folder, files=CODE_FILES, **changes):
    (folder / "state.json").write_text(json.dumps({"files": files, **changes}))


TEST_MAP = {"files": [{"path": "src/app.py", "status": "referenced"}, {"path": "src/cli.py", "status": "unreferenced"}]}


def add_test_map(data):
    """Adds the confirmed test map for TEST_MAP: app.py tested and mutated, cli.py untested with finding Q1."""
    data["groups"] = [{"name": "Session cache", "files": ["src/app.py", "src/cli.py", "tests/test_app.py"]}]
    tests = data["sections"]["tests"]
    tests["testMap"] = [
        {"path": "src/app.py", "status": "tested", "tests": ["tests/test_app.py"]},
        {"path": "src/cli.py", "status": "untested", "tests": []},
    ]
    tests["criteria"] = [{"name": "Determinism", "result": "met: no sleep, clock or random in tests/test_app.py"}]
    tests["findings"] = [make_finding("Q1", "nit", location="src/cli.py:1", proof={
        "method": "code", "command": "review.py test-map", "output": "unreferenced src/cli.py"})]
    return data


INVALID_CASES = [
    ("empty groups", lambda data: data.update(groups=[]), "groups: must be a non-empty list"),
    ("group without files", lambda data: data["groups"][0].update(files=[]),
     "groups[0].files: must be a non-empty list of paths"),
    ("group without name", lambda data: data["groups"][0].pop("name"), "groups[0].name: missing text"),
    ("group not an object", lambda data: data.update(groups=["src/app.py"]), "groups[0].name: missing text"),
    ("judged not an object", lambda data: data["groups"][0].update(judged=["correctness"]),
     "groups[0].judged: must be an object of area id and the group files it judged"),
    ("judged unknown area", lambda data: data["groups"][0]["judged"].update(style=["src/app.py"]),
     "groups[0].judged.style: unknown area"),
    ("judged not a list", lambda data: data["groups"][0]["judged"].update(correctness="src/app.py"),
     "groups[0].judged.correctness: must be a list of paths"),
    ("judged outside group", lambda data: data["groups"][0]["judged"]["naming"].append("src/other.py"),
     "groups[0].judged.naming: paths not in the group (1):\n  src/other.py"),
    ("unknown area", lambda data: data["areas"].append("style"), "areas: unknown area 'style'"),
    ("required area skipped", lambda data: data["areasSkipped"].update(correctness="x"),
     "areasSkipped.correctness: only security, performance, compatibility, ux, tests may be skipped"),
    ("skipped without reason", lambda data: data["areasSkipped"].update(security=""),
     "areasSkipped.security: missing text"),
    ("skipped and listed", lambda data: data["areas"].append("security"), "areasSkipped.security: also listed"),
    ("skipped but applies", lambda data: data["sections"].update(security={"checked": ["x"], "findings": []}),
     "areasSkipped.security: sections.security must say applies false"),
    ("excluded not an object", lambda data: data.update(excluded=["docs/x.py"]), "excluded: must be an object"),
    ("bad language", lambda data: data.update(language="German"), "language: must be a language code"),
    ("labels not an object", lambda data: data.update(labels=["de"]), "labels: must be an object"),
    ("unknown label group", lambda data: data.update(labels={"buttons": {}}), "labels.buttons: unknown group"),
    ("label group not an object", lambda data: data.update(labels={"page": "Seite"}),
     "labels.page: must be an object"),
    ("unknown label key", lambda data: data.update(labels={"severities": {"major": "Schwer"}}),
     "labels.severities.major: unknown key"),
    ("empty label", lambda data: data.update(labels={"verdicts": {"ship": " "}}),
     "labels.verdicts.ship: missing text"),
    ("label drops placeholder", lambda data: data.update(labels={"page": {"nextFix": "Beheben: {command} alle"}}),
     "labels.page.nextFix: placeholders must be {command}, {ids}"),
    ("label adds placeholder", lambda data: data.update(labels={"page": {"show": "Zeige {count}"}}),
     "labels.page.show: placeholders must be none"),
    ("empty areas", lambda data: data.update(areas=[]), "areas: must be a non-empty list"),
    ("no test count", lambda data: data["sections"]["tests"].pop("testCount"), "sections.tests.testCount: give"),
    ("test count with no mutation run",
     lambda data: data["sections"]["tests"]["mutations"][0].update(result="Not run: no PHP on the machine."),
     "sections.tests.testCount: no mutation ran, so no test ran against one; give 0"),
    ("no mutations", lambda data: data["sections"]["tests"].pop("mutations"),
     "sections.tests.mutations: list the mutation runs"),
    ("group without mutation", lambda data: data["groups"].append({"name": "Login", "files": ["src/login.py"]}),
     "sections.tests.mutations: no mutation run for group 'Login'"),
    ("bad mutation result", lambda data: data["sections"]["tests"]["mutations"][0].update(result="ok"),
     "sections.tests.mutations[0].result: must be caught, survived"),
    ("mutation without command", lambda data: data["sections"]["tests"]["mutations"][0].pop("command"),
     "sections.tests.mutations[0].command: missing text"),
    ("survived without finding", lambda data: data["sections"]["tests"]["mutations"][0].update(result="survived"),
     "sections.tests.mutations: 1 survived, but no finding is proven by mutation"),
    ("skipped not an object", lambda data: data.update(areasSkipped=["security"]),
     "areasSkipped: must be an object"),
    ("missing title", lambda data: data.pop("title"), "title: missing text"),
    ("missing summary", lambda data: data.update(summary=" "), "summary: missing text"),
    ("missing range", lambda data: data.pop("range"), "range: missing text"),
    ("bad verdict", lambda data: data.update(verdict="maybe"), "verdict: must be one of"),
    ("no verification", lambda data: data.update(verification=[]), "verification: list the commands run"),
    ("verification without result", lambda data: data["verification"][0].pop("result"),
     "verification[0].result: missing text"),
    ("missing section", lambda data: data["sections"].pop("comments"), "sections.comments: missing"),
    ("unknown section", lambda data: data["sections"].update(style={"checked": ["x"]}),
     "sections.style: unknown section"),
    ("empty checked", lambda data: data["sections"]["task"].update(checked=[]), "sections.task.checked"),
    ("required section left out", lambda data: data["sections"].update(correctness={"applies": False, "reason": "x"}),
     "sections.correctness.applies: only security, performance, compatibility, ux, tests may be left out"),
    ("left out without reason", lambda data: data["sections"]["security"].pop("reason"),
     "sections.security.reason: missing text"),
    ("left out with findings", lambda data: data["sections"]["security"].update(findings=[make_finding("X1")]),
     "sections.security.findings: a section that does not apply"),
    ("id prefix", lambda data: data["sections"]["correctness"]["findings"][0].update(id="D7"),
     "must be B and a number in correctness"),
    ("duplicate id", lambda data: data["sections"]["correctness"]["findings"][1].update(id="B1"), "duplicate id B1"),
    ("bad severity", lambda data: data["sections"]["correctness"]["findings"][0].update(severity="major"),
     "severity: must be one of"),
    ("bad location", lambda data: data["sections"]["correctness"]["findings"][0].update(location="src/app.py"),
     "must be path:line or path:line-line"),
    ("bad also location", lambda data: data["sections"]["correctness"]["findings"][0].update(also=["src/b.py:x"]),
     "also[0]: 'src/b.py:x' must be path:line"),
    ("bad proof method", lambda data: data["sections"]["correctness"]["findings"][0]["proof"].update(method="hunch"),
     "proof.method: must be one of"),
    ("correctness proven by code",
     lambda data: data["sections"]["correctness"]["findings"][0]["proof"].update(method="code"),
     "findings[0].proof.method: a correctness finding needs a run proof, not code"),
    ("code without own exception", lambda data: data["sections"]["task"].update(findings=[make_finding(
        "T1", proof={"method": "code", "command": "rg x", "output": "a:1"})]),
     "findings[0].proof.method: a task finding needs a run proof, not code, "
     "except with proof.exception missing-requirement"),
    ("code with other section's exception", lambda data: data["sections"]["task"].update(findings=[make_finding(
        "T1", proof={"method": "code", "command": "rg x", "output": "a:1", "exception": "shown-text"})]),
     "findings[0].proof.exception: task takes only missing-requirement"),
    ("exception in group C", lambda data: data["sections"]["design"]["findings"][0]["proof"].update(
        exception="missing-requirement"),
     "sections.design.findings[0].proof.exception: design takes no exception"),
    ("unknown exception", lambda data: data["sections"]["task"].update(findings=[make_finding(
        "T1", proof={"method": "code", "command": "rg x", "output": "a:1", "exception": "obvious"})]),
     "findings[0].proof.exception: must be one of missing-requirement, shown-text, missing-release, persisted-rename"),
    ("exception without code", lambda data: data["sections"]["correctness"]["findings"][0]["proof"].update(
        exception="missing-requirement"),
     "sections.correctness.findings[0].proof.exception: only with method code"),
    ("missing release above should-fix", lambda data: data["sections"]["performance"].update(findings=[make_finding(
        "P1", "blocker",
        proof={"method": "code", "command": "rg x", "output": "a:1", "exception": "missing-release"})]),
     "sections.performance.findings[0].severity: at most should-fix with proof.exception missing-release"),
    ("persisted rename above should-fix", lambda data: data["sections"]["compatibility"].update(findings=[make_finding(
        "K1", "blocker", proof={"method": "code", "command": "rg x", "output": "a:1",
                                "exception": "persisted-rename"})]),
     "sections.compatibility.findings[0].severity: at most should-fix with proof.exception persisted-rename"),
    ("tests blocker", lambda data: data["sections"]["tests"].update(findings=[make_finding(
        "Q1", "blocker", proof={"method": "mutation", "command": "make test", "output": "12 passed"})]),
     "sections.tests.findings[0].severity: at most should-fix in tests"),
    ("comments blocker", lambda data: data["sections"]["comments"].update(findings=[make_finding(
        "C1", "blocker", proof={"method": "code", "command": "rg x", "output": "a:1"})]),
     "sections.comments.findings[0].severity: at most should-fix in comments"),
    ("naming blocker", lambda data: data["sections"]["naming"].update(findings=[make_finding(
        "N1", "blocker", proof={"method": "code", "command": "rg x", "output": "a:1"})]),
     "sections.naming.findings[0].severity: at most should-fix in naming"),
    ("no profile", lambda data: data.pop("profile"),
     "profile: record the review profile once areas are recorded"),
    ("profile not an object", lambda data: data.update(profile="fix"),
     "profile: must be an object of kinds, emergency, stage and field"),
    ("empty profile kinds", lambda data: data["profile"].update(kinds=[]),
     "profile.kinds: must be a non-empty list of feature, fix, refactor, dependency, configuration"),
    ("unknown profile kind", lambda data: data["profile"].update(kinds=["fix", "hotfix"]),
     "profile.kinds: must be a non-empty list of feature, fix, refactor, dependency, configuration"),
    ("emergency without fix", lambda data: data["profile"].update(kinds=["feature"], emergency=True),
     "profile.emergency: only with kind fix"),
    ("emergency not a boolean", lambda data: data["profile"].update(emergency="yes"),
     "profile.emergency: must be true or false"),
    ("bad stage", lambda data: data["profile"].update(stage="live"), "profile.stage: must be released or unreleased"),
    ("bad field", lambda data: data["profile"].update(field="mixed"),
     "profile.field: must be brownfield or greenfield"),
    ("greenfield paths in greenfield", lambda data: data["profile"].update(field="greenfield",
                                                                         greenfieldPaths=["src/new/"]),
     "profile.greenfieldPaths: only with field brownfield"),
    ("greenfield paths not a list", lambda data: data["profile"].update(greenfieldPaths="src/new/"),
     "profile.greenfieldPaths: must be a list of paths"),
    ("no design results", lambda data: data["sections"]["design"].pop("results"),
     "sections.design.results: record largeClasses, misplacedMethods, circles, coupling"),
    ("design results without circles", lambda data: data["sections"]["design"]["results"].pop("circles"),
     "sections.design.results.circles: must be a non-empty list of texts"),
    ("no result for earlier misses", lambda data: data["sections"]["correctness"].pop("results"),
     "sections.correctness.results: record earlierMisses"),
    ("unknown result", lambda data: data["sections"]["design"]["results"].update(smells=["None."]),
     "sections.design.results.smells: unknown result; known: largeClasses, misplacedMethods, circles, coupling"),
    ("result in a section that records none", lambda data: data["sections"]["naming"].update(results={"a": ["b"]}),
     "sections.naming.results: not in this section"),
    ("overview without its results", lambda data: data.update(structure=make_structure()),
     "sections.simplicity.results: record severalSolutions, unneededParts"),
    ("no causes for several findings", lambda data: data.pop("causes"),
     "causes: list the causes several findings share, or [] when there is none"),
    ("cause of one finding", lambda data: data.update(causes=[
        {"cause": "No shared check.", "prevention": "Add one.", "findings": ["B1"]}]),
     "causes[0].findings: name 2 or more findings by their ids"),
    ("cause that names one finding twice", lambda data: data.update(causes=[
        {"cause": "No shared check.", "prevention": "Add one.", "findings": ["B1", "B1"]}]),
     "causes[0].findings: name 2 or more findings by their ids"),
    ("cause with a finding instead of its id", lambda data: data.update(causes=[
        {"cause": "No shared check.", "prevention": "Add one.", "findings": [{"id": "B1"}, "D1"]}]),
     "causes[0].findings: name 2 or more findings by their ids"),
    ("cause of an unknown finding", lambda data: data.update(causes=[
        {"cause": "No shared check.", "prevention": "Add one.", "findings": ["B1", "B9"]}]),
     "causes[0].findings: no finding B9"),
    ("cause without its prevention", lambda data: data.update(causes=[
        {"cause": "No shared check.", "findings": ["B1", "D1"]}]),
     "causes[0].prevention: missing text"),
    ("planned structure missing", lambda data: data.update(overview=True),
     "structure: the triage planned the overview; add it, or applies false with the reason"),
    ("structure not an object", lambda data: data.update(structure="fine"), "structure: must be an object"),
    ("structure left out without reason", lambda data: data.update(structure={"applies": False}),
     "structure.reason: missing text"),
    ("structure without a from-scratch design", lambda data: data.update(structure={**make_structure(),
                                                                                    "fromScratch": []}),
     "structure.fromScratch: must be a non-empty list of texts"),
    ("structure with two changes", lambda data: data.update(structure={**make_structure(), "options": {
        **make_structure()["options"], "changes": ["Add a prop", "Add a wall"]}}),
     "structure.options.changes: name 3 likely changes"),
    ("structure with one alternative", lambda data: data.update(structure={**make_structure(), "options": {
        **make_structure()["options"], "rows": make_structure()["options"]["rows"][:2]}}),
     "structure.options.rows: compare the present structure with 2 or more others"),
    ("structure option without a cost", lambda data: data.update(structure={**make_structure(), "options": {
        **make_structure()["options"],
        "rows": [*make_structure()["options"]["rows"], {"name": "Flat", "costs": ["1", "2", " "]}]}}),
     "structure.options.rows[3].costs: say what each of the 3 changes touches"),
    ("structure option with a long cost", lambda data: data.update(structure={**make_structure(), "options": {
        **make_structure()["options"],
        "rows": [*make_structure()["options"]["rows"], {"name": "Flat", "costs": ["1", "2", "word " * 26]}]}}),
     "structure.options.rows[3].costs[2]: sentence of 26 words, at most 25: 'word word word word word word ...'"),
    ("structure verdict on a long part", lambda data: data.update(structure={**make_structure(), "verdicts": [
        {"part": "word " * 26, "verdict": "keep", "reason": "It works."}]}),
     "structure.verdicts[0].part: sentence of 26 words, at most 25: 'word word word word word word ...'"),
    ("structure without verdicts", lambda data: data.update(structure={**make_structure(), "verdicts": []}),
     "structure.verdicts: give each part its verdict"),
    ("unknown structure verdict", lambda data: data.update(structure={**make_structure(), "verdicts": [
        {"part": "Systems", "verdict": "good", "reason": "It works."}]}),
     "structure.verdicts[0].verdict: must be one of keep, change-now, change-when, trade-off"),
    ("structure change without file count", lambda data: data.update(structure={**make_structure(), "verdicts": [
        {"part": "Builders", "verdict": "change-now", "reason": "Unseen.", "firstStep": "Move one.", "files": 0}]}),
     "structure.verdicts[0].files: count the files to move or edit"),
    ("structure change without its event", lambda data: data.update(structure={**make_structure(), "verdicts": [
        {"part": "Rooms", "verdict": "change-when", "reason": "No home.", "firstStep": "Make one.", "files": 1}]}),
     "structure.verdicts[0].when: missing text"),
    ("no depth", lambda data: data["sections"]["design"].pop("depth"),
     "sections.design.depth: record what ran in run and what was only read in read"),
    ("depth without run", lambda data: data["sections"]["design"].update(depth={"read": "Only read."}),
     "sections.design.depth.run: missing text"),
    ("depth with empty read", lambda data: data["sections"]["design"]["depth"].update(read=" "),
     "sections.design.depth.read: missing text"),
    ("depth not an object", lambda data: data["sections"]["design"].update(depth="all ran"),
     "sections.design.depth: must be an object of run and read"),
    ("depth in naming", lambda data: data["sections"]["naming"].update(depth={"run": "new-names ran."}),
     "sections.naming.depth: only correctness, security, performance, compatibility, ux, design, simplicity, "
     "conventions record depth"),
    ("skipped without skip", lambda data: data["sections"]["correctness"]["findings"][0].update(status="skipped"),
     "sections.correctness.findings[0].skip: give kind and reason for a skipped finding"),
    ("skip on open finding", lambda data: data["sections"]["correctness"]["findings"][0].update(
        skip={"kind": "declined", "reason": "Later."}),
     "sections.correctness.findings[0].skip: only for a skipped finding"),
    ("bad skip kind", lambda data: data["sections"]["correctness"]["findings"][0].update(
        status="skipped", skip={"kind": "later", "reason": "Later."}),
     "sections.correctness.findings[0].skip.kind: must be wrong or declined"),
    ("skip without reason", lambda data: data["sections"]["correctness"]["findings"][0].update(
        status="skipped", skip={"kind": "wrong"}),
     "sections.correctness.findings[0].skip.reason: missing text"),
    ("bad group risk", lambda data: data["groups"][0].update(risk="medium"), "groups[0].risk: must be high or absent"),
    ("high risk without second pass", lambda data: data["groups"][0].update(risk="high"),
     "groups[0].secondPass: required for a high-risk group; write 'Ran: ...' or 'Not run: <reason>'"),
    ("second pass without prefix", lambda data: data["groups"][0].update(risk="high", secondPass="done"),
     "groups[0].secondPass: required for a high-risk group; write 'Ran: ...' or 'Not run: <reason>'"),
    ("second pass without high risk", lambda data: data["groups"][0].update(secondPass="Ran: make test."),
     "groups[0].secondPass: only for a high-risk group"),
    ("empty proof output", lambda data: data["sections"]["correctness"]["findings"][0]["proof"].update(output=""),
     "proof.output: missing text"),
    ("empty proof command", lambda data: data["sections"]["correctness"]["findings"][0]["proof"].pop("command"),
     "proof.command: missing text"),
    ("no solutions", lambda data: data["sections"]["correctness"]["findings"][0].update(solutions=[]),
     "solutions: at least one solution required"),
    ("solution without title", lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].pop("title"),
     "solutions[0].title: missing text"),
    ("solution without verified",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].pop("verified"),
     "solutions[0].verified: missing text"),
    ("not run without reason",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(verified="Not run"),
     "write 'Not run: <reason>'"),
    ("patch without fix check",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(patch="fixes/B1.patch"),
     "solutions[0].fixCheck: a solution with a patch says which cases next to the reported one were tried"),
    ("empty fix check",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(fixCheck=" "),
     "solutions[0].fixCheck: missing text"),
    ("fix check not run without reason",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(fixCheck="Not run:"),
     "solutions[0].fixCheck: write 'Not run: <reason>'"),
    ("missing patch file",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(patch="fixes/B1.patch"),
     "no file fixes/B1.patch"),
    ("absolute patch path",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(patch="/etc/hostname"),
     "solutions[0].patch: give a path inside fixes/, relative to the review data"),
    ("patch path leaving fixes",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(patch="fixes/../review.json"),
     "solutions[0].patch: give a path inside fixes/, relative to the review data"),
    ("bad origin", lambda data: data["sections"]["correctness"]["findings"][0].update(origin="old"),
     "origin: must be one of"),
    ("bad status", lambda data: data["sections"]["correctness"]["findings"][0].update(status="done"),
     "status: must be one of"),
    ("ship with open blocker", lambda data: data["sections"]["correctness"]["findings"][1].update(status="open"),
     "verdict: ship with open blocker or should-fix findings B2"),
    ("finding not an object", lambda data: data["sections"]["task"].update(findings=["T1"]),
     "findings[0]: must be an object"),
    ("finding without impact", lambda data: data["sections"]["correctness"]["findings"][0].pop("impact"),
     "findings[0].impact: missing text"),
    ("long checked item",
     lambda data: data["sections"]["task"].update(checked=["Short item.", " ".join(["word"] * 26)]),
     "sections.task.checked[1]: sentence of 26 words, at most 25"),
    ("impact opens with a basis label",
     lambda data: data["sections"]["correctness"]["findings"][0].update(
         impact="Counted consistency (3 of 4 files): the page shows an old balance."),
     "findings[0].impact: opens with the label 'Counted consistency (...)'"),
    ("long finding title",
     lambda data: data["sections"]["correctness"]["findings"][0].update(title=" ".join(["word"] * 13)),
     "findings[0].title: 13 words, at most 12"),
    ("long problem sentence",
     lambda data: data["sections"]["correctness"]["findings"][0].update(
         problem="Short one. " + " ".join(["word"] * 26) + "."),
     "findings[0].problem: sentence of 26 words, at most 25: 'word word word word word word ...'"),
    ("long impact clause", lambda data: data["sections"]["correctness"]["findings"][0].update(
        impact=" ".join(["word"] * 10) + "; " + " ".join(["word"] * 26)),
     "findings[0].impact: sentence of 26 words"),
    ("solution without reason",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].pop("reason"),
     "solutions[0].reason: missing text"),
    ("solution with old detail",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(detail="Why."),
     "solutions[0].detail: replaced by reason"),
    ("long solution title",
     lambda data: data["sections"]["correctness"]["findings"][0]["solutions"][0].update(title=" ".join(["fix"] * 13)),
     "solutions[0].title: 13 words, at most 12"),
    ("summary of three sentences", lambda data: data.update(summary="One. Two. Three."),
     "summary: 3 sentences, at most 2"),
    ("long question sentence", lambda data: data.update(questions=[" ".join(["ask"] * 26) + "?"]),
     "questions[0]: sentence of 26 words"),
]


class ValidateTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_valid_review_has_no_problems(self):
        self.assertEqual(build_report.validate(make_valid_review(), self.folder), [])

    def test_review_with_the_structure_overview_has_no_problems(self):
        self.assertEqual([], build_report.validate(add_whole_review_parts(make_valid_review()), self.folder))

    def test_whole_review_needs_the_results_only_it_records(self):
        write_state(self.folder, mode="whole", test_map=TEST_MAP)
        data = add_whole_review_parts(add_test_map(make_valid_review()))
        data["sections"]["design"]["findings"] = []
        data["sections"]["conventions"].pop("results")
        data["sections"]["correctness"]["results"].pop("faultTracing")

        self.assertEqual(build_report.validate(data, self.folder), [
            "sections.correctness.results.faultTracing: must be a non-empty list of texts",
            "sections.conventions.results: record freshStart",
        ])

    def test_whole_review_needs_the_structure_overview_or_a_reason(self):
        data = make_valid_review()
        context = {"mode": "whole", "lenses": ["code"], "upgraded": False}
        missing = "structure: a whole review of code holds the overview, or applies false with the reason"
        cases = {"missing": (None, [missing]), "left out": ({"applies": False, "reason": "One script."}, []),
                 "present": (make_structure(), [])}
        for name, (structure, expected) in cases.items():
            with self.subTest(name):
                problems = []
                build_report.check_structure(problems, {**data, "structure": structure}, context)
                self.assertEqual(expected, problems)

    def test_triage_fields_are_optional(self):
        data = make_valid_review()
        for key in ("groups", "areas", "areasSkipped"):
            data.pop(key)
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_each_rule_rejects_its_invalid_sample(self):
        for name, change, expected in INVALID_CASES:
            with self.subTest(name):
                data = make_valid_review()
                change(data)
                problems = build_report.validate(data, self.folder)
                self.assertTrue(any(expected in problem for problem in problems), problems)

    def test_impact_with_basis_after_the_effect_is_accepted(self):
        data = make_valid_review()
        finding = data["sections"]["correctness"]["findings"][0]
        finding["impact"] = "Tasks (all of them) show an old balance. The task asks for the current balance."
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_word_limits_count_at_whitespace_and_split_only_at_sentence_ends(self):
        data = make_valid_review()
        finding = data["sections"]["correctness"]["findings"][0]
        finding["title"] = " ".join(["word"] * 12)
        finding["problem"] = "`review.py:77` and `a.b.c` stay in one sentence " + " ".join(["word"] * 16) + "."
        finding["impact"] = "Eine Aufzählung ohne Leerzeichen bleibt ungeprüft: " + "語" * 200
        data["summary"] = "First sentence. Second sentence ends without a stop"
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_existing_patch_and_not_run_reasons_pass(self):
        data = make_valid_review()
        (self.folder / "fixes").mkdir()
        (self.folder / "fixes" / "B1.patch").write_text("diff\n")
        solution = data["sections"]["correctness"]["findings"][0]["solutions"][0]
        solution.update(patch="fixes/B1.patch", verified="Not run: needs the device build.",
                        fixCheck="Not run: needs the device build.")
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_pre_existing_should_fix_allows_ship(self):
        data = make_valid_review()
        self.assertEqual(data["sections"]["design"]["findings"][0]["origin"], "pre-existing")
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_work_folder_state_requires_every_file_with_a_lens_read(self):
        write_state(self.folder, files=[*CODE_FILES, README_FILE], test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["groups"][0]["files"].remove("src/cli.py")
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, ["triage: code files in no group and not excluded (1):\n  src/cli.py",
                                    "triage: other work files in no group and not excluded (1):\n  README.md"])
        data["excluded"] = {"src/cli.py": "entry point stub, no logic", "README.md": "unchanged wording"}
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_mutation_rules_follow_tests_section_and_source_groups(self):
        data = make_valid_review()
        data["sections"]["tests"] = {"applies": False, "reason": "No tested behaviour changed."}
        data["areasSkipped"]["tests"] = "No tested behaviour changed."
        data["areas"].remove("tests")
        self.assertEqual(build_report.validate(data, self.folder), [])

        data = make_valid_review()
        mutation = data["sections"]["tests"]["mutations"][0]
        mutation["result"] = "Not run: needs the device build."
        data["sections"]["tests"]["testCount"] = 0
        self.assertEqual(build_report.validate(data, self.folder), [])
        mutation["result"] = "survived"
        data["sections"]["tests"]["testCount"] = 12
        finding = make_finding("Q1", "nit", proof={"method": "mutation", "command": "make test", "output": "12 passed"})
        data["sections"]["tests"]["findings"] = [finding]
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_work_folder_without_test_map_asks_for_test_map(self):
        write_state(self.folder)
        data = make_valid_review()
        data["excluded"] = {"src/cli.py": "entry point stub, no logic"}
        self.assertEqual(build_report.validate(data, self.folder),
                         ["sections.tests: run review.py test-map before the report"])

    def test_test_map_replaces_group_mutation_rule(self):
        write_state(self.folder, test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["groups"].append({"name": "Command line", "files": ["src/cli.py"]})
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_test_map_rules(self):
        write_state(self.folder, test_map=TEST_MAP)
        tests_of = lambda data: data["sections"]["tests"]  # noqa: E731
        cases = [
            ("mapped file missing", lambda data: tests_of(data)["testMap"].pop(1),
             "sections.tests.testMap: mapped source files missing (1):\n  src/cli.py"),
            ("tested file not mutated", lambda data: tests_of(data)["mutations"][0].update(change="src/x.py:3 y"),
             "sections.tests.mutations: tested files without a mutation run (1):\n  src/app.py"),
            ("untested file without finding", lambda data: tests_of(data)["findings"][0].update(location="a.py:1"),
             "sections.tests.findings: untested files without a finding (1):\n  src/cli.py"),
            ("unknown status", lambda data: tests_of(data)["testMap"][0].update(status="covered"),
             "sections.tests.testMap[0].status: must be tested, untested, no-test-kind"),
            ("tested without tests", lambda data: tests_of(data)["testMap"][0].update(tests=[]),
             "sections.tests.testMap[0].tests: name the tests that run src/app.py"),
            ("no criteria", lambda data: tests_of(data).pop("criteria"),
             "sections.tests.criteria: list each test standard with its result"),
            ("empty criteria", lambda data: tests_of(data).update(criteria=[]),
             "sections.tests.criteria: list each test standard with its result"),
            ("criterion without result", lambda data: tests_of(data)["criteria"][0].pop("result"),
             "sections.tests.criteria[0].result: missing text"),
        ]
        for name, change, expected in cases:
            with self.subTest(name):
                data = add_test_map(make_valid_review())
                change(data)
                self.assertEqual(build_report.validate(data, self.folder), [expected])

    def test_untested_file_named_in_also_counts_as_reported(self):
        write_state(self.folder, test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["sections"]["tests"]["findings"][0].update(location="src/other.py:4", also=["src/cli.py:1-9"])
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_non_object_data_is_rejected(self):
        self.assertEqual(build_report.validate([1, 2]), ["review data must be a JSON object"])

    def test_section_letters_follow_group_order(self):
        self.assertEqual(AREA_LETTERS, "TABREXPKFUDSVLQCN")
        self.assertEqual("".join(section["letter"] for section in CODE_AREAS), "TBXPKUDSVQCN")

    def test_code_proof_passes_with_section_exception_at_its_severity_cap(self):
        cases = [
            ("task", "T1", "blocker", "missing-requirement"),
            ("ux", "U1", "blocker", "shown-text"),
            ("performance", "P1", "should-fix", "missing-release"),
            ("compatibility", "K1", "should-fix", "persisted-rename"),
        ]
        for section_id, finding_id, severity, exception in cases:
            with self.subTest(section_id):
                data = make_valid_review()
                data["verdict"] = "fix-first"
                proof = {"method": "code", "command": "rg x", "output": "a:1", "exception": exception}
                data["sections"][section_id]["findings"] = [make_finding(finding_id, severity, proof=proof)]
                self.assertEqual(build_report.validate(data, self.folder), [])

    def test_test_pass_with_no_mutation_run_passes_with_test_count_zero(self):
        data = make_valid_review()
        data["sections"]["tests"]["mutations"][0]["result"] = "Not run: no PHP on the machine."
        data["sections"]["tests"]["testCount"] = 0
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_empty_greenfield_paths_pass_in_any_field(self):
        for field in ("brownfield", "greenfield"):
            with self.subTest(field):
                data = make_valid_review()
                data["profile"].update(field=field, greenfieldPaths=[])
                self.assertEqual(build_report.validate(data, self.folder), [])

    def test_optional_profile_and_group_fields_pass(self):
        data = make_valid_review()
        data["profile"].update(kinds=["fix", "refactor"], emergency=True, stage="unreleased",
                               greenfieldPaths=["src/new/"])
        data["groups"][0].update(risk="high", secondPass="Not run: no second reviewer this week.")
        data["sections"]["security"] = {"checked": ["Token store."], "findings": [],
                                        "depth": {"run": "Exploit script ran.", "read": "Key rotation only read."}}
        data["areasSkipped"].pop("security")
        data["areas"].append("security")
        data["sections"]["correctness"]["depth"] = {"run": "Race probe ran 200 times."}
        data["sections"]["correctness"]["findings"][0].update(
            status="skipped", skip={"kind": "wrong", "reason": "The cache is per request."})
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_emergency_fix_leaves_group_c_findings_to_follow_up_review(self):
        data = make_valid_review()
        data["profile"]["emergency"] = True
        data["sections"]["design"]["findings"][0]["origin"] = "change"
        self.assertEqual(build_report.validate(data, self.folder), [])
        self.assertEqual(build_report.get_follow_up(data, CODE_AREAS), [{"id": "D1", "title": "Finding D1"}])

        data["profile"]["emergency"] = False
        self.assertEqual(build_report.validate(data, self.folder),
                         ["verdict: ship with open blocker or should-fix findings D1"])
        self.assertEqual(build_report.get_follow_up(data, CODE_AREAS), [])

    def test_emergency_fix_still_blocks_ship_on_group_a_finding(self):
        data = make_valid_review()
        data["profile"]["emergency"] = True
        data["sections"]["correctness"]["findings"][0]["severity"] = "should-fix"
        self.assertEqual(build_report.validate(data, self.folder),
                         ["verdict: ship with open blocker or should-fix findings B1"])

    def test_pre_existing_origin_is_refused_in_whole_review(self):
        write_state(self.folder, mode="whole", test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        add_whole_review_parts(data)
        self.assertEqual(build_report.validate(data, self.folder),
                         ["sections.design.findings[0].origin: a whole review has no pre-existing findings"])
        write_state(self.folder, mode="diff", test_map=TEST_MAP)
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_old_area_ids_are_refused_with_upgrade_hint(self):
        hint = "recorded with old area ids; run `review.py status` to upgrade"
        cases = [
            ("section", lambda data: data["sections"].update(bugs=data["sections"].pop("correctness"))),
            ("area", lambda data: data["areas"].append("integration")),
            ("judged", lambda data: data["groups"][0]["judged"].update(bugs=["src/app.py"])),
            ("skipped area", lambda data: data["areasSkipped"].update(integration="x")),
            ("label", lambda data: data.update(labels={"sections": {"bugs": "Fehler"}})),
            ("finding id", lambda data: data["sections"]["conventions"].update(findings=[make_finding("I1")])),
        ]
        for name, change in cases:
            with self.subTest(name):
                data = make_valid_review()
                change(data)
                self.assertEqual(build_report.validate(data, self.folder), [hint])

    def test_upgraded_review_needs_no_profile_depth_or_skip(self):
        data = make_valid_review()
        data["upgradedTriage"] = True
        data.pop("profile")
        data["sections"]["design"].pop("depth")
        data["sections"]["design"].pop("results")
        data["sections"]["correctness"]["findings"][0]["status"] = "skipped"
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_upgraded_triage_must_be_true(self):
        data = make_valid_review()
        data["upgradedTriage"] = "yes"
        self.assertEqual(build_report.validate(data, self.folder), ["upgradedTriage: must be true or absent"])


class AreaFilesTest(unittest.TestCase):
    AREAS = SKILL_FOLDER / "areas"
    LAYOUT = ["Owns", "Applies", "Model", "Scan", "Results", "Leads", "Proof", "Severity", "Per profile", "Stated limits", "Work"]

    def read_area(self, name):
        path = self.AREAS / f"{name}.md"
        self.assertTrue(path.is_file(), f"area file missing: {path}")
        return path.read_text(encoding="utf-8")

    def test_every_section_has_area_file_titled_with_its_id_and_letter(self):
        for section in CODE_AREAS:
            with self.subTest(section=section["id"]):
                first_line = self.read_area(section["id"]).splitlines()[0]
                self.assertEqual(first_line, f"# {section['title']} (`{section['id']}`, {section['letter']})")

    def test_area_file_headings_follow_layout_order_with_owns_scan_and_leads(self):
        names = [section["id"] for section in CODE_AREAS] + ["concurrency"]
        for name in names:
            with self.subTest(area=name):
                headings = re.findall(r"^## (.+)$", self.read_area(name), re.MULTILINE)
                self.assertEqual(headings, [heading for heading in self.LAYOUT if heading in headings])
                self.assertLessEqual({"Owns", "Scan", "Leads"}, set(headings))


class CommandTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="report test ")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.data_path = self.folder / "review.json"

    def run_script(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True)

    def test_malformed_json_names_line_and_column(self):
        self.data_path.write_text('{\n  "title": "x",\n  "summary" "y"\n}\n')
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("review.json:3:13: Expecting ':' delimiter", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_broken_input_files_are_rejected_without_traceback(self):
        valid = json.dumps(make_valid_review())
        cases = [
            ("missing review data", {}, f"{self.data_path}: no such file"),
            ("review data not UTF-8", {"review.json": b'{"title": "caf\xe9"}'}, f"{self.data_path}: not UTF-8"),
            ("JSON null", {"review.json": b"null"}, "review data must be a JSON object"),
            ("damaged state", {"review.json": valid.encode(), "state.json": b'{"files": ['},
             f"state.json in {self.folder} is damaged"),
        ]
        for name, files, message in cases:
            with self.subTest(case=name):
                for leftover in self.folder.iterdir():
                    leftover.unlink()
                for file_name, content in files.items():
                    (self.folder / file_name).write_bytes(content)

                result = self.run_script("--check", str(self.data_path))

                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_check_validates_without_writing(self):
        self.data_path.write_text(json.dumps(make_valid_review()))
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "review data valid"))
        self.assertEqual(list(self.folder.iterdir()), [self.data_path])

    def test_invalid_data_exits_with_problems(self):
        data = make_valid_review()
        data.pop("summary")
        self.data_path.write_text(json.dumps(data))
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("summary: missing text", result.stderr)

    def test_page_sorts_findings_and_injects_schema(self):
        self.data_path.write_text(json.dumps(make_valid_review()))
        page_path = self.folder / "report.html"
        result = self.run_script(str(self.data_path), str(page_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        page = page_path.read_text()
        self.assertNotIn("{{", page)
        self.assertEqual(page.count("</script>"), 2)
        embedded = re.search(r'id="review-data">(.*?)</script>', page, re.DOTALL).group(1)
        data = json.loads(embedded)
        self.assertEqual([finding["id"] for finding in data["sections"]["correctness"]["findings"]], ["B2", "B1"])
        schema = json.loads(re.search(r"const SCHEMA = (.*?);\n", page).group(1))
        self.assertEqual([section["letter"] for section in schema["sections"]], list("TBXPKUDSVQCN"))

    def test_page_embeds_coverage_from_work_folder(self):
        write_state(self.folder, test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["groups"][0]["files"].remove("src/cli.py")
        data["excluded"] = {"src/cli.py": "entry point stub, no logic"}
        self.data_path.write_text(json.dumps(data))
        page_path = self.folder / "report.html"
        result = self.run_script(str(self.data_path), str(page_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        embedded = re.search(r'id="review-data">(.*?)</script>', page_path.read_text(), re.DOTALL).group(1)
        self.assertEqual(json.loads(embedded)["coverage"],
                         {"read": 2, "total": 3, "parts": "code 2 of 3",
                          "excluded": {"src/cli.py": "entry point stub, no logic"}})

    def test_page_embeds_files_judged_per_area(self):
        data = make_valid_review()
        data["groups"].append({"name": "Login", "files": ["src/login.py"], "judged": {"correctness": ["src/login.py"]}})
        data["sections"]["tests"]["mutations"].append(
            {"group": "Login", "change": "src/login.py:2 returns early", "command": "make test", "result": "caught"})
        self.data_path.write_text(json.dumps(data))
        page_path = self.folder / "report.html"

        result = self.run_script(str(self.data_path), str(page_path))

        self.assertEqual(result.returncode, 0, result.stderr)
        embedded = re.search(r'id="review-data">(.*?)</script>', page_path.read_text(), re.DOTALL).group(1)
        self.assertEqual(json.loads(embedded)["areaCoverage"], [
            {"area": "task", "judged": 0, "total": 3},
            {"area": "correctness", "judged": 3, "total": 3},
            {"area": "performance", "judged": 0, "total": 3},
            {"area": "compatibility", "judged": 0, "total": 3},
            {"area": "ux", "judged": 0, "total": 3},
            {"area": "design", "judged": 0, "total": 3},
            {"area": "simplicity", "judged": 0, "total": 3},
            {"area": "conventions", "judged": 0, "total": 3},
            {"area": "comments", "judged": 0, "total": 3},
            {"area": "naming", "judged": 1, "total": 3},
        ])

    def test_page_counts_files_judged_per_area_over_the_files_of_its_lenses(self):
        write_state(self.folder, files=[*CODE_FILES, README_FILE], test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["groups"][0]["judged"] = {"correctness": ["src/app.py", "src/cli.py", "tests/test_app.py"]}
        data["groups"].append({"name": "Docs", "files": ["README.md"], "judged": {"task": ["README.md"]}})
        add_work_parts(data)
        self.data_path.write_text(json.dumps(data))
        page_path = self.folder / "report.html"

        result = self.run_script(str(self.data_path), str(page_path))

        self.assertEqual(result.returncode, 0, result.stderr)
        embedded = re.search(r'id="review-data">(.*?)</script>', page_path.read_text(), re.DOTALL).group(1)
        coverage = {entry["area"]: entry for entry in json.loads(embedded)["areaCoverage"]}
        self.assertEqual([coverage["task"], coverage["correctness"]], [
            {"area": "task", "judged": 1, "total": 4},
            {"area": "correctness", "judged": 3, "total": 3},
        ])

    def test_page_is_full_document(self):
        page = render_page(make_valid_review())
        self.assertTrue(page.startswith("<!DOCTYPE html>\n<html lang=\"en\">"), page[:80])
        head = page[:page.index("</head>")]
        self.assertIn('<meta charset="utf-8">', head)
        self.assertIn('content="width=device-width', head)
        self.assertTrue(page.rstrip().endswith("</body>\n</html>"), page[-80:])

    def test_page_lists_open_findings_and_next_line(self):
        data = make_valid_review()
        data["sections"]["correctness"]["findings"][1]["status"] = "open"
        page = render_page(data)
        embedded = json.loads(re.search(r'id="review-data">(.*?)</script>', page, re.DOTALL).group(1))
        self.assertEqual(embedded["openFindings"]["correctness"], {
            "blocker": [{"id": "B2", "title": "Finding B2"}], "should-fix": [],
            "nit": [{"id": "B1", "title": "Finding B1"}],
        })
        self.assertEqual(embedded["openFindings"]["security"], {"blocker": [], "should-fix": [], "nit": []})
        self.assertEqual(embedded["next"], "Fix: /hey-review-my-work-fix all or /hey-review-my-work-fix B2 B1 D1; "
                                           "Questions: 1 open, listed above")

    def test_next_line_without_open_findings(self):
        data = build_report.sort_findings(make_valid_review())
        for content in data["sections"].values():
            for finding in content.get("findings", []):
                finding["status"] = "fixed"
        open_findings = build_report.get_open_findings(data, CODE_AREAS)
        self.assertEqual(build_report.get_next_line(open_findings, data["questions"], []),
                         "Questions: 1 open, listed above")
        self.assertEqual(build_report.get_next_line(open_findings, [], []), "Nothing open")

    def test_german_labels_set_language_schema_and_next_line(self):
        data = {**make_valid_review(), **copy.deepcopy(GERMAN)}
        data["sections"]["correctness"]["findings"][1]["status"] = "open"
        data["verdict"] = "fix-first"
        self.assertEqual(build_report.validate(data), [])
        page = render_page(data)
        self.assertTrue(page.startswith('<!DOCTYPE html>\n<html lang="de">'), page[:80])
        schema = json.loads(re.search(r"const SCHEMA = (.*?);\n", page).group(1))
        self.assertEqual(schema["sections"][1]["title"], "Fehler und Versäumnisse")
        self.assertEqual(schema["sections"][0]["title"], "Task fit")
        self.assertEqual(schema["severities"], {"blocker": "Blocker", "should-fix": "Beheben", "nit": "Minor"})
        self.assertEqual(schema["page"]["commands"], "Ausgeführte Befehle")
        self.assertEqual(schema["page"]["problem"], "Problem")
        embedded = json.loads(re.search(r'id="review-data">(.*?)</script>', page, re.DOTALL).group(1))
        self.assertEqual(embedded["next"], "Beheben: /hey-review-my-work-fix all oder /hey-review-my-work-fix B2 B1 D1; "
                                           "Fragen: 1 offen, oben aufgeführt")

    def test_labels_option_prints_every_default(self):
        result = self.run_script("--labels")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), build_report.DEFAULT_LABELS)
        self.assertEqual(set(build_report.DEFAULT_LABELS["sections"]), set(AREA_BY_ID))

    def test_sorting_keeps_input_file_order(self):
        original = make_valid_review()
        sorted_copy = build_report.sort_findings(copy.deepcopy(original))
        self.assertEqual([finding["id"] for finding in original["sections"]["correctness"]["findings"]], ["B1", "B2"])
        sorted_ids = [finding["id"] for finding in sorted_copy["sections"]["correctness"]["findings"]]
        self.assertEqual(sorted_ids, ["B2", "B1"])


SAMPLE = Path(__file__).resolve().parent / "sample" / "review.json"
CHROME = next(filter(None, map(shutil.which, ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"])), None)


def read_sample(**changes):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    data.update(copy.deepcopy(changes))
    assert build_report.validate(data, SAMPLE.parent) == []
    data["coverage"] = {"read": 3, "total": 4, "parts": "code 3 of 4",
                        "excluded": {"src/legacy.ts": "removed next release"}}
    return data


def render_dom(data, probe=""):
    """Returns the page's DOM after its scripts ran; probe is HTML added at the end of the body."""
    with tempfile.TemporaryDirectory(prefix="report render ") as folder:
        page = Path(folder) / "report.html"
        page.write_text(render_page(data).replace("</body>", f"{probe}</body>"), encoding="utf-8")
        result = subprocess.run(
            [CHROME, "--headless", "--disable-gpu", "--no-first-run", f"--user-data-dir={folder}/profile",
             "--host-resolver-rules=MAP * ~NOTFOUND", "--dump-dom", page.as_uri()],
            capture_output=True, text=True, timeout=60)
    return result.stdout


@unittest.skipIf(CHROME is None, "no Chrome or Chromium on PATH")
class GermanRenderTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.dom = render_dom(read_sample(**GERMAN))

    def test_overridden_labels_render(self):
        for text in ('<html lang="de">', "<summary>Ausgeführte Befehle</summary>", "<h2>Fehler und Versäumnisse</h2>",
                     "<h4>Mutationen: 2 gegen 42 Tests, 1 erkannt, 0 überlebt, 1 nicht ausgeführt</h4>",
                     "session.ts:88 drops the refresh call: erkannt</li>", "<strong>Weiter: </strong>Beheben:"):
            with self.subTest(text):
                self.assertIn(text, self.dom)

    def test_not_run_keyword_renders_as_label(self):
        report = re.search(r'<main id="report">.*?</main>', self.dom, re.DOTALL).group(0)
        self.assertIn(": Nicht ausgeführt: needs the staging database</li>", report)
        self.assertIn('class="verified not-run">Nicht ausgeführt: the build checks the string.</p>', report)
        self.assertIn('class="verified not-run">Nicht weiter geprüft: nothing reads the string.</p>', report)
        self.assertNotIn("Not run:", report)

    def test_ran_keyword_of_second_pass_renders_as_label(self):
        self.assertIn("<li>Session: Ausgeführt: second reader on token refresh and logout.</li>", self.dom)

    def test_labels_left_out_stay_english(self):
        self.assertIn("<h4>Problem</h4>", self.dom)
        self.assertIn("<h3>1. Task fit</h3>", self.dom)


@unittest.skipIf(CHROME is None, "no Chrome or Chromium on PATH")
class RenderTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        data = read_sample()
        data["sections"]["tests"].update(
            testMap=[{"path": "src/auth/session.ts", "status": "tested", "tests": ["test/session.test.ts"]},
                     {"path": "src/auth/token.ts", "status": "tested", "tests": ["test/token.test.ts"]},
                     {"path": "src/auth/admin.ts", "status": "untested", "tests": []}],
            criteria=[{"name": "Determinism", "result": "met"}],
        )
        data["areaCoverage"] = [
            {"area": "correctness", "judged": 4, "total": 4}, {"area": "naming", "judged": 3, "total": 4},
        ]
        data["profile"] = {"kinds": ["feature"], "emergency": False, "stage": "unreleased", "field": "brownfield",
                           "greenfieldPaths": []}
        data["coverage"]["excluded"] = {
            "audio/a.wav": "recording", "src/legacy.ts": "removed next release", "audio/b.wav": "recording",
        }
        cls.dom = render_dom(data)

    def test_profile_line_leaves_out_an_empty_list_of_greenfield_paths(self):
        self.assertIn("<h4>Review profile</h4><p>feature, unreleased code, brownfield</p>", self.dom)

    def test_test_map_and_criteria_render(self):
        self.assertIn("<h4>Test map: 2 tested, 1 untested, 0 without tests of their kind</h4>", self.dom)
        self.assertIn("<li>src/auth/session.ts: tested ← test/session.test.ts</li>", self.dom)
        self.assertIn("<li>src/auth/admin.ts: untested</li>", self.dom)
        self.assertIn("<h4>Test standards</h4><ul><li>Determinism: met</li></ul>", self.dom)

    def get_matrix_counts(self, section_id):
        row = re.search(rf'<a href="#{section_id}">.*?</tr>', self.dom).group(0)
        return [int(count) for count in re.findall(r"<td[^>]*>(\d+)", row)]

    def test_script_ran_to_end(self):
        self.assertIn("<summary>Commands run</summary>", self.dom)

    def test_only_sections_with_findings_render_as_sections(self):
        sections = re.findall(r'<section class="review" id="([a-z]+)">', self.dom)
        self.assertEqual(sections, ["causes", "task", "correctness", "design", "questions"])
        self.assertIn('<p class="empty" id="no-findings">No findings in: 3. Security, '
                      "4. Performance and resources (Does not apply: No loop, query or cache size changed.), "
                      "5. Compatibility (Does not apply: No public route, stored format or setting changed.), "
                      "6. User experience (Does not apply: No text or screen changed.), 8. Reuse and simplicity, "
                      "9. Conventions and docs, 10. Tests, 11. Comments, 12. Naming</p>", self.dom)
        self.assertIn('<a href="#no-findings">3. Security</a>', self.dom)
        self.assertIn('<a href="#correctness">2. Correctness</a>', self.dom)

    def test_card_shows_problem_impact_and_reason_with_evidence_folded(self):
        card = re.search(r'<article class="finding closed" data-severity="blocker" id="B1">.*?</article>',
                         self.dom, re.DOTALL).group(0)
        self.assertIn("<h4>Problem</h4><p><code>get</code> returns the cached token", card)
        self.assertIn("<h4>Why it matters</h4><p>Every request after a refresh fails with 401", card)
        self.assertIn('<span class="reason-label">Why this fix: </span>The cache already has a refresh call', card)
        evidence = re.search(r'<details class="evidence">(.*?)</details>', card, re.DOTALL).group(1)
        self.assertIn("<summary>Evidence</summary>", evidence)
        self.assertIn("token=stale-0042", evidence)
        self.assertIn("Verified: Applied in worktree", evidence)
        self.assertIn("Also checked: A session without a cache entry", evidence)
        self.assertIn("Patch: fixes/B1.patch", evidence)
        self.assertNotIn("token=stale-0042", card.replace(evidence, ""))

    def test_evidence_of_solution_without_fix_check_ends_after_verified(self):
        card = re.search(r'id="D1">.*?</article>', self.dom, re.DOTALL).group(0)
        blocks = re.findall(r'<p class="verified[^>]*>[^<]*</p>(.*?)</div>', card)
        self.assertEqual(blocks, ["", ""])

    def test_evidence_names_each_fix_option(self):
        card = re.search(r'id="D1">.*?</article>', self.dom, re.DOTALL).group(0)
        self.assertIn("<h4>1. Move expiry into the session module</h4>", card)
        self.assertIn("<h4>2. Pass an expiry callback to the cache</h4>", card)

    def test_record_folds_checked_lists_and_commands_at_the_end(self):
        tail = self.dom[self.dom.index('<details class="record" id="checked">'):]
        self.assertIn("<summary>What was checked</summary>", tail)
        self.assertIn("<li>Refresh runs before expiry for web and API clients.</li>", tail)
        self.assertIn("<h4>Mutations: 2 run against 42 tests", tail)
        self.assertIn('<details class="record" id="log"><summary>Commands run</summary>', tail)
        self.assertNotIn("<details open", self.dom)
        self.assertNotIn("<li>Refresh runs before expiry", self.dom[:self.dom.index('id="checked"')])

    def test_new_fields_render(self):
        for text in ("Also: src/auth/admin.ts:40-44", ">Pre-existing<", ">Fixed<", ">Skipped<",
                     "Patch: fixes/B1.patch", 'class="finding closed" data-severity="blocker" id="B1"'):
            with self.subTest(text):
                self.assertIn(text, self.dom)
        self.assertEqual(self.dom.count(">Pre-existing<"), 1)

    def test_coverage_line_renders(self):
        self.assertIn("<span>read 3 of 4 files (code 3 of 4)</span>", self.dom)

    def test_files_not_read_render_one_line_per_reason_with_the_paths_folded(self):
        block = re.search(r"<h4>Not read</h4>(.*?)</div>", self.dom, re.DOTALL).group(1)
        self.assertEqual(block, "<ul><li><details><summary>2 files: recording</summary>"
                                "<ul><li>audio/a.wav</li><li>audio/b.wav</li></ul></details></li>"
                                "<li>src/legacy.ts: removed next release</li></ul>")

    def test_files_judged_per_area_open_the_record_of_what_was_checked(self):
        first_block = re.search(r'id="checked"><summary>What was checked</summary>(.*?</div>)', self.dom).group(1)
        self.assertEqual(first_block, '<div class="checked"><h4>Files judged per area</h4>'
                                      "<ul><li>Correctness: 4 of 4</li><li>Naming: 3 of 4</li></ul></div>")

    def test_mutations_render_with_test_count(self):
        self.assertIn("<h4>Mutations: 2 run against 42 tests, 1 caught, 0 survived, 1 not run</h4>", self.dom)
        self.assertIn("<li>Session · session.ts:88 drops the refresh call: caught</li>", self.dom)

    def test_cards_show_chat_numbers(self):
        self.assertRegex(self.dom, r'id="D1">.*?>7\.1</span><span class="finding-id">D1<')
        self.assertRegex(self.dom, r'id="B2">.*?>2\.2</span><span class="finding-id">B2<')

    def test_matrix_counts_open_findings_only(self):
        self.assertEqual(self.get_matrix_counts("correctness"), [0, 0, 0])
        self.assertEqual(self.get_matrix_counts("design"), [0, 1, 0])
        self.assertEqual(self.get_matrix_counts("task"), [0, 1, 0])

    def test_matrix_cells_link_open_findings(self):
        self.assertIn('<td class="n-should-fix">1 <a class="finding-link mono" href="#D1" '
                      'title="Cache knows about token expiry rules">D1</a></td>', self.dom)

    def test_high_risk_group_shows_second_pass(self):
        self.assertIn("<h4>High-risk groups and their second pass</h4><ul>"
                      "<li>Session: Ran: second reader on token refresh and logout.</li></ul>", self.dom)

    def test_depth_renders_with_qualified_reviewer_advice_for_read_part(self):
        record = self.dom[self.dom.index('<details class="record" id="checked">'):]
        security = re.search(r'<h3>3\. Security</h3>.*?(?=<div class="record-area">)', record, re.DOTALL).group(0)
        self.assertIn('<p class="depth">Ran: probe_session.py replayed an old token after logout and got 401.</p>'
                      '<p class="depth">Only read, not run: Token signing in src/auth/sign.ts was only read.</p>'
                      '<p class="depth advice">A qualified reviewer is advised.</p>', security)
        report = re.search(r'<main id="report">.*?</main>', self.dom, re.DOTALL).group(0)
        self.assertEqual(report.count("A qualified reviewer is advised."), 1)

    def test_proof_label_names_code_exception(self):
        card = re.search(r'id="T1">.*?</article>', self.dom, re.DOTALL).group(0)
        self.assertIn("<h4>Proof · code reference, missing requirement</h4>", card)

    def test_skipped_finding_shows_reason(self):
        card = re.search(r'id="B2">.*?</article>', self.dom, re.DOTALL).group(0)
        self.assertIn('<p class="skip">Skipped: The log label changes with the logging rework next sprint.</p>', card)

    def test_page_ends_with_next_line(self):
        self.assertIn('<p class="next"><strong>Next: </strong>Fix: /hey-review-my-work-fix all or '
                      '/hey-review-my-work-fix T1 D1; Questions: 1 open, listed above</p></main>', self.dom)


@unittest.skipIf(CHROME is None, "no Chrome or Chromium on PATH")
class StructureRenderTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.dom = render_dom({**read_sample(), "structure": make_structure()})
        cls.report = re.search(r'<main id="report">.*?</main>', cls.dom, re.DOTALL).group(0)

    def test_overview_stands_before_the_table_of_findings(self):
        self.assertLess(self.report.index("<h2>How the project is built</h2>"), self.report.index('href="#correctness"'))

    def test_options_render_as_a_table_with_one_column_per_change(self):
        self.assertIn("<th>Structure</th><th>Add a prop</th><th>Add a wall</th><th>Add a room</th>", self.report)
        self.assertIn("<td>Now: by system</td><td>1 folder</td><td>2 lists</td><td>no home yet</td>", self.report)

    def test_verdicts_name_the_event_the_first_step_and_the_files(self):
        self.assertIn("<strong>Keep: </strong><span>Systems. No circle is possible.</span>", self.report)
        self.assertIn('<strong>Change when the second room comes: </strong><span>Rooms. A room has no home.</span>'
                      '<p class="muted">Files to move or edit: 2. First step: Make the room folder.</p>', self.report)

    def test_shared_causes_stand_before_the_table_with_their_findings(self):
        cause = ('<li><span>Each client has its own list of kinds.</span><p class="muted">Prevents them all: Keep one '
                 'list.</p><p class="muted">Findings: T1, B1</p></li>')
        self.assertIn(cause, self.report)
        self.assertLess(self.report.index("<h2>Shared causes</h2>"), self.report.index('href="#correctness"'))

    def test_code_names_in_a_change_and_an_event_render_as_code(self):
        structure = make_structure()
        structure["options"]["changes"][0] = "Add a `Prop`"
        structure["verdicts"][2]["when"] = "`Room` gets a second user"

        dom = render_dom({**read_sample(), "structure": structure})

        self.assertIn("<th>Add a <code>Prop</code></th>", dom)
        self.assertIn("<strong>Change when <code>Room</code> gets a second user: </strong>", dom)

    def test_design_results_render_in_the_record(self):
        self.assertIn("<h4>Large classes</h4><ul><li><code>SessionCache</code> has one job.</li></ul>", self.report)


MATRIX_WIDTH_PROBE = """<script>
const wrap = document.querySelector(".matrix-wrap");
document.body.dataset.matrixWidths = `${wrap.scrollWidth} ${wrap.clientWidth}`;
</script>"""


@unittest.skipIf(CHROME is None, "no Chrome or Chromium on PATH")
class LongMatrixRenderTest(unittest.TestCase):

    def test_matrix_with_many_findings_in_one_section_fits_the_page_width(self):
        data = read_sample()
        data["sections"]["correctness"]["findings"] = [make_finding(f"B{number}") for number in range(1, 81)]
        dom = render_dom(data, MATRIX_WIDTH_PROBE)
        self.assertIn('<td class="n-should-fix">80 <a', dom)
        widths = re.search(r'data-matrix-widths="(\d+) (\d+)"', dom)
        self.assertIsNotNone(widths, "the width probe did not run")
        table_width, visible_width = map(int, widths.groups())
        self.assertGreater(visible_width, 0)
        self.assertEqual(table_width, visible_width)


PAGE_WIDTH_PROBE = """<script>
for (const details of document.querySelectorAll("details")) details.open = true;
const page = document.documentElement;
document.body.dataset.pageWidths = `${page.scrollWidth} ${page.clientWidth}`;
</script>"""


@unittest.skipIf(CHROME is None, "no Chrome or Chromium on PATH")
class LongPathRenderTest(unittest.TestCase):

    def test_long_paths_of_files_not_read_wrap_inside_the_page_width(self):
        data = read_sample()
        long_name = "x" * 300
        data["coverage"]["excluded"] = {f"{long_name}/{name}": "recording" for name in ("a.wav", "b.wav")}
        dom = render_dom(data, PAGE_WIDTH_PROBE)
        self.assertIn(f"<li>{long_name}/a.wav</li>", dom)
        widths = re.search(r'data-page-widths="(\d+) (\d+)"', dom)
        self.assertIsNotNone(widths, "the width probe did not run")
        content_width, page_width = map(int, widths.groups())
        self.assertGreater(page_width, 0)
        self.assertEqual(content_width, page_width)


@unittest.skipIf(CHROME is None, "no Chrome or Chromium on PATH")
class EmergencyRenderTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        data = read_sample(profile={"kinds": ["fix"], "emergency": True, "stage": "released", "field": "brownfield",
                                    "greenfieldPaths": ["src/auth/v2/"]})
        data["sections"]["design"]["findings"][0]["origin"] = "change"
        data["reviewMode"] = "diff"
        cls.dom = render_dom(data)

    def test_profile_line_names_kind_stage_field_and_mode(self):
        self.assertIn("<h4>Review profile</h4><p>bug fix, emergency, released code, brownfield, "
                      "greenfield in src/auth/v2/, diff review</p>", self.dom)

    def test_emergency_fix_lists_group_c_findings_for_follow_up_review(self):
        self.assertIn("<h4>Follow-up review</h4><ul><li>D1: Cache knows about token expiry rules</li></ul>", self.dom)

    def test_follow_up_findings_stay_in_their_section(self):
        self.assertIn('<article class="finding" data-severity="should-fix" id="D1">', self.dom)


def read_page_parts(page):
    """Returns (embedded data, schema) of a built page."""
    embedded = json.loads(re.search(r'id="review-data">(.*?)</script>', page, re.DOTALL).group(1))
    schema = json.loads(re.search(r"const SCHEMA = (.*?);\n", page).group(1))
    return embedded, schema


class SampleCommandTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sample report test ")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "sample"
        shutil.copytree(SAMPLE.parent, self.folder)

    def build_sample(self):
        page_path = self.folder.parent / "report.html"
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), str(self.folder / "review.json"), str(page_path)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result, page_path.read_text(encoding="utf-8")

    def test_code_review_keeps_the_twelve_code_sections_with_their_titles(self):
        _, page = self.build_sample()
        _, schema = read_page_parts(page)
        self.assertEqual([section["title"] for section in schema["sections"]], [
            "Task fit", "Correctness", "Security", "Performance and resources", "Compatibility", "User experience",
            "Design and architecture", "Reuse and simplicity", "Conventions and docs", "Tests", "Comments", "Naming",
        ])
        self.assertEqual((schema["page"]["eyebrow"], schema["verdicts"]["fix-first"]),
                         ("Code review", "Fix before merge"))

    def test_code_review_prints_chat_numbers_as_the_page_numbers_sections(self):
        result, _ = self.build_sample()
        self.assertEqual(result.stdout.splitlines()[1:], [
            "chat numbers:",
            "1. Task fit",
            "  1.1 T1 Should fix: Mobile clients get no refresh",
            "2. Correctness",
            "  2.1 B1 Blocker: Session returns the cached token after refresh",
            "  2.2 B2 Minor: Log line names the wrong function",
            "7. Design and architecture",
            "  7.1 D1 Should fix: Cache knows about token expiry rules",
        ])

    def test_criteria_label_is_test_standards_on_tests_only(self):
        _, page = self.build_sample()
        _, schema = read_page_parts(page)
        labels = {section["id"]: section["criteriaLabel"] for section in schema["sections"] if section["criteriaLabel"]}
        self.assertEqual(labels, {"tests": "Test standards"})


MIXED_FILES = [*CODE_FILES, README_FILE]
REGISTRY_ORDER = ["task", "research", "correctness", "robustness", "evidence", "security", "performance",
                  "compatibility", "fit", "ux", "design", "simplicity", "conventions", "clarity", "tests", "comments",
                  "naming"]


def make_mixed_review():
    """A valid review of the code files and README.md, for a work folder written with MIXED_FILES and TEST_MAP."""
    data = add_test_map(make_valid_review())
    data["groups"].append({"name": "Docs", "files": ["README.md"]})
    return add_work_parts(data)


class MixedReviewTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mixed report test ")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        write_state(self.folder, files=MIXED_FILES, test_map=TEST_MAP)

    def build_schema(self, data):
        state = build_report.read_state(self.folder)
        page, _ = build_report.build_page(build_report.add_review_facts(data, state), state)
        return read_page_parts(page)

    def test_mixed_review_is_valid(self):
        self.assertEqual(build_report.validate(make_mixed_review(), self.folder), [])

    def test_mixed_review_numbers_code_and_work_sections_in_registry_order(self):
        embedded, schema = self.build_schema(make_mixed_review())
        self.assertEqual([section["id"] for section in schema["sections"]], REGISTRY_ORDER)
        self.assertEqual((schema["page"]["eyebrow"], schema["verdicts"]["ship"]),
                         ("Code and work review", "Ready to merge"))
        self.assertEqual(embedded["coverage"]["parts"], "code 3 of 3, other work 1 of 1")

    def test_work_area_left_out_of_a_mixed_review_is_refused(self):
        data = make_mixed_review()
        data["areas"].remove("fit")
        del data["sections"]["fit"]
        problems = build_report.validate(data, self.folder)
        self.assertIn("areas: missing fit; each judges every group", problems)
        self.assertIn("sections.fit: missing", problems)

    def test_task_finding_on_a_work_file_takes_a_quote_with_its_criterion(self):
        data = make_mixed_review()
        data["sections"]["task"]["findings"] = [make_finding(
            "T1", "nit", location="README.md:3", proof={"method": "quote", "command": "README.md:3",
                                                          "output": "Refresh is manual."},
            criterion={"name": "Goal: automatic refresh", "source": "task text"})]
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_task_finding_on_a_work_file_may_point_at_a_place_without_a_line(self):
        data = make_mixed_review()
        data["sections"]["task"]["findings"] = [make_finding(
            "T1", "nit", location="README.md intro", also=["README.md"],
            proof={"method": "quote", "command": "README.md:3", "output": "Refresh is manual."},
            criterion={"name": "Goal: automatic refresh", "source": "task text"})]
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_task_finding_on_a_code_file_still_needs_path_and_line(self):
        data = make_mixed_review()
        data["sections"]["task"]["findings"] = [make_finding(
            "T1", "nit", location="src/app.py", proof={"method": "run", "command": "pytest", "output": "1 failed"})]
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, ["sections.task.findings[0].location: 'src/app.py' must be path:line or "
                                    "path:line-line"])

    def test_code_area_refuses_a_work_proof(self):
        data = make_mixed_review()
        data["sections"]["correctness"]["findings"][0]["proof"] = {
            "method": "quote", "command": "src/app.py:3", "output": "return cached"}
        problems = build_report.validate(data, self.folder)
        self.assertIn("sections.correctness.findings[0].proof.method: must be one of test, script, run, build, code, "
                      "mutation, exploit", problems)

    def test_work_area_finding_needs_its_criterion(self):
        data = make_mixed_review()
        data["sections"]["clarity"]["findings"] = [make_finding(
            "L1", "nit", location="README.md intro", proof={"method": "quote", "command": "README.md:1",
                                                              "output": "Sessions are handled."})]
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, ["sections.clarity.findings[0].criterion: must be an object of name and source, "
                                    "the opened source of the criterion"])


class LensContractTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="lens report test ")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_code_review_refuses_fields_and_judgement(self):
        write_state(self.folder, test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["fields"] = []
        data["judgement"] = [{"title": "Tone", "location": "src/app.py:1",
                              "criterion": {"name": "Plain words", "source": "README.md § Style"}}]
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, [
            "judgement: only for a review of other work; no file of the review is other work",
            "fields: only for a review of other work; no file of the review is other work",
        ])

    def test_work_review_refuses_a_profile(self):
        write_work_state(self.folder, mode="diff")
        data = make_valid_work_review()
        data["excluded"] = {"tools/spawn.py": "build script, unchanged behaviour"}
        data["profile"] = {"kinds": ["fix"], "emergency": False, "stage": "released", "field": "brownfield"}
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, ["profile: only for a review of code; no file of the review is code"])

    def test_area_of_a_lens_the_review_does_not_read_is_unknown(self):
        write_state(self.folder, test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["areas"].append("research")
        problems = build_report.validate(data, self.folder)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("areas: unknown area 'research'; known: task, correctness,"), problems)

    def test_work_review_shows_a_cross_area_the_triage_names(self):
        data = make_valid_work_review()
        data["areas"].append("ux")
        data["sections"]["ux"] = {"checked": ["Shown texts of the level."], "findings": []}
        self.assertEqual(build_report.validate(data), [])
        sections = build_report.get_sections(data, ["work"], [])
        self.assertEqual([section["id"] for section in sections],
                         ["task", "research", "robustness", "evidence", "fit", "ux", "simplicity", "clarity", FIELD_ID])

    def test_code_review_shows_clarity_when_the_triage_names_it_for_commit_messages(self):
        write_state(self.folder, test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["areas"].append("clarity")
        data["sections"]["clarity"] = {"checked": ["The commit messages of the range."], "findings": []}
        self.assertEqual(build_report.validate(data, self.folder), [])
        sections = build_report.get_sections(data, ["code"], [])
        self.assertEqual([section["id"] for section in sections],
                         ["task", "correctness", "security", "performance", "compatibility", "ux", "design",
                          "simplicity", "conventions", "clarity", "tests", "comments", "naming"])

    def test_task_finding_without_work_folder_may_point_at_a_place_without_a_line(self):
        data = make_valid_work_review()
        data["sections"]["task"]["findings"] = [make_finding(
            "T1", "nit", location="data/level 1.json wave 3",
            proof={"method": "quote", "command": "data/level 1.json:3", "output": "\"units\": 46"},
            criterion={"name": "Goal: unit cap", "source": "task text"})]
        self.assertEqual(build_report.validate(data), [])


FIELD = "Level design"
FIELD_ID = "field-level-design"
LEVEL_FILE = "data/level 1.json"
DESIGN_FILE = "docs/design.md"


def make_work_finding(finding_id, severity="should-fix", **changes):
    finding = {
        "id": finding_id,
        "severity": severity,
        "title": f"Finding {finding_id}",
        "location": f"{LEVEL_FILE}:3",
        "problem": "The wave has 46 units against a cap of 40.",
        "impact": "The first level stalls on low-end devices.",
        "proof": {"method": "calculation", "command": f"{LEVEL_FILE}:3 units", "output": "46 - 40 = 6 over the cap"},
        "criterion": {"name": "Unit cap per wave", "source": "docs/budget.md § Waves"},
        "solutions": [{"title": "Lower the wave to 40", "reason": "It meets the cap with the fewest changes.",
                       "verified": "Applied in the copy; the sum is 40."}],
    }
    finding.update(changes)
    return finding


def make_valid_work_review():
    sections = {area["id"]: {"checked": [f"{area['title']} checked."], "findings": []}
                for area in list_lens_areas("work")}
    sections["research"] = {"applies": False, "reason": "The work is level data, not research."}
    sections[FIELD_ID] = {"checked": ["Wave sizes against the budget."], "findings": [],
                          "criteria": [{"name": "Unit cap per wave", "result": "one wave over the cap"}]}
    sections["robustness"]["findings"] = [make_work_finding("R1", "nit"),
                                          make_work_finding("R2", "blocker", status="fixed")]
    sections[FIELD_ID]["findings"] = [make_work_finding("LD1", "should-fix", origin="pre-existing")]
    files = [DESIGN_FILE, LEVEL_FILE]
    areas = ["task", "robustness", "evidence", "fit", "clarity", "simplicity", FIELD_ID]
    return {
        "title": "Level 1 review </script><!--",
        "summary": "One fixed blocker.",
        "range": "main...feature",
        "task": "Make level 1 harder.",
        "verdict": "ship",
        "causes": [],
        "fields": [FIELD],
        "areas": areas,
        "groups": [{"name": "Level 1", "files": files, "judged": {area: files for area in areas}}],
        "sections": sections,
        "judgement": [{"title": "Wave pacing feels slow", "location": f"{LEVEL_FILE}:5",
                       "criterion": {"name": "Pacing", "source": "docs/design.md § Flow"}}],
        "questions": ["Keep the old boss wave?"],
        "verification": [{"command": "python3 sum_units.py", "result": "46"}],
    }


def write_work_state(folder, **changes):
    files = [
        {"path": DESIGN_FILE, "class": "prose", "lens": "work"},
        {"path": LEVEL_FILE, "class": "data", "lens": "work"},
        {"path": "tools/spawn.py", "class": "source", "lens": "code"},
    ]
    (folder / "state.json").write_text(json.dumps({"files": files, **changes}))


def set_path(data, path, value):
    """Sets a dotted path in nested dicts and lists; a missing key is created."""
    *parents, last = path.split(".")
    target = data
    for key in parents:
        target = target[int(key)] if isinstance(target, list) else target[key]
    if isinstance(target, list):
        target[int(last)] = value
    else:
        target[last] = value


def remove_path(data, path):
    *parents, last = path.split(".")
    target = data
    for key in parents:
        target = target[int(key)] if isinstance(target, list) else target[key]
    del target[last]


ROBUSTNESS_FINDING = "sections.robustness.findings.0"
# (case, dotted path, new value or None to remove it, expected problem)
WORK_INVALID_CASES = [
    ("task missing", "task", None, "task: missing text"),
    ("verdict unknown", "verdict", "merge", "verdict: must be one of ship, fix-first, rework"),
    ("summary of three sentences", "summary", "One. Two. Three.", "summary: 3 sentences, at most 2"),
    ("no commands", "verification", [], "verification: list the commands run"),
    ("fields not a list", "fields", "Level design", "fields: must be a list of field names"),
    ("field section missing", f"sections.{FIELD_ID}", None, f"sections.{FIELD_ID}: missing"),
    ("general section missing", "sections.clarity", None, "sections.clarity: missing"),
    ("unknown section", "sections.economy", {"checked": ["x"]}, "sections.economy: unknown section"),
    ("required area left out", "sections.fit.applies", False,
     "sections.fit.applies: only research and field areas may be left out"),
    ("area missing from areas", "areas", ["task"],
     "areas: missing robustness, evidence, fit, simplicity, clarity; each judges every group"),
    ("field area applies outside areas", "areas.6", "task",
     f"sections.{FIELD_ID}: not in areas, so it must say applies false"),
    ("code area in a work review", "areas.0", "tests", "areas: unknown area 'tests'"),
    ("optional area applies outside areas", "sections.research", {"checked": ["Sources."]},
     "sections.research: not in areas, so it must say applies false"),
    ("optional area left out inside areas", "areas.6", "research",
     "sections.research: says applies false but is in areas"),
    ("criteria on a general section", "sections.clarity.criteria", [{"name": "x", "result": "y"}],
     "sections.clarity.criteria: only the tests and field sections list criteria"),
    ("field criterion without result", f"sections.{FIELD_ID}.criteria.0.result", "",
     f"sections.{FIELD_ID}.criteria[0].result: missing text"),
    ("applied field without its criteria", f"sections.{FIELD_ID}.criteria", None,
     f"sections.{FIELD_ID}.criteria: list each criterion of the field's saved file with its result"),
    ("nothing checked", "sections.evidence.checked", [], "sections.evidence.checked: list what was checked"),
    ("finding letter of another area", f"{ROBUSTNESS_FINDING}.id", "C1",
     "sections.robustness.findings[0].id: 'C1' must be R and a number in robustness"),
    ("duplicate finding id", f"{ROBUSTNESS_FINDING}.id", "R2", "sections.robustness.findings[1].id: duplicate id R2"),
    ("field finding with general letter", f"sections.{FIELD_ID}.findings.0.id", "L1",
     f"'L1' must be LD and a number in {FIELD_ID}"),
    ("proof kind of code review", f"{ROBUSTNESS_FINDING}.proof.method", "mutation",
     "sections.robustness.findings[0].proof.method: must be one of run, calculation, quote"),
    ("only the criterion as proof", f"{ROBUSTNESS_FINDING}.proof", None,
     "a finding with only its criterion goes to the judgement list"),
    ("proof without output", f"{ROBUSTNESS_FINDING}.proof.output", " ",
     "sections.robustness.findings[0].proof.output: missing text"),
    ("criterion without source", f"{ROBUSTNESS_FINDING}.criterion.source", "",
     "sections.robustness.findings[0].criterion.source: missing text"),
    ("criterion missing", f"{ROBUSTNESS_FINDING}.criterion", None,
     "sections.robustness.findings[0].criterion: must be an object of name and source"),
    ("location missing", f"{ROBUSTNESS_FINDING}.location", "", "sections.robustness.findings[0].location: missing text"),
    ("no solution", f"{ROBUSTNESS_FINDING}.solutions", [], "sections.robustness.findings[0].solutions: at least one"),
    ("patch outside fixes", f"{ROBUSTNESS_FINDING}.solutions.0.patch", "R1.patch",
     "give a path inside fixes/, relative to the review data"),
    ("skipped without reason", f"{ROBUSTNESS_FINDING}.status", "skipped",
     "sections.robustness.findings[0].skip: give kind and reason for a skipped finding"),
    ("ship with open blocker", f"{ROBUSTNESS_FINDING}.severity", "blocker",
     "verdict: ship with open blocker or should-fix findings R1"),
    ("judgement without source", "judgement.0.criterion.source", "", "judgement[0].criterion.source: missing text"),
    ("judgement not a list", "judgement", "pacing", "judgement: must be a list of title, location and criterion"),
    ("judged area unknown", "groups.0.judged.tests", [LEVEL_FILE], "groups[0].judged.tests: unknown area"),
    ("judged file outside the group", "groups.0.judged.task", ["docs/other.md"],
     "groups[0].judged.task: paths not in the group (1):\n  docs/other.md"),
    ("unknown label key", "labels", {"page": {"eyebrow": "x"}}, "labels.page.eyebrow: unknown key"),
    ("label placeholder dropped", "labels", {"page": {"criterion": "Kriterium"}},
     "labels.page.criterion: placeholders must be {name}, {source}"),
]


class WorkValidateTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_valid_review_has_no_problems(self):
        self.assertEqual(build_report.validate(make_valid_work_review(), self.folder), [])

    def test_each_rule_rejects_its_invalid_sample(self):
        for name, path, value, expected in WORK_INVALID_CASES:
            with self.subTest(name):
                data = make_valid_work_review()
                if value is None:
                    remove_path(data, path)
                else:
                    set_path(data, path, value)
                problems = build_report.validate(data, self.folder)
                self.assertTrue(any(expected in problem for problem in problems), problems)

    def test_research_area_in_areas_applies(self):
        data = make_valid_work_review()
        data["areas"].append("research")
        data["sections"]["research"] = {"checked": ["Sources of the budget."]}
        for group in data["groups"]:
            group["judged"]["research"] = group["files"]
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_work_without_field_has_general_sections_only(self):
        data = make_valid_work_review()
        data["fields"] = []
        data["areas"].remove(FIELD_ID)
        del data["sections"][FIELD_ID]
        del data["groups"][0]["judged"][FIELD_ID]
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_field_with_dropped_criteria_is_named_but_left_out(self):
        data = make_valid_work_review()
        data["areas"].remove(FIELD_ID)
        del data["groups"][0]["judged"][FIELD_ID]
        data["sections"][FIELD_ID] = {"applies": False, "reason": "Criteria for level design not approved."}
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_field_letters_set_in_section_replace_derived_ones(self):
        data = make_valid_work_review()
        data["sections"][FIELD_ID]["letter"] = "LV"
        data["sections"][FIELD_ID]["findings"][0]["id"] = "LV1"
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_fields_with_same_letters_need_a_set_letter(self):
        data = make_valid_work_review()
        data["fields"].append("Lighting data")
        problems = build_report.validate(data, self.folder)
        self.assertIn("fields: 'Lighting data': letters LD are taken; set sections.field-lighting-data.letter",
                      problems)

    def test_field_without_latin_letters_needs_a_set_letter(self):
        data = make_valid_work_review()
        data["fields"].append("Экономика")
        problems = build_report.validate(data, self.folder)
        self.assertIn("fields: 'Экономика': no two or three letters A-Z for its finding ids; "
                      "set sections.field-экономика.letter", problems)

    def test_pre_existing_finding_is_refused_in_whole_review(self):
        write_work_state(self.folder, mode="whole")
        data = make_valid_work_review()
        data["excluded"] = {"tools/spawn.py": "build script, unchanged behaviour"}
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, [f"sections.{FIELD_ID}.findings[0].origin: a whole review has no pre-existing findings"])

    def test_work_folder_state_requires_every_prose_and_data_file_grouped(self):
        write_work_state(self.folder, mode="diff")
        data = make_valid_work_review()
        data["groups"][0]["files"] = [LEVEL_FILE]
        data["groups"][0]["judged"] = {area: [LEVEL_FILE] for area in data["areas"]}
        data["excluded"] = {"tools/spawn.py": "build script, unchanged behaviour"}
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, [f"triage: other work files in no group and not excluded (1):\n  {DESIGN_FILE}"])


class FieldAreaTest(unittest.TestCase):

    def test_field_area_id_is_lower_case_with_hyphens(self):
        cases = [("Level design", "field-level-design"), ("UI / UX texts", "field-ui-ux-texts"),
                 ("economy", "field-economy")]
        for field, expected in cases:
            with self.subTest(field):
                self.assertEqual(get_field_area_id(field), expected)

    def test_field_letters_are_initials_or_first_two_letters(self):
        cases = [("Level design", "LD"), ("UI / UX texts", "UUT"), ("economy", "EC"), ("one two three four", "OTT"),
                 ("Экономика", "")]
        for field, expected in cases:
            with self.subTest(field):
                self.assertEqual(get_field_letters(field), expected)


class WorkCommandTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="work report test ")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.data_path = self.folder / "review.json"
        self.page_path = self.folder / "report.html"

    def run_script(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True)

    def build_page(self, data):
        self.data_path.write_text(json.dumps(data))
        result = self.run_script(str(self.data_path), str(self.page_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.page_path.read_text()
        embedded, schema = read_page_parts(page)
        return result, page, embedded, schema

    def test_invalid_data_exits_with_problems(self):
        data = make_valid_work_review()
        data.pop("task")
        self.data_path.write_text(json.dumps(data))
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("task: missing text", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_damaged_state_is_rejected_without_traceback(self):
        self.data_path.write_text(json.dumps(make_valid_work_review()))
        (self.folder / "state.json").write_text('{"files": [')
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"state.json in {self.folder} is damaged", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_page_schema_holds_general_areas_then_fields(self):
        _, page, _, schema = self.build_page(make_valid_work_review())
        self.assertNotIn("{{", page)
        self.assertEqual(page.count("</script>"), 2)
        self.assertEqual([(section["id"], section["letter"]) for section in schema["sections"]], [
            ("task", "T"), ("research", "A"), ("robustness", "R"), ("evidence", "E"), ("fit", "F"),
            ("simplicity", "S"), ("clarity", "L"), (FIELD_ID, "LD"),
        ])
        self.assertEqual((schema["sections"][-1]["title"], schema["sections"][-1]["criteriaLabel"]),
                         (FIELD, "Field criteria"))
        self.assertEqual((schema["page"]["eyebrow"], schema["verdicts"]["ship"]), ("Work review", "Ready to use"))

    def test_page_sorts_findings_and_shows_criterion_after_impact(self):
        _, _, embedded, _ = self.build_page(make_valid_work_review())
        findings = embedded["sections"]["robustness"]["findings"]
        self.assertEqual([finding["id"] for finding in findings], ["R2", "R1"])
        self.assertEqual(findings[1]["impact"], "The first level stalls on low-end devices. "
                                                "Criterion: Unit cap per wave (source: docs/budget.md § Waves)")

    def test_page_lists_judgement_apart_from_questions_and_counts_each_in_next_line(self):
        _, _, embedded, _ = self.build_page(make_valid_work_review())
        self.assertEqual((embedded["judgement"], embedded["questions"]), (
            [f"{LEVEL_FILE}:5: Wave pacing feels slow. Criterion: Pacing (source: docs/design.md § Flow)"],
            ["Keep the old boss wave?"],
        ))
        self.assertEqual(embedded["next"], "Fix: /hey-review-my-work-fix all or /hey-review-my-work-fix R1 LD1; "
                                           "Questions: 1 open, listed above; Judgement: 1 open, listed above")

    def test_page_embeds_coverage_and_files_judged_from_work_folder(self):
        write_work_state(self.folder, mode="diff")
        data = make_valid_work_review()
        data["excluded"] = {"tools/spawn.py": "build script, unchanged behaviour"}
        _, _, embedded, _ = self.build_page(data)
        self.assertEqual(embedded["coverage"], {"read": 2, "total": 3, "parts": "code 0 of 1, other work 2 of 2",
                                                "excluded": {"tools/spawn.py": "build script, unchanged behaviour"}})
        self.assertEqual(embedded["areaCoverage"],
                         [{"area": area, "judged": 2, "total": 2} for area in data["areas"]])

    def test_output_numbers_findings_as_the_page_does(self):
        result, _, _, _ = self.build_page(make_valid_work_review())
        self.assertEqual(result.stdout.splitlines()[1:], [
            "chat numbers:",
            "3. Robustness",
            "  3.1 R2 Blocker: Finding R2",
            "  3.2 R1 Minor: Finding R1",
            "8. Level design",
            "  8.1 LD1 Should fix: Finding LD1",
        ])

    def test_labels_override_section_titles_and_page_texts(self):
        data = make_valid_work_review()
        data["language"] = "de"
        data["labels"] = {"sections": {"clarity": "Klarheit"},
                          "page": {"criterion": "Kriterium: {name} (Quelle: {source})"}}
        _, page, embedded, schema = self.build_page(data)
        self.assertIn('<html lang="de"', page)
        self.assertEqual(schema["sections"][6]["title"], "Klarheit")
        self.assertTrue(embedded["sections"]["robustness"]["findings"][0]["impact"].endswith(
            "Kriterium: Unit cap per wave (Quelle: docs/budget.md § Waves)"))


@unittest.skipIf(CHROME is None, "no Chrome or Chromium on PATH")
class WorkRenderTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.dom = render_dom(make_valid_work_review())

    def test_judgement_renders_in_its_own_block_after_the_questions(self):
        questions = self.dom.index('<section class="review" id="questions">')
        judgement = self.dom.index('<section class="review" id="judgement">')
        self.assertLess(questions, judgement)
        self.assertIn("<h2>Needs your judgement</h2></div><ul><li>data/level 1.json:5: Wave pacing feels slow.",
                      self.dom[judgement:])

    def test_field_criteria_render_under_their_label(self):
        self.assertIn("<h4>Field criteria</h4><ul><li>Unit cap per wave: one wave over the cap</li></ul>", self.dom)


if __name__ == "__main__":
    unittest.main()
