"""Tests for review_tool/file_classes.py: python3 -m unittest discover -s tests"""
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path

from review_case import CODE_AREAS, CODE_PROFILE, SCRIPT, OtherWorkScriptTest, OtherWorkTriageBase, RepositoryTestCase
from review_tool.file_classes import CODE_CLASSES, Classing
from review_tool.listings.sources import find_words
from review_tool.runner_settings import tomllib
from review_tool.source_tests import read_test_files


class ReviewedFileClassTest(RepositoryTestCase):
    def test_file_classes(self):
        self.write("tests/helpers.py", "X = 1\n")
        self.write("web/button.spec.ts", "it()\n")
        self.write("Assets/PlayerTests.cs", "class PlayerTests {}\n")
        self.write("package-lock.json", "{}\n")
        self.write("Assets/Player.cs.meta", "guid: 1\n")
        self.write("config/settings.yaml", "a: 1\n")
        self.write("config/README.md", "# Settings\n")
        self.write("app/config/routes.py", "ROUTES = []\n")
        self.write("icon.png", "\0binary")
        self.write("tests/snapshots/menu.png", "\0binary")
        self.write("tests/fixtures/blob.bin", "\0binary")
        self.write("art/brush.psd", "\0binary")
        self.write("src/latest.py", "X = 1\n")
        self.write("package.json", "{}\n")
        self.write("web/tsconfig.base.json", "{}\n")
        self.write("Dockerfile", "FROM scratch\n")
        self.write("Assets/Game.asmdef", "{}\n")
        self.write(".github/workflows/ci.yml", "on: push\n")
        self.write("Server/appsettings.Development.json", "{}\n")
        self.write("docs/guide.md", "# Guide\n")
        self.write("data/level 1.json", "{}\n")
        _work, state = self.init_review()
        classes = {entry["path"]: (entry["class"], entry["lens"]) for entry in state["files"]}
        self.assertEqual(classes["tests/helpers.py"], ("test", "code"))
        self.assertEqual(classes["web/button.spec.ts"], ("test", "code"))
        self.assertEqual(classes["Assets/PlayerTests.cs"], ("test", "code"))
        self.assertEqual(classes["tests/snapshots/menu.png"], ("test", "code"))
        self.assertEqual(classes["tests/fixtures/blob.bin"], ("binary", None))
        self.assertEqual(classes["package-lock.json"], ("generated", None))
        self.assertEqual(classes["Assets/Player.cs.meta"], ("generated", None))
        self.assertEqual(classes["config/settings.yaml"], ("config", "code"))
        self.assertEqual(classes["config/README.md"], ("prose", "work"))
        self.assertEqual(classes["app/config/routes.py"], ("source", "code"))
        self.assertEqual(classes["package.json"], ("config", "code"))
        self.assertEqual(classes["web/tsconfig.base.json"], ("config", "code"))
        self.assertEqual(classes["Dockerfile"], ("config", "code"))
        self.assertEqual(classes["Assets/Game.asmdef"], ("config", "code"))
        self.assertEqual(classes[".github/workflows/ci.yml"], ("config", "code"))
        self.assertEqual(classes["Server/appsettings.Development.json"], ("config", "code"))
        self.assertEqual(classes["icon.png"], ("image", "work"))
        self.assertEqual(classes["art/brush.psd"], ("binary", None))
        self.assertEqual(classes["docs/guide.md"], ("prose", "work"))
        self.assertEqual(classes["data/level 1.json"], ("data", "work"))
        self.assertEqual(classes["src/latest.py"], ("source", "code"))

    def test_unity_text_assets_are_data_not_source(self):
        paths = ["Assets/Intro.playable", "Assets/Day.lighting", "Assets/Water.shadergraph",
                 "Assets/Grass.terrainlayer", "Assets/Run.overridecontroller", "Assets/Map.rendertexture"]
        for path in paths:
            self.write(path, "%YAML 1.1\nm_Name: Intro\n")
        _work, state = self.init_review()
        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(classes.get(path), "data")

    def test_init_classes_compound_test_folders_as_tests(self):
        paths = {
            "functionaltests/helpers/Request.php": "test",
            "Assets/EditorTests/Spawn.cs": "test",
            "app/unit_tests/check.py": "test",
            "web/e2e/login.ts": "test",
            "application/helpers/url_helper.php": "source",
            "maps/map_ydtest/Loader.cs": "source",
            "Assets/Latests/Spawn.cs": "source",
        }
        for path in paths:
            self.write(path, "x\n")

        _work, state = self.init_review("--whole")

        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        self.assertEqual({path: classes.get(path) for path in paths}, paths)

    def test_submodule_pointer_is_its_own_class_and_needs_no_group(self):
        sub = self.repo / "sub"
        self.git(self.top, "init", "--quiet", str(sub))
        self.write("lib.py", "LIB = 1\n", folder=sub)
        self.git(sub, "add", "-A")
        self.git(sub, "commit", "--quiet", "-m", "one")
        self.commit("work with submodule")
        self.write("lib.py", "LIB = 2\n", folder=sub)
        self.git(sub, "commit", "--quiet", "-am", "two")
        self.write("src/app.py", "def run():\n    return 7\n")
        work, state = self.init_review("--base", "HEAD")
        review = {"task": "Return 7.", "areas": CODE_AREAS, "profile": CODE_PROFILE, "reportPage": True,
                  "groups": [{"name": "app", "files": ["src/app.py"]}]}
        (work / "review.json").write_text(json.dumps(review))

        self.assertEqual({entry["path"]: entry["class"] for entry in state["files"]},
                         {"sub": "submodule", "src/app.py": "source"})
        self.assertIn("read 1 of 1 files: code 1 of 1; excluded: 0", self.review("mark", "triage"))
        self.assertEqual(self.review("new-names").splitlines(), ["new names: 0 declared on added lines, 0 new words"])

    def test_new_file_over_two_megabytes_is_unread_binary_in_every_mode(self):
        self.write("src/large.py", "X = 1\n" * 360_000)
        for arguments in (["--base", "HEAD"], ["--whole", "--path", "src/large.py"]):
            with self.subTest(arguments=arguments):
                output = self.review("init", *arguments)
                work = Path(output.splitlines()[0].removeprefix("work dir: "))
                files = {entry["path"]: entry for entry in json.loads((work / "state.json").read_text())["files"]}

                self.assertEqual((files["src/large.py"]["class"], files["src/large.py"]["binary"]), ("binary", True))
                self.assertIn("  src/large.py  (over 2 MB, not read)", output)

    def test_text_file_marked_minus_diff_is_read_as_source(self):
        self.write(".gitattributes", "hidden.py -diff\n")
        self.write("hidden.py", "HIDDEN_DIFF_NAME = 1\n")
        _work, state = self.init_review("--base", "HEAD", "--path", "hidden.py")

        output = self.review("new-names")

        self.assertEqual([(entry["class"], entry["added"], entry["binary"]) for entry in state["files"]],
                         [("source", 1, False)])
        self.assertEqual(output.splitlines(), [
            "new names: 1 declared on added lines, 1 new words",
            "  HIDDEN_DIFF_NAME  constant  new word  uses 0  hidden.py:1",
        ])

    def test_utf16_source_with_byte_order_mark_is_source(self):
        (self.repo / "src/wide.cs").write_bytes("class Wide {}\n".encode("utf-16"))
        for arguments in (["--base", "HEAD", "--path", "src/wide.cs"], ["--whole", "--path", "src/wide.cs"]):
            with self.subTest(arguments=arguments):
                _work, state = self.init_review(*arguments)

                self.assertEqual([(entry["class"], entry["added"], entry["binary"]) for entry in state["files"]],
                                 [("source", 1, False)])

    @unittest.skipIf(sys.platform == "win32", "symlinks need Developer Mode on Windows")
    def test_symlink_is_its_own_class_in_every_mode(self):
        os.symlink("app.py", self.repo / "src/app link.py")
        for arguments in (["--base", "HEAD", "--path", "src/app link.py"], ["--whole", "--path", "src/app link.py"]):
            with self.subTest(arguments=arguments):
                _work, state = self.init_review(*arguments)

                self.assertEqual([(entry["path"], entry["class"]) for entry in state["files"]],
                                 [("src/app link.py", "link")])


