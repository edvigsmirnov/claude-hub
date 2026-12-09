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


def make_valid_review():
    sections = {
        section["id"]: {"checked": [f"{section['title']} checked."], "findings": []}
        for section in build_report.SECTIONS
    }
    sections["security"] = {"applies": False, "reason": "No input, network or file handling changed."}
    sections["tests"].update(testCount=12, mutations=[
        {"group": "Session cache", "change": "src/app.py:3 returns early", "command": "make test",
         "result": "caught"},
    ])
    sections["bugs"]["findings"] = [make_finding("B1", "nit"), make_finding("B2", "blocker", status="fixed")]
    sections["design"]["findings"] = [make_finding("D1", "should-fix", origin="pre-existing",
                                                   proof={"method": "code", "command": "rg x", "output": "a:1"})]
    return {
        "title": "repo feature review </script><!--",
        "summary": "One fixed blocker.",
        "range": "origin/main...feature",
        "verdict": "ship",
        "sections": sections,
        "questions": ["Keep the old endpoint?"],
        "verification": [{"command": "make test", "result": "12 passed"}],
        "groups": [{"name": "Session cache", "files": ["src/app.py", "tests/test_app.py"],
                    "judged": {"bugs": ["src/app.py", "tests/test_app.py"], "naming": ["src/app.py"]}}],
        "areas": ["task", "bugs", "tests", "design", "integration", "simplicity", "comments", "naming"],
        "areasSkipped": {"security": "No input, network or file handling changed."},
    }


GERMAN = {
    "language": "de",
    "labels": {
        "page": {
            "commands": "Ausgeführte Befehle",
            "mutations": "Mutationen: {count} gegen {tests} Tests, {caught} erkannt, {survived} überlebt, "
                         "{notRun} nicht ausgeführt",
            "caught": "erkannt",
            "notRun": "Nicht ausgeführt: {reason}",
            "next": "Weiter:",
            "nextFix": "Beheben: {command} all oder {command} {ids}",
            "nextQuestions": "Fragen: {count} offen, oben aufgeführt",
            "nothingOpen": "Nichts offen",
        },
        "sections": {"bugs": "Fehler und Versäumnisse"},
        "severities": {"should-fix": "Beheben"},
        "verdicts": {"fix-first": "Vor dem Merge beheben"},
    },
}


