"""Tests for Classing and the class moves in review_tool/file_classes.py: python3 -m unittest discover -s tests"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from review_tool.file_classes import CODE_CLASSES, Classing, FileClass  # noqa: E402
from review_tool.globs import compile_glob  # noqa: E402
from review_tool.listings.sources import list_head_sources  # noqa: E402
from review_tool.record import read_file_classes, read_file_lenses  # noqa: E402


class ClassMoveTest(unittest.TestCase):
    FILES = [{"path": "config/balance.json", "class": "config"}, {"path": "config/units.json", "class": "config"},
             {"path": "dist/app.js", "class": "source"}]

    def test_later_move_wins_for_the_files_both_globs_match(self):
        moves = [{"glob": "config/**", "class": "data", "reason": "balance tables designers edit"},
                 {"glob": "config/units.json", "class": "config", "reason": "unit loader settings"}]

        classes, problems = read_file_classes(self.FILES, {"classMoves": moves})

        self.assertEqual((classes, problems), ({"config/balance.json": ("data", "work"),
                                                "config/units.json": ("config", "code"),
                                                "dist/app.js": ("source", "code")}, []))

    def test_move_to_a_never_read_class_leaves_the_file_without_a_lens(self):
        moves = [{"glob": "dist/**", "class": "generated", "reason": "bundler output"}]

        lenses, problems = read_file_lenses(self.FILES, {"classMoves": moves})

        self.assertEqual((lenses, problems), ({"config/balance.json": "code", "config/units.json": "code"}, []))


class ClassingTest(unittest.TestCase):
    """Classing names the kind of evidence behind each class, so init can show which classes are guesses."""

    def make_classing(self, files, triage=None):
        """Writes files into a new folder and returns a Classing of that folder, with the triage record if given."""
        temp = tempfile.TemporaryDirectory(prefix="classing-")
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        for relative, content in files.items():
            (folder / relative).parent.mkdir(parents=True, exist_ok=True)
            (folder / relative).write_text(content, encoding="utf-8")
        return Classing(folder, "folder", triage)

    def classify_in_folder(self, files, paths):
        """Writes files into a new folder and returns {path: (class, step, evidence)} for paths."""
        classing = self.make_classing(files)
        return {path: tuple(classing.classify(path))[:3] for path in paths}

    def classify_samples(self, samples, settings=None):
        """Writes settings files into a new folder and returns {path: (class, step, evidence)} of each sample's
        path, classed with the sample as the file's first bytes."""
        classing = self.make_classing(settings or {})
        return {path: tuple(classing.classify(path, sample=sample.encode()))[:3] for path, sample in samples.items()}

    def test_triage_moves_outrank_saved_rules_and_the_later_saved_rule_wins(self):
        rules = [{"glob": "config/**", "class": "data", "reason": "balance tables"},
                 {"glob": "config/loader/**", "class": "config", "reason": "loader settings"},
                 {"glob": "**/package-lock.json", "class": "generated", "reason": "npm lock"},
                 {"glob": "tools/fixtures/**", "class": "test", "reason": "tool test inputs"}]
        moves = [{"glob": "config/units.json", "class": "source", "reason": "a script, not a table"}]
        classing = self.make_classing({".claude/review-criteria/classes.json": json.dumps({"rules": rules})},
                                      {"classMoves": moves})
        paths = ["config/balance.json", "config/loader/paths.json", "config/units.json", "web/package-lock.json",
                 "tools/fixtures/input.txt"]

        classes = {path: tuple(classing.classify(path)) for path in paths}

        self.assertEqual(classes, {
            "config/balance.json": ("data", "project", "project rule config/**", None, set()),
            "config/loader/paths.json": ("config", "project", "project rule config/loader/**", None, set()),
            "config/units.json": ("source", "review", "triage move config/units.json", None, set()),
            "web/package-lock.json": ("generated", "project", "project rule **/package-lock.json", None, {"lock"}),
            "tools/fixtures/input.txt": ("test", "project", "project rule tools/fixtures/**", None, {"fixture"}),
        })

    def test_guess_rule_matches_the_file_it_was_guessed_from(self):
        cases = {
            "Gui/Form1.Designer.cs": "**/*.Designer.cs",
            "Assets/Test_Scene.json": "**/Test_*",
            "web/Order.Spec.rb": "**/*.Spec.*",
            "Tools/App.CSPROJ": "**/*.CSPROJ",
            "app/[slug]/tests/a.json": "app/[[]slug]/tests/**",
        }
        classing = self.make_classing({})
        for path, rule in cases.items():
            with self.subTest(path):
                self.assertEqual(classing.classify(path).rule, rule)
                self.assertIsNotNone(compile_glob(rule).fullmatch(path))

    def test_guess_names_its_rule_and_marks(self):
        classing = self.make_classing({})
        paths = [
            "package-lock.json", "web/app.min.js", "lib/vendor/x/y.js", "src/OrderTest.cs",
            "game/Tests/Fixtures/order.json", "config/balance/units.json", "Shop.csproj", ".github/workflows/ci.yml",
        ]

        classes = {path: tuple(classing.classify(path)) for path in paths}

        self.assertEqual(classes, {
            "package-lock.json": ("generated", "guess", "lock file name", "**/package-lock.json", {"lock"}),
            "web/app.min.js": ("generated", "guess", "generated file ending", "**/*.min.js", set()),
            "lib/vendor/x/y.js": ("generated", "guess", 'folder name "vendor"', "lib/vendor/**", set()),
            "src/OrderTest.cs": ("test", "guess", "test file name", "**/*Test.*", set()),
            "game/Tests/Fixtures/order.json": ("test", "guess", 'folder name "Tests"', "game/Tests/**", {"fixture"}),
            "config/balance/units.json": ("config", "guess", 'folder name "config"', "config/**", set()),
            "Shop.csproj": ("config", "guess", "configuration file suffix", "**/*.csproj", set()),
            ".github/workflows/ci.yml": ("config", "guess", 'folder name ".github"', ".github/**", set()),
        })

    def test_markup_document_under_a_declared_test_root_is_prose(self):
        classes = self.classify_in_folder({"pytest.ini": "[pytest]\ntestpaths = tests\n"},
                                          ["tests/README.md", "tests/expected.txt"])

        self.assertEqual(classes, {
            "tests/README.md": ("prose", "default", "document format"),
            "tests/expected.txt": ("test", "declared", "pytest.ini testpaths"),
        })

    def test_go_testdata_inside_a_module_is_declared_test_data_with_the_fixture_mark(self):
        classing = self.make_classing({"svc/go.mod": "module shop/svc\n"})

        classes = {path: tuple(classing.classify(path)) for path in ["svc/parser/testdata/input.json",
                                                                     "tools/testdata/input.json"]}

        self.assertEqual(classes, {
            "svc/parser/testdata/input.json": ("test", "declared", "go testdata", None, {"fixture"}),
            "tools/testdata/input.json": ("data", "default", "data format", None, set()),
        })

    def test_lock_and_meta_files_inside_a_test_project_are_generated(self):
        classing = self.make_classing({
            "Shop.Verify/Shop.Verify.csproj":
                '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" /></ItemGroup></Project>\n',
        })
        paths = ["Shop.Verify/packages.lock.json", "Shop.Verify/Order.cs.meta", "Shop.Verify/Order.cs"]

        classes = {path: tuple(classing.classify(path)) for path in paths}

        self.assertEqual(classes, {
            "Shop.Verify/packages.lock.json":
                ("generated", "guess", "lock file name", "**/packages.lock.json", {"lock"}),
            "Shop.Verify/Order.cs.meta": ("generated", "guess", "generated file ending", "**/*.meta", set()),
            "Shop.Verify/Order.cs": ("test", "declared", "Shop.Verify/Shop.Verify.csproj test project", None, set()),
        })

    def test_check_neutral_files_are_task_files_and_documents_or_images_classed_prose_or_image(self):
        classing = self.make_classing({})
        cases = {
            ".claude/tasks/x/PLAN.md": True,
            "docs/guide.md": True,
            "tests/README.md": True,
            "assets/logo.png": True,
            "tests/fixtures/expected.md": False,
            "tests/snapshots/home.png": False,
            "requirements.txt": False,
            "src/main.py": False,
        }

        neutral = {path: classing.is_check_neutral(path) for path in cases}

        self.assertEqual(neutral, cases)

    def test_content_signals_class_a_file_that_its_path_leaves_open(self):
        classes = self.classify_samples({
            "api/order.pb.go": "// Code generated by protoc-gen-go. DO NOT EDIT.\npackage api\n",
            "Models/Order.cs": "// <auto-generated>\n//   This code was generated by a tool.\n// </auto-generated>\n"
                               "class Order {}\n",
            "web/order.js": "/*\n * This file is automatically generated.\n */\nexport const order = 1;\n",
            "app/orders.py": "import os\n# @generated\n",
            "Assets/Player.cs.meta": "fileFormatVersion: 2\nguid: 0a1b\n",
            "web/app.js": "var a=" + "1," * 200 + "2;\n",
            "web/app.js.map": '{"version":3,"sources":["a.ts"],"mappings":"AAAA"}\n',
            "checks/orders.py": "import pytest\n\n\ndef test_order():\n    assert True\n",
            "app/helpers.py": "def test_value():\n    return 1\n",
            "web/order.check.ts": "import { describe, it, expect } from 'vitest';\n"
                                  "describe('order', () => { it('adds', () => expect(1).toBe(1)); });\n",
            "web/math.ts": "export const add = (a, b) => a + b;\nif (import.meta.vitest) {\n"
                           "  const { it, expect } = import.meta.vitest;\n  it('adds', () => expect(add(1, 2)).toBe(3));\n}\n",
            "Game/OrderChecks.cs": "using NUnit.Framework;\n\n[TestFixture]\nclass OrderChecks\n{\n    [Test]\n"
                                   "    public void Adds() {}\n}\n",
            "app/OrderCheck.php": "<?php\nclass OrderCheck extends \\PHPUnit\\Framework\\TestCase {}\n",
        })

        generated_comment = ("generated", "content", "generated-code comment")
        test_definitions = ("test", "content", "test definitions")
        self.assertEqual(classes, {
            "api/order.pb.go": generated_comment,
            "Models/Order.cs": generated_comment,
            "web/order.js": generated_comment,
            "app/orders.py": ("source", "default", ""),
            "Assets/Player.cs.meta": ("generated", "content", "Unity .meta file"),
            "web/app.js": ("generated", "content", "minified"),
            "web/app.js.map": ("generated", "content", "source map"),
            "checks/orders.py": test_definitions,
            "app/helpers.py": ("source", "default", ""),
            "web/order.check.ts": test_definitions,
            "web/math.ts": ("source", "default", ""),
            "Game/OrderChecks.cs": test_definitions,
            "app/OrderCheck.php": test_definitions,
        })

    def test_words_about_other_generated_files_leave_a_file_handwritten(self):
        classes = self.classify_samples({
            "docs/clients.md": "# Automatically generated clients\n\nWe write the retry layer by hand.\n",
            "docs/api.md": "<!-- Automatically generated by docgen. -->\n# API\n",
            "app/check.py": '"""\nSuch scripts are automatically generated and cannot contain markers.\n"""\n',
            "app/tables.py": "# Automatically generated by scripts/make_tables.py.\nTABLES = {}\n",
            "app/tokens.py": "# DO NOT MODIFY: automatically generated code\nTOKENS = []\n",
            "app/nodes.py": '"""\nThis module was auto-generated from nodes.cfg.\n"""\n',
        })

        generated_comment = ("generated", "content", "generated-code comment")
        self.assertEqual(classes, {
            "docs/clients.md": ("prose", "default", "document format"),
            "docs/api.md": generated_comment,
            "app/check.py": ("source", "default", ""),
            "app/tables.py": generated_comment,
            "app/tokens.py": generated_comment,
            "app/nodes.py": generated_comment,
        })

    def test_declarations_win_over_content_signals(self):
        classes = self.classify_samples({
            "Models/Order.cs": "// <auto-generated />\nclass Order {}\n",
            "tests/values.py": "# @generated\nVALUES = [1]\n",
        }, settings={
            ".editorconfig": "[*.cs]\ngenerated_code = false\n",
            "pytest.ini": "[pytest]\ntestpaths = tests\n",
        })

        self.assertEqual(classes, {
            "Models/Order.cs": ("source", "default", ""),
            "tests/values.py": ("test", "declared", "pytest.ini testpaths"),
        })

    def test_refine_corrects_a_path_class_only_where_content_ranks_higher(self):
        classing = Classing(Path(tempfile.gettempdir()) / "no-such-classing-folder", "folder")
        sample = b"import pytest\n\ndef test_order():\n    assert True\n"
        cases = {
            "guess": (FileClass("generated", "guess", "generated folder name"), ("test", "content")),
            "default": (FileClass("source", "default", ""), ("test", "content")),
            "declared": (FileClass("source", "declared", "x"), ("source", "declared")),
            "fact": (FileClass("binary", "fact", "binary content"), ("binary", "fact")),
        }
        for step, (path_class, expected) in cases.items():
            with self.subTest(step):
                refined = classing.refine(path_class, "app/orders.py", sample)
                self.assertEqual((refined.name, refined.step), expected)

    def test_folder_scan_leaves_out_a_file_its_content_shows_generated_and_counts_it(self):
        temp = tempfile.TemporaryDirectory(prefix="classing-")
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        (folder / "src").mkdir()
        (folder / "src/order.py").write_text("ORDER = 1\n")
        (folder / "src/model.py").write_text("# Code generated by schema-gen. DO NOT EDIT.\nORDER = 2\n")
        state = {"root": str(folder), "root_kind": "folder", "paths": []}

        sources, left_out = list_head_sources(state, None, CODE_CLASSES, Classing(folder, "folder"))

        self.assertEqual([path for path, _content in sources], ["src/order.py"])
        self.assertEqual(left_out, {"generated files": 1})

    def test_jest_test_match_in_package_json_declares_tests_and_replaces_the_default_names(self):
        classes = self.classify_in_folder({
            "package.json": '{"name": "shop", "jest": {"testMatch": ["**/checks/**/*.js"]}}\n',
            "checks/order.js": "test('order', () => {});\n",
            "src/order.test.js": "test('order', () => {});\n",
        }, ["checks/order.js", "src/order.test.js"])

        self.assertEqual(classes, {
            "checks/order.js": ("test", "declared", "package.json testMatch"),
            "src/order.test.js": ("test", "guess", "test file name"),
        })

    def test_jest_script_configuration_gives_literal_roots_and_extended_globs(self):
        classes = self.classify_in_folder({
            "jest.config.ts": (
                "import type { Config } from 'jest';\n"
                "// testMatch: ['**/*.js'] is the old setting\n"
                "const config: Config = {\n"
                "  roots: ['<rootDir>/web'],\n"
                "  testMatch: ['<rootDir>/web/**/?(*.)+(check).[jt]s?(x)'],\n"
                "};\n"
                "export default config;\n"
            ),
            "web/cart/order.check.tsx": "it('orders', () => {});\n",
            "lib/order.check.ts": "export const order = 1;\n",
        }, ["web/cart/order.check.tsx", "lib/order.check.ts"])

        self.assertEqual(classes, {
            "web/cart/order.check.tsx": ("test", "declared", "jest.config.ts testMatch"),
            "lib/order.check.ts": ("source", "default", ""),
        })

    def test_jest_test_match_that_is_not_literal_falls_back_to_the_default_names(self):
        classes = self.classify_in_folder({
            "jest.config.js": "const patterns = ['**/*.check.js'];\nmodule.exports = { testMatch: patterns };\n",
            "src/order.check.js": "test('order', () => {});\n",
            "src/order.test.js": "test('order', () => {});\n",
        }, ["src/order.check.js", "src/order.test.js"])

        self.assertEqual(classes, {
            "src/order.check.js": ("source", "default", ""),
            "src/order.test.js": ("test", "runner", "jest.config.js testMatch not literal: jest default test files"),
        })

    def test_jest_test_regex_matches_the_path_as_jest_matches_an_absolute_one(self):
        classes = self.classify_in_folder({
            "jest.config.json": '{"testRegex": "/__checks__/.*\\\\.js$"}\n',
            "__checks__/order.js": "test('order', () => {});\n",
            "src/order.js": "export const order = 1;\n",
        }, ["__checks__/order.js", "src/order.js"])

        self.assertEqual(classes, {
            "__checks__/order.js": ("test", "declared", "jest.config.json testRegex"),
            "src/order.js": ("source", "default", ""),
        })

    def test_vitest_include_of_the_test_section_declares_tests_and_coverage_include_does_not(self):
        classes = self.classify_in_folder({
            "vite.config.ts": (
                "export default defineConfig({\n"
                "  plugins: [react()],\n"
                "  test: {\n"
                "    include: ['checks/**/*.ts'],\n"
                "    coverage: { include: ['src/**'] },\n"
                "  },\n"
                "});\n"
            ),
            "checks/order.ts": "it('orders', () => {});\n",
            "src/order.ts": "export const order = 1;\n",
        }, ["checks/order.ts", "src/order.ts"])

        self.assertEqual(classes, {
            "checks/order.ts": ("test", "declared", "vite.config.ts include"),
            "src/order.ts": ("source", "default", ""),
        })

    def test_vite_configuration_without_test_section_leaves_the_default_names(self):
        classes = self.classify_in_folder({
            "vite.config.ts": "export default defineConfig({ plugins: [react()] });\n",
            "src/order.test.ts": "it('orders', () => {});\n",
        }, ["src/order.test.ts"])

        self.assertEqual(classes, {"src/order.test.ts": ("test", "runner", "jest and vitest default test files")})

    def test_runner_default_names_hold_only_for_their_own_language(self):
        classes = self.classify_in_folder({
            "svc/go.mod": "module shop/svc\n",
            "svc/order_test.go": "package svc\n",
            "tools/order_test.go": "package tools\n",
            "app/test_orders.py": "def test_order():\n    assert True\n",
            "app/conftest.py": "import pytest\n",
            "web/__tests__/order.js": "test('order', () => {});\n",
            "lib/test_orders.rb": "class TestOrders; end\n",
        }, ["svc/order_test.go", "tools/order_test.go", "app/test_orders.py", "app/conftest.py",
            "web/__tests__/order.js", "lib/test_orders.rb"])

        self.assertEqual(classes, {
            "svc/order_test.go": ("test", "runner", "go *_test.go"),
            "tools/order_test.go": ("test", "guess", "test file name"),
            "app/test_orders.py": ("test", "runner", "pytest default test_*.py, *_test.py"),
            "app/conftest.py": ("test", "runner", "pytest conftest.py"),
            "web/__tests__/order.js": ("test", "runner", "jest and vitest default test files"),
            "lib/test_orders.rb": ("test", "guess", "test file name"),
        })

    def test_pytest_configuration_replaces_the_default_names_under_its_folder(self):
        classes = self.classify_in_folder({
            "lib/pytest.ini": "[pytest]\npython_files = check_*.py\n",
            "lib/test_orders.py": "def test_order():\n    assert True\n",
            "other/test_stock.py": "def test_stock():\n    assert True\n",
        }, ["lib/test_orders.py", "other/test_stock.py"])

        self.assertEqual(classes, {
            "lib/test_orders.py": ("test", "guess", "test file name"),
            "other/test_stock.py": ("test", "runner", "pytest default test_*.py, *_test.py"),
        })

    def test_jest_settings_that_leave_files_out_keep_them_out_of_the_tests(self):
        cases = {
            "negated testMatch": '"testMatch": ["**/checks/**/*.js", "!**/checks/support/**"]',
            "testPathIgnorePatterns":
                '"testMatch": ["**/checks/**/*.js"], "testPathIgnorePatterns": ["<rootDir>/checks/support/"]',
        }
        for name, options in cases.items():
            with self.subTest(name):
                classes = self.classify_in_folder({
                    "package.json": f'{{"jest": {{{options}}}}}\n',
                    "checks/order.js": "test('order', () => {});\n",
                    "checks/support/clock.js": "export const now = 1;\n",
                }, ["checks/order.js", "checks/support/clock.js"])

                self.assertEqual(classes, {
                    "checks/order.js": ("test", "declared", "package.json testMatch"),
                    "checks/support/clock.js": ("source", "default", ""),
                })

    def test_vitest_exclude_keeps_files_out_of_the_tests(self):
        classes = self.classify_in_folder({
            "vitest.config.ts": "export default defineConfig({\n"
                                "  test: { include: ['checks/**/*.ts'], exclude: ['checks/support/**'] },\n});\n",
        }, ["checks/order.ts", "checks/support/clock.ts"])

        self.assertEqual(classes, {
            "checks/order.ts": ("test", "declared", "vitest.config.ts include"),
            "checks/support/clock.ts": ("source", "default", ""),
        })

    def test_declaration_wins_over_a_runner_default_of_another_settings_file(self):
        classes = self.classify_in_folder({
            "package.json": '{"jest": {}}\n',
            "vitest.config.ts": "export default defineConfig({ test: { include: ['src/**/*.test.js'] } });\n",
        }, ["src/order.test.js"])

        self.assertEqual(classes, {"src/order.test.js": ("test", "declared", "vitest.config.ts include")})

    def test_cargo_package_without_autotests_declares_no_tests_folder(self):
        classes = self.classify_in_folder({
            "engine/Cargo.toml": '[package]\nname = "engine"\nautotests = false\n',
        }, ["engine/tests/smoke.rs"])

        self.assertEqual(classes, {"engine/tests/smoke.rs": ("test", "guess", 'folder name "tests"')})

    def test_sonar_tests_of_the_repository_root_without_inclusions_declare_nothing(self):
        classes = self.classify_in_folder({"sonar-project.properties": "sonar.tests=.\n"}, ["app/main.py"])

        self.assertEqual(classes, {"app/main.py": ("source", "default", "")})

    def test_later_editorconfig_section_wins(self):
        classes = self.classify_in_folder({
            ".editorconfig": "[*.cs]\ngenerated_code = true\n\n[src/*.cs]\ngenerated_code = false\n",
        }, ["src/Main.cs", "gen/Model.cs"])

        self.assertEqual(classes, {
            "src/Main.cs": ("source", "default", ""),
            "gen/Model.cs": ("generated", "declared", ".editorconfig generated_code"),
        })

    def test_unity_folder_joins_the_test_assembly_it_references_by_name(self):
        classes = self.classify_in_folder({
            "Assets/Verify/Verify.asmdef": '{"name": "Game.Verify", "defineConstraints": ["UNITY_INCLUDE_TESTS"]}\n',
            "Assets/More/More.asmref": '{"reference": "Game.Verify"}\n',
        }, ["Assets/More/Clock.cs"])

        self.assertEqual(classes, {"Assets/More/Clock.cs": (
            "test", "declared", "Assets/More/More.asmref reference to test assembly Assets/Verify/Verify.asmdef")})

    def test_class_comes_with_the_kind_of_evidence_that_decided_it(self):
        cases = [
            ("package-lock.json", False, None, ("generated", "guess")),
            ("lib/vendor/x.js", False, None, ("generated", "guess")),
            ("tests/helpers.py", False, None, ("test", "guess")),
            ("tests/blob.bin", True, None, ("binary", "fact")),
            ("config/app.json", False, None, ("config", "guess")),
            ("docs/guide.md", False, None, ("prose", "default")),
            ("data/levels.csv", False, None, ("data", "default")),
            ("src/main.py", False, None, ("source", "default")),
            ("deps/lib", False, "submodule", ("submodule", "fact")),
        ]
        classing = self.make_classing({})
        for path, binary, kind, expected in cases:
            with self.subTest(path):
                file_class = classing.classify(path, binary, kind)
                self.assertEqual((file_class.name, file_class.step), expected)


if __name__ == "__main__":
    unittest.main()
