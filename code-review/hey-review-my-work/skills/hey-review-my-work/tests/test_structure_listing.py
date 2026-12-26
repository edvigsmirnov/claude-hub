"""Tests for review_tool/listings/structure_listing.py: python3 -m unittest discover -s tests"""
import unittest

from review_case import RepositoryTestCase


class StructureListingTest(RepositoryTestCase):
    def test_structure_lists_links_a_change_adds_with_base_counts_and_new_circles(self):
        self.commit_files({
            "game/Core/Service.cs": "using Game.Util;\nnamespace Game.Core;\npublic class Service { Helper helper; }\n",
            "game/Util/Helper.cs": "namespace Game.Util;\npublic class Helper {}\n",
        })
        self.write("game/Util/Helper.cs", (
            "using Game.Core;\nusing System.Linq;\nnamespace Game.Util;\npublic class Helper { Service service; }\n"
        ))
        self.init_review("--base", "HEAD")

        output = self.review("structure")

        self.assertEqual(output.splitlines(), [
            "new links: 1 (0 inside one folder, not listed), in 1 folder edges",
            "  game/Util -> game/Core  base: 0 forward, 1 back; I 0.00 -> 1.00  game/Util/Helper.cs:4",
            "new outside imports: 1",
            "  System.Linq  game/Util/Helper.cs:2",
            "new circles of folders: 1",
            "  game/Util -> game/Core -> game/Util",
            "    game/Util -> game/Core  game/Util/Helper.cs:4",
            "    game/Core -> game/Util  game/Core/Service.cs:3",
            "new circles of files: 1",
            "  game/Util/Helper.cs -> game/Core/Service.cs -> game/Util/Helper.cs",
            "    game/Util/Helper.cs -> game/Core/Service.cs  game/Util/Helper.cs:4",
            "    game/Core/Service.cs -> game/Util/Helper.cs  game/Core/Service.cs:3",
            "read: .cs 2 files, 2 linked; .py 4 files, 2 linked",
        ])

    def test_structure_reports_no_circle_when_the_change_deletes_the_way_back(self):
        self.commit_files({"core/service.py": "import util.helper\n", "util/helper.py": ""})
        self.write("core/service.py", "")
        self.write("util/helper.py", "import core.service\n")
        self.init_review("--base", "HEAD")

        output = self.review("structure").splitlines()

        self.assertIn("  util -> core  base: 0 forward, 1 back; I 0.00 -> 1.00  util/helper.py:1", output)
        self.assertIn("new circles of folders: 0", output)
        self.assertIn("new circles of files: 0", output)

    def test_structure_counts_no_link_of_a_renamed_file_as_new(self):
        body = "import util.helper\n\n\ndef serve(request):\n    return util.helper.clean(request)\n"
        self.commit_files({"core/service.py": body, "util/helper.py": ""})
        (self.repo / "core/service.py").unlink()
        self.write("core/server.py", body)
        self.git(self.repo, "add", "-A", "core")
        self.init_review("--base", "HEAD")

        self.assertEqual(self.review("structure").splitlines()[0],
                         "new links: 0 (0 inside one folder, not listed), in 0 folder edges")

    def test_structure_of_a_merge_request_compares_the_pushed_head_with_its_base(self):
        self.commit_files({"core/service.py": "", "util/helper.py": ""})
        self.git(self.repo, "push", "--quiet", "--force", "origin", "feature:main")
        self.write("core/service.py", "import util.helper\n")
        self.commit("use the helper")
        self.git(self.repo, "push", "--quiet", "origin", "feature:refs/merge-requests/7/head")
        self.write("core/service.py", "")
        self.init_review("--mr", "7")

        self.assertIn("  core -> util  base: 0 forward, 0 back; I - -> -  core/service.py:1",
                      self.review("structure").splitlines())

    def test_structure_of_a_whole_review_describes_the_tree(self):
        self.commit_files({
            "core/service.py": "import util.helper\nimport requests\n",
            "util/helper.py": "import core.service\nimport util.text\n",
            "util/text.py": "",
            "lua/a.lua": "local x = 1\n",
            "lua/b.lua": "local y = 1\n",
        })
        self.init_review("--whole")

        output = self.review("structure")

        self.assertEqual(output.splitlines(), [
            "structure: 9 files, 11 lines, 4 links",
            "read: .py 7 files, 5 linked",
            "not checked: no link found in 2 files .lua",
            "folders: 5, by lines",
            "  src: 3 files, 4 lines",
            "  core: 1 files, 2 lines",
            "  lua: 2 files, 2 lines",
            "  util: 2 files, 2 lines",
            "  tests: 1 files, 1 lines",
            "largest files:",
            "  core/service.py: 2 lines",
            "  src/app.py: 2 lines",
            "  util/helper.py: 2 lines",
            "  lua/a.lua: 1 lines",
            "  lua/b.lua: 1 lines",
            "  src/extra file.py: 1 lines",
            "  src/new mod.py: 1 lines",
            "  tests/test_app.py: 1 lines",
            "  util/text.py: 0 lines",
            "files that 8 or more use and that use 8 or more: 0",
            "files used from 4 or more other folders: 0",
            "links between folders: 3",
            "  core -> util  links: 1 forward, 1 back; I 0.50 -> 0.50  core/service.py:1",
            "  tests -> src  links: 1 forward, 0 back; I 1.00 -> 0.00  tests/test_app.py:1",
            "  util -> core  links: 1 forward, 1 back; I 0.50 -> 0.50  util/helper.py:1",
            "folders that use each other: 1",
            "  core <-> util  1 forward core/service.py:1, 1 back util/helper.py:1",
            "circles of folders: 1",
            "  2 folders: core, util",
            "    core -> util  core/service.py:1",
            "    util -> core  util/helper.py:1",
            "circles of files: 1",
            "  2 files: core/service.py, util/helper.py",
            "    core/service.py -> util/helper.py  core/service.py:1",
            "    util/helper.py -> core/service.py  util/helper.py:1",
        ])

    def test_structure_reads_no_data_file_as_code(self):
        self.commit_files({
            "sounds/step.ogg": "version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n",
            "tests/answers/search.json": '{"items": []}\n',
            "input/actions.inputactions": '{\n    "maps": []\n}\n',
            "fixes/app.patch":"--- a/src/app.py\n+++ b/src/app.py\n",
        })
        self.init_review("--whole")

        self.assertEqual(self.review("structure").splitlines()[1:3], [
            "read: .py 4 files, 2 linked", "folders: 2, by lines",
        ])

    def test_structure_refuses_edges_when_the_review_is_not_whole(self):
        self.write("src/app.py", "CHANGED = 1\n")
        self.init_review("--base", "HEAD")

        self.assertIn("--edges is for a whole review", self.read_review_error("structure", "--edges"))


if __name__ == "__main__":
    unittest.main()
