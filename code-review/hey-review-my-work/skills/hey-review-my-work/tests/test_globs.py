"""Tests for review_tool/globs.py: python3 -m unittest discover -s tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from review_tool.globs import compile_glob  # noqa: E402


class GlobTest(unittest.TestCase):
    """compile_glob reads class correction and EditorConfig patterns the way git reads .gitattributes patterns."""

    def test_pattern_matches_paths_as_git_wildmatch(self):
        cases = [
            ("config/balance/**", "config/balance/a.json", True),
            ("config/balance/**", "config/balance/deep/a.json", True),
            ("config/balance/**", "other/config/balance/a.json", False),
            ("*.json", "a/b/c.json", True),
            ("src/*.py", "src/a.py", True),
            ("src/*.py", "src/sub/a.py", False),
            ("**/Tests/**", "Assets/Game/Tests/A.cs", True),
            ("**/Tests/**", "Assets/GameTests/A.cs", False),
            ("/docs/*.md", "docs/a.md", True),
            ("docs/", "docs/a/b.md", True),
            ("docs/", "src/docs/b.md", False),
            ("file?.txt", "file1.txt", True),
            ("file?.txt", "file12.txt", False),
            ("[!a]b.txt", "cb.txt", True),
            ("[!a]b.txt", "ab.txt", False),
            ("[^a]b.txt", "cb.txt", True),
            ("[^a]b.txt", "ab.txt", False),
            ("[a^]b.txt", "^b.txt", True),
            ("[]a]b.txt", "]b.txt", True),
            ("[!]a]b.txt", "]b.txt", False),
            ("[a-c]b.txt", "bb.txt", True),
            ("[user-id]b.txt", "db.txt", True),
            ("[user-id]b.txt", "rb.txt", True),
            ("[user-id]b.txt", "ib.txt", False),
            ("a[!b]c.txt", "a/c.txt", False),
            ("[[]slug]/a.txt", "[slug]/a.txt", True),
            ("a+b(1).txt", "a+b(1).txt", True),
            ("{a,b}.txt", "{a,b}.txt", True),
        ]
        for pattern, path, matches in cases:
            with self.subTest(pattern=pattern, path=path):
                self.assertEqual(bool(compile_glob(pattern).fullmatch(path)), matches)

    def test_braces_match_one_of_their_parts(self):
        cases = [
            ("*.{cs,vb}", "src/a.vb", True),
            ("*.{cs,vb}", "src/a.js", False),
            ("{a,{b,c}}.x", "c.x", True),
            ("{a,b}.txt", "{a,b}.txt", False),
            ("{unclosed.txt", "{unclosed.txt", True),
        ]
        for pattern, path, matches in cases:
            with self.subTest(pattern=pattern, path=path):
                self.assertEqual(bool(compile_glob(pattern, braces=True).fullmatch(path)), matches)

    def test_extended_glob_groups_match_as_jest_reads_them(self):
        cases = [
            ("**/?(*.)+(spec|test).[jt]s?(x)", "src/order.test.tsx", True),
            ("**/?(*.)+(spec|test).[jt]s?(x)", "test.js", True),
            ("**/?(*.)+(spec|test).[jt]s?(x)", "src/order.check.js", False),
            ("@(src|lib)/*.js", "lib/a.js", True),
            ("@(src|lib)/*.js", "app/a.js", False),
            ("*(ab).js", "ababab.js", True),
            ("!(draft)*.md", "final.md", True),
            ("!(draft)*.md", "draft-1.md", False),
            ("?(x).js", "?(x).js", False),
        ]
        for pattern, path, matches in cases:
            with self.subTest(pattern=pattern, path=path):
                compiled = compile_glob(pattern, braces=True, extglob=True)
                self.assertEqual(bool(compiled.fullmatch(path)), matches)

    def test_extended_glob_groups_are_plain_characters_without_extglob(self):
        self.assertTrue(compile_glob("?(x).js").fullmatch("a(x).js"))


if __name__ == "__main__":
    unittest.main()