class OtherWorkInitTest(OtherWorkScriptTest):
    def test_branch_review_lists_files_changed_since_the_base(self):
        work, state = self.init_work()

        self.assertEqual(work.parent, self.repo / ".git" / "hey-review-my-work")
        self.assertEqual((state["mode"], state["base_ref"], state["root"]), ("diff", "main", str(self.repo)))
        self.assertEqual([entry["path"] for entry in state["files"]], ["data/level 1.json"])

    def test_since_head_reviews_only_uncommitted_changes(self):
        self.write(self.repo, "docs/design.md", "# Design\n\nForty-six units.\n")

        _work, state = self.init_work("--since", "HEAD")

        self.assertEqual([entry["path"] for entry in state["files"]], ["docs/design.md"])

    def test_whole_review_lists_every_file(self):
        _work, state = self.init_work("--whole")

        self.assertEqual(state["mode"], "whole")
        self.assertEqual({entry["path"] for entry in state["files"]}, {"docs/design.md", "data/level 1.json"})

    def test_generated_attribute_makes_the_file_generated(self):
        self.write(self.repo, ".gitattributes", "data/*.json linguist-generated\n")

        _work, state = self.init_work("--whole")

        classes = {entry["path"]: entry["class"] for entry in state["files"]}
        self.assertEqual(classes, {".gitattributes": "config", "docs/design.md": "prose",
                                   "data/level 1.json": "generated"})

    def init_classes(self, files, *args):
        for relative, content in files.items():
            self.write(self.repo, relative, content)
        _work, state = self.init_work("--whole", *args)
        return {entry["path"]: entry["class"] for entry in state["files"]}

    def test_unset_vendored_attribute_makes_a_vendor_folder_reviewed(self):
        classes = self.init_classes({
            ".gitattributes": "vendor/ours/** -linguist-vendored\n",
            "vendor/ours/lib.py": "X = 1\n",
            "vendor/theirs/lib.py": "Y = 1\n",
        }, "--path", "vendor")

        self.assertEqual(classes, {"vendor/ours/lib.py": "source", "vendor/theirs/lib.py": "generated"})

    def test_documentation_attribute_makes_a_document_in_a_test_folder_prose(self):
        classes = self.init_classes({
            ".gitattributes": "tests/guide.txt linguist-documentation\n",
            "tests/guide.txt": "How the tests run\n",
            "tests/expected.txt": "Expected output\n",
        }, "--path", "tests")

        self.assertEqual(classes, {"tests/guide.txt": "prose", "tests/expected.txt": "test"})

    def test_editorconfig_generated_code_declares_generated_and_not_generated_files(self):
        classes = self.init_classes({
            "src/.editorconfig": "[Gen/*.cs]\ngenerated_code = true\n\n[*.designer.cs]\ngenerated_code = false\n",
            "src/Gen/Model.cs": "class Model {}\n",
            "src/Form.designer.cs": "partial class Form {}\n",
            "src/Main.cs": "class Main {}\n",
        }, "--path", "src/Gen", "src/Form.designer.cs", "src/Main.cs")

        self.assertEqual(classes, {"src/Gen/Model.cs": "generated", "src/Form.designer.cs": "source",
                                   "src/Main.cs": "source"})

    def test_editorconfig_lookup_stops_at_the_file_that_says_root(self):
        classes = self.init_classes({
            ".editorconfig": "[*.cs]\ngenerated_code = true\n",
            "app/.editorconfig": "root = true\n",
            "app/Main.cs": "class Main {}\n",
            "lib/Model.cs": "class Model {}\n",
        }, "--path", "app/Main.cs", "lib/Model.cs")

        self.assertEqual(classes, {"app/Main.cs": "source", "lib/Model.cs": "generated"})

    def test_sonar_test_settings_declare_the_test_files(self):
        classes = self.init_classes({
            "sonar-project.properties": "sonar.sources=app\nsonar.tests=checks\nsonar.test.inclusions=**/*_check.py\n",
            "checks/order_check.py": "def check_order():\n    assert True\n",
            "checks/helper.py": "VALUE = 1\n",
            "app/main.py": "VALUE = 2\n",
        }, "--path", "checks", "app")

        self.assertEqual(classes, {"checks/order_check.py": "test", "checks/helper.py": "source",
                                   "app/main.py": "source"})

    def test_pytest_testpaths_declare_whole_test_folders_and_only_the_test_files_of_other_folders(self):
        classes = self.init_classes({
            "pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["qa/tests", "shop"]\n',
            "qa/tests/helpers.py": "VALUE = 1\n",
            "shop/checks/test_orders.py": "def test_order():\n    assert True\n",
            "shop/orders.py": "VALUE = 2\n",
            "app/main.py": "VALUE = 3\n",
        }, "--path", "qa", "shop", "app")

        self.assertEqual(classes, {"qa/tests/helpers.py": "test", "shop/checks/test_orders.py": "test",
                                   "shop/orders.py": "source", "app/main.py": "source"})

    def test_pytest_testpaths_of_the_repository_root_keep_source_and_settings_out_of_the_tests(self):
        classes = self.init_classes({
            "setup.cfg": "[tool:pytest]\ntestpaths = .\npython_files = check_*.py\n",
            "shop/check_orders.py": "def test_order():\n    assert True\n",
            "shop/orders.py": "VALUE = 2\n",
        }, "--path", "setup.cfg", "shop")

        self.assertEqual(classes, {"setup.cfg": "config", "shop/check_orders.py": "test", "shop/orders.py": "source"})

    def test_pytest_python_files_name_the_test_files_under_the_configuration_folder(self):
        classes = self.init_classes({
            "lib/pytest.ini": "[pytest]\npython_files = check_*.py\n",
            "lib/check_orders.py": "def test_order():\n    assert True\n",
            "lib/orders.py": "VALUE = 1\n",
            "other/check_stock.py": "VALUE = 2\n",
        }, "--path", "lib/check_orders.py", "lib/orders.py", "other")

        self.assertEqual(classes, {"lib/check_orders.py": "test", "lib/orders.py": "source",
                                   "other/check_stock.py": "source"})

    def test_phpunit_test_suites_declare_directories_and_files(self):
        classes = self.init_classes({
            "phpunit.xml.dist": (
                "<phpunit><testsuites><testsuite name=\"unit\"><directory>./qa/tests</directory>"
                "<directory suffix=\"Check.php\">src</directory>"
                "<file>extra/SmokeCheck.php</file></testsuite></testsuites></phpunit>\n"
            ),
            "qa/tests/Clock.php": "<?php\n",
            "extra/SmokeCheck.php": "<?php\n",
            "src/OrderCheck.php": "<?php\n",
            "src/Order.php": "<?php\n",
        }, "--path", "qa", "extra", "src")

        self.assertEqual(classes, {"qa/tests/Clock.php": "test", "extra/SmokeCheck.php": "test",
                                   "src/OrderCheck.php": "test", "src/Order.php": "source"})

    @unittest.skipIf(tomllib is None, "Python before 3.11 has no TOML reader")
    def test_cargo_test_target_path_declares_a_test_file(self):
        classes = self.init_classes({
            "engine/Cargo.toml": '[package]\nname = "engine"\n\n[[test]]\nname = "smoke"\npath = "checks/smoke.rs"\n',
            "engine/checks/smoke.rs": "fn main() {}\n",
            "engine/src/lib.rs": "pub fn run() {}\n",
        }, "--path", "engine/checks", "engine/src")

        self.assertEqual(classes, {"engine/checks/smoke.rs": "test", "engine/src/lib.rs": "source"})

    def test_dotnet_test_project_owns_its_folder_down_to_the_next_project(self):
        test_project = '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>' \
                       '<PackageReference Include="Microsoft.NET.Test.Sdk" /></ItemGroup></Project>\n'
        classes = self.init_classes({
            "Verify/Orders.Verify/Orders.Verify.csproj": test_project,
            "Verify/Orders.Verify/OrderRules.cs": "class OrderRules {}\n",
            "Verify/Orders.Verify/Shared/Shared.csproj": '<Project Sdk="Microsoft.NET.Sdk" />\n',
            "Verify/Orders.Verify/Shared/Clock.cs": "class Clock {}\n",
            "App/App.csproj": '<Project Sdk="Microsoft.NET.Sdk" />\n',
            "App/Program.cs": "class Program {}\n",
        }, "--path", "Verify/Orders.Verify/OrderRules.cs", "Verify/Orders.Verify/Shared/Clock.cs", "App/Program.cs")

        self.assertEqual(classes, {"Verify/Orders.Verify/OrderRules.cs": "test",
                                   "Verify/Orders.Verify/Shared/Clock.cs": "source", "App/Program.cs": "source"})

    def test_unity_test_assembly_owns_its_folder_and_the_folders_that_reference_it(self):
        classes = self.init_classes({
            "Assets/Game/Verify/Game.Verify.asmdef":
                '{"name": "Game.Verify", "precompiledReferences": ["nunit.framework.dll"]}\n',
            "Assets/Game/Verify/Game.Verify.asmdef.meta": "fileFormatVersion: 2\nguid: 0A1B2C\n",
            "Assets/Game/Verify/OrderVerify.cs": "class OrderVerify {}\n",
            "Assets/Game/Extra/Game.Extra.asmref": '{"reference": "GUID:0a1b2c"}\n',
            "Assets/Game/Extra/More.cs": "class More {}\n",
            "Assets/Game/Game.asmdef": '{"name": "Game"}\n',
            "Assets/Game/Player.cs": "class Player {}\n",
        }, "--path", "Assets/Game/Verify/OrderVerify.cs", "Assets/Game/Extra/More.cs", "Assets/Game/Player.cs")

        self.assertEqual(classes, {"Assets/Game/Verify/OrderVerify.cs": "test", "Assets/Game/Extra/More.cs": "test",
                                   "Assets/Game/Player.cs": "source"})

    def test_project_files_beside_each_other_or_unparsable_declare_nothing(self):
        test_project = '<Project><ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" />' \
                       '</ItemGroup></Project>\n'
        classes = self.init_classes({
            "Game.Verify.csproj": test_project,
            "Game.csproj": "<Project />\n",
            "src/Player.cs": "class Player {}\n",
            "broken/Broken.csproj": "<Project",
            "broken/Thing.cs": "class Thing {}\n",
        }, "--path", "src/Player.cs", "broken/Thing.cs")

        self.assertEqual(classes, {"src/Player.cs": "source", "broken/Thing.cs": "source"})

    def test_tree_word_search_leaves_out_a_file_its_content_shows_generated_and_counts_it(self):
        self.write(self.repo, "src/order.py", "ORDER = 1\n")
        self.write(self.repo, "src/model.py", "# Code generated by schema-gen. DO NOT EDIT.\nORDER = 2\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "--quiet", "-m", "order")

        places, left_out = find_words(
            self.repo, "HEAD", ["ORDER"], Classing(self.repo, "git"), classes=CODE_CLASSES)

        self.assertEqual(places, {"ORDER": [("src/order.py", None)]})
        self.assertEqual(left_out, {"prose files": 1, "data files": 1, "generated files": 1})

    def test_test_map_leaves_out_a_test_file_its_content_shows_generated(self):
        self.write(self.repo, "tests/test_orders.py", "import pytest\n\n\ndef test_order():\n    assert True\n")
        self.write(self.repo, "tests/test_schema.py", "# @generated\nSCHEMA = {}\n")
        state = {"root": str(self.repo), "root_kind": "git", "mode": "diff", "head": None, "paths": []}

        tests = read_test_files(state, Classing(self.repo, "git"))

        self.assertEqual(sorted(tests), ["tests/test_orders.py"])

    def test_unity_yaml_file_marked_generated_is_data(self):
        self.write(self.repo, ".gitattributes", "*.asset linguist-generated\n")
        self.write(self.repo, "data/shop.asset",
                   "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n--- !u!114 &11400000\nMonoBehaviour:\n  price: 40\n")

        _work, state = self.init_work("--whole", "--path", "data/shop.asset")

        self.assertEqual([(entry["path"], entry["class"], entry["lens"]) for entry in state["files"]],
                         [("data/shop.asset", "data", "work")])

    def test_marked_generated_file_without_unity_header_stays_generated(self):
        self.write(self.repo, ".gitattributes", "*.asset linguist-generated\n")
        self.write(self.repo, "data/shop.asset", "price: 40\n%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n")

        _work, state = self.init_work("--whole", "--path", "data/shop.asset")

        self.assertEqual([(entry["path"], entry["class"], entry["lens"]) for entry in state["files"]],
                         [("data/shop.asset", "generated", None)])

    def test_plain_folder_is_reviewed_whole_in_the_cache_folder(self):
        folder = self.top / "plain folder"
        self.write(folder, "notes.md", "# Notes\n")

        work, state = self.init_work(cwd=folder)

        self.assertEqual(work.parent.parent, self.top / "home" / ".cache" / "hey-review-my-work")
        self.assertEqual((state["mode"], state["root_kind"]), ("whole", "folder"))
        self.assertEqual([entry["path"] for entry in state["files"]], ["notes.md"])

    def test_base_in_plain_folder_is_refused(self):
        folder = self.top / "plain folder"
        self.write(folder, "notes.md", "# Notes\n")

        result = self.run_review("init", "--base", "main", cwd=folder)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), "error: --base, --since and --mr need a git repository")

    def test_new_review_archives_the_earlier_one(self):
        first, _state = self.init_work()

        second, _state = self.init_work()

        self.assertEqual(sorted(path.name for path in (first.parent / "_done").iterdir()), [first.name])
        self.assertTrue((second / "state.json").is_file())