def write_state(folder, **changes):
    files = [
        {"path": "src/app.py", "class": "source"},
        {"path": "src/cli.py", "class": "source"},
        {"path": "tests/test_app.py", "class": "test"},
        {"path": "README.md", "class": "docs"},
    ]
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
    ("judged not an object", lambda data: data["groups"][0].update(judged=["bugs"]),
     "groups[0].judged: must be an object of area id and the group files it judged"),
    ("judged unknown area", lambda data: data["groups"][0]["judged"].update(style=["src/app.py"]),
     "groups[0].judged.style: unknown area"),
    ("judged not a list", lambda data: data["groups"][0]["judged"].update(bugs="src/app.py"),
     "groups[0].judged.bugs: must be a list of paths"),
    ("judged outside group", lambda data: data["groups"][0]["judged"]["naming"].append("src/other.py"),
     "groups[0].judged.naming: paths not in the group (1):\n  src/other.py"),
    ("unknown area", lambda data: data["areas"].append("style"), "areas: unknown area 'style'"),
    ("required area skipped", lambda data: data["areasSkipped"].update(bugs="x"),
     "areasSkipped.bugs: only security and tests may be skipped"),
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
    ("required section left out", lambda data: data["sections"].update(bugs={"applies": False, "reason": "x"}),
     "sections.bugs.applies: only security and tests"),
    ("left out without reason", lambda data: data["sections"]["security"].pop("reason"),
     "sections.security.reason: missing text"),
    ("left out with findings", lambda data: data["sections"]["security"].update(findings=[make_finding("X1")]),
     "sections.security.findings: a section that does not apply"),
    ("id prefix", lambda data: data["sections"]["bugs"]["findings"][0].update(id="D7"),
     "must be B and a number in bugs"),
    ("duplicate id", lambda data: data["sections"]["bugs"]["findings"][1].update(id="B1"), "duplicate id B1"),
    ("bad severity", lambda data: data["sections"]["bugs"]["findings"][0].update(severity="major"),
     "severity: must be one of"),
    ("bad location", lambda data: data["sections"]["bugs"]["findings"][0].update(location="src/app.py"),
     "must be path:line or path:line-line"),
    ("bad also location", lambda data: data["sections"]["bugs"]["findings"][0].update(also=["src/b.py:x"]),
     "also[0]: 'src/b.py:x' must be path:line"),
    ("bad proof method", lambda data: data["sections"]["bugs"]["findings"][0]["proof"].update(method="hunch"),
     "proof.method: must be one of"),
    ("bug proven by code", lambda data: data["sections"]["bugs"]["findings"][0]["proof"].update(method="code"),
     "a bug needs a run proof"),
    ("empty proof output", lambda data: data["sections"]["bugs"]["findings"][0]["proof"].update(output=""),
     "proof.output: missing text"),
    ("empty proof command", lambda data: data["sections"]["bugs"]["findings"][0]["proof"].pop("command"),
     "proof.command: missing text"),
    ("no solutions", lambda data: data["sections"]["bugs"]["findings"][0].update(solutions=[]),
     "solutions: at least one solution required"),
    ("solution without title", lambda data: data["sections"]["bugs"]["findings"][0]["solutions"][0].pop("title"),
     "solutions[0].title: missing text"),
    ("solution without verified",
     lambda data: data["sections"]["bugs"]["findings"][0]["solutions"][0].pop("verified"),
     "solutions[0].verified: missing text"),
    ("not run without reason",
     lambda data: data["sections"]["bugs"]["findings"][0]["solutions"][0].update(verified="Not run"),
     "write 'Not run: <reason>'"),
    ("missing patch file",
     lambda data: data["sections"]["bugs"]["findings"][0]["solutions"][0].update(patch="fixes/B1.patch"),
     "no file fixes/B1.patch"),
    ("bad origin", lambda data: data["sections"]["bugs"]["findings"][0].update(origin="old"),
     "origin: must be one of"),
    ("bad status", lambda data: data["sections"]["bugs"]["findings"][0].update(status="done"),
     "status: must be one of"),
    ("ship with open blocker", lambda data: data["sections"]["bugs"]["findings"][1].update(status="open"),
     "verdict: ship with open blocker or should-fix findings B2"),
    ("finding not an object", lambda data: data["sections"]["task"].update(findings=["T1"]),
     "findings[0]: must be an object"),
    ("finding without impact", lambda data: data["sections"]["bugs"]["findings"][0].pop("impact"),
     "findings[0].impact: missing text"),
    ("long finding title", lambda data: data["sections"]["bugs"]["findings"][0].update(title=" ".join(["word"] * 13)),
     "findings[0].title: 13 words, at most 12"),
    ("long problem sentence",
     lambda data: data["sections"]["bugs"]["findings"][0].update(problem="Short one. " + " ".join(["word"] * 26) + "."),
     "findings[0].problem: sentence of 26 words, at most 25: 'word word word word word word ...'"),
    ("long impact clause", lambda data: data["sections"]["bugs"]["findings"][0].update(
        impact=" ".join(["word"] * 10) + "; " + " ".join(["word"] * 26)),
     "findings[0].impact: sentence of 26 words"),
    ("solution without reason",
     lambda data: data["sections"]["bugs"]["findings"][0]["solutions"][0].pop("reason"),
     "solutions[0].reason: missing text"),
    ("solution with old detail",
     lambda data: data["sections"]["bugs"]["findings"][0]["solutions"][0].update(detail="Why."),
     "solutions[0].detail: replaced by reason"),
    ("long solution title",
     lambda data: data["sections"]["bugs"]["findings"][0]["solutions"][0].update(title=" ".join(["fix"] * 13)),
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

    def test_word_limits_count_at_whitespace_and_split_only_at_sentence_ends(self):
        data = make_valid_review()
        finding = data["sections"]["bugs"]["findings"][0]
        finding["title"] = " ".join(["word"] * 12)
        finding["problem"] = "`review.py:77` and `a.b.c` stay in one sentence " + " ".join(["word"] * 16) + "."
        finding["impact"] = "Eine Aufzählung ohne Leerzeichen bleibt ungeprüft: " + "語" * 200
        data["summary"] = "First sentence. Second sentence ends without a stop"
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_existing_patch_and_not_run_reason_pass(self):
        data = make_valid_review()
        (self.folder / "fixes").mkdir()
        (self.folder / "fixes" / "B1.patch").write_text("diff\n")
        solution = data["sections"]["bugs"]["findings"][0]["solutions"][0]
        solution.update(patch="fixes/B1.patch", verified="Not run: needs the device build.")
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_pre_existing_should_fix_allows_ship(self):
        data = make_valid_review()
        self.assertEqual(data["sections"]["design"]["findings"][0]["origin"], "pre-existing")
        self.assertEqual(build_report.validate(data, self.folder), [])

    def test_work_folder_state_requires_every_source_and_test_file_read(self):
        write_state(self.folder, test_map=TEST_MAP)
        data = add_test_map(make_valid_review())
        data["groups"][0]["files"].remove("src/cli.py")
        problems = build_report.validate(data, self.folder)
        self.assertEqual(problems, ["triage: source and test files in no group and not excluded (1):\n  src/cli.py"])
        data["excluded"] = {"src/cli.py": "entry point stub, no logic"}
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
        self.assertEqual(build_report.validate(data, self.folder), [])
        mutation["result"] = "survived"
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
        self.assertEqual([finding["id"] for finding in data["sections"]["bugs"]["findings"]], ["B2", "B1"])
        schema = json.loads(re.search(r"const SCHEMA = (.*?);\n", page).group(1))
        self.assertEqual([section["letter"] for section in schema["sections"]], list("TBXQDISCN"))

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
                         {"read": 2, "total": 3, "excluded": {"src/cli.py": "entry point stub, no logic"}})

    def test_page_embeds_files_judged_per_area(self):
        data = make_valid_review()
        data["groups"].append({"name": "Login", "files": ["src/login.py"], "judged": {"bugs": ["src/login.py"]}})
        data["sections"]["tests"]["mutations"].append(
            {"group": "Login", "change": "src/login.py:2 returns early", "command": "make test", "result": "caught"})
        self.data_path.write_text(json.dumps(data))
        page_path = self.folder / "report.html"

        result = self.run_script(str(self.data_path), str(page_path))

        self.assertEqual(result.returncode, 0, result.stderr)
        embedded = re.search(r'id="review-data">(.*?)</script>', page_path.read_text(), re.DOTALL).group(1)
        self.assertEqual(json.loads(embedded)["areaCoverage"], [
            {"area": "task", "judged": 0, "total": 3},
            {"area": "bugs", "judged": 3, "total": 3},
            {"area": "design", "judged": 0, "total": 3},
            {"area": "integration", "judged": 0, "total": 3},
            {"area": "simplicity", "judged": 0, "total": 3},
            {"area": "comments", "judged": 0, "total": 3},
            {"area": "naming", "judged": 1, "total": 3},
        ])

    def test_page_is_full_document(self):
        page = build_report.render_page(make_valid_review())
        self.assertTrue(page.startswith("<!DOCTYPE html>\n<html lang=\"en\">"), page[:80])
        head = page[:page.index("</head>")]
        self.assertIn('<meta charset="utf-8">', head)
        self.assertIn('content="width=device-width', head)
        self.assertTrue(page.rstrip().endswith("</body>\n</html>"), page[-80:])

    def test_page_lists_open_findings_and_next_line(self):
        data = make_valid_review()
        data["sections"]["bugs"]["findings"][1]["status"] = "open"
        page = build_report.render_page(data)
        embedded = json.loads(re.search(r'id="review-data">(.*?)</script>', page, re.DOTALL).group(1))
        self.assertEqual(embedded["openFindings"]["bugs"], {
            "blocker": [{"id": "B2", "title": "Finding B2"}], "should-fix": [],
            "nit": [{"id": "B1", "title": "Finding B1"}],
        })
        self.assertEqual(embedded["openFindings"]["security"], {"blocker": [], "should-fix": [], "nit": []})
        self.assertEqual(embedded["next"], "Fix: /hey-review-my-code-fix all or /hey-review-my-code-fix B2 B1 D1; "
                                           "Questions: 1 open, listed above")

    def test_next_line_without_open_findings(self):
        data = build_report.sort_findings(make_valid_review())
        for content in data["sections"].values():
            for finding in content.get("findings", []):
                finding["status"] = "fixed"
        open_findings = build_report.get_open_findings(data)
        self.assertEqual(build_report.get_next_line(open_findings, data["questions"]),
                         "Questions: 1 open, listed above")
        self.assertEqual(build_report.get_next_line(open_findings, []), "Nothing open")

    def test_german_labels_set_language_schema_and_next_line(self):
        data = {**make_valid_review(), **copy.deepcopy(GERMAN)}
        data["sections"]["bugs"]["findings"][1]["status"] = "open"
        data["verdict"] = "fix-first"
        self.assertEqual(build_report.validate(data), [])
        page = build_report.render_page(data)
        self.assertTrue(page.startswith('<!DOCTYPE html>\n<html lang="de">'), page[:80])
        schema = json.loads(re.search(r"const SCHEMA = (.*?);\n", page).group(1))
        self.assertEqual(schema["sections"][1]["title"], "Fehler und Versäumnisse")
        self.assertEqual(schema["sections"][0]["title"], "Task fit and edge cases")
        self.assertEqual(schema["severities"], {"blocker": "Blocker", "should-fix": "Beheben", "nit": "Minor"})
        self.assertEqual(schema["page"]["commands"], "Ausgeführte Befehle")
        self.assertEqual(schema["page"]["problem"], "Problem")
        embedded = json.loads(re.search(r'id="review-data">(.*?)</script>', page, re.DOTALL).group(1))
        self.assertEqual(embedded["next"], "Beheben: /hey-review-my-code-fix all oder /hey-review-my-code-fix B2 B1 D1; "
                                           "Fragen: 1 offen, oben aufgeführt")

    def test_labels_option_prints_every_default(self):
        result = self.run_script("--labels")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), build_report.DEFAULT_LABELS)
        self.assertEqual(set(build_report.DEFAULT_LABELS["sections"]), set(build_report.SECTION_BY_ID))

    def test_sorting_keeps_input_file_order(self):
        original = make_valid_review()
        sorted_copy = build_report.sort_findings(copy.deepcopy(original))
        self.assertEqual([finding["id"] for finding in original["sections"]["bugs"]["findings"]], ["B1", "B2"])
        self.assertEqual([finding["id"] for finding in sorted_copy["sections"]["bugs"]["findings"]], ["B2", "B1"])


