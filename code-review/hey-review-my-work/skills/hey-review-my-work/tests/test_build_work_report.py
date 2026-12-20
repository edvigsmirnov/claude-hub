import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "build_work_report.py"
sys.path.insert(0, str(SKILL))
sys.dont_write_bytecode = True

import build_work_report  # noqa: E402
import work  # noqa: E402

FIELD = "Level design"
FIELD_ID = "field-level-design"
LEVEL_FILE = "data/level 1.json"
DESIGN_FILE = "docs/design.md"


def make_finding(finding_id, severity="should-fix", **changes):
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


def make_valid_review():
    sections = {area["id"]: {"checked": [f"{area['title']} checked."], "findings": []} for area in work.GENERAL_AREAS}
    sections["research"] = {"applies": False, "reason": "The work is level data, not research."}
    sections[FIELD_ID] = {"checked": ["Wave sizes against the budget."], "findings": [],
                          "criteria": [{"name": "Unit cap per wave", "result": "one wave over the cap"}]}
    sections["robustness"]["findings"] = [make_finding("R1", "nit"), make_finding("R2", "blocker", status="fixed")]
    sections[FIELD_ID]["findings"] = [make_finding("LD1", "should-fix", origin="pre-existing")]
    files = [DESIGN_FILE, LEVEL_FILE]
    areas = ["task", "robustness", "evidence", "fit", "clarity", "simplicity", FIELD_ID]
    return {
        "title": "Level 1 review </script><!--",
        "summary": "One fixed blocker.",
        "range": "main...feature",
        "task": "Make level 1 harder.",
        "verdict": "ship",
        "fields": [FIELD],
        "areas": areas,
        "groups": [{"name": "Level 1", "files": files, "judged": {area: files for area in areas}}],
        "sections": sections,
        "judgement": [{"title": "Wave pacing feels slow", "location": f"{LEVEL_FILE}:5",
                       "criterion": {"name": "Pacing", "source": "docs/design.md § Flow"}}],
        "questions": ["Keep the old boss wave?"],
        "verification": [{"command": "python3 sum_units.py", "result": "46"}],
    }


def write_state(folder, **changes):
    files = [
        {"path": DESIGN_FILE, "class": "prose"},
        {"path": LEVEL_FILE, "class": "data"},
        {"path": "tools/spawn.py", "class": "code"},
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
INVALID_CASES = [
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
     "areas: missing robustness, evidence, fit, clarity, simplicity; each judges every group"),
    ("field area applies outside areas", "areas.6", "task",
     f"sections.{FIELD_ID}: not in areas, so it must say applies false"),
    ("unknown area", "areas.0", "tests", "areas: unknown tests"),
    ("optional area applies outside areas", "sections.research", {"checked": ["Sources."]},
     "sections.research: not in areas, so it must say applies false"),
    ("optional area left out inside areas", "areas.6", "research",
     "sections.research: says applies false but is in areas"),
    ("criteria on a general section", "sections.clarity.criteria", [{"name": "x", "result": "y"}],
     "sections.clarity.criteria: only field sections list criteria"),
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
    ("unknown label key", "labels", {"page": {"testMap": "x"}}, "labels.page.testMap: unknown key"),
    ("label placeholder dropped", "labels", {"page": {"criterion": "Kriterium"}},
     "labels.page.criterion: placeholders must be {name}, {source}"),
]


class ValidateTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_valid_review_has_no_problems(self):
        self.assertEqual(build_work_report.validate(make_valid_review(), self.folder), [])

    def test_each_rule_rejects_its_invalid_sample(self):
        for name, path, value, expected in INVALID_CASES:
            with self.subTest(name):
                data = make_valid_review()
                if value is None:
                    remove_path(data, path)
                else:
                    set_path(data, path, value)
                problems = build_work_report.validate(data, self.folder)
                self.assertTrue(any(expected in problem for problem in problems), problems)

    def test_non_object_data_is_rejected(self):
        self.assertEqual(build_work_report.validate([], self.folder), ["review data must be a JSON object"])

    def test_research_area_in_areas_applies(self):
        data = make_valid_review()
        data["areas"].append("research")
        data["sections"]["research"] = {"checked": ["Sources of the budget."]}
        for group in data["groups"]:
            group["judged"]["research"] = group["files"]
        self.assertEqual(build_work_report.validate(data, self.folder), [])

    def test_work_without_field_has_general_sections_only(self):
        data = make_valid_review()
        data["fields"] = []
        data["areas"].remove(FIELD_ID)
        del data["sections"][FIELD_ID]
        del data["groups"][0]["judged"][FIELD_ID]
        self.assertEqual(build_work_report.validate(data, self.folder), [])

    def test_field_with_dropped_criteria_is_named_but_left_out(self):
        data = make_valid_review()
        data["areas"].remove(FIELD_ID)
        del data["groups"][0]["judged"][FIELD_ID]
        data["sections"][FIELD_ID] = {"applies": False, "reason": "Criteria for level design not approved."}
        self.assertEqual(build_work_report.validate(data, self.folder), [])

    def test_field_letters_set_in_section_replace_derived_ones(self):
        data = make_valid_review()
        data["sections"][FIELD_ID]["letter"] = "LV"
        data["sections"][FIELD_ID]["findings"][0]["id"] = "LV1"
        self.assertEqual(build_work_report.validate(data, self.folder), [])

    def test_fields_with_same_letters_need_a_set_letter(self):
        data = make_valid_review()
        data["fields"].append("Lighting data")
        problems = build_work_report.validate(data, self.folder)
        self.assertIn("fields: 'Lighting data': letters LD are taken; set sections.field-lighting-data.letter",
                      problems)

    def test_field_without_latin_letters_needs_a_set_letter(self):
        data = make_valid_review()
        data["fields"].append("Экономика")
        problems = build_work_report.validate(data, self.folder)
        self.assertIn("fields: 'Экономика': no two or three letters A-Z for its finding ids; "
                      "set sections.field-экономика.letter", problems)

    def test_pre_existing_finding_is_refused_in_whole_review(self):
        write_state(self.folder, mode="whole")
        data = make_valid_review()
        data["excluded"] = {"tools/spawn.py": "code, reviewed by hey-review-my-code"}
        problems = build_work_report.validate(data, self.folder)
        self.assertEqual(problems, [f"sections.{FIELD_ID}.findings[0].origin: a whole review has no pre-existing findings"])

    def test_work_folder_state_requires_every_prose_and_data_file_grouped(self):
        write_state(self.folder, mode="diff")
        data = make_valid_review()
        data["groups"][0]["files"] = [LEVEL_FILE]
        data["groups"][0]["judged"] = {area: [LEVEL_FILE] for area in data["areas"]}
        data["excluded"] = {"tools/spawn.py": "code, reviewed by hey-review-my-code"}
        problems = build_work_report.validate(data, self.folder)
        self.assertEqual(problems, [f"triage: prose, data and image files in no group and not excluded (1):\n"
                                    f"  {DESIGN_FILE}"])


class FieldAreaTest(unittest.TestCase):

    def test_field_area_id_is_lower_case_with_hyphens(self):
        cases = [("Level design", "field-level-design"), ("UI / UX texts", "field-ui-ux-texts"),
                 ("economy", "field-economy")]
        for field, expected in cases:
            with self.subTest(field):
                self.assertEqual(work.get_field_area_id(field), expected)

    def test_field_letters_are_initials_or_first_two_letters(self):
        cases = [("Level design", "LD"), ("UI / UX texts", "UUT"), ("economy", "EC"), ("one two three four", "OTT"),
                 ("Экономика", "")]
        for field, expected in cases:
            with self.subTest(field):
                self.assertEqual(work.get_field_letters(field), expected)


