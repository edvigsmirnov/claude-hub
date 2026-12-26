"""Tests for review_tool/listings/structure.py: python3 -m unittest discover -s tests"""
import posixpath
import sys
import unittest
from pathlib import Path

SKILL_FOLDER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_FOLDER))
from review_tool.listings import structure  # noqa: E402
from review_tool.listings.scanner import make_scanner  # noqa: E402


def split_lines(path, text):
    scanner = make_scanner(path)
    for number, line in enumerate(text.split("\n"), 1):
        code, _holds_comment = scanner.scan_line(line)
        yield structure.SourceLine(number, code, list(scanner.literals))


def search_links(tree):
    """Returns the LinkSearch of {path: text}."""
    suffixes = {posixpath.splitext(path)[1].lower() for path in tree}
    return structure.find_links(
        structure.read_file_references(path, split_lines(path, text), suffixes) for path, text in tree.items()
    )


def list_links(tree):
    return {(link.source, link.target) for link in search_links(tree).links}


class ImportLinkTest(unittest.TestCase):
    def assert_target(self, source, text, target, *others):
        """Checks that the source file with the text links to the target alone, or to nothing when it is None."""
        tree = {source: text, **dict.fromkeys(filter(None, (target, *others)), "")}
        self.assertEqual({(source, target)} if target else set(), list_links(tree))

    def test_import_of_each_language_links_to_the_named_file(self):
        cases = {
            "typescript relative": ("src/a.ts", "import { b } from './lib/b'", "src/lib/b.ts"),
            "typescript folder": ("src/a.ts", "import { b } from './lib'", "src/lib/index.ts"),
            "typescript alias": ("src/a/a.ts", "import { b } from '@/lib/b'", "src/lib/b.ts"),
            "typescript over lines": ("src/a.ts", "import {\n  b,\n} from './b'", "src/b.tsx"),
            "typescript compiled name": ("src/a.ts", "import { b } from './b.js'", "src/b.ts"),
            "javascript call": ("src/a.js", "const b = require('../lib/b')", "lib/b.js"),
            "python module": ("app/a.py", "import app.core.b", "app/core/b.py"),
            "python member": ("app/a.py", "from app.core.b import run", "app/core/b.py"),
            "python relative member": ("app/a.py", "from . import b", "app/b.py"),
            "python parent": ("app/ui/a.py", "from ..core import run", "app/core.py"),
            "python over lines": ("app/a.py", "from app.core import (\n    b,\n)", "app/core/b.py"),
            "python alias": ("app/a.py", "import b as c", "app/b.py"),
            "php namespace": ("app/A.php", "<?php\nuse App\\Models\\User;", "app/Models/User.php"),
            "php group": ("app/A.php", "<?php\nuse App\\Models\\{User};", "app/Models/User.php"),
            "php inline name": ("app/A.php", "<?php\n$u = new \\App\\Models\\User();", "app/Models/User.php"),
            "php require": ("a.php", "<?php\nrequire_once __DIR__ . '/lib/b.php';", "lib/b.php"),
            "rust crate": ("src/a.rs", "use crate::core::b::Item;", "src/core/b.rs"),
            "rust module": ("src/lib.rs", "pub mod core;", "src/core/mod.rs"),
            "c quoted": ("src/a.c", '#include "lib/b.h"', "src/lib/b.h"),
            "c angle": ("src/a.cpp", "#include <core/b.hpp>", "include/core/b.hpp"),
            "java": ("src/com/shop/A.java", "import com.shop.cart.Cart;", "src/com/shop/cart/Cart.java"),
            "dart package": ("lib/a.dart", "import 'package:shop/core/b.dart';", "lib/core/b.dart"),
            "shell": ("bin/a.sh", 'source "$ROOT/lib/b.sh"', "lib/b.sh"),
        }
        for name, (source, text, target) in cases.items():
            with self.subTest(name):
                self.assert_target(source, text, target)

    def test_go_import_links_to_the_package_folder(self):
        tree = {
            "main.go": 'package main\nimport (\n\t"example.com/shop/core/store"\n\t"example.com/shop/util"\n)',
            "core/store/read.go": "package store",
            "core/store.go": "package core",
            "util/text.go": "package util",
        }
        self.assertEqual({("main.go", "core/store"), ("main.go", "util")}, list_links(tree))

    def test_import_of_the_root_package_links_to_the_root_folder(self):
        tree = {
            "shop.go": 'package shop\nimport "example.com/shop/core/store"',
            "cmd/main.go": 'package main\nimport "example.com/shop"',
            "core/store/read.go": "package store",
        }
        self.assertIn(("cmd/main.go", "."), list_links(tree))

    def test_import_of_an_outside_library_is_no_link(self):
        cases = {
            "typescript": ("src/a.ts", "import path from 'path'", "src/path.ts"),
            "typescript subpath": ("src/a.ts", "import get from 'lodash/get'", "src/get.ts"),
            "python member": ("app/a.py", "from json import loads", "app/loads.py"),
            "php": ("app/A.php", "<?php\nuse Vendor\\Model;", "app/Model.php"),
            "java": ("src/shop/A.java", "import java.util.List;", "src/shop/List.java"),
            "url": ("src/a.js", "load('https://cdn.example.com/lib/b.js')", "lib/b.js"),
        }
        for name, (source, text, other) in cases.items():
            with self.subTest(name):
                self.assert_target(source, text, None, other)

    def test_nested_import_links_to_each_file_it_names(self):
        cases = {
            "one line": "use crate::{core::{x, y}, store::Item};",
            "over lines": "use crate::{\n    core::{x, y},\n    store::Item,\n};",
        }
        for name, text in cases.items():
            with self.subTest(name):
                tree = {"src/lib.rs": text, "src/core.rs": "", "src/store.rs": ""}
                self.assertEqual({("src/lib.rs", "src/core.rs"), ("src/lib.rs", "src/store.rs")}, list_links(tree))

    def test_names_imported_over_several_lines_are_no_modules(self):
        cases = {
            "names": "import {\n  config,\n} from './settings'",
            "default and names": "import React, {\n  config,\n} from './settings'",
            "types": "import type {\n  config,\n} from './settings'",
        }
        for name, text in cases.items():
            with self.subTest(name):
                search = search_links({"src/a.ts": text, "src/settings.ts": "", "lib/config.ts": ""})
                self.assertEqual([("src/a.ts", "src/settings.ts")], [link[:2] for link in search.links])
                self.assertEqual([], list(search.outside_imports))

    def test_outside_imports_hold_only_libraries(self):
        cases = {
            "c# resource": ("a.cs", "using System;\nusing var item = new Reader(path);", ["System"]),
            "c# alias": ("a.cs", "using Object = UnityEngine.Object;", ["UnityEngine.Object"]),
            "c++ namespace": ("a.cpp", "using namespace std;", ["std"]),
            "typescript constant": ("a.ts", "export const TYPE = 'text/html'", []),
            "typescript attribute": ("a.ts", "import x from 'lib' with { type: 'json' }", ["lib"]),
            "shell variable": ("a.sh", 'export PATH="$HOME/bin"', []),
            "php trait block": ("a.php", "<?php\nuse Loggable {\n    write as log;\n}", ["Loggable"]),
        }
        for name, (path, text, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(expected, list(search_links({path: text}).outside_imports))

    def test_line_that_only_looks_like_an_import_is_no_link(self):
        cases = {
            "c# query": ("a/A.cs", "var found =\n    from item in items\n    select item;", "b/Item.cs"),
            "typescript field": ("a/a.ts", "interface Page {\n  from?: Rows\n}", "b/Rows.ts"),
            "web route": ("src/a.ts", "app.use('/api/users', users)", "pages/api/users.ts"),
            "method named from": ("src/a.ts", "Array.from('pages/list')", "pages/list.ts"),
        }
        for name, (source, text, other) in cases.items():
            with self.subTest(name):
                self.assert_target(source, text, None, other)

    def test_import_in_a_comment_is_no_link(self):
        self.assert_target("src/a.ts", "// import { b } from './b'", None, "src/b.ts")

    def test_line_that_only_starts_with_an_import_word_is_no_link(self):
        cases = {
            "assignment": ("app/a.py", "use = store", "app/store.py"),
            "rust inline module": ("src/a.rs", "mod tests {", "src/tests.rs"),
            "namespace line": ("app/A.php", "<?php\nnamespace App\\Models;", "app/App.php"),
        }
        for name, (source, text, other) in cases.items():
            with self.subTest(name):
                self.assert_target(source, text, None, other)

    def test_declared_namespace_finds_a_file_in_another_folder(self):
        tree = {
            "app/A.php": "<?php\nuse Lock\\Lock;",
            "third/lock-php/Lock.php": "<?php\nnamespace Lock;",
            "other/Lock.php": "<?php\nnamespace Other;",
        }
        self.assertEqual({("app/A.php", "third/lock-php/Lock.php")}, list_links(tree))

    def test_name_with_several_files_links_to_the_nearest(self):
        self.assertEqual({("web/a.py", "web/lib/store.py")}, list_links({
            "web/a.py": "import store", "web/lib/store.py": "", "api/lib/store.py": "",
        }))

    def test_name_with_several_equally_near_files_is_no_link(self):
        self.assertEqual(set(), list_links({
            "main/a.py": "import store", "web/lib/store.py": "", "api/lib/store.py": "",
        }))

    def test_import_that_names_the_own_file_name_links_to_the_other_file(self):
        self.assertEqual({("compression/bz2.py", "bz2.py")}, list_links({
            "compression/bz2.py": "import bz2", "bz2.py": "",
        }))

    def test_link_carries_the_first_line_that_names_the_target(self):
        found = search_links({"app/a.py": "import os\nimport app.b\nfrom app.b import run", "app/b.py": ""})
        self.assertEqual([structure.Link("app/a.py", "app/b.py", 2)], found.links)


class TextLinkTest(unittest.TestCase):
    def test_path_with_a_file_suffix_in_a_string_links_to_the_file(self):
        self.assertEqual({("tests/check.py", "tools/run.py")}, list_links({
            "tests/check.py": 'SCRIPT = ROOT / "tools/run.py"', "tools/run.py": "",
        }))

    def test_path_between_languages_is_a_link(self):
        self.assertEqual({("build.sh", "tools/pack.py")}, list_links({
            "build.sh": "python3 tools/pack.py --all", "tools/pack.py": "",
        }))

    def test_path_without_a_suffix_outside_an_import_is_no_link(self):
        self.assertEqual(set(), list_links({
            "src/a.js": "get('user/play')", "src/user/play.js": "",
        }))

    def test_loader_call_links_to_the_file_it_names(self):
        cases = {
            "file name": ("$this->load->model('user_model');", "app/models/user_model.php"),
            "called word ends the name": ("$this->load->helper('url');", "app/helpers/url_helper.php"),
            "called word names the folder": ("$this->load->library('email');", "app/libraries/Email.php"),
        }
        for name, (code, target) in cases.items():
            with self.subTest(name):
                source = "app/controllers/shop.php"
                tree = {source: f"<?php\n{code}", target: "", "app/config/email.php": ""}
                self.assertEqual({(source, target)}, list_links(tree))


class TypeNameLinkTest(unittest.TestCase):
    DOOR = "namespace Game.World\n{\n    public class Door\n    {\n        public enum Side { Left }\n    }\n}"

    def assert_uses_door(self, expected, text):
        tree = {"World/Door.cs": self.DOOR, "Player/Hand.cs": text}
        self.assertEqual({("Player/Hand.cs", "World/Door.cs")} if expected else set(), list_links(tree))

    def test_use_of_a_visible_type_is_a_link(self):
        cases = {
            "using": "using Game.World;\nclass Hand { void Open(Door door) { } }",
            "namespace inside": "namespace Game.World.Parts;\nclass Hand : Door { }",
            "property of its own name": "using Game.World;\nclass Hand { public Door Door { get; } }",
            "namespace before the type": "class Hand { World.Door door; }",
            "nested type": "class Hand { int side = (int)Door.Side.Left; }\nclass Other : Game.World.Door { }",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assert_uses_door(True, text)

    def test_other_thing_with_the_name_of_a_type_is_no_link(self):
        cases = {
            "type of an outside namespace": "using Library;\nclass Hand { Door door; }",
            "member of an expression": "using Game.World;\nclass Hand { void Open() { frame.Door.Open(); } }",
            "member with another type": "using Game.World;\nclass Hand { float Door; void Open() { Close(Door); } }",
            "assigned member": "using Game.World;\nclass Hand { object frame = new Frame { Door = 1 }; }",
            "nested type without its owner": "using Game.World;\nclass Hand { Side side; }",
            "string": 'using Game.World;\nclass Hand { string name = "Door"; }',
            "own type": "using Game.World;\nclass Hand { Door door; }\nclass Door { }",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assert_uses_door(False, text)

    def test_type_of_the_innermost_namespace_wins(self):
        self.assertEqual({("b/Hand.cs", "a/Door.cs")}, list_links({
            "a/Door.cs": "namespace Game;\nclass Door { }", "c/Door.cs": "class Door { }",
            "b/Hand.cs": "namespace Game.Player;\nclass Hand : Door { }",
        }))

    def test_delegate_is_a_type(self):
        self.assertEqual({("b/Hand.cs", "a/Events.cs")}, list_links({
            "a/Events.cs": "public delegate void Opened(int code);", "b/Hand.cs": "class Hand { Opened opened; }",
        }))

    def test_type_declared_in_two_folders_is_ambiguous(self):
        found = search_links({"a/Door.cs": "class Door { }", "b/Door.cs": "class Door { }", "c/Hand.cs": "Door door;"})
        self.assertEqual(([], {"Door"}), (found.links, found.ambiguous_names))

    def test_type_in_several_files_of_one_folder_links_to_the_file_of_its_name(self):
        self.assertEqual({("c/Hand.cs", "a/Door.cs")}, list_links({
            "a/Door.Audio.cs": "partial class Door { }", "a/Door.cs": "partial class Door { }",
            "c/Hand.cs": "Door door;",
        }))

    def test_type_name_is_no_link_where_most_files_import_by_path(self):
        self.assertEqual({("a.ts", "b.ts"), ("c.ts", "b.ts")}, list_links({
            "a.ts": "import { b } from './b'\nlet x: Door", "b.ts": "", "c.ts": "import './b'\nclass Door {}",
        }))


class FamilyTest(unittest.TestCase):
    def test_files_are_grouped_by_the_languages_that_use_each_other(self):
        found = search_links({"b.tsx": "", "a.js": "", "c.py": "", "d.h": "", "e.cpp": ""})
        self.assertEqual({".c": ["d.h", "e.cpp"], ".py": ["c.py"], ".ts": ["a.js", "b.tsx"]}, found.files_by_family)

    def test_import_never_links_to_a_file_of_another_family(self):
        self.assertEqual(set(), list_links({"a.py": "import store", "store.ts": ""}))


def build_tree(tree, test_paths=()):
    return structure.Tree(search_links(tree), {path: text.count("\n") for path, text in tree.items()}, set(test_paths))


class CircleTest(unittest.TestCase):
    def test_circles_hold_the_nodes_that_reach_each_other(self):
        cases = {
            "none": ({("a", "b"), ("b", "c"), ("a", "c")}, []),
            "two nodes": ({("a", "b"), ("b", "a"), ("b", "c")}, [["a", "b"]]),
            "largest first": ({("a", "b"), ("b", "a"), ("x", "y"), ("y", "z"), ("z", "x")},
                              [["x", "y", "z"], ["a", "b"]]),
            "joined circles": ({("a", "b"), ("b", "a"), ("b", "c"), ("c", "b")}, [["a", "b", "c"]]),
        }
        for name, (edges, circles) in cases.items():
            with self.subTest(name):
                self.assertEqual(circles, structure.find_circles(edges))

    def test_circle_through_a_long_chain_is_found(self):
        count = 3000
        edges = {(number, (number + 1) % count) for number in range(count)}
        self.assertEqual([list(range(count))], structure.find_circles(edges))

    def test_shortest_circle_is_the_one_with_the_fewest_links(self):
        edges = {("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"), ("d", "c")}
        self.assertEqual(["c", "d", "c"], structure.find_shortest_circle(edges, ["a", "b", "c", "d"]))


class StructureTextTest(unittest.TestCase):
    def test_path_between_languages_closes_no_circle(self):
        tree = build_tree({"a/run.py": 'JS = "b/view.js"', "b/view.js": 'const script = "a/run.py"'})
        lines = structure.format_structure(tree, False, str)
        self.assertEqual(["links between folders: 2", "circles of folders: 0", "circles of files: 0"],
                         [line for line in lines if line.startswith(("links between", "circles"))])

    def test_central_file_counts_no_test_file_as_user(self):
        parts = {f"part{number}/m{number}.py": "import core.hub" for number in range(8)}
        needs = {f"need{number}.py": "" for number in range(8)}
        hub = {"core/hub.py": "\n".join(f"import need{number}" for number in range(8))}
        tree = build_tree({**parts, **needs, **hub, "tests/test_hub.py": "import core.hub"}, ["tests/test_hub.py"])
        lines = structure.format_structure(tree, False, str)
        self.assertIn("  core/hub.py: used by 8, uses 8", lines)
        self.assertIn("  core/hub.py: 8 folders", lines)

    def test_many_folder_links_are_listed_only_on_request(self):
        parts = {f"part{number}/m{number}.py": "import core.hub" for number in range(structure.LISTED_EDGES + 1)}
        tree = build_tree({**parts, "core/hub.py": ""})
        edge = "  part0 -> core  links: 1 forward, 0 back; I 1.00 -> 0.00  part0/m0.py:1"
        self.assertEqual([False, True], [edge in structure.format_structure(tree, shows_edges, str)
                                         for shows_edges in (False, True)])

    def test_circle_the_base_already_had_is_not_new(self):
        base = build_tree({"a/a.ts": "import '../b/b'", "b/b.ts": "import '../a/a'"})
        head = build_tree({"a/a.ts": "import '../b/b'\nimport './c'", "b/b.ts": "import '../a/a'", "a/c.ts": ""})
        lines = structure.format_change(base, head, {}, str)
        self.assertEqual(["new circles of folders: 0", "new circles of files: 0"],
                         [line for line in lines if line.startswith("new circles")])

    def test_outside_import_is_new_only_when_the_base_lacks_it(self):
        base = build_tree({"a.ts": "import React from 'react'"})
        head = build_tree({"a.ts": "import React from 'react'\nimport { map } from 'rxjs/operators'"})
        lines = structure.format_change(base, head, {}, str)
        self.assertEqual(["new outside imports: 1", "  rxjs/operators  a.ts:2"],
                         lines[lines.index("new outside imports: 1"):][:2])


class ImportLineTest(unittest.TestCase):
    def test_import_line_is_told_from_other_code(self):
        cases = {
            "import a.b": True, "from a import (": True, "using Game.World;": True, "namespace Game;": True,
            '} from "";': True, 'const a = require("");': True, '\t""': True, "use App\\User;": True,
            "using var reader = new Reader(path);": False, "using (var reader = Open())": False,
            "use = 1": False, "return total;": False,
        }
        for code, expected in cases.items():
            with self.subTest(code):
                self.assertEqual(expected, structure.is_import_line(code))


class MovedFolderTest(unittest.TestCase):
    def list_new_links(self, base, head, renames):
        return structure.format_change(build_tree(base), build_tree(head), renames, str)[0]

    def test_import_of_a_moved_go_folder_is_no_new_link(self):
        base = {"main.go": 'package main\nimport "ex.com/s/lib/old"', "lib/old/x.go": "", "lib/old/gone.go": ""}
        head = {"main.go": 'package main\nimport "ex.com/s/lib/new"', "lib/new/x.go": ""}
        self.assertEqual("new links: 0 (0 inside one folder, not listed), in 0 folder edges",
                         self.list_new_links(base, head, {"lib/new/x.go": "lib/old/x.go"}))

    def test_import_of_a_folder_that_took_only_some_files_is_a_new_link(self):
        base = {"main.go": 'package main\nimport "ex.com/s/lib/old"', "lib/old/x.go": "", "lib/old/y.go": ""}
        head = {"main.go": 'package main\nimport "ex.com/s/lib/new"', "lib/new/x.go": "", "lib/old/y.go": ""}
        self.assertEqual("new links: 1 (0 inside one folder, not listed), in 1 folder edges",
                         self.list_new_links(base, head, {"lib/new/x.go": "lib/old/x.go"}))


if __name__ == "__main__":
    unittest.main()