SAMPLE = Path(__file__).resolve().parent / "sample" / "review.json"
CHROME = next(filter(None, map(shutil.which, ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"])), None)


def read_sample(**changes):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    data.update(copy.deepcopy(changes))
    assert build_report.validate(data, SAMPLE.parent) == []
    data["coverage"] = {"read": 3, "total": 4, "excluded": {"src/legacy.ts": "removed next release"}}
    return data


def render_dom(data):
    with tempfile.TemporaryDirectory(prefix="report render ") as folder:
        page = Path(folder) / "report.html"
        page.write_text(build_report.render_page(data), encoding="utf-8")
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
        self.assertNotIn("Not run:", report)

    def test_labels_left_out_stay_english(self):
        self.assertIn("<h4>Problem</h4>", self.dom)
        self.assertIn("<h3>1. Task fit and edge cases</h3>", self.dom)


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
        data["areaCoverage"] = [{"area": "bugs", "judged": 4, "total": 4}, {"area": "naming", "judged": 3, "total": 4}]
        cls.dom = render_dom(data)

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
        self.assertEqual(sections, ["bugs", "design", "questions"])
        self.assertIn('<p class="empty" id="no-findings">No findings in: 1. Task fit and edge cases, '
                      "3. Security (Does not apply: No input parsing, network or file handling changed.), "
                      "4. Tests, 6. Integration and conventions, 7. Duplication and simplicity, 8. Comments, "
                      "9. Naming</p>", self.dom)
        self.assertIn('<a href="#no-findings">1. Task fit and edge cases</a>', self.dom)
        self.assertIn('<a href="#bugs">2. Bugs and oversights</a>', self.dom)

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
        self.assertIn("Patch: fixes/B1.patch", evidence)
        self.assertNotIn("token=stale-0042", card.replace(evidence, ""))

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

    def test_coverage_and_not_read_list_render(self):
        self.assertIn("<span>read 3 of 4 source and test files</span>", self.dom)
        self.assertIn("<h4>Not read</h4><ul><li>src/legacy.ts: removed next release</li></ul>", self.dom)

    def test_files_judged_per_area_render_with_section_titles(self):
        self.assertIn("<h4>Files judged per area</h4><ul><li>Bugs and oversights: 4 of 4</li>"
                      "<li>Naming: 3 of 4</li></ul>", self.dom)

    def test_mutations_render_with_test_count(self):
        self.assertIn("<h4>Mutations: 2 run against 42 tests, 1 caught, 0 survived, 1 not run</h4>", self.dom)
        self.assertIn("<li>Session · session.ts:88 drops the refresh call: caught</li>", self.dom)

    def test_cards_show_chat_numbers(self):
        self.assertRegex(self.dom, r'id="D1">.*?>5\.1</span><span class="finding-id">D1<')
        self.assertRegex(self.dom, r'id="B2">.*?>2\.2</span><span class="finding-id">B2<')

    def test_matrix_counts_open_findings_only(self):
        self.assertEqual(self.get_matrix_counts("bugs"), [0, 0, 0])
        self.assertEqual(self.get_matrix_counts("design"), [0, 1, 0])

    def test_matrix_cells_link_open_findings(self):
        self.assertIn('<td class="n-should-fix">1 <a class="finding-link mono" href="#D1" '
                      'title="Cache knows about token expiry rules">D1</a></td>', self.dom)

    def test_page_ends_with_next_line(self):
        self.assertIn('<p class="next"><strong>Next: </strong>Fix: /hey-review-my-code-fix all or '
                      '/hey-review-my-code-fix D1; Questions: 1 open, listed above</p></main>', self.dom)


if __name__ == "__main__":
    unittest.main()