class CommandTest(unittest.TestCase):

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
        embedded = json.loads(re.search(r'id="review-data">(.*?)</script>', page, re.DOTALL).group(1))
        schema = json.loads(re.search(r"const SCHEMA = (.*?);\n", page).group(1))
        return result, page, embedded, schema

    def test_check_validates_without_writing(self):
        self.data_path.write_text(json.dumps(make_valid_review()))
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "review data valid"))
        self.assertEqual(list(self.folder.iterdir()), [self.data_path])

    def test_invalid_data_exits_with_problems(self):
        data = make_valid_review()
        data.pop("task")
        self.data_path.write_text(json.dumps(data))
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("task: missing text", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_damaged_state_is_rejected_without_traceback(self):
        self.data_path.write_text(json.dumps(make_valid_review()))
        (self.folder / "state.json").write_text('{"files": [')
        result = self.run_script("--check", str(self.data_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"state.json in {self.folder} is damaged", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_page_schema_holds_general_areas_then_fields(self):
        _, page, _, schema = self.build_page(make_valid_review())
        self.assertNotIn("{{", page)
        self.assertEqual(page.count("</script>"), 2)
        self.assertEqual([(section["id"], section["letter"]) for section in schema["sections"]], [
            ("task", "T"), ("research", "Q"), ("robustness", "R"), ("evidence", "E"), ("fit", "F"),
            ("clarity", "C"), ("simplicity", "S"), (FIELD_ID, "LD"),
        ])
        self.assertEqual(schema["sections"][-1]["title"], FIELD)
        self.assertEqual(schema["page"]["eyebrow"], "Work review")
        self.assertEqual(schema["proofLabels"], build_work_report.PROOF_KINDS)

    def test_page_sorts_findings_and_shows_criterion_after_impact(self):
        _, _, embedded, _ = self.build_page(make_valid_review())
        findings = embedded["sections"]["robustness"]["findings"]
        self.assertEqual([finding["id"] for finding in findings], ["R2", "R1"])
        self.assertEqual(findings[1]["impact"], "The first level stalls on low-end devices. "
                                                "Criterion: Unit cap per wave (source: docs/budget.md § Waves)")

    def test_page_lists_judgement_before_questions_and_counts_both_in_next_line(self):
        _, _, embedded, _ = self.build_page(make_valid_review())
        self.assertEqual(embedded["questions"], [
            f"{LEVEL_FILE}:5: Wave pacing feels slow. Criterion: Pacing (source: docs/design.md § Flow)",
            "Keep the old boss wave?",
        ])
        self.assertEqual(embedded["next"], "Fix: /hey-review-my-work-fix all or /hey-review-my-work-fix R1 LD1; "
                                           "Judgement: 2 open, listed above")

    def test_page_embeds_coverage_and_files_judged_from_work_folder(self):
        write_state(self.folder, mode="diff")
        data = make_valid_review()
        data["excluded"] = {"tools/spawn.py": "code, reviewed by hey-review-my-code"}
        _, _, embedded, _ = self.build_page(data)
        self.assertEqual(embedded["coverage"], {"read": 2, "total": 2, "code": 1,
                                                "excluded": {"tools/spawn.py": "code, reviewed by hey-review-my-code"}})
        self.assertEqual(embedded["areaCoverage"],
                         [{"area": area, "judged": 2, "total": 2} for area in data["areas"]])

    def test_output_numbers_findings_as_the_page_does(self):
        result, _, _, _ = self.build_page(make_valid_review())
        self.assertEqual(result.stdout.splitlines()[1:], [
            "chat numbers:",
            "3. Robustness",
            "  3.1 R2 Blocker: Finding R2",
            "  3.2 R1 Minor: Finding R1",
            "8. Level design",
            "  8.1 LD1 Should fix: Finding LD1",
        ])

    def test_labels_override_section_titles_and_page_texts(self):
        data = make_valid_review()
        data["language"] = "de"
        data["labels"] = {"sections": {"clarity": "Klarheit"},
                          "page": {"criterion": "Kriterium: {name} (Quelle: {source})"}}
        _, page, embedded, schema = self.build_page(data)
        self.assertIn('<html lang="de"', page)
        self.assertEqual(schema["sections"][5]["title"], "Klarheit")
        self.assertTrue(embedded["sections"]["robustness"]["findings"][0]["impact"].endswith(
            "Kriterium: Unit cap per wave (Quelle: docs/budget.md § Waves)"))

    def test_labels_option_prints_defaults(self):
        result = self.run_script("--labels")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), json.loads(json.dumps(build_work_report.DEFAULT_LABELS)))


if __name__ == "__main__":
    unittest.main()