class FileClassTest(OtherWorkScriptTest):
    def setUp(self):
        super().setUp()
        self.bin = self.top / "bin"
        self.bin.mkdir()
        (self.bin / "git").symlink_to(shutil.which("git"))
        self.env["PATH"] = str(self.bin)

    def add_converter(self, name):
        script = self.bin / name
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755)

    def write_bytes(self, relative, content):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def read_classes(self, state):
        return {entry["path"]: entry["class"] for entry in state["files"]}

    def test_whole_review_sorts_files_into_classes(self):
        self.write(self.repo, "tools/build.py", "print(1)\n")
        self.write(self.repo, "package-lock.json", "{}\n")
        self.write_bytes("art/icon.png", b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
        self.write_bytes("art/brush.psd", b"8BPS\0\1\0\0")

        _work, state = self.init_work("--whole")

        self.assertEqual(self.read_classes(state), {
            "docs/design.md": "prose", "data/level 1.json": "data", "tools/build.py": "source",
            "package-lock.json": "generated", "art/icon.png": "image", "art/brush.psd": "binary",
        })

    def test_office_file_without_converter_is_binary_with_install_hint(self):
        self.write_bytes("docs/spec.docx", b"PK\3\4\0\0")

        _work, state = self.init_work("--whole", "--path", "docs/spec.docx")

        self.assertEqual(
            [(entry["class"], entry.get("note")) for entry in state["files"]],
            [("binary", "no converter; install pandoc to read it")],
        )

    def test_office_file_in_a_test_folder_is_unread_binary_without_converter_or_hint(self):
        self.add_converter("pandoc")
        self.write_bytes("tests/fixtures/spec.docx", b"PK\3\4\0\0")
        self.write_bytes("tests/fixtures/old.doc", b"\xd0\xcf\x11\xe0\0\0")

        _work, state = self.init_work("--whole", "--path", "tests/fixtures")

        self.assertEqual(
            {entry["path"]: (entry["class"], entry.get("converter"), entry.get("note")) for entry in state["files"]},
            {"tests/fixtures/spec.docx": ("binary", None, None), "tests/fixtures/old.doc": ("binary", None, None)},
        )

    def test_office_file_with_converter_is_read_through_it(self):
        self.add_converter("soffice")
        self.write_bytes("data/costs.xlsx", b"PK\3\4\0\0")

        _work, state = self.init_work("--whole", "--path", "data/costs.xlsx")

        self.assertEqual(
            [(entry["class"], entry.get("converter"), entry["tokens"]) for entry in state["files"]],
            [("data", "soffice", None)],
        )

    def test_markup_document_under_a_test_folder_is_prose_unless_in_a_fixture_folder(self):
        files = {
            "docs/specs/plan.md": "prose",
            "spec/notes.rst": "prose",
            "tests/README.md": "prose",
            "tests/specs/expected.md": "prose",
            "tests/fixtures/expected.md": "test",
            "tests/expected.txt": "test",
            "spec/fixtures/expected_output.txt": "test",
            "spec/model_spec.rb": "test",
            "specs/runner.js": "test",
        }
        for path in files:
            self.write(self.repo, path, "x\n")

        _work, state = self.init_work("--whole", "--path", "docs/specs", "spec", "tests", "specs")

        self.assertEqual(self.read_classes(state), files)

    def read_listed_details(self, output):
        """Returns {path: details} of the file lines that init or list printed, details being the text in the
        closing parentheses or None."""
        line_pattern = re.compile(r"^  \S+ +\S+ +\+\d+ -\d+  ~\S+  (.+?)(?:  \((.*)\))?$")
        details = {}
        for line in output.splitlines():
            match = line_pattern.match(line)
            if match:
                details[match.group(1)] = match.group(2)
        return details

    def test_init_names_the_evidence_and_marks_behind_each_class(self):
        self.write(self.repo, ".gitattributes", "gen/** linguist-generated\n")
        self.write(self.repo, "gen/out.py", "x = 1\n")
        self.write(self.repo, "qa/test_orders.py", "def test_total():\n    pass\n")
        self.write(self.repo, "config/balance.json", '{"gold": 5}\n')
        self.write(self.repo, "tests/fixtures/expected.txt", "x\n")
        self.write(self.repo, "package-lock.json", "{}\n")
        self.write(self.repo, "tools/build.py", "print(1)\n")
        paths = ["gen", "qa", "config", "tests", "package-lock.json", "tools", "docs"]

        result = self.run_review("init", "--whole", "--path", *paths)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_listed_details(result.stdout), {
            "gen/out.py": "by .gitattributes linguist-generated",
            "qa/test_orders.py": "by pytest default test_*.py, *_test.py",
            "config/balance.json": 'guess: folder name "config"',
            "tests/fixtures/expected.txt": 'guess: folder name "tests"; fixture',
            "package-lock.json": "guess: lock file name; lock",
            "tools/build.py": None,
            "docs/design.md": None,
        })

    def test_init_groups_guessed_files_by_class_evidence_and_rule(self):
        self.write(self.repo, "config/balance.json", '{"gold": 5}\n')
        self.write(self.repo, "config/units.json", '{"tank": 2}\n')
        self.write(self.repo, "tests/helpers.rb", "def helper; end\n")
        self.write(self.repo, "web/package-lock.json", "{}\n")

        result = self.run_review("init", "--whole", "--path", "config", "tests", "web", "docs")

        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        heading = "class guesses (triage confirms or corrects each pattern):"
        self.assertIn(heading, lines, result.stdout)
        self.assertEqual(lines[lines.index(heading) + 1:], [
            '  config    folder name "config"  config/**             2 files',
            '  generated lock file name        **/package-lock.json  1 file',
            '  test      folder name "tests"   tests/**              1 file',
        ])

    def test_init_without_a_toml_reader_names_the_test_settings_it_left_out(self):
        self.write(self.repo, "pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["qa"]\n')
        self.write(self.repo, "lib/pyproject.toml", '[project]\nname = "lib"\n')
        self.write(self.repo, "engine/Cargo.toml", '[package]\nname = "engine"\n')
        script = self.top / "review_without_toml.py"
        script.write_text(f"import runpy, sys\nsys.modules['tomllib'] = None\nrunpy.run_path({str(SCRIPT)!r}, "
                          "run_name='__main__')\n")

        result = self.run_review("init", "--whole", script=script)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test settings not read (TOML needs Python 3.11 or later): engine/Cargo.toml, pyproject.toml",
                      result.stdout.splitlines())

    def test_init_without_guesses_prints_no_guess_block(self):
        self.write(self.repo, "tools/build.py", "print(1)\n")

        result = self.run_review("init", "--whole", "--path", "tools", "docs", "data")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("class guesses", result.stdout)
        self.assertEqual(self.read_listed_details(result.stdout),
                         {"tools/build.py": None, "docs/design.md": None, "data/level 1.json": None})

    def test_init_keeps_the_class_evidence_in_the_state(self):
        self.write(self.repo, "tests/fixtures/expected.txt", "x\n")

        _work, state = self.init_work("--whole", "--path", "tests")

        self.assertEqual(
            [{key: entry.get(key) for key in ("class", "classStep", "classEvidence", "classRule", "marks")}
             for entry in state["files"]],
            [{"class": "test", "classStep": "guess", "classEvidence": 'folder name "tests"',
              "classRule": "tests/**", "marks": ["fixture"]}],
        )

    def test_whole_text_file_size_is_its_bytes_in_tokens(self):
        _work, state = self.init_work("--whole", "--path", "docs/design.md")

        size = len("# Design\n\nForty units.\n")
        self.assertEqual([entry["tokens"] for entry in state["files"]], [-(-size // 4)])


class OddLayoutInitTest(OtherWorkTriageBase):
    """init on repositories whose folders carry no standard names, with the evidence each class came from."""

    def read_class_evidence(self, state, paths):
        """Returns {path: (class, step, evidence)} of the state's entries for paths."""
        entries = {entry["path"]: entry for entry in state["files"]}
        self.assertTrue(set(paths) <= set(entries), f"init listed {sorted(entries)}")
        return {path: (entries[path]["class"], entries[path]["classStep"], entries[path].get("classEvidence"))
                for path in paths}

    def test_tests_outside_test_folders_are_found_by_their_content(self):
        files = {
            "Game/Scripts/Shop.cs": "public class Shop { public int Price = 40; }\n",
            "Game/Checks/ShopChecks.cs": "using NUnit.Framework;\n\npublic class ShopChecks\n{\n    [Test]\n"
                                         "    public void BuysTheTank() { }\n}\n",
            "lib/orders.py": "TOTAL = 0\n",
            "tools/verify/orders_check.py": "import unittest\n\n\nclass OrdersCheck(unittest.TestCase):\n"
                                            "    def test_total_starts_at_zero(self):\n        pass\n",
        }
        for path, content in files.items():
            self.write(self.repo, path, content)

        _work, state = self.init_work("--whole", "--path", "Game", "lib", "tools/verify")

        self.assertEqual(self.read_class_evidence(state, files), {
            "Game/Scripts/Shop.cs": ("source", "default", None),
            "Game/Checks/ShopChecks.cs": ("test", "content", "test definitions"),
            "lib/orders.py": ("source", "default", None),
            "tools/verify/orders_check.py": ("test", "content", "test definitions"),
        })

    def test_vendored_folder_the_repository_unsets_is_read_as_source(self):
        self.write(self.repo, ".gitattributes", "server/vendor/** -linguist-vendored\n")
        self.write(self.repo, "server/vendor/acme/Client.php", "<?php\nclass Client {}\n")
        self.write(self.repo, "web/vendor/chart.js", "export const draw = () => 1;\n")

        _work, state = self.init_work("--whole", "--path", "server", "web")

        self.assertEqual(self.read_class_evidence(state, ["server/vendor/acme/Client.php", "web/vendor/chart.js"]), {
            "server/vendor/acme/Client.php": ("source", "default", None),
            "web/vendor/chart.js": ("generated", "guess", 'folder name "vendor"'),
        })

    def test_balance_data_under_config_corrected_and_saved_is_data_in_the_next_init(self):
        self.write(self.repo, "config/balance/units.json", '{"tank": 40}\n')
        self.write(self.repo, "config/balance/shop.json", '{"tank": 120}\n')
        balance = ["config/balance/shop.json", "config/balance/units.json"]
        first = self.run_review("init", "--whole")
        self.assertIn('  config    folder name "config"  config/**  2 files', first.stdout.splitlines())
        self.work = Path(first.stdout.splitlines()[0].removeprefix("work dir: "))
        move = {"glob": "config/balance/**", "class": "data", "reason": "balance tables designers edit",
                "save": True}
        self.write_review(groups=[{"name": "Level 1", "files": ["docs/design.md", "data/level 1.json", *balance]}],
                          classMoves=[move])
        triage = self.mark("triage")
        self.assertEqual(triage.returncode, 0, triage.stderr)

        _work, state = self.init_work("--whole")

        self.assertEqual(self.read_class_evidence(state, balance), {
            path: ("data", "project", "project rule config/balance/**") for path in balance})
        self.assertNotIn("guess", [entry["classStep"] for entry in state["files"]])


if __name__ == "__main__":
    unittest.main()
