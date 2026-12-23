#!/usr/bin/env python3
"""Work folder, snapshot worktree or folder copy and fix patches for a verified review of code and other work.

Commands (run inside the reviewed repository or folder):
  init [--base REF | --since TREEISH | --mr N [--remote NAME] | --whole] [--path P ...]
                     (moves the earlier reviews of this checkout to _done/ in the work base, without their
                      worktrees and scratch files, except a review another running Claude Code session holds,
                      which it prints as a held: line; names the newest archived review that shares a file and has
                      open findings)
  estimate [--base REF | --since TREEISH | --whole] [--path P ...]  (sizes a review without starting one)
  list               (the files of the review again, with class, lens, reading units and size)
  criteria [FILE [--draft]]  (lists the project's saved field criteria, or checks one criteria file)
  earlier            (the open findings of the earlier review init named)
  finish             (moves the review to _done/ now, without its worktrees and scratch files, and prints its new
                      folder and state; refused while its worktree has unsaved edits)
  status             (state: none, in-progress, findings-open, fixed, or outdated for a review recorded by the
                      earlier hey-review-my-work, which only status and finish accept; the first status of a
                      Claude Code session records its context size, where the session's first group starts; a
                      held: line per review of this checkout another running session holds)
  take               (inside a Claude Code session: makes it the holder of the --work review, else of the newest
                      review another session holds; that session no longer sees it)
  tree-key
  mark STEP [--candidates C --proofs P]
                     (steps in order: triage, baseline, group-N in any order, seams, tests when the tests area
                      applies, fixes, report; each refuses before the steps ahead of it are marked.
                      mark triage refuses while the triage record lacks a part or a file with a lens is in no
                      group and not excluded; mark group-N needs the candidates noted and proofs run, refuses
                      while an area other than tests lacks a file of group N whose lens it judges in
                      groups[N-1].judged.<area>, and records the group's context growth and sizes at its first
                      mark)
  now STEP [reading | second-reading | proving]
                     (the step the session works on, and for a group what it does there; mark STEP clears it)
  progress           (for the plugin: the steps of this session's review and their states as JSON; writes nothing)
  auto [on [--max N] | off]   (automatic sessions for this review; off by default, at most N in a row, 20)
  handoff            (inside a Claude Code session: the plugin clears the context and continues the review when the
                      turn ends; refused while auto is off, after the report, after N in a row, or when nothing new was
                      saved since the last automatic session: a step, fix, finding, judged file or test check)
  handoff take --session ID --reason REASON [--empty-answer]  (for the plugin: prints none, go, held or dropped)
  hook stop          (Stop hook: records running background work in the session's handoff marker)
  check record COMMAND RESULT [--log FILE] | check list
  artifact SLUG VERSION
  worktree create [--base] [--sparse [PATH ...]] | reset | link PATH ... | remove
                     (--sparse checks out only the review's files and the paths given; outside git: create, reset
                      and remove a folder copy instead)
  patch save ID
  apply ID ... | apply all
  mutate SPEC.json [--timeout SECONDS]
  test-map [--coverage FILE ...]   (lcov or Cobertura XML)
  new-names [--group N] [--nearby]  (declarations on added lines with their kind, marked new word or word in
                      base, with head uses of functions, types, fields and constants, then renamed names and
                      files; a whole review lists the declarations of the files. --nearby: the functions holding a
                      changed line, with their parameters and the names declared inside)
  comments [--group N] [--all | --nearby | --stale-names]  (comment units on added lines, every one in a whole
                      review, by category: code, task, doc, inline; directive and license only counted unless
                      --all. --nearby: unchanged units in and directly above changed functions. --stale-names:
                      comments that still name removed or renamed names or removed string literals)
  new-imports        (dependency lines the change adds: source and target module, base edge counts both ways,
                      instability of both ends, new module cycles; a whole review lists all dependency lines)
  removed-names [--data]  (identifiers on deleted lines that the head's source and test files no longer contain,
                      with the new name of a renamed one and the docs and config that still name them; --data:
                      data files too)
  new-warnings --head FILE [--base FILE] [--filter added|file]  (SARIF or "path:line[:col]: text" and
                      "path(line,col): text" warnings of the head run that no base run entry matches by path, rule,
                      message without numbers and line text; kept on added lines or in changed files)
  copies [--group N] [--renamed]  (added runs of 5+ code lines equal to code elsewhere in the head source and
                      test files, whitespace and comments ignored; a whole review compares each file of group N)
  co-change [--since DATE]  (history partners of each changed file: at least 5 shared commits and 30 % degree,
                      marked touched or untouched by the change; a whole review lists partners only)

--work DIR before the command picks a work folder. The default is the newest review of this checkout; inside a
Claude Code session, the newest one of this checkout the session holds, else the review it holds in another folder,
else the newest one of this checkout no other running session holds.
"""
import argparse
import base64
import codecs
import collections
import configparser
import contextlib
import ctypes
import datetime
import difflib
import functools
import glob
import hashlib
import json
import keyword
import math
import os
import posixpath
import re
import shutil
import signal
import string
import subprocess
import sys
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ElementTree
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python before 3.11: TOML test settings are not read.
    tomllib = None

# Review areas in report order; a finding id is the area's letter and a number. lenses: the file lenses whose files
# the area judges in every group. cross: the area may also judge files of the other lens that meet its trigger.
# group: the filing and proof group of a code area, A behaviour, B quality, C maintainability; None for a work
# area. optional: may be left out with a reason. depth: an applied area records what ran and what was only read.
# specialist: a part that only was read calls for a qualified reviewer. codeExceptions: the code-reference proofs a
# group A or B area accepts. maxSeverity: the highest severity a finding of the area may take. Each field the work
# belongs to adds one area after these, with two or three letters.
AREAS = [
    {"id": "task", "letter": "T", "title": "Task fit", "lenses": ["code", "work"], "cross": False, "group": "A",
     "optional": False, "depth": False, "specialist": False, "codeExceptions": ["missing-requirement"],
     "maxSeverity": "blocker"},
    {"id": "research", "letter": "A", "title": "Research adequacy", "lenses": ["work"], "cross": False,
     "group": None, "optional": True, "depth": False, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "correctness", "letter": "B", "title": "Correctness", "lenses": ["code"], "cross": False, "group": "A",
     "optional": False, "depth": False, "specialist": True, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "robustness", "letter": "R", "title": "Robustness", "lenses": ["work"], "cross": False, "group": None,
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "evidence", "letter": "E", "title": "Evidence", "lenses": ["work"], "cross": False, "group": None,
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "security", "letter": "X", "title": "Security", "lenses": ["code"], "cross": False, "group": "B",
     "optional": True, "depth": True, "specialist": True, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "performance", "letter": "P", "title": "Performance and resources", "lenses": ["code"], "cross": False,
     "group": "B", "optional": True, "depth": True, "specialist": False, "codeExceptions": ["missing-release"],
     "maxSeverity": "blocker"},
    {"id": "compatibility", "letter": "K", "title": "Compatibility", "lenses": ["code"], "cross": True,
     "group": "B", "optional": True, "depth": True, "specialist": False, "codeExceptions": ["persisted-rename"],
     "maxSeverity": "blocker"},
    {"id": "fit", "letter": "F", "title": "Fit with surroundings", "lenses": ["work"], "cross": False,
     "group": None, "optional": False, "depth": False, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "ux", "letter": "U", "title": "User experience", "lenses": ["code"], "cross": True, "group": "B",
     "optional": True, "depth": True, "specialist": True, "codeExceptions": ["shown-text"],
     "maxSeverity": "blocker"},
    {"id": "design", "letter": "D", "title": "Design and architecture", "lenses": ["code"], "cross": False,
     "group": "C", "optional": False, "depth": True, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "simplicity", "letter": "S", "title": "Reuse and simplicity", "lenses": ["code", "work"],
     "cross": False, "group": "C", "optional": False, "depth": True, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "conventions", "letter": "V", "title": "Conventions and docs", "lenses": ["code"], "cross": True,
     "group": "C", "optional": False, "depth": True, "specialist": False, "codeExceptions": [],
     "maxSeverity": "blocker"},
    {"id": "clarity", "letter": "L", "title": "Clarity", "lenses": ["work"], "cross": True, "group": None,
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "blocker"},
    {"id": "tests", "letter": "Q", "title": "Tests", "lenses": ["code"], "cross": False, "group": "C",
     "optional": True, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "should-fix"},
    {"id": "comments", "letter": "C", "title": "Comments", "lenses": ["code"], "cross": False, "group": "C",
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "should-fix"},
    {"id": "naming", "letter": "N", "title": "Naming", "lenses": ["code"], "cross": False, "group": "C",
     "optional": False, "depth": False, "specialist": False, "codeExceptions": [], "maxSeverity": "should-fix"},
]
AREA_BY_ID = {area["id"]: area for area in AREAS}
AREA_LETTERS = "".join(area["letter"] for area in AREAS)
# A finding id: one area letter or a field's two or three letters, then a number.
FINDING_ID = re.compile(r"^([A-Z]{1,3})([0-9]+)$")
FIELD_AREA_PREFIX = "field-"
# Saved field criteria, one file per field in the reviewed project (areas/criteria.md § Saved criteria).
CRITERIA_FOLDER = ".claude/review-criteria"
# The project's saved class rules, written by mark triage from the triage's class moves marked "save". It lives in
# the criteria folder, so the tree key leaves it out and saving rules does not read as a change since init.
CLASS_RULES_FILE = f"{CRITERIA_FOLDER}/classes.json"
CRITERIA_HEADER_KEYS = ("Field", "Built", "Approved", "Topics from", "Decisions applied", "Sources")
CRITERIA_DATE_KEYS = ("Built", "Approved")
CRITERION_KEYS = ("Check", "Sources", "Proof", "Added")
CRITERION_UNDERSTOOD = "named only"
CRITERIA_HEADER_LINE = re.compile(r"^([A-Z][a-z]*(?: [a-z]+)*): (.*)$")
CRITERION_HEADING = re.compile(r"^## (\d+)\. (\S.*)$")
CRITERION_LINE = re.compile(r"^- ([A-Z][a-z]*): (.*)$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Area ids and finding letters of code reviews recorded with the nine areas used before the twelve code areas.
LEGACY_AREA_IDS = ["task", "bugs", "security", "tests", "design", "integration", "simplicity", "comments", "naming"]
LEGACY_AREAS = {"bugs": "correctness", "integration": "conventions"}
LEGACY_LETTERS = {"I": "V"}
LEGACY_FINDING_ID = re.compile(f"^([{''.join(LEGACY_LETTERS)}])([0-9]+)$")
ADDED_AREA_REASON = "added after this review's triage"
SECOND_PASS = re.compile(r"^(Ran|Not run):\s*\S")
BASE_CANDIDATES = [
    "origin/HEAD", "origin/main", "origin/master", "origin/develop", "origin/dev",
    "main", "master", "develop", "dev",
]
MAINLINE_BRANCHES = {candidate.removeprefix("origin/") for candidate in BASE_CANDIDATES} - {"HEAD"}
# Variables that choose transport, helpers and config files. Every other GIT_* variable, such as GIT_DIR or
# GIT_INDEX_FILE set by a git hook, would point the commands at another repository or index.
KEPT_GIT_VARIABLES = {
    "GIT_EXEC_PATH", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSL_CAINFO", "GIT_SSL_NO_VERIFY", "GIT_ASKPASS",
    "GIT_TERMINAL_PROMPT", "GIT_HTTP_PROXY_AUTHMETHOD", "GIT_ALLOW_PROTOCOL", "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_COUNT", "GIT_CEILING_DIRECTORIES",
}
KEPT_GIT_PREFIXES = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
# git grep has no plumbing form, so the settings that change its output format are pinned.
GREP_PINNED = [
    "-c", "grep.lineNumber=false", "-c", "grep.column=false", "-c", "grep.fullName=false", "-c", "color.grep=never",
]
# Control characters and the lone surrogates that stand for bytes that are not UTF-8.
PATH_CHARACTERS_TO_ESCAPE = re.compile("[\x00-\x1f\x7f\udc80-\udcff]")
C_ESCAPES = {"\a": "\\a", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\v": "\\v", "\f": "\\f", "\r": "\\r",
             '"': '\\"', "\\": "\\\\"}
REVIEW_IDENTITY = ["-c", "user.name=review", "-c", "user.email=review@localhost"]
SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vs"}
LARGEST_COUNTED_FILE = 2_000_000
LARGE_FILE_NOTE = "over 2 MB, not read"
OVER_SIZE_LABEL = "files over 2 MB"
BINARY_SAMPLE_BYTES = 8000
# The header of Unity's text serialization. The GameCI .gitattributes for Unity marks these files linguist-generated
# only to hide them from language statistics; people author them in the Unity Editor, so they are reviewed as data.
UNITY_YAML_HEADER = re.compile(rb"%YAML [0-9.]+\r?\n%TAG !u! tag:unity3d\.com,")
# Pack limits for a long git cat-file --batch run, so its memory stays bounded on large repositories.
CAT_FILE_LIMITS = [
    "-c", "core.packedGitWindowSize=64m", "-c", "core.packedGitLimit=512m", "-c", "core.deltaBaseCacheLimit=64m",
]
# The bytes of a word: git's word characters (ASCII letters, digits, "_") and every non-ASCII byte, so a UTF-8 name
# such as "Größe" is one word. Translating with a table turns every other byte into a space.
WORD_BYTES = (string.ascii_letters + string.digits + "_").encode() + bytes(range(0x80, 0x100))
NON_WORD_TO_SPACE = bytes(byte if byte in WORD_BYTES else 0x20 for byte in range(256))
# Names such as PHP "$total" and TypeScript "#count" also hold "$" or "#".
NON_NAME_TO_SPACE = bytes(byte if byte in WORD_BYTES + b"$#" else 0x20 for byte in range(256))
PR_SET_PDEATHSIG = 1
LIBC = ctypes.CDLL(None) if sys.platform.startswith("linux") else None
REVIEW_PID = os.getpid()
UTF16_MARKS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
FILE_KINDS = {"160000": "submodule", "120000": "link"}
STATE_LOCK_WAIT_SECONDS = 30
STATE_LOCK_STALE_SECONDS = 600
# No command holds a snapshot index this long (the longest measured run took 36 s), so an older copy is left over.
INDEX_COPY_MAX_AGE_SECONDS = 3600
INDEX_COPY_NAME = re.compile(r"^review-index-([0-9]+)-")
MUTATION_RECORD = "mutation-active.json"
# Names the work base in the common git dir and the cache folder under ~/.cache.
SKILL_NAME = "hey-review-my-work"
# The steps of a review in order; the reading groups come after baseline, and tests only when the tests area
# applies. A review without code-lens files marks baseline without running one.
STEPS_BEFORE_GROUPS = ("triage", "baseline")
STEPS_AFTER_GROUPS = ("seams", "tests", "fixes", "report")
# What a session does in a reading group, in the usual order; only a high-risk group gets a second reading.
ACTIVITIES = ("reading", "second-reading", "proving")
EARLIER_SKILL_NOTE = ("recorded by the earlier hey-review-my-work, which this version cannot continue; run finish, "
                      "then init to start the review again")
ARCHIVE_FOLDER = "_done"
PROC = Path("/proc")
# Field 22 of /proc/<pid>/stat is the process start time in clock ticks since boot: with the pid it tells a
# Claude Code session from a later process that reuses its pid.
PROC_START_FIELD = 22
# The review's notes of candidates and leads, kept across sessions (SKILL.md § 3).
CANDIDATES_FILE = "candidates.md"
# Throwaway files of a review; an archived review keeps its state, review.json, candidates, report and patches.
ARCHIVE_DROPPED = ("scratch", "no-hooks", MUTATION_RECORD)
SKILL_FOLDER = Path(__file__).resolve().parent
# Outside git, fixes are made in a folder copy under the cache folder; git diff --no-index puts a/<copy name>/ and
# b/<copy name>/ before each path of its patches.
COPY_FOLDER = "copies"
COPY_PATCH_STRIP = 2
# The lens of each file class: the code areas judge code-lens files, the work areas work-lens files. A class
# without a lens (generated, binary, link, submodule) is never read.
LENS_BY_CLASS = {"source": "code", "test": "code", "config": "code", "prose": "work", "data": "work", "image": "work"}
LENS_NAMES = {"code": "code", "work": "other work"}
# The classes a triage class move may give a file: every class but the git kinds, which git's mode decides.
MOVABLE_CLASSES = sorted({*LENS_BY_CLASS, "generated", "binary"})
CLASS_MOVES_SHAPE = ('"classMoves": a list of {"glob": "<pattern>", "class": "<class>", "reason": "...", '
                     '"save": true or false}')
# The classes the code tools list and search: the code-lens classes.
CODE_CLASSES = {file_class for file_class, lens in LENS_BY_CLASS.items() if lens == "code"}
# The classes whose mention of a removed name counts as a use; configuration that names it is a stale reference.
CODE_USE_CLASSES = {"source", "test"}
# The classes a name search reads by default: code and documents.
SEARCHED_CLASSES = CODE_CLASSES | {"prose"}
PASS_AREAS = {"tests"}
GROUP_STEP = re.compile(r"^group-([0-9]+)$")
BYTES_PER_TOKEN = 4
# No measured source; a code group of this size fits one session by the group context model below.
SESSION_READ_TOKENS = 80_000
# The context-guard plugin's first note comes at this setting, with the same default, so a review session stops
# where the guard would ask to save.
CONTEXT_BUDGET_SETTING = "CONTEXT_GUARD_FIRST_WARNING"
DEFAULT_CONTEXT_BUDGET_TOKENS = 350_000
# Fit over 20 single-group review sessions: reading a group, its callers, proofs and notes grows the context by
# about 136k tokens plus half the group's code size; the code size alone predicts the growth poorly.
GROUP_CONTEXT_BASE_TOKENS = 136_000
GROUP_CONTEXT_TOKENS_PER_CODE_TOKEN = 0.52
# Median context at the start of those 20 sessions.
REVIEW_SESSION_START_TOKENS = 53_000
# Context growth of one reviewed group of other work only, by its place in the session ("first" after a session
# start, else "later"): the median growth of the work groups recorded by `mark group-N`, fitted offline over
# WORK_MODEL_RUNS reviews. Groups whose files the session had opened before the review are not in the fit.
WORK_GROUP_GROWTH_TOKENS = {"first": 43_300, "later": 16_100}
WORK_MODEL_RUNS = 5
CODE_MODEL_LABEL = "from code reviews"
# The context size is in the last assistant entry's usage; the tail holds it even for a long session.
TRANSCRIPT_TAIL_BYTES = 400_000
AUTO_SESSIONS_MAX = 20
# The setup's Sessions question: each next session started by the user, or automatically.
SESSIONS_ANSWERS = ("manual", "auto")
EARLIER_ANSWERS = ("fresh", "recheck")
MUTATION_KEYS = ("group", "path", "find", "replace", "command", "note")
# code-maat's default of 5 shared commits finds almost no partners in a history under 200 commits.
CO_CHANGE_MIN_SHARED = 5
CO_CHANGE_MIN_SHARED_SHORT = 3
CO_CHANGE_SHORT_HISTORY = 200
CO_CHANGE_MIN_DEGREE = 30
CO_CHANGE_MAX_FILES = 30

LOCK_FILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "cargo.lock", "poetry.lock", "composer.lock",
    "go.sum", "gemfile.lock", "packages.lock.json", "uv.lock",
}
GENERATED_SUFFIXES = (
    ".meta", ".min.js", ".min.css", ".map", ".g.cs", ".designer.cs", ".pb.go", "_pb2.py", ".generated.cs",
)
GENERATED_FOLDERS = {"generated", "dist", "vendor", "node_modules", "third_party"}
# The comment by which a generator marks its output: protoc, gRPC, .NET and go headers and the common wordings.
# It counts only in the file's leading comment block, where go's rule places it; "do not edit" alone, which
# LICENSE_COMMENT matches, is too weak to decide a class. "automatically generated" counts only where it speaks of
# the file itself, since handwritten files describe other generated files with the same words.
GENERATED_WORDS = r"(?:auto-|automatically |mechanically )generated"
GENERATED_MARKER = re.compile(
    r"@generated|<auto-generated|Code generated .* DO NOT EDIT\.|Generated by .*do not edit"
    r"|Any modifications to this file will be lost"
    rf"|^[^\w\n]*{GENERATED_WORDS} (?:by|from|with|using|file|code)\b"
    rf"|\bthis (?:file|code|module|script|class|header) (?:is|was|has been) {GENERATED_WORDS}\b"
    rf"|\bdo not (?:edit|modify)\b.*\b{GENERATED_WORDS}\b|\b{GENERATED_WORDS}\b.*\bdo not (?:edit|modify)\b",
    re.IGNORECASE | re.MULTILINE)
# The starts of comment lines and of block comments with their ends; "<?" opens an XML declaration or PHP code,
# which a generated header may follow. In a document "#" opens a heading, so only "//" opens a comment line there.
LINE_COMMENT_STARTS = ("//", "#", "--", ";", "<?")
DOCUMENT_LINE_COMMENT_STARTS = ("//",)
BLOCK_COMMENTS = {"/*": "*/", "<!--": "-->", '"""': '"""', "'''": "'''"}
# Linguist's rule for minified JavaScript and CSS: an average line length over this many characters.
MINIFIED_LINE_LENGTH = 110
MINIFIABLE_SUFFIXES = (".js", ".mjs", ".cjs", ".css")
# Test definitions by language, a test framework's import and a test both in the file's first bytes, as CodeQL's
# Tests.qll reads them. vitest's in-source tests (import.meta.vitest) and Rust's #[cfg(test)] blocks sit inside
# source files, which stay source.
PYTHON_TEST_IMPORT = re.compile(r"^\s*(?:import|from)\s+(?:pytest|unittest)\b", re.MULTILINE)
PYTHON_TEST_DEFINITION = re.compile(r"^\s*(?:async\s+)?def\s+test_|^\s*class\s+\w+\(.*TestCase\b", re.MULTILINE)
SCRIPT_TEST_CALL = re.compile(r"(?<![\w$.])(?:describe|it|test)\s*\(")
SCRIPT_TEST_SUPPORT = re.compile(
    r"(?<![\w$.])expect\s*\(|(?:from\s*|require\(\s*)['\"](?:vitest|@jest/globals|node:test)['\"]")
SCRIPT_IN_SOURCE_TESTS = "import.meta.vitest"
CSHARP_TEST_ATTRIBUTE = re.compile(r"\[\s*(?:Test|TestFixture|TestMethod|TestClass|Fact|Theory|UnityTest)\s*[\],(]")
PHP_TEST_CASE = re.compile(r"\bextends\s+\\?(?:\w+\\)*TestCase\b")
# The .gitattributes attributes, from GitHub Linguist, by which a repository declares a file's class.
CLASS_ATTRIBUTES = ("linguist-generated", "linguist-vendored", "linguist-documentation")
# Suffixes of the files Unity writes in its YAML text format; a generated mark on them only hides them from
# language statistics, so they stay data until their first bytes show another format.
UNITY_YAML_SUFFIXES = {
    ".asset", ".prefab", ".unity", ".mat", ".anim", ".controller", ".playable", ".lighting", ".terrainlayer",
    ".overridecontroller", ".rendertexture",
}
# SonarQube's project file at the repository root; sonar.tests names test folders, sonar.test.inclusions narrows them.
SONAR_PROJECT_FILE = "sonar-project.properties"
PROPERTY_LINE = re.compile(r"([^=:\s]+)\s*[=:]?\s*(.*)")
# pytest's configuration files in the order pytest prefers them within one folder, with the section that holds
# its options in an ini file.
PYTEST_FILES = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")
PYTEST_INI_SECTIONS = {"pytest.ini": "pytest", ".pytest.ini": "pytest", "tox.ini": "pytest", "setup.cfg": "tool:pytest"}
PHPUNIT_FILES = ("phpunit.xml", "phpunit.xml.dist")
DOTNET_PROJECT_SUFFIXES = (".csproj", ".fsproj", ".vbproj")
UNITY_ASSEMBLY_SUFFIXES = (".asmdef", ".asmref")
UNITY_TEST_REFERENCES = {"UnityEngine.TestRunner", "UnityEditor.TestRunner"}
UNITY_META_GUID = re.compile(r"^guid:\s*([0-9a-fA-F]+)", re.MULTILINE)
# jest's configuration files; package.json holds jest's options under its "jest" key.
JEST_CONFIG_NAME = re.compile(r"jest\.config\.(?:json|[cm]?[jt]s)")
JEST_OPTIONS = ("rootDir", "roots", "testMatch", "testRegex", "testPathIgnorePatterns")
# vitest's configuration files; vitest prefers vitest.config to vite.config, which counts only with a test section.
VITEST_CONFIG_NAME = re.compile(r"(?:vitest|vite)\.config\.[cm]?[jt]s")
VITEST_OPTIONS = ("include", "exclude")
# The test files runners find without settings, each for its own language: pytest's test_*.py and *_test.py,
# conftest.py as pytest's test support, go's *_test.go, and jest's and vitest's files under __tests__ or named
# with .test or .spec before a JavaScript or TypeScript suffix.
PYTEST_DEFAULT_TEST_FILE = re.compile(r"(?:.*/)?(?:test_[^/]*|[^/]*_test)\.py")
PYTEST_SUPPORT_FILE = re.compile(r"(?:.*/)?conftest\.py")
GO_TEST_FILE = re.compile(r"(?:.*/)?[^/]*_test\.go")
SCRIPT_DEFAULT_TEST_FILE = re.compile(r"(?:.*/)?(?:__tests__/(?:.*/)?[^/]*|(?:[^/]*\.)?(?:test|spec))\.[cm]?[jt]sx?")
# Files jest and vitest leave out unless their settings name other ones.
SCRIPT_DEFAULT_EXCLUDE = re.compile(r"(?:.*/)?node_modules/.*")
# A JavaScript or TypeScript string literal without substitutions, its content in one of three groups.
SCRIPT_STRING = r"""'((?:\\.|[^'\\\n])*)'|"((?:\\.|[^"\\\n])*)"|`((?:\\.|[^`\\$])*)`"""
SCRIPT_STRING_CONTENT = re.compile(SCRIPT_STRING)
# An option value that is a string or an array of strings, followed by the end of its entry.
SCRIPT_STRINGS_VALUE = re.compile(
    rf"\s*(?:(?:{SCRIPT_STRING})|\[\s*(?:(?:{SCRIPT_STRING})\s*,\s*)*(?:(?:{SCRIPT_STRING})\s*,?\s*)?\])\s*(?=[,}}])")
SCRIPT_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
# The tokens of a JavaScript or TypeScript configuration file that place an option in its object literals:
# comments, keys with their colon, strings (a template string whole) and brackets; any other word or character is
# a token of its own.
SCRIPT_TOKEN = re.compile(r"""
    (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<key>(?:[A-Za-z_$][\w$]*|'[^'\\\n]*'|"[^"\\\n]*")\s*:(?!:))
  | (?P<string>'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`)
  | (?P<open>[{\[])
  | (?P<close>[}\]])
  | [\w$]+|\S
""", re.VERBOSE | re.DOTALL)
# The value of a configuration option that is set to anything but a string or an array of strings.
NOT_LITERAL = object()
GLOB_CHARACTERS = re.compile(r"[*?\[{]")
GROUP_CLOSINGS = {"{": "}", "(": ")"}
# Extended glob groups as micromatch reads them, each a format for the regular expression of its parts.
EXTGLOB_FORMS = {"?": "{}?", "*": "{}*", "+": "{}+", "@": "{}", "!": "(?!{})[^/]*"}
TEST_FOLDERS = {
    "test", "tests", "spec", "specs", "__tests__", "testing", "functionaltests", "unittests", "integrationtests",
    "acceptancetests", "e2e",
}
TEST_FOLDER_ENDINGS = ("_tests", "-tests", ".tests", "_test", "-test", ".test")
# A folder such as EditorTests: "Tests" after a lower-case letter, so "Latests" stays a plain folder.
COMPOUND_TEST_FOLDER = re.compile(r"[a-z]Tests$")
FIXTURE_FOLDERS = {"fixture", "fixtures", "__fixtures__", "testdata", "snapshots", "__snapshots__"}
# go's folder of test data inside a module, which the go tool ignores as a package.
GO_TEST_DATA = re.compile(r"(?:.*/)?testdata/.*")
TEST_STEM_ENDINGS = ("Test", "Tests", "Spec", "_test", "_spec")
DOC_SUFFIXES = {".md", ".rst", ".adoc", ".txt"}
# Document formats written for readers: under a test folder such a file is prose unless it sits in a fixture folder,
# while plain text there is usually expected output.
WRITTEN_DOC_SUFFIXES = DOC_SUFFIXES - {".txt"}
# Image files the Read tool shows as images; other image formats count as binary.
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
# The evidence of an office or PDF file's class: read through a converter, or binary without one.
CONVERTED_EVIDENCE = "converted text"
NO_CONVERTER_EVIDENCE = "no converter"
# Suffix: (class after conversion, converter commands in order of preference).
CONVERTED_SUFFIXES = {
    ".docx": ("prose", ("pandoc",)),
    ".odt": ("prose", ("pandoc",)),
    ".rtf": ("prose", ("pandoc",)),
    ".epub": ("prose", ("pandoc",)),
    ".pdf": ("prose", ("pdftotext",)),
    ".doc": ("prose", ("soffice", "libreoffice")),
    ".pptx": ("prose", ("soffice", "libreoffice")),
    ".odp": ("prose", ("soffice", "libreoffice")),
    ".xlsx": ("data", ("soffice", "libreoffice")),
    ".xls": ("data", ("soffice", "libreoffice")),
    ".ods": ("data", ("soffice", "libreoffice")),
}
# Build, tool and CI configuration and the settings files code reads at start: read with the code. Names are
# compared in lower case.
CONFIG_NAMES = {
    "package.json", "composer.json", "pyproject.toml", "setup.cfg", "cargo.toml", "pom.xml", "cmakelists.txt",
    "makefile", "gnumakefile", "dockerfile", "jenkinsfile", "global.json", "nuget.config", ".editorconfig",
    ".gitattributes", ".gitignore", ".npmrc", ".nvmrc", ".python-version", ".tool-versions", ".gitlab-ci.yml",
    ".travis.yml", "azure-pipelines.yml", "bitbucket-pipelines.yml", ".flake8", ".pylintrc", ".clang-format",
    ".clang-tidy", ".rubocop.yml", ".golangci.yml", ".yamllint", "stylecop.json", ".globalconfig",
}
CONFIG_SUFFIXES = {
    ".csproj", ".vcxproj", ".fsproj", ".vbproj", ".sln", ".slnx", ".props", ".targets", ".asmdef", ".asmref",
    ".ini", ".gradle",
}
# Configuration names with a variable part, such as tsconfig.base.json or docker-compose.dev.yml.
VARIANT_CONFIG_NAME = re.compile(
    r"(?:tsconfig|jsconfig|appsettings)[\w.-]*\.json|requirements[\w.-]*\.(?:txt|in)|(?:docker-)?compose[\w.-]*\.ya?ml"
    r"|\.(?:eslint|prettier|stylelint|babel|markdownlint)rc(?:\.\w+)?"
    r"|(?:eslint|prettier|stylelint|babel|vite|webpack|jest|vitest|rollup)\.config\.\w+"
    r"|\.?ruff\.toml|(?:phpunit|phpcs)\.xml(?:\.dist)?|phpstan\.neon(?:\.dist)?|biome\.jsonc?|[\w.-]*\.env\.example"
)
# Folders whose data files (JSON, YAML, INI and the like) are settings; CI folders whose YAML files are pipelines.
CONFIG_FOLDERS = {"config", "settings"}
CI_FOLDERS = {".github", ".circleci"}
TABLE_SUFFIXES = {".csv", ".tsv"}
DATA_CONTEXT_LINES = 10
NEW_SIDE_HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
OLD_SIDE_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s")
# Per heading format, the line that opens or closes a block whose lines are never headings: a Markdown code fence,
# an AsciiDoc listing or literal block.
BLOCK_DELIMITERS = {".md": re.compile(r"^ {0,3}(`{3,}|~{3,})"), ".adoc": re.compile(r"^(-{4,}|\.{4,})\s*$")}
# The formats of the files that builds and tests do not read, when their class is prose or image. ".txt" stays out
# because of requirements files.
CHECK_NEUTRAL_SUFFIXES = WRITTEN_DOC_SUFFIXES | IMAGE_SUFFIXES
CHECK_NEUTRAL_FOLDERS = (".claude/tasks/",)
IMPORT_LINE = re.compile(
    r"^\s*(#\s*include|@?import|from|use|using|require\w*|include\w*|load|source)\b"
    r"|\b(require|import|import_module)\s*\("
)
IMPORT_WORD = re.compile(r"[\w-]+")
MENTIONED_NAME = re.compile(r"[\w.-]+")
NAME_KEY_SEPARATORS = re.compile(r"[-_.]")
SHARED_STEM_LIMIT = 3
HUNK_HEADER = re.compile(r"^@@ -([0-9]+)(?:,[0-9]+)? \+([0-9]+)")
# Text warning lines: "path:line[:column]: text" (flake8, mypy, ESLint unix, PHPStan raw, go vet) and
# "path(line,column): text" (MSBuild, Unity).
WARNING_COLON_LINE = re.compile(
    r"^(?P<path>(?:[A-Za-z]:)?[^:(]+?):(?P<line>[0-9]+)(?::(?P<column>[0-9]+))?:\s*(?P<text>.*)$"
)
WARNING_PARENTHESIS_LINE = re.compile(
    r"^(?P<path>[^(]+?)\((?P<line>[0-9]+)(?:,(?P<column>[0-9]+))?(?:,[0-9]+,[0-9]+)?\)\s*:\s*(?P<text>.*)$"
)
# The rule of a text warning: "[rule]" (mypy, ESLint unix with its severity prefix), "(rule)" or a code (CS0168).
WARNING_RULE = re.compile(
    r"\[(?:(?:Error|Warning)/)?(?P<bracket>[^\]\s]+)\]|\((?P<parenthesis>[\w./@-]+)\)|\b(?P<code>[A-Z]+[0-9]+)\b"
)
# MSBuild ends a warning with its project file, whose absolute path differs between the base and head checkouts.
MSBUILD_PROJECT_SUFFIX = re.compile(r"\s+\[[^\]]+\.\w*proj\]$")
ToolWarning = collections.namedtuple("ToolWarning", "path line column rule message")
CodeLine = collections.namedtuple("CodeLine", "number text is_distinctive words")
FunctionExtent = collections.namedtuple("FunctionExtent", "start end name parameters inside")
CommentUnit = collections.namedtuple("CommentUnit", "path first last category text")
# Kinds that other code reaches, so a count of their uses tells whether anything calls them.
UNIT_KINDS = {"function", "method", "type", "field", "constant"}
STALE_LITERAL_MIN_LENGTH = 4
# Listing order; directive and license comments are only counted unless --all (Pascarella and Bacchelli 2017 count
# them "of limited meaning to human readers").
COMMENT_CATEGORIES = ("code", "task", "doc", "inline", "directive", "license")
COUNTED_ONLY_CATEGORIES = {"directive", "license"}
DIRECTIVE_COMMENT = re.compile(
    r"\bnoqa\b|\btype:\s*ignore\b|\bpragma\b|\bpylint:|eslint-|@ts-|phpcs:|#\s*(?:end)?region\b|ReSharper disable|"
    r"^#!|coding[:=]"
)
LICENSE_COMMENT = re.compile(r"copyright|licen[cs]e|SPDX-|auto-?generated|@generated|do not edit", re.IGNORECASE)
TASK_COMMENT = re.compile(r"\b(?:TODO|FIXME|HACK|XXX)\b")
# A tag with at most one argument, such as "@dataProvider cases"; "@return int the count" is documentation.
ANNOTATION_LINE = re.compile(r"@[\w\\-]+(?:\s+\S+)?")
DOC_COMMENT_OPENINGS = ("///", "/**", '"""', "'''", "#'")
COMMENT_MARKERS = re.compile(
    r"\s*(?:/{2,3}|#'?|/\*+|\*+(?!/)|\"\"\"|''')?\s*(.*?)\s*(?:\*+/|\"\"\"|''')?\s*", re.DOTALL
)
PLAIN_WORD_RUN = re.compile(r"[A-Za-z]+(?:[ ,]+[A-Za-z]+){3}")
CALL_OPENING = re.compile(r"\w\(")
CODE_PUNCTUATION = re.compile(r"[=(){}\[\];<>+*/&|]")
COPY_MIN_LINES = 5
COPY_MIN_DISTINCTIVE_LINES = 3
# Import and namespace lines repeat across files by necessity, so copies skips them (PMD CPD's --ignore-usings).
COPY_SKIPPED_DEPENDENCY_KINDS = {"namespace", "python", "script", "go"}
PACKAGE_LINE = re.compile(r"^\s*(?:namespace|package)\s+[\w.\\]+\s*[;{]?\s*$")
SCRIPT_SUFFIXES = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")
DependencyRule = collections.namedtuple("DependencyRule", "suffixes pattern kind option")
DeclarationRule = collections.namedtuple("DeclarationRule", "suffixes pattern separator")
CSHARP_USING = re.compile(r"^\s*(?:global\s+)?using\s+(?:static\s+)?(?:\w+\s*=\s*)?([\w.]+)\s*;")
CSHARP_USING_NAMESPACE = re.compile(r"^\s*(?:global\s+)?using\s+([\w.]+)\s*;")
CSHARP_NAMESPACE = re.compile(r"^\s*namespace\s+([\w.]+)")
DEPENDENCY_RULES = [
    DependencyRule((".cs",), CSHARP_USING, "namespace", "."),
    DependencyRule((".java", ".kt", ".kts"), re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)"), "namespace", "."),
    DependencyRule((".php",), re.compile(r"^\s*use\s+(?:function\s+|const\s+)?\\?(\w+(?:\\\w+)+)"), "namespace", "\\"),
    DependencyRule((".php",), re.compile(
        r"\b(?:require|include)(?:_once)?\b[^'\"]*['\"]([^'\"]+\.php)['\"]"), "path", ("", "")),
    DependencyRule((".php",), re.compile(r"->load->model\(\s*['\"]([^'\"]+)['\"]"), "loader", ("models/", "")),
    DependencyRule((".php",), re.compile(r"->load->library\(\s*['\"]([^'\"]+)['\"]"), "loader", ("libraries/", "")),
    DependencyRule((".php",), re.compile(
        r"->load->helper\(\s*['\"]([^'\"]+)['\"]"), "loader", ("helpers/", "_helper")),
    DependencyRule((".php",), re.compile(r"(?<![>\w$])model\(\s*['\"]([^'\"\\]+)['\"]"), "loader", ("Models/", "")),
    DependencyRule((".php",), re.compile(
        r"(?<![>\w$])model\(\s*['\"]\\*(\w+(?:\\+\w+)+)['\"]"), "namespace", "\\"),
    DependencyRule(SCRIPT_SUFFIXES, re.compile(
        r"^\s*import\s+(?:[^'\"]*?\bfrom\s*)?['\"]([^'\"]+)['\"]"), "script", None),
    DependencyRule(SCRIPT_SUFFIXES, re.compile(
        r"^\s*(?:export\s[^'\"]*?|\}\s*)from\s*['\"]([^'\"]+)['\"]"), "script", None),
    DependencyRule(SCRIPT_SUFFIXES, re.compile(r"\b(?:require|import)\(\s*['\"]([^'\"]+)['\"]\s*\)"), "script", None),
    DependencyRule((".py",), re.compile(r"^\s*from\s+(\.*[\w.]*)\s+import\b"), "python", None),
    DependencyRule((".py",), re.compile(r"^\s*import\s+([\w.]+(?:\s*,\s*[\w.]+)*)"), "python", None),
    DependencyRule((".go",), re.compile(
        r"^\s*(?:import\s+)?(?:(?!return\b|case\b)[\w.]+\s+)?\"([^\"]+)\"\s*$"), "go", None),
    DependencyRule((".rs",), re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+(?:::)?([\w:]+)"), "rust", None),
    DependencyRule((".c", ".h", ".cc", ".cpp", ".hpp"), re.compile(
        r"^\s*#\s*include\s*\"([^\"]+)\""), "path", ("", "")),
]
DECLARATION_RULES = [
    DeclarationRule((".cs",), CSHARP_NAMESPACE, "."),
    DeclarationRule((".java", ".kt", ".kts"), re.compile(r"^\s*package\s+([\w.]+)"), "."),
    DeclarationRule((".php",), re.compile(r"^\s*namespace\s+\\?([\w\\]+)\s*[;{]"), "\\"),
    DeclarationRule(("go.mod",), re.compile(r"^\s*module\s+(\S+)"), None),
]
DEPENDENCY_LINE_FILTER = (
    r"import|using|use[[:space:]]|require|include|from|package|namespace|module|model\(|load->"
    r'|^[[:space:]]*([[:alnum:]_.]+[[:space:]]+)?"[^"]+"[[:space:]]*$'
)
# DEPENDENCY_LINE_FILTER for the code text of a scanned line, where string literals are empty.
DEPENDENCY_CODE_FILTER = re.compile(
    r"import|using|use\s|require|include|from|package|namespace|module|model\(|load->"
    r'|^\s*([\w.]+\s+)?""\s*$'
)
RESOLVED_EXTENSIONS = ("", ".py", ".php", ".rs", ".go", ".h", ".hpp", *SCRIPT_SUFFIXES, ".mts", ".cts")
# TypeScript resolves an import of a compiled `.js` name to its source file (module resolution "node16").
SCRIPT_SOURCE_SUFFIXES = {
    ".js": (".ts", ".tsx", ".d.ts"), ".jsx": (".tsx",), ".mjs": (".mts", ".d.mts"), ".cjs": (".cts", ".d.cts"),
}
MARKUP_SUFFIXES = (".html", ".htm", ".xml", ".xaml", ".vue", ".svelte")
# How a language writes comments and strings, in the shape of tokei's languages.json. quotes close on their own
# line; spanning_quotes may run over lines; raw_quotes run over lines and know no escapes. form names the string
# forms a language adds: "python" (triple quotes, a docstring counts as a comment), "triple" ("""), "csharp"
# (verbatim and raw strings), "script" (template and regex literals), "php" (heredoc, #[ attributes), "rust" (char
# literals).
SourceSyntax = collections.namedtuple(
    "SourceSyntax", "line_markers blocks nested_blocks quotes spanning_quotes raw_quotes form",
    defaults=((), (), False, "\"'", "", "", ""),
)
SLASH_SYNTAX = SourceSyntax(("//",), (("/*", "*/"),))
HASH_SYNTAX = SourceSyntax(("#",))
SOURCE_SYNTAX = {
    **dict.fromkeys((".c", ".h", ".cc", ".cpp", ".hpp", ".java", ".scss", ".less"), SLASH_SYNTAX),
    **dict.fromkeys((".kt", ".kts", ".swift", ".scala", ".dart"),
                    SLASH_SYNTAX._replace(nested_blocks=True, form="triple")),
    **dict.fromkeys(SCRIPT_SUFFIXES, SLASH_SYNTAX._replace(form="script")),
    ".cs": SLASH_SYNTAX._replace(form="csharp"),
    ".go": SLASH_SYNTAX._replace(raw_quotes="`"),
    ".rs": SLASH_SYNTAX._replace(nested_blocks=True, quotes="", spanning_quotes='"', form="rust"),
    ".css": SourceSyntax((), (("/*", "*/"),)),
    ".php": SourceSyntax(("//", "#"), (("/*", "*/"),), quotes="", spanning_quotes="\"'", form="php"),
    ".py": SourceSyntax(("#",), form="python"),
    **dict.fromkeys((".sh", ".bash", ".zsh", ".rb", ".pl", ".r", ".ps1", ".yaml", ".yml", ".toml"), HASH_SYNTAX),
    ".lua": SourceSyntax(("--",), (("--[[", "]]"),)),
    ".hs": SourceSyntax(("--",), (("{-", "-}"),), nested_blocks=True, quotes='"'),
    **dict.fromkeys(MARKUP_SUFFIXES, SourceSyntax((), (("<!--", "-->"),), quotes="")),
    ".sql": SourceSyntax(("--",), (("/*", "*/"),)),
}
UNKNOWN_SYNTAX = SourceSyntax(("#", "//"))
# A "/" after one of these code endings starts a regex literal, after anything else it divides (ctags' rule).
REGEX_LITERAL_AFTER = re.compile(
    r"(?:^|[(,=:\[!&|?{};+\-*%<>~^]|\b(?:return|typeof|case|of|in|delete|void|throw|new|yield|await|else|do))\s*$"
)
CSHARP_RAW_QUOTES = re.compile(r'\$*"{3,}')
PHP_HEREDOC = re.compile(r"<<<[ \t]*(?P<heredoc_quote>[\"']?)(?P<heredoc_name>[A-Za-z_]\w*)(?P=heredoc_quote)")
RUST_CHARACTER = re.compile(r"b?'(?:\\.[^']*|[^\\'])'")
PHP_VERSION = re.compile(r"[0-9]+")
CODE_TOKEN = re.compile(r"[#$]?[^\W\d][\w$]*|::|=>|:=|==|\.\.\.|\d\w*|\S")
WORD_TOKEN = re.compile(r"[#$]?[^\W\d][\w$]*")
ALL_CAPITALS = re.compile(r"\$?[A-Z][A-Z0-9_]+")
# Words of languages without their own rules below: the word before a declared name, and all reserved words.
DECLARING_WORDS = {
    "class", "struct", "interface", "enum", "record", "trait", "type", "typedef", "union", "delegate", "event",
    "namespace", "module", "def", "function", "fn", "func", "lambda", "var", "let", "const", "val", "mut", "auto",
    "for", "void", "bool", "boolean", "int", "uint", "long", "ulong", "short", "ushort", "byte", "sbyte", "char",
    "float", "double", "decimal", "string", "object", "dynamic", "unsigned", "signed",
}
LANGUAGE_WORDS = DECLARING_WORDS | {
    "return", "new", "throw", "await", "yield", "case", "default", "in", "is", "as", "not", "and", "or", "else",
    "if", "elif", "while", "do", "switch", "match", "break", "continue", "pass", "goto", "import", "from", "using",
    "package", "typeof", "sizeof", "nameof", "instanceof", "delete", "echo", "print", "then", "of", "where",
    "select", "orderby", "by", "on", "equals", "into", "when", "with", "except", "catch", "try", "finally", "raise",
    "assert", "public", "private", "protected", "internal", "static", "readonly", "final", "abstract", "virtual",
    "override", "sealed", "async", "extern", "volatile", "unsafe", "partial", "export", "pub", "ref", "out",
    "params", "this", "base", "self", "super", "true", "false", "null", "None", "True", "False", "nil",
    "undefined", "global", "nonlocal", "get", "set", "operator", "implicit", "explicit", "fixed", "lock",
    "checked", "unchecked", "stackalloc", "impl", "extends", "implements", "del", "$this", "_",
}
LANGUAGE_WORD_BYTES = frozenset(word.encode().translate(NON_WORD_TO_SPACE).strip() for word in LANGUAGE_WORDS)
PYTHON_WORDS = set(keyword.kwlist) | {"self", "_"}
SCRIPT_WORDS = {
    "break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete", "do", "else", "enum",
    "export", "extends", "false", "finally", "for", "function", "if", "import", "in", "instanceof", "new", "null",
    "return", "super", "switch", "this", "throw", "true", "try", "typeof", "var", "void", "while", "with", "yield",
    "let", "static", "implements", "interface", "package", "private", "protected", "public", "await", "undefined",
    "string", "number", "boolean", "any", "unknown", "never", "object", "symbol", "bigint", "keyof", "as",
}
SCRIPT_MEMBER_MODIFIERS = {
    "public", "private", "protected", "static", "readonly", "abstract", "override", "declare", "accessor", "async",
    "get", "set", "*",
}
CSHARP_TYPE_WORDS = {
    "bool", "byte", "char", "decimal", "double", "float", "int", "long", "object", "sbyte", "short", "string", "uint",
    "ulong", "ushort", "void", "var", "dynamic", "nint", "nuint",
}
CSHARP_WORDS = CSHARP_TYPE_WORDS | {
    "abstract", "as", "base", "break", "case", "catch", "checked", "class", "const", "continue", "default",
    "delegate", "do", "else", "enum", "event", "explicit", "extern", "false", "finally", "fixed", "for", "foreach",
    "goto", "if", "implicit", "in", "interface", "internal", "is", "lock", "namespace", "new", "null", "operator",
    "out", "override", "params", "private", "protected", "public", "readonly", "ref", "return", "sealed", "sizeof",
    "stackalloc", "static", "struct", "switch", "this", "throw", "true", "try", "typeof", "unchecked", "unsafe",
    "using", "virtual", "volatile", "while", "get", "set", "init", "add", "remove", "partial", "async", "await",
    "global", "nameof", "when", "where", "yield", "required", "from", "select", "orderby", "ascending",
    "descending", "by", "on", "equals", "into", "_",
}
PHP_WORDS = {
    "abstract", "and", "array", "as", "break", "callable", "case", "catch", "class", "clone", "const", "continue",
    "declare", "default", "do", "echo", "else", "elseif", "empty", "enddeclare", "endfor", "endforeach", "endif",
    "endswitch", "endwhile", "extends", "final", "finally", "fn", "for", "foreach", "function", "global", "goto",
    "if", "implements", "include", "include_once", "instanceof", "insteadof", "interface", "isset", "list", "match",
    "namespace", "new", "or", "print", "private", "protected", "public", "readonly", "require", "require_once",
    "return", "static", "switch", "throw", "trait", "try", "unset", "use", "var", "while", "xor", "yield", "$this",
    "true", "false", "null", "TRUE", "FALSE", "NULL", "self", "parent", "int", "float", "bool", "string", "void",
    "mixed", "never", "iterable", "object",
}
PHP_MEMBER_MODIFIERS = {"public", "private", "protected", "static", "readonly", "var", "final", "abstract", "?"}
LANGUAGE_BY_SUFFIX = {".py": "python", ".cs": "csharp", ".php": "php", **dict.fromkeys(SCRIPT_SUFFIXES, "script")}
WORDS_BY_LANGUAGE = {
    "python": PYTHON_WORDS, "script": SCRIPT_WORDS, "csharp": CSHARP_WORDS, "php": PHP_WORDS, "other": LANGUAGE_WORDS,
}
TYPE_WORDS = {"class", "struct", "interface", "enum", "record", "trait", "union", "typedef", "delegate"}
DEFINING_WORDS = {"def", "function", "fn", "func"}
DECLARATORS = {"const", "let", "var"}
DIRECTIVE_WORDS = {"using", "namespace", "package", "import", "use"}
# A "{" after one of these opens an object literal, an array or an initializer, not a block of statements.
LITERAL_OPENERS = {"=", "(", ",", "return", "[", "?", "|", "&", "yield", "await"}
# In an import or export statement, a "{" after one of these opens a name list (`import type {a}`, `export {b}`)
# or the default export object; any other "{" there opens a function body.
MODULE_LIST_OPENERS = {"import", "export", "type", ",", "default"}
SCRIPT_STATEMENT_PREFIXES = ([], ["export"], ["declare"], ["export", "declare"])
AUGMENTING_OPERATORS = {"+", "-", "*", "/", "%", "&", "|", "^", "<", ">", "!", "@", "~", ":"}
PARAMETER_OPENERS = {"(", ",", "*", "&", "..."}
PARAMETER_ENDS = {",", ")", ":", "=", "?"}
DECLARATION_ENDS = {"=", ";", ",", ")", "(", "{", ":", "=>", "in", None}
OPENING_BRACKETS = {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}
# Tokens before a Python target or a bracket that opens a nested target list; after anything else a bracket
# opens a subscript or a call.
TARGET_LIST_STARTS = (None, "(", "[", ",", "*")
# Text formats of data; binary formats (images, fonts, audio, video, archives, built code) are decided by their
# binary content, and only a format that can be text stays here (.svg, .fbx in its ASCII form, .dat).
DATA_SUFFIXES = {
    ".json", ".yaml", ".yml", ".toml", ".xml", ".csv", ".tsv", ".ini", ".cfg", ".conf", ".properties",
    ".asset", ".prefab", ".unity", ".mat", ".anim", ".controller", ".playable", ".lighting", ".shadergraph",
    ".terrainlayer", ".overridecontroller", ".rendertexture", ".asmdef", ".svg", ".fbx", ".dat",
}


class ReviewError(Exception):
    pass


class NoWorkFolderError(ReviewError):
    pass


class ReviewHeldError(ReviewError):
    """Another running Claude Code session holds the review; holder is its holder record."""

    def __init__(self, holder):
        super().__init__(f"held by session {holder.get('session') or '?'} (pid {holder['pid']})")
        self.holder = holder


def get_git_environment(extra=None):
    """Returns the process environment without the GIT_* variables that select a repository, plus extra."""
    environment = {
        name: value for name, value in os.environ.items()
        if not name.startswith("GIT_") or name in KEPT_GIT_VARIABLES or name.startswith(KEPT_GIT_PREFIXES)
    }
    environment.update(extra or {})
    return environment


def stop_with_review():
    """Runs in a git child on Linux before git starts: the kernel kills the child when review.py ends, even by
    SIGKILL, which no cleanup in review.py can catch."""
    LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
    # review.py ended between the fork and the line above, so the kernel will not send the signal.
    if os.getppid() != REVIEW_PID:
        os._exit(1)


CHILD_SETUP = stop_with_review if LIBC else None
STOP_SIGNALS = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name))
# depth counts the open held_stop blocks; signal is the stop signal that arrived inside one.
STOP_HOLD = {"depth": 0, "signal": None}


class StopSignal(SystemExit):
    """Raised by the handler of a stop signal, so every finally block runs; main then ends review.py by the signal."""

    def __init__(self, signal_number):
        super().__init__(128 + signal_number)
        self.signal_number = signal_number


def stop_on_signal(signal_number, _frame):
    if STOP_HOLD["depth"]:
        STOP_HOLD["signal"] = signal_number
        return
    raise StopSignal(signal_number)


@contextlib.contextmanager
def held_stop():
    """Delays a stop signal that arrives inside the block to the block's end.

    Wraps the creation of a child, file or lock together with the assignment that arms its cleanup, since Python
    raises a handler's exception at any bytecode, library code included. The block must end in bounded time.
    """
    STOP_HOLD["depth"] += 1
    try:
        yield
    finally:
        STOP_HOLD["depth"] -= 1
        held_signal = STOP_HOLD["signal"]
        if not STOP_HOLD["depth"] and held_signal:
            STOP_HOLD["signal"] = None
            raise StopSignal(held_signal)


@contextlib.contextmanager
def start_child(command, stop=subprocess.Popen.kill, **options):
    """Yields a started subprocess.Popen of command; options go to Popen.

    On leaving the block, by an exception or a stop signal included, a child still running is stopped with
    stop(process), then its pipes are closed and it is waited for.
    """
    process = None
    try:
        with held_stop():
            process = subprocess.Popen(command, **options)
        yield process
    finally:
        if process is not None:
            if process.poll() is None:
                stop(process)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream:
                    stream.close()
            process.wait()


def run_child(command, input_bytes=None, **options):
    """Runs command to its end and returns its subprocess.CompletedProcess with stdout and stderr as bytes."""
    stdin = subprocess.PIPE if input_bytes is not None else None
    with start_child(command, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as process:
        stdout, stderr = process.communicate(input_bytes)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def run_git(root, *args, env=None, check=True, input_bytes=None):
    """Runs git in root; env holds only the variables to add, such as GIT_INDEX_FILE."""
    result = run_child(
        ["git", "-C", str(root), *args], input_bytes=input_bytes, env=get_git_environment(env),
        preexec_fn=CHILD_SETUP,
    )
    if check and result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise ReviewError(f"git {' '.join(args)} failed: {message}")
    return result


def read_git_text(root, *args, env=None):
    return run_git(root, *args, env=env).stdout.decode("utf-8", "replace").strip()


def find_repo_root(folder):
    result = run_git(folder, "rev-parse", "--show-toplevel", check=False)
    if result.returncode != 0:
        return None
    return Path(result.stdout.decode("utf-8", "replace").strip())


def resolve_commit(root, ref):
    result = run_git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    if result.returncode != 0:
        return None
    return result.stdout.decode().strip()


def find_merge_base(root, first, second):
    result = run_git(root, "merge-base", first, second, check=False)
    if result.returncode != 0:
        return None
    return result.stdout.decode().strip()


def get_current_branch(root):
    result = run_git(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    return result.stdout.decode("utf-8", "surrogateescape").strip() or None


def is_own_remote_ref(root, candidate, branch):
    """Returns True when the candidate resolves to a remote ref of the branch, as origin/HEAD to origin/<branch>."""
    full_name = read_git_text(root, "rev-parse", "--symbolic-full-name", candidate)
    return full_name.startswith("refs/remotes/") and full_name.split("/", 3)[-1] == branch


def find_default_base(root, head, branch):
    """Returns the first base candidate sharing history with head, its merge base, and the candidates tried.

    On a branch other than a mainline branch, a candidate naming the branch's own remote ref is skipped: its merge
    base is the head itself, so the review would hold only the uncommitted changes.
    """
    tried = []
    for candidate in BASE_CANDIDATES:
        commit = resolve_commit(root, candidate)
        if commit is None:
            continue
        if branch and branch not in MAINLINE_BRANCHES and is_own_remote_ref(root, candidate, branch):
            continue
        tried.append(candidate)
        merge_base = find_merge_base(root, head, commit)
        if merge_base:
            return candidate, merge_base, tried
    return None, None, tried


def describe_missing_base(root, problem):
    message = f"{problem}; pass --base REF, or --base HEAD for the uncommitted changes only"
    if read_git_text(root, "rev-parse", "--is-shallow-repository") == "true":
        message += "; this is a shallow clone: git fetch --unshallow"
    return message


@contextlib.contextmanager
def open_snapshot_index(root):
    """Yields a git environment whose index holds the working state, ignored files left out."""
    git_dir = Path(read_git_text(root, "rev-parse", "--absolute-git-dir"))
    real_index = Path(read_git_text(root, "rev-parse", "--git-path", "index"))
    if not real_index.is_absolute():
        real_index = root / real_index
    remove_old_index_copies(git_dir)
    temp_index = None
    try:
        with held_stop():
            handle, temp_index = tempfile.mkstemp(prefix=f"review-index-{int(time.time())}-", dir=git_dir)
        os.close(handle)
        if real_index.exists():
            # The copy keeps the index timestamp: git rereads the entries written in that same second (racy
            # entries), so an edit that kept the file size and timestamp still reaches the snapshot.
            shutil.copy2(real_index, temp_index)
        else:
            os.remove(temp_index)
        env = {"GIT_INDEX_FILE": temp_index}
        run_git(root, "add", "-A", env=env)
        yield env
    finally:
        if temp_index:
            # A git command killed when a signal stops review.py leaves its lock beside the index, and may still
            # be renaming the lock to the index: the lock goes first, so a later rename finds nothing.
            Path(f"{temp_index}.lock").unlink(missing_ok=True)
            Path(temp_index).unlink(missing_ok=True)


def remove_old_index_copies(git_dir):
    """Deletes the snapshot index copies that a killed command left in the git dir.

    A copy's age is the creation time in its name, since the copy keeps the timestamp of the index it copies;
    copies named without one are aged by their timestamp.
    """
    oldest_kept = time.time() - INDEX_COPY_MAX_AGE_SECONDS
    for copy in git_dir.glob("review-index-*"):
        named_time = INDEX_COPY_NAME.match(copy.name)
        with contextlib.suppress(OSError):
            created = int(named_time.group(1)) if named_time else copy.stat().st_mtime
            if created < oldest_kept:
                copy.unlink()


def get_working_tree_key(root, left_out=None):
    """Returns the tree id of the working state; left_out names a folder whose files the tree leaves out."""
    with open_snapshot_index(root) as env:
        if left_out:
            run_git(root, "rm", "-r", "--cached", "--quiet", "--ignore-unmatch", "--", left_out, env=env)
        return read_git_text(root, "write-tree", env=env)


def list_working_files(state):
    """Returns the root-relative paths of the files that make up the working state."""
    root = Path(state["root"])
    if state["root_kind"] == "git":
        listed = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
        return [name for name in listed.decode("utf-8", "surrogateescape").split("\0") if name]
    targets = [root / path for path in state["paths"]] or [root]
    return [os.path.relpath(file_path, root) for target in targets for file_path in walk_folder_files(target)]


def get_folder_key(state, skip=None):
    root = Path(state["root"])
    digest = hashlib.sha1()
    for name in list_working_files(state):
        path = root / name
        if not path.is_file() or (skip and skip(name)):
            continue
        content = path.read_bytes()
        digest.update(f"{name}\0{len(content)}\0".encode("utf-8", "surrogateescape"))
        digest.update(content)
    return digest.hexdigest()


def is_saved_criteria(path):
    return Path(path).as_posix().startswith(f"{CRITERIA_FOLDER}/")


def get_tree_key(state):
    """Returns the key of the code under review. It leaves out the saved field criteria, which the review itself
    writes, so saving them does not read as a change since init."""
    if state["root_kind"] != "git":
        return get_folder_key(state, skip=is_saved_criteria)
    root = Path(state["root"])
    if state["mode"] == "mr":
        return read_git_text(root, "rev-parse", f"{state['head']}^{{tree}}")
    return get_working_tree_key(root, left_out=CRITERIA_FOLDER)


def get_check_key(state):
    """Returns the key recorded checks are matched by: the working state without check-neutral files.

    A docs, image or task-file edit keeps the key, so recorded results stay reusable after it.
    """
    if state["mode"] == "mr":
        return get_tree_key(state)
    root = Path(state["root"])
    classing = Classing(root, state["root_kind"])
    if state["root_kind"] != "git":
        return get_folder_key(state, skip=classing.is_check_neutral)
    with open_snapshot_index(root) as env:
        listed = run_git(root, "ls-files", "--stage", "-z", env=env).stdout
    records = [(record, record.split(b"\t", 1)[1].decode("utf-8", "surrogateescape"))
               for record in listed.split(b"\0") if record]
    classing.read_attributes(path for _record, path in records)
    digest = hashlib.sha1()
    for record, path in records:
        if not classing.is_check_neutral(path):
            digest.update(record + b"\0")
    return digest.hexdigest()


def parse_numstat(output):
    """Parses `--numstat -z` output; a rename record has an empty path, then the old and the new path."""
    files = []
    tokens = iter(output.decode("utf-8", "surrogateescape").split("\0"))
    for record in tokens:
        if not record:
            continue
        added, deleted, path = record.split("\t", 2)
        entry = {}
        if not path:
            entry["renamed_from"] = next(tokens)
            path = next(tokens)
        binary = added == "-"
        files.append({
            "path": path,
            "added": None if binary else int(added),
            "deleted": None if binary else int(deleted),
            "binary": binary,
            **entry,
        })
    return files


def parse_raw_modes(output):
    """Returns {path: mode} from `--raw -z` output: the new mode, or the old one for a deleted path."""
    modes = {}
    tokens = iter(output.decode("utf-8", "surrogateescape").split("\0"))
    for record in tokens:
        if not record.startswith(":"):
            continue
        old_mode, new_mode, _old_id, _new_id, status = record[1:].split(" ", 4)
        if status[0] in "RC":
            next(tokens)
        modes[next(tokens)] = old_mode if new_mode == "000000" else new_mode
    return modes


def is_binary_content(sample):
    """Returns True for content git counts as binary (a NUL byte), except UTF-16 text with a byte order mark."""
    return b"\0" in sample[:BINARY_SAMPLE_BYTES] and not sample.startswith(UTF16_MARKS)


def decode_source_line(content):
    """Returns the text of source bytes without a byte order mark: UTF-8, else cp1252, which reads Latin-1 words."""
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("cp1252", "replace")


def decode_source(content):
    for mark, encoding in ((codecs.BOM_UTF8, "utf-8-sig"), *((mark, "utf-16") for mark in UTF16_MARKS)):
        if content.startswith(mark):
            return content.decode(encoding, "replace")
    return decode_source_line(content)


def build_diff_command(mode, base, head, *options):
    """Returns the git arguments that diff the reviewed state against base; diff mode reads the snapshot index.

    Plumbing commands, so user settings for colour, external diff tools and path prefixes do not apply.
    """
    if mode == "mr":
        return ["diff-tree", "-r", *options, base, head]
    return ["diff-index", "--cached", *options, base]


def read_content_sample(root, mode, base, head, entry):
    """Returns the first bytes of the file at the reviewed state, or at the base when the change deletes it."""
    path = entry["path"]
    base_side = (base, entry.get("renamed_from", path))
    if mode == "mr":
        sides = [(head, path), base_side]
    elif (root / path).is_file():
        with open(root / path, "rb") as handle:
            return handle.read(BINARY_SAMPLE_BYTES)
    else:
        sides = [base_side]
    for commit, name in sides:
        result = run_git(root, "cat-file", "blob", f"{commit}:{name}", check=False)
        if result.returncode == 0:
            return result.stdout[:BINARY_SAMPLE_BYTES]
    return b""


def read_head_sizes(root, mode, head):
    """Returns {path: size in bytes} of the files at the reviewed state; diff mode reads the working tree."""
    if mode == "diff":
        return None
    sizes = {}
    listed = run_git(root, "ls-tree", "-r", "-l", "-z", head).stdout.decode("utf-8", "surrogateescape")
    for record in listed.split("\0"):
        if record:
            details, path = record.split("\t", 1)
            size = details.split()[3]
            sizes[path] = int(size) if size.isdigit() else 0
    return sizes


def get_head_size(root, head_sizes, path):
    if head_sizes is not None:
        return head_sizes.get(path, 0)
    with contextlib.suppress(OSError):
        return os.lstat(root / path).st_size
    return 0


def list_changed_files(root, mode, base, head, pathspec, env=None):
    """Returns the changed files with line counts, rename sources, file kinds and the 2 MB reading limit.

    git counts a file as binary by a NUL byte or by a -diff attribute; a file that is_binary_content does not
    count as binary is counted again from its text patch, so a -diff source or a UTF-16 source is still read.
    A text file over 2 MB stays readable while its patch is under 2 MB: a large data file changed in a few
    records is read at those records.
    """
    def run_diff(*options, paths=pathspec):
        command = build_diff_command(mode, base, head, "-z", "-M", *options)
        return run_git(root, *command, "--", *paths, env=env).stdout

    files = parse_numstat(run_diff("--numstat"))
    modes = parse_raw_modes(run_diff("--raw"))
    head_sizes = read_head_sizes(root, mode, head)
    recount = []
    for entry in files:
        kind = FILE_KINDS.get(modes.get(entry["path"]))
        is_text_file = not kind and not entry["binary"]
        if kind:
            entry["kind"] = kind
        elif entry["binary"] and not is_binary_content(read_content_sample(root, mode, base, head, entry)):
            recount.append(entry)
            is_text_file = True
        if get_head_size(root, head_sizes, entry["path"]) > LARGEST_COUNTED_FILE and not (
                is_text_file and is_patch_within_limit(root, mode, base, head, entry, env)):
            entry.update(binary=True, note=LARGE_FILE_NOTE)
    for entry in recount:
        patch = read_line_diff(root, mode, base, head, entry["path"], env, entry.get("renamed_from"))
        added, deleted = count_patch_lines(patch)
        entry.update(added=added, deleted=deleted, binary=bool(entry.get("note")))
    return files


def is_patch_within_limit(root, mode, base, head, entry, env):
    """Returns True when the -U0 patch of a changed text file is at most the 2 MB reading limit."""
    patch = read_line_diff(root, mode, base, head, entry["path"], env, entry.get("renamed_from"))
    return len(patch) <= LARGEST_COUNTED_FILE


def count_patch_lines(patch):
    """Returns (added, deleted) line counts of a one-file patch.

    Counted from the patch because --numstat ignores --text for a file with a -diff attribute.
    """
    added = deleted = 0
    in_hunks = False
    for line in patch.split(b"\n"):
        if line.startswith(b"@@"):
            in_hunks = True
        elif in_hunks and line.startswith(b"+"):
            added += 1
        elif in_hunks and line.startswith(b"-"):
            deleted += 1
    return added, deleted


def read_class_attributes(root, paths):
    """Returns {path: {attribute: True or False}} for the CLASS_ATTRIBUTES that .gitattributes sets ("attr",
    "attr=true") or unsets ("-attr", "attr=false") on each path; unspecified attributes are left out."""
    if not paths:
        return {}
    stdin = "\0".join(paths).encode("utf-8", "surrogateescape") + b"\0"
    result = run_git(root, "check-attr", "-z", "--stdin", *CLASS_ATTRIBUTES, input_bytes=stdin, check=False)
    fields = result.stdout.decode("utf-8", "surrogateescape").split("\0")
    attributes = {}
    for index in range(0, len(fields) - 2, 3):
        path, attribute, value = fields[index:index + 3]
        if value in ("set", "true"):
            attributes.setdefault(path, {})[attribute] = True
        elif value in ("unset", "false"):
            attributes.setdefault(path, {})[attribute] = False
    return attributes


def read_properties(file_path):
    """Returns {key: value} of a Java properties file: "key=value" or "key: value" lines, "#" and "!" comments,
    a trailing backslash continuing the value on the next line."""
    properties = {}
    pending = ""
    for raw_line in file_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = pending + raw_line.strip()
        if line.endswith("\\"):
            pending = line[:-1]
            continue
        pending = ""
        if not line or line.startswith(("#", "!")):
            continue
        match = PROPERTY_LINE.match(line)
        properties[match[1]] = match[2].strip()
    return properties


def read_editorconfig(file_path):
    """Returns (root, [(compiled section pattern, {key: value})]) of an .editorconfig file, keys and values in
    lower case; root is True when its preamble says root = true."""
    is_root = False
    sections = []
    for raw_line in file_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            sections.append((compile_glob(line[1:-1], braces=True), {}))
            continue
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key, value = key.strip().lower(), value.strip().lower()
        if sections:
            sections[-1][1][key] = value
        elif key == "root":
            is_root = value == "true"
    return is_root, sections


def read_text_sample(root, mode, base, head, entry):
    """Returns the first bytes of a text file under review; None for a binary file, a link or a submodule."""
    if entry["binary"] or entry.get("kind"):
        return None
    return read_content_sample(root, mode, base, head, entry)


def compile_glob(pattern, braces=False, extglob=False):
    """Returns a regular expression that full-matches the paths a git wildmatch pattern names, relative to the root:
    "**/" matches any folders, "/**" everything inside a folder, "*" and "?" stay inside one name, "[...]" is a
    character class ("!" or "^" negates). A pattern without "/" matches a name at any depth; one ending in "/" matches
    everything inside the folder. With braces, "{a,b}" matches one of its comma-separated parts, as in EditorConfig
    section names. With extglob, "?(a|b)", "*(...)", "+(...)" and "@(...)" match zero or one, any number, one or
    more, or exactly one of their parts, and "!(...)" a name part that does not start with one, as in the globs
    jest and vitest read."""
    pattern = pattern.strip()
    if pattern.endswith("/"):
        pattern += "**"
    if "/" not in pattern.rstrip("/"):
        pattern = "**/" + pattern
    return re.compile(translate_glob(pattern.lstrip("/"), braces, extglob))


def translate_glob(pattern, braces, extglob=False):
    parts = []
    index = 0
    while index < len(pattern):
        if (extglob and pattern[index] in EXTGLOB_FORMS and pattern.startswith("(", index + 1)
                and find_group_end(pattern, index + 1) is not None):
            end = find_group_end(pattern, index + 1)
            choices = split_group_choices(pattern[index + 2:end], "|")
            group = "(?:" + "|".join(translate_glob(choice, braces, extglob) for choice in choices) + ")"
            parts.append(EXTGLOB_FORMS[pattern[index]].format(group))
            index = end + 1
        elif pattern.startswith("**/", index) and (index == 0 or pattern[index - 1] == "/"):
            parts.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            parts.append(".*")
            index += 2
        elif pattern[index] == "*":
            parts.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            parts.append("[^/]")
            index += 1
        elif pattern[index] == "[" and find_set_end(pattern, index) is not None:
            end = find_set_end(pattern, index)
            parts.append(translate_set(pattern[index + 1:end]))
            index = end + 1
        elif braces and pattern[index] == "{" and find_group_end(pattern, index) is not None:
            end = find_group_end(pattern, index)
            choices = split_group_choices(pattern[index + 1:end], ",")
            parts.append("(?:" + "|".join(translate_glob(choice, braces, extglob) for choice in choices) + ")")
            index = end + 1
        else:
            parts.append(re.escape(pattern[index]))
            index += 1
    return "".join(parts)


def find_set_end(pattern, start):
    """Returns the index of the "]" that closes the character class opened at start, else None; a "]" in the first
    place, after a negation if there is one, is a member of the class."""
    first = start + (2 if pattern.startswith(("!", "^"), start + 1) else 1)
    end = pattern.find("]", first + 1)
    return end if end >= 0 else None


def translate_set(text):
    """Returns the regular expression of the character class that holds text, as git reads it: no class matches "/",
    and a range that ends before it starts, such as the "r-i" of "[user-id]", matches only its first character."""
    negated = text.startswith(("!", "^"))
    members = text[negated:]
    parts = []
    index = 0
    while index < len(members):
        first, last = members[index], members[index + 2:index + 3]
        is_range = last and members[index + 1] == "-"
        parts.append(f"{re.escape(first)}-{re.escape(last)}" if is_range and first <= last else re.escape(first))
        index += 3 if is_range else 1
    return f"(?!/)[{'^' if negated else ''}{''.join(parts)}]"


def find_group_end(pattern, start):
    """Returns the index of the bracket that closes the "{" or "(" at start, else None."""
    opening = pattern[start]
    closing = GROUP_CLOSINGS[opening]
    depth = 0
    for index in range(start, len(pattern)):
        if pattern[index] == opening:
            depth += 1
        elif pattern[index] == closing:
            depth -= 1
            if depth == 0:
                return index
    return None


def split_group_choices(text, separator):
    """Returns the parts of a group's text between separators, separators inside nested groups kept."""
    choices = [""]
    depth = 0
    for character in text:
        if character == separator and depth == 0:
            choices.append("")
            continue
        if character in GROUP_CLOSINGS:
            depth += 1
        elif character in GROUP_CLOSINGS.values():
            depth -= 1
        choices[-1] += character
    return choices


def is_test_name(name):
    return find_test_name_rule(name) is not None


def find_test_name_rule(name):
    """Returns the glob of the test file name rule that the file name matches, spelled as in the name because globs
    tell upper from lower case, else None."""
    lower = name.lower()
    stem = name.split(".")[0]
    if lower.startswith("test_"):
        return f"**/{name[:len('test_')]}*"
    if lower == "conftest.py":
        return f"**/{name}"
    ending = next((ending for ending in TEST_STEM_ENDINGS if stem.endswith(ending)), None)
    if ending:
        return f"**/*{ending}.*" if "." in name else f"**/*{ending}"
    infix = re.search(r"\.(?:test|spec)\.", name, re.IGNORECASE)
    return f"**/*{infix[0]}*" if infix else None


def is_test_folder(name):
    lower = name.lower()
    return lower in TEST_FOLDERS or lower.endswith(TEST_FOLDER_ENDINGS) or bool(COMPOUND_TEST_FOLDER.search(name))


def find_test_guess(path):
    """Returns (evidence, rule) of the name or folder rule that guesses the file is a test file, else None."""
    parts = path.split("/")
    name_rule = find_test_name_rule(parts[-1])
    if name_rule:
        return "test file name", name_rule
    return find_folder_rule(parts, is_test_folder)


def find_folder_rule(parts, is_rule_folder):
    """Returns (evidence, rule) for the outermost folder of the path parts that is_rule_folder accepts, the rule
    being that folder's glob with the folder names' own brackets escaped, else None."""
    for depth, part in enumerate(parts[:-1]):
        if is_rule_folder(part):
            return f'folder name "{part}"', glob.escape("/".join(parts[:depth + 1])) + "/**"
    return None


def find_generated_guess(parts):
    """Returns the FileClass that the file's name or folder guesses generated, else None."""
    name = parts[-1]
    lower = name.lower()
    if lower in LOCK_FILES:
        return FileClass("generated", "guess", "lock file name", f"**/{name}", frozenset({"lock"}))
    ending = next((ending for ending in GENERATED_SUFFIXES if lower.endswith(ending)), None)
    if ending:
        return FileClass("generated", "guess", "generated file ending", f"**/*{name[-len(ending):]}")
    folder_rule = find_folder_rule(parts, lambda part: part.lower() in GENERATED_FOLDERS)
    return FileClass("generated", "guess", *folder_rule) if folder_rule else None


def find_config_guess(parts, suffix):
    """Returns (evidence, rule) of the name, suffix or folder rule that guesses the file is build, tool or CI
    configuration or a settings file, else None; a document stays prose."""
    name = parts[-1]
    lower = name.lower()
    if lower in CONFIG_NAMES or VARIANT_CONFIG_NAME.fullmatch(lower):
        return "configuration file name", f"**/{name}"
    if suffix in CONFIG_SUFFIXES:
        return "configuration file suffix", f"**/*{name[-len(suffix):]}"
    return find_folder_rule(parts, lambda part: (
        (part.lower() in CI_FOLDERS and suffix in (".yml", ".yaml"))
        or (part.lower() in CONFIG_FOLDERS and suffix in DATA_SUFFIXES)
    ))


def get_folder_marks(path):
    """Returns the marks the file's folders give it: "fixture" inside a fixture folder."""
    is_fixture = any(part.lower() in FIXTURE_FOLDERS for part in path.split("/")[:-1])
    return frozenset({"fixture"}) if is_fixture else frozenset()


def get_rule_marks(path, file_class):
    """Returns the marks of a file a class move or saved rule classes: "lock" for a lock file name, and the folder
    marks for a test file."""
    marks = get_folder_marks(path) if file_class == "test" else frozenset()
    return marks | {"lock"} if path.split("/")[-1].lower() in LOCK_FILES else marks


@functools.cache
def find_converter(suffix):
    """Returns the first installed converter command for an office or PDF suffix, else None."""
    return next((command for command in CONVERTED_SUFFIXES[suffix][1] if shutil.which(command)), None)


# A file's class, the kind of evidence that decided it ("fact", "review": a triage class move, "project": a saved
# class rule, "declared", "content": the file's first bytes, "runner": a test runner's default file names, "guess"
# or "default": the suffix alone), that evidence in words, for a guess the glob of the files the same rule guesses
# (rule), and marks: "lock" for a lock file, "fixture" for a file in a fixture folder.
FileClass = collections.namedtuple("FileClass", "name step evidence rule marks", defaults=(None, frozenset()))
# The kinds of evidence that a file's content overrules.
STEPS_AFTER_CONTENT = ("runner", "guess", "default")
# Test files a repository declares: those under one of the roots (repository-relative folders, "" for all) that
# match one of the patterns and none of the excludes (each a compiled glob or a PathSearch over the
# repository-relative path; no patterns: every file); source names the file and key that declare them, and step is
# "declared", or "runner" when the patterns are a runner's default.
TestDeclaration = collections.namedtuple(
    "TestDeclaration", "roots patterns source excludes step", defaults=((), "declared"))


class PathSearch(collections.namedtuple("PathSearch", "expression")):
    """A runner's regular expression over absolute paths, such as jest's testRegex, for a repository-relative path.
    Its fullmatch, named so that a TestDeclaration holds it beside compiled globs, finds the expression in the path
    with a leading "/" added."""

    def fullmatch(self, path):
        return self.expression.search("/" + path)


# A repository's test settings: TestDeclarations, and {folder: source or None} of the folders that hold a .NET
# project or Unity assembly, source naming a test one.
TestSettings = collections.namedtuple("TestSettings", "declarations project_folders")


def classify_test_file(path, binary, suffix, step, evidence, rule=None):
    """Returns the FileClass of a file under a test root, else None for a document in a markup format, which is
    written for readers unless it sits in a fixture folder. Text fixtures and snapshot images go with the tests;
    other binary files there are never read."""
    marks = get_folder_marks(path)
    if suffix in WRITTEN_DOC_SUFFIXES and "fixture" not in marks:
        return None
    if binary and suffix not in IMAGE_SUFFIXES:
        return FileClass("binary", "fact", "binary content")
    return FileClass("test", step, evidence, rule, marks)


def read_test_settings(root, root_kind):
    """Returns the TestSettings of the repository, read from the test settings in its working tree, with the
    runners' default test files after the declarations; a settings file that does not parse is left out."""
    declarations = []
    sonar_file = root / SONAR_PROJECT_FILE
    if sonar_file.is_file():
        declarations += read_settings_file(read_sonar_declarations, [], sonar_file)
    paths = list_working_files({"root": str(root), "root_kind": root_kind, "paths": []})
    pytest_files = collections.defaultdict(list)
    jest_files = collections.defaultdict(list)
    vitest_files = collections.defaultdict(list)
    project_files = collections.defaultdict(list)
    go_modules = []
    for path in paths:
        folder, _separator, name = path.rpartition("/")
        lower = name.lower()
        if lower in PYTEST_FILES:
            pytest_files[folder].append(path)
        elif JEST_CONFIG_NAME.fullmatch(lower) or lower == "package.json":
            jest_files[folder].append(path)
        elif VITEST_CONFIG_NAME.fullmatch(lower):
            vitest_files[folder].append(path)
        elif lower == "go.mod":
            go_modules.append(folder)
        elif lower in PHPUNIT_FILES:
            declarations += read_settings_file(read_phpunit_declarations, [], root / path, folder)
        elif lower == "cargo.toml":
            declarations += read_settings_file(read_cargo_declarations, [], root / path, folder)
        elif lower.endswith(DOTNET_PROJECT_SUFFIXES + UNITY_ASSEMBLY_SUFFIXES):
            project_files[folder].append(path)
    # The folders whose runner configuration replaces pytest's or the script runners' default test files.
    pytest_folders, script_folders = set(), set()
    for folder, files in pytest_files.items():
        files.sort(key=lambda path: PYTEST_FILES.index(path.rpartition("/")[2].lower()))
        path, options = read_first_settings(root, files, read_pytest_options)
        pytest_declarations = make_pytest_declarations(folder, options, path) if path else []
        if pytest_declarations:
            declarations += pytest_declarations
            pytest_folders.add(folder)
    for folder, files in jest_files.items():
        # jest refuses a folder with two configurations; a jest.config file is taken before package.json.
        files.sort(key=lambda path: path.lower().endswith("package.json"))
        path, options = read_first_settings(root, files, read_jest_options)
        if path:
            declarations += make_jest_declarations(folder, options, path)
            script_folders.add(folder)
    for folder, files in vitest_files.items():
        files.sort(key=lambda path: path.rpartition("/")[2].lower().startswith("vite."))
        path, options = read_first_settings(root, files, read_vitest_options)
        if path:
            declarations += make_vitest_declarations(folder, options, path)
            script_folders.add(folder)
    declarations += make_runner_defaults(pytest_folders, script_folders, go_modules)
    declarations.sort(key=lambda declaration: declaration.step == "runner")
    return TestSettings(declarations, read_project_folders(root, project_files))


def read_settings_file(reader, default, file_path, *args):
    """Returns reader(file_path, *args), or default when the file does not parse or has an unexpected shape."""
    try:
        return reader(file_path, *args)
    except (OSError, ValueError, SyntaxError, AttributeError, TypeError, configparser.Error, re.error):
        return default


def read_first_settings(root, paths, reader):
    """Returns the first of paths whose file reader reads, with the options it returns, else (None, None); reader
    returns None for a file that holds no settings of its runner."""
    for path in paths:
        options = read_settings_file(reader, None, root / path)
        if options is not None:
            return path, options
    return None, None


def join_folder(folder, relative):
    """Returns the repository-relative folder a settings file in folder names by relative ("" for the root), or
    None when it lies outside the repository or holds glob characters."""
    if GLOB_CHARACTERS.search(relative) or relative.startswith("/"):
        return None
    joined = posixpath.normpath(posixpath.join(folder, relative.strip().rstrip("/")))
    if joined == ".":
        return ""
    return None if joined.startswith("..") else joined


def read_sonar_declarations(file_path):
    properties = read_properties(file_path)
    roots = [join_folder("", folder) for folder in properties.get("sonar.tests", "").split(",") if folder.strip()]
    roots = [folder for folder in roots if folder is not None]
    patterns = [compile_glob(pattern) for pattern in properties.get("sonar.test.inclusions", "").split(",")
                if pattern.strip()]
    # The repository root as a test folder without inclusions would class every file as a test.
    if not roots or ("" in roots and not patterns):
        return []
    return [TestDeclaration(tuple(roots), tuple(patterns), f"{SONAR_PROJECT_FILE} sonar.tests")]


def read_pytest_options(file_path):
    """Returns {option: [values]} of a pytest configuration file, or None when it holds no pytest section."""
    name = file_path.name.lower()
    if name in PYTEST_INI_SECTIONS:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(file_path.read_text(encoding="utf-8"))
        section = PYTEST_INI_SECTIONS[name]
        if not parser.has_section(section):
            # A pytest.ini file is pytest's configuration even without a [pytest] section.
            return {} if section == "pytest" and name != "tox.ini" else None
        return {key: parser.get(section, key).split() for key in parser.options(section)}
    if tomllib is None:
        return None
    data = tomllib.loads(file_path.read_text(encoding="utf-8"))
    if name == "pyproject.toml":
        tool = data.get("tool", {}).get("pytest")
        options = tool.get("ini_options", tool) if isinstance(tool, dict) else None
    else:
        options = data.get("pytest")
    if not isinstance(options, dict):
        return None
    return {key: value.split() if isinstance(value, str) else [str(item) for item in value]
            for key, value in options.items() if isinstance(value, (str, list))}


def make_pytest_declarations(folder, options, source):
    """Returns the TestDeclarations of pytest options: the files under testpaths, else the python_files names under
    the configuration's folder."""
    roots = [join_folder(folder, path) for path in options.get("testpaths", [])]
    roots = [root for root in roots if root is not None]
    names = options.get("python_files", [])
    if roots:
        return make_root_declarations(roots, names or ["test_*.py", "*_test.py"], f"{source} testpaths")
    if names:
        return [TestDeclaration((folder,), tuple(compile_glob(name) for name in names), f"{source} python_files")]
    return []


def make_root_declarations(roots, names, source):
    """Returns the TestDeclarations of the folders a runner searches for test files named by the globs in names:
    every file under a root with a test folder in its path, since helpers and data sit beside the tests there, and
    only the named files under any other root, which may hold the source too."""
    test_roots = [root for root in roots if any(is_test_folder(part) for part in root.split("/"))]
    other_roots = [root for root in roots if root not in test_roots]
    declarations = [TestDeclaration(tuple(test_roots), (), source)] if test_roots else []
    if other_roots:
        declarations.append(TestDeclaration(tuple(other_roots), tuple(compile_glob(name) for name in names), source))
    return declarations


def read_phpunit_declarations(file_path, folder):
    """Returns the TestDeclarations of the test suites of a PHPUnit configuration: their directories, whose test
    files end in the suffix attribute or PHPUnit's default Test.php, and their files."""
    source = f"{posixpath.join(folder, file_path.name)} testsuite"
    declarations, files = [], []
    for suite in ElementTree.parse(file_path).getroot().iter("testsuite"):
        for element in suite:
            target = join_folder(folder, (element.text or "").strip())
            if target is None or not target:
                continue
            if element.tag == "directory":
                name = "*" + glob.escape(element.get("suffix", "Test.php"))
                declarations += make_root_declarations([target], [name], source)
            elif element.tag == "file":
                files.append(re.compile(re.escape(target)))
    if files:
        declarations.append(TestDeclaration(("",), tuple(files), source))
    return declarations


def read_cargo_declarations(file_path, folder):
    """Returns the TestDeclarations of a cargo package: its tests/ folder unless autotests is off, and the paths of
    its [[test]] targets."""
    if tomllib is None:
        return []
    data = tomllib.loads(file_path.read_text(encoding="utf-8"))
    package = data.get("package")
    if not isinstance(package, dict):
        return []
    source = posixpath.join(folder, file_path.name)
    declarations = []
    if package.get("autotests", True) is not False:
        declarations.append(TestDeclaration((join_folder(folder, "tests"),), (), f"{source} tests/"))
    targets = [join_folder(folder, target.get("path", "")) for target in data.get("test", [])
               if isinstance(target, dict) and isinstance(target.get("path"), str)]
    targets = [target for target in targets if target]
    if targets:
        declarations.append(TestDeclaration(
            ("",), tuple(re.compile(re.escape(target)) for target in targets), f"{source} [[test]] path"))
    return declarations


def read_jest_options(file_path):
    """Returns {option: [strings] or NOT_LITERAL} for the JEST_OPTIONS a jest configuration file or package.json's
    jest key sets, or None for a package.json without that key."""
    text = file_path.read_text(encoding="utf-8-sig")
    if file_path.suffix.lower() != ".json":
        return read_script_options(text, JEST_OPTIONS)
    data = json.loads(text)
    if file_path.name.lower() == "package.json":
        data = data.get("jest")
    return read_json_options(data, JEST_OPTIONS) if isinstance(data, dict) else None


def read_vitest_options(file_path):
    """Returns {option: [strings] or NOT_LITERAL} for the VITEST_OPTIONS a vitest or vite configuration file sets
    in its test section, or None for a vite configuration without one."""
    text = file_path.read_text(encoding="utf-8-sig")
    if file_path.name.lower().startswith("vite.") and "test" not in read_script_options(text, ("test",)):
        return None
    return read_script_options(text, VITEST_OPTIONS, within="test")


def read_json_options(data, names):
    """Returns {name: [strings] or NOT_LITERAL} for the names a JSON object sets; a string counts as a list of one."""
    options = {}
    for name in names:
        if name not in data:
            continue
        value = [data[name]] if isinstance(data[name], str) else data[name]
        is_strings = isinstance(value, list) and all(isinstance(item, str) for item in value)
        options[name] = value if is_strings else NOT_LITERAL
    return options


def read_script_options(text, names, within=None):
    """Returns {name: [strings] or NOT_LITERAL} for the names a JavaScript or TypeScript configuration sets in an
    object literal outside any other object or array, or, with within, in the object such an object's key within
    holds; the first object that sets a name wins. A value other than a string or an array of strings is
    NOT_LITERAL. Regular expression literals are not read, so a bracket inside one can hide the options after it."""
    expected = [None] if within is None else [None, within]
    options = {}
    # The key whose value each open bracket starts: None for an object that is no key's value, "[" for an array.
    stack = []
    key = None
    for token in SCRIPT_TOKEN.finditer(text):
        kind = token.lastgroup
        if kind == "comment":
            continue
        if kind == "open":
            stack.append(key if token.group() == "{" else "[")
        elif kind == "close" and stack:
            stack.pop()
        if kind != "key":
            key = None
            continue
        key = token.group()[:-1].strip().strip("'\"")
        if stack == expected and key in names and key not in options:
            options[key] = read_script_strings(text, token.end())
    return options


def read_script_strings(text, start):
    """Returns the strings of the string or array of strings at start, else NOT_LITERAL."""
    value = SCRIPT_STRINGS_VALUE.match(text, start)
    if not value:
        return NOT_LITERAL
    return [SCRIPT_ESCAPE.sub(r"\1", "".join(groups)) for groups in SCRIPT_STRING_CONTENT.findall(value.group())]


def make_jest_declarations(folder, options, source):
    """Returns the TestDeclaration of a jest configuration in folder: the files under its roots that its testMatch
    or testRegex names, or jest's default test files there when neither is set or the one set is not literal."""
    root_dir = folder
    if isinstance(options.get("rootDir"), list) and len(options["rootDir"]) == 1:
        joined = join_folder(folder, options["rootDir"][0])
        root_dir = folder if joined is None else joined
    roots = [root_dir]
    if isinstance(options.get("roots"), list):
        joined = [join_folder(root_dir, path.replace("<rootDir>", ".")) for path in options["roots"]]
        roots = [path for path in joined if path is not None] or roots
    excludes = [SCRIPT_DEFAULT_EXCLUDE]
    if isinstance(options.get("testPathIgnorePatterns"), list):
        searches = compile_path_searches(options["testPathIgnorePatterns"], root_dir)
        excludes = excludes if searches is None else searches
    patterns = [SCRIPT_DEFAULT_TEST_FILE]
    step, evidence = "runner", f"{source}: jest default test files"
    for name in ("testMatch", "testRegex"):
        if name not in options:
            continue
        declared = None if options[name] is NOT_LITERAL else compile_jest_patterns(name, options[name], root_dir)
        if declared is None:
            evidence = f"{source} {name} not literal: jest default test files"
        else:
            patterns, negated = declared
            excludes += negated
            step, evidence = "declared", f"{source} {name}"
        break
    return [TestDeclaration(tuple(roots), tuple(patterns), evidence, tuple(excludes), step)]


def compile_jest_patterns(name, values, root_dir):
    """Returns (patterns, excludes) of jest's testMatch globs, a glob starting with "!" an exclude, or of its
    testRegex expressions, "<rootDir>" read as root_dir; None when an expression does not compile."""
    if name == "testRegex":
        searches = compile_path_searches(values, root_dir)
        return None if searches is None else (searches, [])
    prefix = "/" + root_dir if root_dir else ""
    patterns, excludes = [], []
    for glob in values:
        compiled = compile_glob(glob.lstrip("!").replace("<rootDir>", prefix), braces=True, extglob=True)
        (excludes if glob.startswith("!") else patterns).append(compiled)
    return patterns, excludes


def compile_path_searches(expressions, root_dir):
    """Returns a PathSearch per jest regular expression, "<rootDir>" read as the start of root_dir, or None when
    one does not compile."""
    start = "^" + re.escape("/" + root_dir if root_dir else "")
    try:
        return [PathSearch(re.compile(expression.replace("<rootDir>", start))) for expression in expressions]
    except re.error:
        return None


def make_vitest_declarations(folder, options, source):
    """Returns the TestDeclaration of a vitest configuration in folder: the files its include names, or vitest's
    default test files when include is not set or not literal."""
    patterns = [SCRIPT_DEFAULT_TEST_FILE]
    step, evidence = "runner", f"{source}: vitest default test files"
    include = options.get("include")
    if include is NOT_LITERAL:
        evidence = f"{source} include not literal: vitest default test files"
    elif include is not None:
        patterns = compile_folder_globs(folder, include)
        step, evidence = "declared", f"{source} include"
    excludes = [SCRIPT_DEFAULT_EXCLUDE]
    if isinstance(options.get("exclude"), list):
        excludes = compile_folder_globs(folder, options["exclude"])
    return [TestDeclaration((folder,), tuple(patterns), evidence, tuple(excludes), step)]


def compile_folder_globs(folder, globs):
    """Returns the compiled globs of patterns relative to folder, as vitest reads include and exclude, leaving out
    a pattern that points outside the repository."""
    joined = [posixpath.normpath(posixpath.join(folder, glob.strip())) for glob in globs]
    return [compile_glob("/" + path, braces=True, extglob=True) for path in joined if not path.startswith("..")]


def make_runner_defaults(pytest_folders, script_folders, go_modules):
    """Returns the TestDeclarations of the runners' default test files: pytest's outside pytest_folders and the
    script runners' outside script_folders, the folders whose configuration replaces them; conftest.py everywhere;
    go's inside the go_modules folders, with the testdata folders the go tool sets aside for tests."""
    declarations = [
        TestDeclaration(("",), (PYTEST_DEFAULT_TEST_FILE,), "pytest default test_*.py, *_test.py",
                        compile_folders(pytest_folders), "runner"),
        TestDeclaration(("",), (PYTEST_SUPPORT_FILE,), "pytest conftest.py", (), "runner"),
        TestDeclaration(("",), (SCRIPT_DEFAULT_TEST_FILE,), "jest and vitest default test files",
                        (SCRIPT_DEFAULT_EXCLUDE, *compile_folders(script_folders)), "runner"),
    ]
    if go_modules:
        declarations.append(TestDeclaration(tuple(go_modules), (GO_TEST_FILE,), "go *_test.go", (), "runner"))
        declarations.append(TestDeclaration(tuple(go_modules), (GO_TEST_DATA,), "go testdata", (), "declared"))
    return declarations


def compile_folders(folders):
    """Returns a regular expression per folder that full-matches the paths inside it, "" naming the repository."""
    return tuple(re.compile(re.escape(folder) + "/.*" if folder else ".*") for folder in sorted(folders))


def read_project_folders(root, project_files):
    """Returns {folder: source or None} for each folder that holds one .NET project or Unity assembly file, its
    files belonging to it down to the next such folder; source names a test project, None any other project.
    A folder with several project files, such as the project files Unity writes beside each other, is left out."""
    folders = {}
    unity_tests = {}
    references = {}
    for folder, paths in project_files.items():
        if len(paths) != 1:
            continue
        path = paths[0]
        if path.lower().endswith(".asmref"):
            reference = read_settings_file(read_unity_reference, "", root / path)
            references[folder] = (reference, path)
        elif path.lower().endswith(".asmdef"):
            keys = read_settings_file(read_unity_test_assembly, [], root / path)
            folders[folder] = f"{path} test assembly" if keys else None
            unity_tests.update(dict.fromkeys(keys, path))
        else:
            is_test = read_settings_file(is_dotnet_test_project, False, root / path)
            folders[folder] = f"{path} test project" if is_test else None
    for folder, (reference, path) in references.items():
        assembly = unity_tests.get(reference)
        folders[folder] = f"{path} reference to test assembly {assembly}" if assembly else None
    return folders


def is_dotnet_test_project(file_path):
    """Returns True for a .NET project that references the test SDK or says it is a test project."""
    project = ElementTree.parse(file_path).getroot()
    if "mstest.sdk" in project.get("Sdk", "").lower():
        return True
    for element in project.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "PackageReference" and element.get("Include", "").lower() == "microsoft.net.test.sdk":
            return True
        if tag == "Sdk" and element.get("Name", "").lower() == "mstest.sdk":
            return True
        if tag in ("IsTestProject", "IsTestingPlatformApplication") and (element.text or "").strip() == "true":
            return True
    return False


def read_unity_test_assembly(file_path):
    """Returns the keys an assembly reference may name a Unity test assembly by (its name and "GUID:<guid>" of
    its .meta file), or [] for an assembly that is not a test assembly."""
    data = json.loads(file_path.read_text(encoding="utf-8-sig"))
    is_test = (
        "nunit.framework.dll" in data.get("precompiledReferences", [])
        or "UNITY_INCLUDE_TESTS" in data.get("defineConstraints", [])
        or bool(UNITY_TEST_REFERENCES & set(data.get("references", [])))
    )
    if not is_test:
        return []
    keys = [data.get("name", "")]
    meta_path = file_path.with_name(file_path.name + ".meta")
    if meta_path.is_file():
        guid = UNITY_META_GUID.search(meta_path.read_text(encoding="utf-8", errors="replace"))
        if guid:
            keys.append(f"GUID:{guid[1].lower()}")
    return [key for key in keys if key]


def read_unity_reference(file_path):
    """Returns the assembly an .asmref file adds its folder to: a name or "GUID:<guid>"."""
    reference = json.loads(file_path.read_text(encoding="utf-8-sig")).get("reference", "")
    return "GUID:" + reference[5:].lower() if reference.startswith("GUID:") else reference


def read_content_signal(suffix, text, may_be_generated):
    """Returns the FileClass that a text file's first characters show, else None: generated by a marker in its
    leading comment block or by its shape, unless may_be_generated is False, then test by the test definitions of
    its language. A missing signal is no evidence for any class."""
    if may_be_generated:
        line_starts = DOCUMENT_LINE_COMMENT_STARTS if suffix in WRITTEN_DOC_SUFFIXES else LINE_COMMENT_STARTS
        if GENERATED_MARKER.search(read_leading_comments(text, line_starts)):
            return FileClass("generated", "content", "generated-code comment")
        shape = find_generated_shape(suffix, text)
        if shape:
            return FileClass("generated", "content", shape)
    if has_test_definitions(suffix, text):
        return FileClass("test", "content", "test definitions")
    return None


def read_leading_comments(text, line_starts):
    """Returns the lines before the text's first line that is neither blank nor a comment; line_starts are the
    starts of a comment line, and a block comment counts whole."""
    lines = []
    closing = None
    for line in text.splitlines():
        stripped = line.strip()
        if closing:
            lines.append(line)
            closing = None if closing in stripped else closing
            continue
        if stripped and not stripped.startswith(line_starts):
            opening = next((start for start in BLOCK_COMMENTS if stripped.startswith(start)), None)
            if opening is None:
                break
            if BLOCK_COMMENTS[opening] not in stripped[len(opening):]:
                closing = BLOCK_COMMENTS[opening]
        lines.append(line)
    return "\n".join(lines)


def find_generated_shape(suffix, text):
    """Returns the name of the generated format a text file's first characters have, else None."""
    if suffix == ".meta" and text.startswith("fileFormatVersion: "):
        return "Unity .meta file"
    if suffix == ".map" and text.lstrip().startswith('{"version":3') and '"mappings"' in text:
        return "source map"
    lines = text.splitlines()
    if suffix in MINIFIABLE_SUFFIXES and lines and sum(map(len, lines)) / len(lines) > MINIFIED_LINE_LENGTH:
        return "minified"
    return None


def has_test_definitions(suffix, text):
    """Returns True when the text defines tests the way its language's test frameworks find them."""
    if suffix == ".py":
        return bool(PYTHON_TEST_IMPORT.search(text) and PYTHON_TEST_DEFINITION.search(text))
    if suffix in SCRIPT_SUFFIXES or suffix in (".mts", ".cts"):
        return bool(SCRIPT_IN_SOURCE_TESTS not in text and SCRIPT_TEST_CALL.search(text)
                    and SCRIPT_TEST_SUPPORT.search(text))
    if suffix == ".cs":
        return bool(CSHARP_TEST_ATTRIBUTE.search(text))
    if suffix == ".php":
        return bool(PHP_TEST_CASE.search(text))
    return False


class Classing:
    """Decides file classes for one command, so every part of it classes a file the same way. Create one per
    command from the review's root and pass it to the functions that class files.

    A class is one of source, test, config, prose, data, image, generated, binary, or the kind "link" or
    "submodule". An office or PDF file is the class of its converted text when a converter is installed, else
    binary. get_file_lens names the lens that reads each class.
    """

    def __init__(self, root, root_kind, review=None):
        """review: the triage record, whose class moves then outrank every other evidence but the git kinds."""
        self.root = Path(root)
        self.root_kind = root_kind
        self.review_moves = read_class_moves(review, ())[0] if isinstance(review, dict) else []
        # [(compiled glob, class, glob)] of the project's saved class rules, read on first use.
        self.project_rules = None
        self.attributes = {}
        self.sampled_paths = set()
        self.unity_yaml_paths = set()
        self.editorconfigs = {}
        self.test_settings = None
        # {(path, binary, kind): FileClass} by the path alone; read_attributes clears it.
        self.path_classes = {}

    def read_attributes(self, paths, read_sample=None):
        """Records the CLASS_ATTRIBUTES .gitattributes gives the paths; a folder review has none. read_sample,
        given a path, returns the file's first bytes or None; without it, a file with a Unity YAML suffix is taken
        to be in that format."""
        if self.root_kind != "git":
            return
        self.path_classes.clear()
        for path, values in read_class_attributes(self.root, list(paths)).items():
            self.attributes[path] = values
            if read_sample and (values.get("linguist-generated") or values.get("linguist-vendored")):
                self.sampled_paths.add(path)
                sample = read_sample(path)
                if sample is not None and UNITY_YAML_HEADER.match(sample):
                    self.unity_yaml_paths.add(path)

    def find_generated_declaration(self, path, suffix):
        """Returns (True or False, evidence) when the repository declares whether the file is generated or
        vendored, else (None, "")."""
        values = self.attributes.get(path, {})
        marks = [values.get("linguist-generated"), values.get("linguist-vendored")]
        if True in marks:
            is_unity_yaml = path in self.unity_yaml_paths or (
                path not in self.sampled_paths and suffix in UNITY_YAML_SUFFIXES)
            # Unity's own text format is data people edit in the editor; the mark only hides it from statistics.
            attribute = "linguist-generated" if values.get("linguist-generated") is True else "linguist-vendored"
            return (None, "") if is_unity_yaml else (True, f".gitattributes {attribute}")
        if False in marks:
            return False, ".gitattributes"
        value = self.read_editorconfig_value(path, "generated_code")
        if value in ("true", "false"):
            return value == "true", ".editorconfig generated_code"
        return None, ""

    def read_editorconfig_value(self, path, key):
        """Returns the value the .editorconfig files give key for the file, else None: files from the file's
        folder up to the one that says root = true, the nearer file and the later section winning."""
        parts = path.split("/")
        for depth in range(len(parts) - 1, -1, -1):
            folder = "/".join(parts[:depth])
            if folder not in self.editorconfigs:
                file_path = self.root / folder / ".editorconfig"
                self.editorconfigs[folder] = read_editorconfig(file_path) if file_path.is_file() else (False, [])
            is_root, sections = self.editorconfigs[folder]
            relative = "/".join(parts[depth:])
            for pattern, values in reversed(sections):
                if key in values and pattern.fullmatch(relative):
                    return values[key]
            if is_root:
                return None
        return None

    def find_test_declaration(self, path):
        """Returns (step, source) of the declaration or runner default that makes the file a test file, else None;
        a settings file's declaration wins over a runner default."""
        if self.test_settings is None:
            self.test_settings = read_test_settings(self.root, self.root_kind)
        folders = path.split("/")[:-1]
        for depth in range(len(folders), -1, -1):
            folder = "/".join(folders[:depth])
            if folder in self.test_settings.project_folders:
                if self.test_settings.project_folders[folder]:
                    return "declared", self.test_settings.project_folders[folder]
                break
        for declaration in self.test_settings.declarations:
            if any(exclude.fullmatch(path) for exclude in declaration.excludes):
                continue
            in_root = any(not root or path.startswith(root + "/") for root in declaration.roots)
            if in_root and (not declaration.patterns or any(
                    pattern.fullmatch(path) for pattern in declaration.patterns)):
                return declaration.step, declaration.source
        return None

    def find_rule_class(self, path):
        """Returns the FileClass that the triage's class moves give the file, else the project's saved class rules,
        the later entry of each winning; None when no glob of either matches."""
        if self.project_rules is None:
            rules_path = get_criteria_root(self.root, self.root_kind) / CLASS_RULES_FILE
            self.project_rules = [(compile_glob(rule["glob"]), rule["class"], rule["glob"])
                                  for rule in read_saved_class_rules(rules_path)]
        for step, evidence, rules in (("review", "triage move", self.review_moves),
                                      ("project", "project rule", self.project_rules)):
            for pattern, name, glob in reversed(rules):
                if pattern.fullmatch(path):
                    return FileClass(name, step, f"{evidence} {glob}", marks=get_rule_marks(path, name))
        return None

    def classify(self, path, binary=False, kind=None, sample=None):
        """Returns the FileClass of the file at path; binary, kind and sample, the file's first bytes, are facts the
        caller has read. Without a sample the content is not read; refine adds it once the caller reads it."""
        key = (path, binary, kind)
        if key not in self.path_classes:
            self.path_classes[key] = self.classify_path(path, binary, kind)
        file_class = self.path_classes[key]
        return file_class if sample is None or binary else self.refine(file_class, path, sample)

    def refine(self, file_class, path, sample):
        """Returns file_class, a text file's class by its path, or the class its first bytes in sample show when the
        path's evidence ranks below the content's: a runner default, a guess or the suffix alone."""
        if file_class.step not in STEPS_AFTER_CONTENT:
            return file_class
        suffix = os.path.splitext(path.lower())[1]
        may_be_generated = self.find_generated_declaration(path, suffix)[0] is None
        text = decode_source(sample[:BINARY_SAMPLE_BYTES])
        return read_content_signal(suffix, text, may_be_generated) or file_class

    def is_check_neutral(self, path):
        """Returns True for a file that builds and tests do not read: a task file, or a document in a markup format
        or an image whose class by its path is prose or image."""
        relative = Path(path).as_posix()
        if relative.startswith(CHECK_NEUTRAL_FOLDERS):
            return True
        if os.path.splitext(relative.lower())[1] not in CHECK_NEUTRAL_SUFFIXES:
            return False
        return self.classify(relative).name in ("prose", "image")

    def classify_path(self, path, binary, kind):
        if kind:
            return FileClass(kind, "fact", "git mode")
        rule_class = self.find_rule_class(path)
        if rule_class:
            return rule_class
        parts = path.split("/")
        suffix = os.path.splitext(parts[-1].lower())[1]
        generated, evidence = self.find_generated_declaration(path, suffix)
        if generated:
            return FileClass("generated", "declared", evidence)
        if self.attributes.get(path, {}).get("linguist-documentation") and suffix in DOC_SUFFIXES and not binary:
            return FileClass("prose", "declared", ".gitattributes linguist-documentation")
        # A tool writes lock files and Unity's .meta files in every folder, those of a test project included.
        if generated is None and (parts[-1].lower() in LOCK_FILES or suffix == ".meta"):
            return find_generated_guess(parts)
        test_declaration = self.find_test_declaration(path)
        if test_declaration:
            test_class = classify_test_file(path, binary, suffix, *test_declaration)
            if test_class:
                return test_class
        if generated is None:
            generated_guess = find_generated_guess(parts)
            if generated_guess:
                return generated_guess
        test_guess = find_test_guess(path)
        if test_guess:
            test_class = classify_test_file(path, binary, suffix, "guess", *test_guess)
            if test_class:
                return test_class
        if suffix in IMAGE_SUFFIXES:
            return FileClass("image", "default", "image format")
        if suffix in CONVERTED_SUFFIXES:
            if find_converter(suffix):
                return FileClass(CONVERTED_SUFFIXES[suffix][0], "fact", CONVERTED_EVIDENCE)
            return FileClass("binary", "fact", NO_CONVERTER_EVIDENCE)
        if binary:
            return FileClass("binary", "fact", "binary content")
        config_guess = find_config_guess(parts, suffix)
        if config_guess:
            return FileClass("config", "guess", *config_guess)
        if suffix in DOC_SUFFIXES:
            return FileClass("prose", "default", "document format")
        if suffix in DATA_SUFFIXES:
            return FileClass("data", "default", "data format")
        return FileClass("source", "default", "")


def create_review_classing(work, state):
    """Returns the Classing for a review's scans: its root, with the triage's class moves once review.json holds
    them."""
    review = load_review(work)
    return Classing(state["root"], state["root_kind"], review if isinstance(review, dict) else None)


def get_file_lens(file_class):
    """Returns "code" or "work" for a class that is read, else None."""
    return LENS_BY_CLASS.get(file_class)


def describe_conversion(entry, file_class):
    """Sets how an office or PDF file whose FileClass comes from its conversion is read: its converter command, or
    a note naming what to install. Files the tests own and generated files are never read, so they get neither."""
    suffix = os.path.splitext(entry["path"].lower())[1]
    if suffix not in CONVERTED_SUFFIXES or file_class.evidence not in (CONVERTED_EVIDENCE, NO_CONVERTER_EVIDENCE):
        return
    converter = find_converter(suffix)
    if converter:
        entry["converter"] = converter
    elif not entry.get("note"):
        entry["note"] = f"no converter; install {' or '.join(CONVERTED_SUFFIXES[suffix][1])} to read it"


def count_file_lines(file_path):
    """Returns (line count, binary); large files count as binary without being read."""
    if file_path.stat().st_size > LARGEST_COUNTED_FILE:
        return None, True
    content = file_path.read_bytes()
    if is_binary_content(content):
        return None, True
    if content.startswith(UTF16_MARKS):
        content = decode_source(content).encode("utf-8")
    lines = content.count(b"\n")
    if content and not content.endswith(b"\n"):
        lines += 1
    return lines, False


def list_whole_files(base_folder, relative_paths):
    files = []
    for relative in relative_paths:
        file_path = base_folder / relative
        if file_path.is_symlink():
            files.append({"path": relative, "added": None, "deleted": None, "binary": True, "kind": "link"})
            continue
        lines, binary = count_file_lines(file_path)
        entry = {"path": relative, "added": lines, "deleted": 0 if lines is not None else None, "binary": binary}
        if file_path.stat().st_size > LARGEST_COUNTED_FILE:
            entry["note"] = LARGE_FILE_NOTE
        files.append(entry)
    return files


def is_skipped_folder(parent, name):
    """Skips known tool folders and cache folders marked by the CACHEDIR.TAG convention."""
    return name in SKIPPED_FOLDERS or (Path(parent) / name / "CACHEDIR.TAG").is_file()


def walk_folder_files(target):
    if target.is_file():
        yield target
        return
    for folder, subfolders, names in os.walk(target):
        subfolders[:] = sorted(name for name in subfolders if not is_skipped_folder(folder, name))
        for name in sorted(names):
            yield Path(folder) / name


def to_relative_paths(root, paths):
    relative = []
    for path in paths:
        # abspath keeps a symbolic link as given; resolve would replace it by its target.
        absolute = Path(os.path.abspath(path))
        if not os.path.lexists(absolute):
            raise ReviewError(f"path not found: {path}")
        relative.append(Path(os.path.relpath(absolute, root)).as_posix())
    return relative


def get_work_base(root, root_kind):
    """Returns the folder of all work folders: in the common git dir, so every checkout of a repository shares it."""
    if root_kind == "git":
        common_dir = read_git_text(root, "rev-parse", "--git-common-dir")
        return (root / common_dir).resolve() / SKILL_NAME
    return get_cache_folder() / f"{root.name}-{hash_root(root)}"


def get_criteria_root(root, root_kind):
    """Returns the folder whose CRITERIA_FOLDER holds the project's saved criteria: the main worktree of a git
    repository, so criteria saved during a review in a temporary worktree outlive it; else the root itself."""
    if root_kind != "git":
        return root
    common_dir = (root / read_git_text(root, "rev-parse", "--git-common-dir")).resolve()
    if common_dir.name != ".git" or common_dir.parent == root.resolve():
        return root
    return common_dir.parent


def get_cache_folder():
    return Path.home() / ".cache" / SKILL_NAME


def hash_root(root):
    return hashlib.sha1(str(root).encode()).hexdigest()[:8]


def locate_root():
    folder = Path.cwd()
    root = find_repo_root(folder)
    if root is not None:
        return root, "git"
    return folder, "folder"


def read_created_time(folder):
    """Returns the work folder's creation time; a damaged state sorts first, so a newer review is found."""
    try:
        return load_state(folder).get("created", "")
    except ReviewError:
        return ""


def get_folder_order(folder):
    return read_created_time(folder), folder.name


def list_work_folders(work_base):
    """Returns the open reviews' work folders, oldest first; archived ones in <work base>/_done/ are left out."""
    if not work_base.is_dir():
        return []
    folders = [folder for folder in work_base.iterdir() if (folder / "state.json").is_file()]
    return sorted(folders, key=get_folder_order)


def list_all_work_folders(work_base):
    """Returns the work folders of open and archived reviews, oldest first."""
    folders = list_work_folders(work_base) + list_work_folders(work_base / ARCHIVE_FOLDER)
    return sorted(folders, key=get_folder_order)


def load_state(work):
    try:
        return json.loads((work / "state.json").read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ReviewError(
            f"state.json in {work} is damaged ({error}); restore it or delete the work folder"
        ) from error


@contextlib.contextmanager
def lock_state(work):
    """Holds <work>/state.json.lock while a command reads, changes and writes state.json.

    A waiting command retries for STATE_LOCK_WAIT_SECONDS, then stops; a lock older than
    STATE_LOCK_STALE_SECONDS is left from a killed command and is taken over.
    """
    lock_path = work / "state.json.lock"
    deadline = time.monotonic() + STATE_LOCK_WAIT_SECONDS
    holds_lock = False
    try:
        while True:
            try:
                with held_stop():
                    handle = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    holds_lock = True
                break
            except FileExistsError:
                with contextlib.suppress(FileNotFoundError):
                    if time.time() - lock_path.stat().st_mtime > STATE_LOCK_STALE_SECONDS:
                        lock_path.unlink()
                        print(f"note: took over {lock_path}, left by a stopped command", file=sys.stderr)
                        continue
                if time.monotonic() > deadline:
                    raise ReviewError(
                        f"{lock_path} is held by another review command; retry, or delete it when none runs"
                    )
                time.sleep(0.05)
        with os.fdopen(handle, "w") as lock_file:
            lock_file.write(f"{os.getpid()} {datetime.datetime.now().isoformat(timespec='seconds')}\n")
        yield
    finally:
        if holds_lock:
            lock_path.unlink(missing_ok=True)


def write_json_file(path, data):
    """Writes data as JSON through a temporary file, so a stopped command never leaves half a file."""
    temp_path = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    # A file name that is not UTF-8 holds lone surrogates; backslashreplace writes them as JSON \u escapes,
    # which json.loads reads back unchanged.
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    with held_stop():
        temp_path.write_text(text, encoding="utf-8", errors="backslashreplace")
        os.replace(temp_path, path)


def save_state(work, state):
    write_json_file(work / "state.json", state)


def get_free_path(parent, name):
    """Returns parent/name, or the first free parent/name-2, parent/name-3 and so on when it exists."""
    path = parent / name
    suffix = 2
    while path.exists():
        path = parent / f"{name}-{suffix}"
        suffix += 1
    return path


def create_work_folder(work_base, label):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    work = get_free_path(work_base, f"{stamp}-{label}")
    work.mkdir(parents=True)
    return work


def fetch_merge_request(root, number, remote):
    for ref in (f"refs/merge-requests/{number}/head", f"refs/pull/{number}/head"):
        result = run_git(root, "fetch", "--quiet", remote, ref, check=False)
        if result.returncode == 0:
            return read_git_text(root, "rev-parse", "FETCH_HEAD"), ref
    raise ReviewError(f"no merge request or pull request {number} on {remote}")


def read_target_branch(root, number):
    commands = []
    if shutil.which("gh"):
        commands.append((["gh", "pr", "view", str(number), "--json", "baseRefName"], "baseRefName"))
    if shutil.which("glab"):
        commands.append((["glab", "mr", "view", str(number), "--output", "json"], "target_branch"))
    for command, key in commands:
        result = run_child(command, cwd=root)
        if result.returncode != 0:
            continue
        with contextlib.suppress(ValueError):
            branch = json.loads(result.stdout).get(key)
            if branch:
                return branch
    return None


def require_no_unmerged_files(root):
    """Stops while a merge or rebase has conflicts: their markers would be read as code."""
    listed = run_git(root, "ls-files", "--unmerged", "-z").stdout.decode("utf-8", "surrogateescape")
    paths = sorted({record.split("\t", 1)[1] for record in listed.split("\0") if record})
    if paths:
        raise ReviewError(f"unmerged files: {', '.join(map(format_path, paths))}; finish the merge or rebase first")


def describe_changes(root, arguments):
    """Returns mode, base ref, base commit, head commit and changed files of the target."""
    pathspec = [f":(literal){path}" for path in to_relative_paths(root, arguments.path)]
    head = resolve_commit(root, "HEAD")
    if arguments.mr is not None:
        head, _ref = fetch_merge_request(root, arguments.mr, arguments.remote)
        target = read_target_branch(root, arguments.mr)
        base_ref, base = None, None
        if target:
            target_commit = resolve_commit(root, f"{arguments.remote}/{target}") or resolve_commit(root, target)
            if target_commit:
                base_ref, base = f"{arguments.remote}/{target}", find_merge_base(root, head, target_commit)
        if base is None:
            base_ref, base, _tried = find_default_base(root, head, None)
        if base is None:
            raise ReviewError("no base found for the merge request; pass --base")
        return "mr", base_ref, base, head, list_changed_files(root, "mr", base, head, pathspec)

    require_no_unmerged_files(root)
    since = arguments.since
    if arguments.whole or (arguments.path and not (arguments.base or since)) or head is None:
        listed = run_git(
            root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *pathspec,
        ).stdout.decode("utf-8", "surrogateescape").split("\0")
        existing = sorted({path for path in listed if path and (root / path).is_file()})
        return "whole", None, None, head, list_whole_files(root, existing)

    if since:
        base_ref, base = since, resolve_exact_base(root, since)
    elif arguments.base:
        base_commit = resolve_commit(root, arguments.base)
        if base_commit is None:
            raise ReviewError(f"unknown base ref: {arguments.base}")
        base_ref, base = arguments.base, find_merge_base(root, head, base_commit)
        if base is None:
            raise ReviewError(describe_missing_base(root, f"no merge base with {arguments.base}"))
    else:
        base_ref, base, tried = find_default_base(root, head, get_current_branch(root))
        if base is None:
            problem = f"no merge base with {', '.join(tried)}" if tried else (
                f"no base branch found among {', '.join(BASE_CANDIDATES)}"
            )
            raise ReviewError(describe_missing_base(root, problem))
    with open_snapshot_index(root) as env:
        files = list_changed_files(root, "diff", base, head, pathspec, env)
    return "diff", base_ref, base, head, files


def resolve_exact_base(root, treeish):
    """Returns the commit to review from: the commit itself, or for a tree a snapshot commit on HEAD holding it.

    The base worktree and the co-change history need a commit, so a tree such as a recorded tree key is wrapped.
    """
    commit = resolve_commit(root, treeish)
    if commit:
        return commit
    tree = run_git(root, "rev-parse", "--verify", "--quiet", f"{treeish}^{{tree}}", check=False)
    if tree.returncode != 0:
        raise ReviewError(f"unknown commit or tree for --since: {treeish}")
    return create_snapshot_commit(root, tree.stdout.decode().strip())


def describe_folder(root, arguments):
    targets = [Path(path) for path in arguments.path] or [root]
    relative = []
    for target in targets:
        if not target.exists():
            raise ReviewError(f"path not found: {target}")
        for file_path in walk_folder_files(target):
            relative.append(Path(os.path.relpath(file_path.resolve(), root)).as_posix())
    return "whole", None, None, None, list_whole_files(root, sorted(set(relative)))


def estimate_tokens(byte_count):
    return -(-byte_count // BYTES_PER_TOKEN)


def count_sessions(tokens):
    return max(1, -(-tokens // SESSION_READ_TOKENS))


def read_file_diff(root, mode, base, head, path, env, context_option="--function-context", renamed_from=None):
    """Returns the diff of one text file; for a renamed file only the lines the move changed."""
    pathspec = [f":(literal){name}" for name in (renamed_from, path) if name]
    command = build_diff_command(mode, base, head, "-p", "--text", "-M", context_option)
    return run_git(root, *command, "--", *pathspec, env=env).stdout


def read_line_diff(root, mode, base, head, path, env, renamed_from=None):
    """Returns the -U0 diff of one text file. A UTF-16 file is diffed by its decoded lines: git splits it at
    bytes, so its own diff lines hold half characters."""
    patch = read_file_diff(root, mode, base, head, path, env, "-U0", renamed_from)
    # A listed text file holds a NUL byte only when it is UTF-16 with a byte order mark (is_binary_content).
    if b"\0" not in patch:
        return patch
    head_name = f"{head}:{path}" if mode == "mr" else f":{path}"
    old_lines = split_text_lines(read_blob_text(root, f"{base}:{renamed_from or path}", env))
    new_lines = split_text_lines(read_blob_text(root, head_name, env))
    return "\n".join(difflib.unified_diff(old_lines, new_lines, n=0, lineterm="")).encode("utf-8")


def read_blob_text(root, name, env):
    """Returns the decoded text of a blob such as HEAD:src/app.py; empty when the side does not hold the file."""
    result = run_git(root, "cat-file", "blob", name, env=env, check=False)
    return decode_source(result.stdout) if result.returncode == 0 else ""


def split_text_lines(text):
    """Splits at newlines only, as git counts lines; str.splitlines also splits at form feeds and others."""
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def get_rename_sources(state):
    """Returns {path: old path} of the renamed files under review."""
    return {entry["path"]: entry["renamed_from"] for entry in state["files"] if entry.get("renamed_from")}


def add_reading_sizes(root, mode, base, head, files):
    """Sets each read text file's size in tokens. A whole review reads whole files. In a change, a code-lens file
    reads its diff with whole changed functions; a work-lens file and a data file in a test folder read their diff
    and, in the file as it is now, the line ranges in their "units": the section around each changed prose line,
    the record and ten lines around each changed data line, the header row and changed rows of a table. Images and
    converted files get no size."""
    for entry in files:
        entry["tokens"] = None
    readable = [
        entry for entry in files
        if entry["lens"] and entry["class"] != "image" and not entry["binary"] and not entry.get("converter")
    ]
    if mode == "whole":
        for entry in readable:
            entry["tokens"] = estimate_tokens((root / entry["path"]).stat().st_size)
        return
    index = open_snapshot_index(root) if mode == "diff" else contextlib.nullcontext()
    with index as env:
        for entry in readable:
            renamed_from = entry.get("renamed_from")
            if entry["lens"] == "code" and not is_test_data(entry):
                diff = read_file_diff(root, mode, base, head, entry["path"], env, renamed_from=renamed_from)
                entry["tokens"] = estimate_tokens(len(diff))
            else:
                add_reading_units(root, mode, base, head, entry, env)


def is_test_data(entry):
    """Returns True for a data file in a test folder, such as a JSON fixture. Data has no functions, so its
    function-context diff can span the whole file; its changed records are read instead."""
    return entry["class"] == "test" and os.path.splitext(entry["path"].lower())[1] in DATA_SUFFIXES


def add_reading_units(root, mode, base, head, entry, env):
    """Sets a changed text file's reading units and its size: the units plus the deleted lines of the diff, whose
    added lines are inside the units. Without units, the diff."""
    patch = read_line_diff(root, mode, base, head, entry["path"], env, entry.get("renamed_from"))
    changed = list_changed_lines(patch)
    lines = read_reviewed_lines(root, mode, head, entry["path"], env) if changed else None
    if not lines:
        entry["tokens"] = estimate_tokens(len(patch))
        return
    units = find_reading_units(entry, lines, changed)
    entry["units"] = units
    unit_bytes = sum(len("\n".join(lines[first - 1:last]).encode("utf-8")) for first, last in units)
    entry["tokens"] = estimate_tokens(unit_bytes + count_deleted_bytes(patch))


def count_deleted_bytes(patch):
    """Returns the bytes of the deleted lines of a one-file patch, each with its "-" mark."""
    deleted = 0
    in_hunks = False
    for line in patch.split(b"\n"):
        if line.startswith(b"@@"):
            in_hunks = True
        elif in_hunks and line.startswith(b"-"):
            deleted += len(line)
    return deleted


def read_reviewed_bytes(root, mode, head, path, env=None):
    """Returns the file's bytes at the reviewed state: the head blob in a merge-request review, else the working
    tree file; None when the change deletes it."""
    if mode == "mr":
        result = run_git(root, "cat-file", "blob", f"{head}:{path}", env=env, check=False)
        return result.stdout if result.returncode == 0 else None
    if (root / path).is_file():
        return (root / path).read_bytes()
    return None


def read_reviewed_lines(root, mode, head, path, env):
    """Returns the lines of the file at the reviewed state, None when the change deletes it."""
    content = read_reviewed_bytes(root, mode, head, path, env)
    if content is None:
        return None
    lines = decode_source(content).split("\n")
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    return lines


def list_changed_lines(patch):
    """Returns the line numbers on the new side of a -U0 patch; a pure deletion gives the line after which it
    happened, so the unit around it is still read."""
    changed = set()
    for match in NEW_SIDE_HUNK.finditer(patch):
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        changed.update(range(start, start + count) if count else [max(start, 1)])
    return sorted(changed)


def find_reading_units(entry, lines, changed):
    """Returns the merged 1-based line ranges to read for the changed lines of one prose or data file."""
    suffix = os.path.splitext(entry["path"].lower())[1]
    last_index = len(lines) - 1
    sections = list_sections(lines, suffix) if entry["class"] == "prose" else None
    known_records = {}
    ranges = []
    for line_number in changed:
        index = min(line_number, last_index + 1) - 1
        if sections is not None:
            ranges.append(sections[index])
        elif suffix in TABLE_SUFFIXES:
            ranges += [(0, 0), (index, index)]
        else:
            first, last = find_record(lines, index, known_records)
            ranges.append((min(first, max(index - DATA_CONTEXT_LINES, 0)),
                           max(last, min(index + DATA_CONTEXT_LINES, last_index))))
    return merge_ranges([(first + 1, last + 1) for first, last in ranges])


def get_heading_level(line, suffix):
    """Returns the heading level of a Markdown or AsciiDoc heading line, else None."""
    if suffix == ".adoc":
        match = re.match(r"^(=+)\s", line)
    elif suffix == ".md":
        match = MARKDOWN_HEADING.match(line)
    else:
        return None
    return len(match.group(1)) if match else None


def list_heading_levels(lines, suffix):
    """Returns the heading level of each line, None for a line that is no heading; a line inside a Markdown code
    fence or an AsciiDoc listing or literal block is no heading, so a shell comment there does not end a section."""
    block_delimiter = BLOCK_DELIMITERS[suffix]
    levels = []
    open_block = None
    for line in lines:
        delimiter = block_delimiter.match(line)
        if open_block:
            if delimiter and delimiter.group(1)[0] == open_block[0] and len(delimiter.group(1)) >= len(open_block):
                open_block = None
            levels.append(None)
        elif delimiter:
            open_block = delimiter.group(1)
            levels.append(None)
        else:
            levels.append(get_heading_level(line, suffix))
    return levels


def list_sections(lines, suffix):
    """Returns, per line, the 0-based first and last line of the section around it: from the nearest heading above
    to the line before the next heading; in a file without a heading format, the paragraph between blank lines (a
    blank line joins the paragraphs on both sides). One pass each way, so many changed lines stay linear."""
    if suffix in BLOCK_DELIMITERS:
        levels = list_heading_levels(lines, suffix)
        starts_section = [level is not None for level in levels]
    else:
        # A line starts its own range unless the line above is part of the same paragraph.
        starts_section = [index == 0 or not lines[index - 1].strip() for index in range(len(lines))]
    firsts = []
    for index in range(len(lines)):
        firsts.append(index if index == 0 or starts_section[index] else firsts[index - 1])
    lasts = [0] * len(lines)
    for index in reversed(range(len(lines))):
        if suffix in BLOCK_DELIMITERS:
            ends_section = index + 1 == len(lines) or starts_section[index + 1]
        else:
            ends_section = index + 1 == len(lines) or not lines[index + 1].strip()
        lasts[index] = index if ends_section else lasts[index + 1]
    return list(zip(firsts, lasts))


def get_indent(line):
    return len(line) - len(line.lstrip())


def find_record(lines, index, known):
    """Returns the 0-based first and last line of the innermost indented block around a line: its opening line
    with less indentation, the block, and a closing bracket line at the opener's indentation (JSON). A line at
    the top level, or directly inside the bracket that opens the whole document, is its own record. A YAML list
    item line opens its own record: the item and the lines indented deeper. `known` is a dict kept across the calls
    for one file ({} at first), so many changed lines stay linear."""
    openers = known.setdefault("openers", {})
    block_ends = known.setdefault("block_ends", {})
    indent = get_indent(lines[index])
    item_text = lines[index].lstrip()
    if item_text == "-" or item_text.startswith("- "):
        # Unity YAML writes list items at their key's indentation, so walking up from one would take the whole
        # document as its record.
        return index, find_block_end(lines, index, indent, block_ends)
    first = index
    while first > 0 and (not lines[first].strip() or get_indent(lines[first]) >= indent):
        # Every line between a non-blank line and its opener is blank or indented at least as deep as that line,
        # so the walk jumps over them.
        is_jump = lines[first].strip() and openers.get(first, first) < first
        first = openers[first] if is_jump else first - 1
    if lines[index].strip():
        openers[index] = first
    opener_indent = get_indent(lines[first])
    opens_document = first == 0 and lines[first].strip() in ("{", "[")
    if opener_indent >= indent or opens_document:
        return index, index
    return first, find_block_end(lines, first, opener_indent, block_ends)


def find_block_end(lines, first, opener_indent, block_ends):
    """Returns the 0-based last line of the block that line `first` opens: the following blank lines and lines
    indented deeper than `opener_indent`, plus a closing bracket line at that indentation (JSON). `block_ends`
    caches the result per opener for one file."""
    if first not in block_ends:
        last = first
        while last + 1 < len(lines) and (not lines[last + 1].strip() or get_indent(lines[last + 1]) > opener_indent):
            last += 1
        if last + 1 < len(lines) and lines[last + 1].strip()[:1] in ("}", "]"):
            last += 1
        block_ends[first] = last
    return block_ends[first]


def merge_ranges(ranges):
    merged = []
    for first, last in sorted(ranges):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return merged


def format_units(units):
    return ", ".join(f"{first}-{last}" if last > first else str(first) for first, last in units)


def format_path(path):
    """Returns the path for one listing line: unchanged, or quoted in git's C style when it holds control
    characters or bytes that are not UTF-8 (decoded as lone surrogates)."""
    if not PATH_CHARACTERS_TO_ESCAPE.search(path):
        return path
    parts = []
    for character in path:
        if character in C_ESCAPES:
            parts.append(C_ESCAPES[character])
        elif "\udc80" <= character <= "\udcff":
            parts.append(f"\\{ord(character) - 0xdc00:03o}")
        elif PATH_CHARACTERS_TO_ESCAPE.match(character):
            parts.append(f"\\{ord(character):03o}")
        else:
            parts.append(character)
    return '"' + "".join(parts) + '"'


def format_place(path, line_number):
    return f"{format_path(path)}:{line_number}"


def format_count(value):
    return "-" if value is None else str(value)


def format_tokens(value):
    return "-" if value is None else f"{value / 1000:.1f}k"


def format_file_totals(files):
    """Returns the file count by class and the added and deleted lines, such as "3 (docs 1, source 2), +9 -4"."""
    totals = {}
    for entry in files:
        totals[entry["class"]] = totals.get(entry["class"], 0) + 1
    added = sum(entry["added"] or 0 for entry in files)
    deleted = sum(entry["deleted"] or 0 for entry in files)
    breakdown = ", ".join(f"{name} {count}" for name, count in sorted(totals.items()))
    return f"{len(files)} ({breakdown}), +{added} -{deleted}"


def sum_lens_tokens(files):
    """Returns {"code": tokens, "work": tokens}: the reading size of the files of each lens."""
    sizes = dict.fromkeys(LENS_NAMES, 0)
    for entry in files:
        if entry.get("lens"):
            sizes[entry["lens"]] += entry.get("tokens") or 0
    return sizes


def format_lens_tokens(sizes):
    return ", ".join(f"{LENS_NAMES[lens]} ~{format_tokens(tokens)}" for lens, tokens in sizes.items())


def print_files(files):
    print(f"files: {format_file_totals(files)}")
    reading = sum(entry.get("tokens") or 0 for entry in files)
    unsized = " images and converted files not counted;" if any(
        entry["class"] == "image" or entry.get("converter") for entry in files) else ""
    print(f"reading: ~{format_tokens(reading)} tokens, {format_lens_tokens(sum_lens_tokens(files))};{unsized} "
          f"sessions at {format_tokens(SESSION_READ_TOKENS)} each: {count_sessions(reading)}")
    for entry in files:
        details = []
        evidence = describe_class_evidence(entry)
        if evidence:
            details.append(evidence)
        details.extend(entry.get("marks", ()))
        if entry.get("units"):
            details.append(f"lines {format_units(entry['units'])}")
        if entry.get("converter"):
            details.append(f"read through {entry['converter']}")
        if entry.get("note"):
            details.append(entry["note"])
        print(f"  {entry['class']:<9} {entry.get('lens') or '-':<4}  "
              f"+{format_count(entry['added'])} -{format_count(entry['deleted'])}  "
              f"~{format_tokens(entry.get('tokens'))}  {format_path(entry['path'])}"
              + (f"  ({'; '.join(details)})" if details else ""))
    print_class_guesses(files)


def describe_class_evidence(entry):
    """Returns the words that say what decided the file's class: "by <evidence>", "guess: <evidence>", or None when
    a fact or the suffix alone decided it, or the entry comes from a review made before classes kept evidence."""
    step = entry.get("classStep")
    if step in (None, "fact", "default") or not entry.get("classEvidence"):
        return None
    prefix = "guess:" if step == "guess" else "by"
    return f"{prefix} {entry['classEvidence']}"


def print_class_guesses(files):
    """Prints, when any file's class is a guess, one line per class, evidence and rule glob with its file count, for
    the triage to confirm or correct each pattern."""
    counts = collections.Counter(
        (entry["class"], entry["classEvidence"], entry["classRule"])
        for entry in files if entry.get("classStep") == "guess")
    if not counts:
        return
    evidence_width = max(len(evidence) for _class, evidence, _rule in counts)
    rule_width = max(len(rule) for _class, _evidence, rule in counts)
    print("class guesses (triage confirms or corrects each pattern):")
    for (name, evidence, rule), count in sorted(counts.items()):
        print(f"  {name:<9} {evidence:<{evidence_width}}  {rule:<{rule_width}}  "
              f"{count} {'file' if count == 1 else 'files'}")


def read_review_target(root, root_kind, arguments):
    """Returns mode, base ref, base commit, head commit and the target's files with their class, lens and reading
    size."""
    if root_kind == "git":
        mode, base_ref, base, head, files = describe_changes(root, arguments)
    else:
        if arguments.base or arguments.since or getattr(arguments, "mr", None) is not None:
            raise ReviewError("--base, --since and --mr need a git repository")
        mode, base_ref, base, head, files = describe_folder(root, arguments)

    classing = Classing(root, root_kind)
    entries = {entry["path"]: entry for entry in files}
    classing.read_attributes(entries, lambda path: read_text_sample(root, mode, base, head, entries[path]))
    for entry in files:
        sample = read_text_sample(root, mode, base, head, entry)
        file_class = classing.classify(entry["path"], entry["binary"], entry.get("kind"), sample)
        entry["class"] = file_class.name
        entry["classStep"] = file_class.step
        if file_class.evidence:
            entry["classEvidence"] = file_class.evidence
        if file_class.rule:
            entry["classRule"] = file_class.rule
        if file_class.marks:
            entry["marks"] = sorted(file_class.marks)
        entry["lens"] = get_file_lens(entry["class"])
        describe_conversion(entry, file_class)
    add_reading_sizes(root, mode, base, head, files)
    return mode, base_ref, base, head, files


def print_estimate_size(base_ref, base, files):
    """Prints an estimate's base, files, reading size and sessions, and returns {"code": tokens, "work": tokens}.
    Sessions pack code and other work together, as the triage packs mixed groups; taskview.py's review gate reads
    them from the second line."""
    base_text = f"{base_ref} ({base[:7]})" if base else "none, whole files"
    print(f"estimate: base {base_text}; files {format_file_totals(files)}")
    sizes = sum_lens_tokens(files)
    reading = sum(sizes.values())
    sessions = count_sessions(reading) if reading else 0
    print(f"estimate: reading ~{format_tokens(reading)} tokens, {format_lens_tokens(sizes)}; sessions {sessions} "
          f"(~{format_tokens(SESSION_READ_TOKENS)} tokens each, the triage's packing)")
    return sizes


def run_estimate(arguments):
    root, root_kind = locate_root()
    _mode, base_ref, base, _head, files = read_review_target(root, root_kind, arguments)
    budget = read_context_budget()
    sizes = print_estimate_size(base_ref, base, files)
    growth, label = estimate_group_growth(sizes["code"], sizes["work"])
    fits = "yes" if REVIEW_SESSION_START_TOKENS + growth <= budget else "no"
    print(f"estimate: one group of this size grows the context ~{format_tokens(growth)} tokens ({label}); start "
          f"~{format_tokens(REVIEW_SESSION_START_TOKENS)}; fits one session of ~{format_tokens(budget)}: {fits}")


def run_init(arguments):
    root, root_kind = locate_root()
    mode, base_ref, base, head, files = read_review_target(root, root_kind, arguments)

    work_base = get_work_base(root, root_kind)
    work = create_work_folder(work_base, head[:7] if head else "nohead")
    session = get_session_process()
    state = {
        "version": 1,
        "root": str(root),
        "root_kind": root_kind,
        "mode": mode,
        "paths": arguments.path,
        "base_ref": base_ref,
        "base": base,
        "head": head,
        "tree_key": None,
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "steps": [],
        "checks": [],
        "artifact": None,
        "worktree": None,
        "worktree_base": None,
        "copy": None,
        "applied": [],
        "files": files,
        "holder": make_holder(session) if session else None,
    }
    if root_kind == "folder" or head is not None:
        state["tree_key"] = get_tree_key(state)
    save_state(work, state)
    if session:
        write_held_pointer(work, session)

    print(f"work dir: {work}")
    base_text = f"{base_ref} ({base[:7]})" if base else "none, whole files"
    head_text = head[:7] if head else "none"
    if mode == "diff":
        head_text += " + working tree"
    print(f"mode: {mode}; base: {base_text}; head: {head_text}")
    if not files:
        print("no changes found; pass --base REF, --since TREEISH, --whole or --path")
    print_files(files)
    unread_settings = list_unread_settings(root, root_kind)
    if unread_settings:
        print("test settings not read (TOML needs Python 3.11 or later): "
              + ", ".join(format_path(path) for path in unread_settings))
    archive_earlier_reviews(work_base, root, work)
    earlier = find_earlier_review(work_base, root, files)
    if earlier:
        state["earlier"] = earlier
        save_state(work, state)
        print(format_earlier(earlier, len(files)))


def list_unread_settings(root, root_kind):
    """Returns the paths of the repository's pytest and Cargo settings files in TOML when this Python has no TOML
    reader, else an empty list."""
    if tomllib is not None:
        return []
    unread = []
    for path in list_working_files({"root": str(root), "root_kind": root_kind, "paths": []}):
        name = path.rpartition("/")[2].lower()
        if name in ("pytest.toml", ".pytest.toml", "cargo.toml") or (
                name == "pyproject.toml"
                and "[tool.pytest" in (root / path).read_text(encoding="utf-8", errors="replace")):
            unread.append(path)
    return unread


def run_list(arguments):
    print_files(load_state(find_work(arguments))["files"])


def find_earlier_review(work_base, root, files):
    """Returns {path, state, open, shared} of the newest archived review of this checkout that read one of these
    files, when it has open findings; otherwise None. Reviews of the earlier hey-review-my-work are skipped."""
    paths = {entry["path"] for entry in files}
    for folder in reversed(list_work_folders(work_base / ARCHIVE_FOLDER)):
        try:
            earlier = load_state(folder)
        except ReviewError:
            continue
        if earlier.get("root") != str(root) or is_recorded_by_earlier_skill(earlier):
            continue
        shared = len(paths & {entry["path"] for entry in earlier.get("files", [])})
        if not shared:
            continue
        review = load_review(folder)
        open_count = count_open_findings(review)
        if not open_count:
            return None
        return {"path": str(folder), "state": get_review_state(earlier, review), "open": open_count, "shared": shared}
    return None


def format_earlier(earlier, file_count):
    return (f"earlier review: {earlier['path']}; {earlier['state']}, {earlier['open']} open findings, "
            f"{earlier['shared']} of {file_count} files shared")


def is_archived_with(earlier_root, root):
    """Returns True when init in root archives a review of earlier_root: the same checkout, or one that no longer
    exists. A review of another existing checkout of the repository may be running in another session."""
    return earlier_root == str(root) or not Path(earlier_root).exists()


def archive_earlier_reviews(work_base, root, current_work):
    """Moves the earlier reviews of this checkout, and those of deleted checkouts, to <work base>/_done/ without
    their worktrees and scratch files. A review another running Claude Code session holds stays open, and so does
    one whose worktree has unsaved edits, which is named."""
    for folder in list_work_folders(work_base):
        if folder == current_work:
            continue
        try:
            earlier_root = load_state(folder).get("root", "")
        except ReviewError:
            continue
        if not is_archived_with(earlier_root, root):
            continue
        try:
            archived = archive_review(root, folder, keeps_held=True)
        except ReviewHeldError as held:
            print(format_held(folder, held.holder))
            continue
        if archived is None:
            print(f"kept the earlier review {folder.name}, its worktree has unsaved edits: "
                  f"review.py --work {folder} worktree remove")
            continue
        _, review_state = archived
        print(f"archived the earlier review {folder.name} ({review_state})")


def archive_review(root, work, keeps_held=False):
    """Moves an open review's work folder to _done/ beside it, without its worktrees and scratch files.

    root is the git checkout that registered the worktrees. Returns (archived folder, review state), or None when
    the review's worktree has unsaved edits: the review then stays open and unchanged. With keeps_held, a review
    another running Claude Code session holds also stays open, and ReviewHeldError names its holder.
    """
    with lock_state(work):
        state = load_state(work)
        # Checked under the state lock, so a session that takes the review at the same moment keeps it.
        if keeps_held and is_held_by_another(state, get_session_process()):
            raise ReviewHeldError(read_holder(state))
        worktree = state.get("worktree")
        if worktree and check_worktree(root, worktree["path"], worktree["baseline"]) == "ok" \
                and has_worktree_edits(worktree):
            return None
        remove_worktrees(root, state)
        for name in ARCHIVE_DROPPED:
            remove_path(work / name)
        save_state(work, state)
        review_state = get_review_state(state, load_review(work))
    archive = work.parent / ARCHIVE_FOLDER
    archive.mkdir(exist_ok=True)
    archived = get_free_path(archive, work.name)
    work.rename(archived)
    return archived, review_state


def run_finish(arguments):
    work = find_work(arguments, allows_earlier_skill=True)
    if work.parent.name == ARCHIVE_FOLDER:
        raise ReviewError(f"{work} is already archived")
    with lock_state(work):
        state = load_state(work)
        folder_copy = state.get("copy")
        if folder_copy and Path(folder_copy["path"]).is_dir() and has_copy_edits(folder_copy):
            raise ReviewError("the folder copy has unsaved edits; patch save or worktree reset first")
        remove_folder_copy(state)
        save_state(work, state)
    root = Path(state["root"])
    if not root.exists():
        # Its checkout was deleted; git finds the shared worktree list from this one.
        root, _ = locate_root()
    archived = archive_review(root, work)
    if archived is None:
        raise ReviewError("the worktree has unsaved edits; patch save or worktree reset first")
    archived_folder, review_state = archived
    print(f"archived: {archived_folder} ({review_state})")


def remove_path(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def find_work(arguments, allows_earlier_skill=False):
    """Returns the work folder named by --work, else the review of this checkout that pick_work chooses. Raises
    ReviewError for a review recorded by the earlier hey-review-my-work unless allows_earlier_skill is set."""
    if arguments.work:
        work = Path(arguments.work)
        if not (work / "state.json").is_file():
            raise ReviewError(f"no state.json in {work}")
    else:
        root, root_kind = locate_root()
        work = pick_work(get_work_base(root, root_kind), root)
    if not allows_earlier_skill and is_recorded_by_earlier_skill(load_state(work)):
        raise ReviewError(f"{work}: {EARLIER_SKILL_NOTE}")
    return work


def pick_work(work_base, root):
    """Returns the open review that a command without --work works on.

    Outside Claude Code: the newest one of this checkout. Inside: the newest one of this checkout this session
    holds, else the review of another folder this session holds, else the newest one of this checkout no other
    running session holds, which this session then holds. Raises NoWorkFolderError when there is none.
    """
    folders = [folder for folder in reversed(list_work_folders(work_base)) if load_state(folder)["root"] == str(root)]
    session = get_session_process()
    if session is None:
        if not folders:
            raise NoWorkFolderError("no review work folder here; run init first")
        return folders[0]
    own = next((folder for folder in folders if is_held_by(load_state(folder), session)), None)
    if own is not None:
        return own
    held_elsewhere = read_held_pointer(session)
    if held_elsewhere is not None:
        return held_elsewhere
    if not folders:
        raise NoWorkFolderError("no review work folder here; run init first")
    for folder in folders:
        if hold_review(folder, session):
            return folder
    held_lines = "\n".join(format_held(folder, holder) for folder, holder in list_held_reviews(work_base, root))
    raise NoWorkFolderError(f"no review of this session here; run init, or take a held review:\n{held_lines}")


def get_session_process():
    """Returns {"pid", "start"} of the Claude Code process that runs this command, or None outside Claude Code.

    The process, not the session id, holds a review: CLAUDE_PID stays the same through /clear and /compact, so the
    session after a handoff goes on with the same review.
    """
    try:
        pid = int(os.environ.get("CLAUDE_PID", ""))
    except ValueError:
        return None
    return {"pid": pid, "start": read_process_start(pid)}


def read_process_start(pid):
    """Returns the start time of a running process as text, or None when it does not run or the system gives no
    start time (Windows). The text is only compared with an earlier read on the same machine."""
    if os.name == "nt":
        return None
    if PROC.is_dir():
        try:
            stat = (PROC / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        # The process name in parentheses may hold spaces, so the fields are counted after its closing one.
        fields_after_name = stat.rsplit(")", 1)[-1].split()
        return fields_after_name[PROC_START_FIELD - 3]
    try:
        result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5,
                                check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None


def make_holder(session):
    """Returns the holder record of a review: the session's process, its session id and when the hold began."""
    return {**session, "session": os.environ.get("CLAUDE_CODE_SESSION_ID"),
            "time": datetime.datetime.now().isoformat(timespec="seconds")}


def read_holder(state):
    """Returns the review's holder record, or None when it has none or the record is damaged."""
    holder = state.get("holder")
    if not isinstance(holder, dict) or not isinstance(holder.get("pid"), int):
        return None
    return holder


def is_held_by(state, session):
    holder = read_holder(state)
    return holder is not None and holder["pid"] == session["pid"] and holder.get("start") == session["start"]


def is_held_by_another(state, session):
    """Returns whether a running Claude Code process other than session (None outside Claude Code) holds the review.

    A process holds its review also while it waits for a prompt, so an open but idle chat keeps its review open.
    """
    holder = read_holder(state)
    if holder is None or (session is not None and is_held_by(state, session)):
        return False
    start = holder.get("start")
    if start is None:
        return is_process_running(holder["pid"])
    return read_process_start(holder["pid"]) == start


def list_held_reviews(work_base, root):
    """Returns (work folder, holder) of each open review of this checkout that another running Claude Code session
    holds, oldest first."""
    session = get_session_process()
    held = []
    for folder in list_work_folders(work_base):
        try:
            state = load_state(folder)
        except ReviewError:
            continue
        if state.get("root") == str(root) and is_held_by_another(state, session):
            held.append((folder, read_holder(state)))
    return held


def format_held(work, holder):
    """Returns the held: line of a review another session holds. Last active is when that session's transcript
    last changed, so the user can tell a working session from a chat left open."""
    since = holder.get("time") or "?"
    transcript = find_session_transcript(holder.get("session"))
    active = since
    if transcript is not None:
        with contextlib.suppress(OSError):
            active = datetime.datetime.fromtimestamp(transcript.stat().st_mtime).isoformat(timespec="seconds")
    return (f"held: {work} by session {holder.get('session') or '?'} (pid {holder['pid']}), since {since}, "
            f"last active {active}")


def print_held_reviews():
    root, root_kind = locate_root()
    for folder, holder in list_held_reviews(get_work_base(root, root_kind), root):
        print(format_held(folder, holder))


def run_take(arguments):
    """Makes this Claude Code session the holder of the review --work names, else of the newest review of this
    checkout that another session holds. Refused while this session holds another review."""
    session = get_session_process()
    if session is None:
        raise ReviewError("take runs only inside a Claude Code session (no CLAUDE_PID)")
    if arguments.work:
        work = find_work(arguments)
        if work.parent.name == ARCHIVE_FOLDER:
            raise ReviewError(f"{work} is already archived")
    else:
        root, root_kind = locate_root()
        held = list_held_reviews(get_work_base(root, root_kind), root)
        if not held:
            raise ReviewError("no review held by another session here")
        work = held[-1][0]
    # A session goes on with the newest review it holds, so a second one it took would not be the one it works on.
    for folder in list_work_folders(work.parent):
        if folder != work and is_held_by(load_state(folder), session):
            raise ReviewError(f"this session holds the review {folder}; finish it first, then take")
    with lock_state(work):
        state = load_state(work)
        holder = read_holder(state)
        if is_held_by(state, session):
            print(f"took: {work} (already this session's)")
            return
        if is_held_by_another(state, session):
            taken_from = f"from session {holder.get('session') or '?'} (pid {holder['pid']})"
        else:
            taken_from = "(not held)"
        state["holder"] = make_holder(session)
        save_state(work, state)
    write_held_pointer(work, session)
    print(f"took: {work} {taken_from}")


def hold_review(work, session):
    """Makes session the holder of the review unless another running session holds it; returns whether it did."""
    with lock_state(work):
        state = load_state(work)
        if is_held_by_another(state, session):
            return False
        if not is_held_by(state, session):
            state["holder"] = make_holder(session)
            save_state(work, state)
    write_held_pointer(work, session)
    return True


def get_held_pointer_path(session):
    return get_cache_folder() / "held" / f"{session['pid']}.json"


def write_held_pointer(work, session):
    """Records the review a Claude Code process holds outside every repository, so a command run from another
    folder, such as the first one after a cleared context, finds it."""
    path = get_held_pointer_path(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_file(path, {"work": str(work), "start": session["start"]})


def read_held_pointer(session):
    """Returns the work folder of the open review this Claude Code process last held, or None when it holds none:
    no pointer, a pointer of an earlier process with the same pid, a finished review, or one another session took."""
    path = get_held_pointer_path(session)
    try:
        pointer = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(pointer, dict) or pointer.get("start") != session["start"]:
        return None
    work = Path(pointer.get("work") or "")
    if not (work / "state.json").is_file() or work.parent.name == ARCHIVE_FOLDER:
        return None
    try:
        state = load_state(work)
    except ReviewError:
        return None
    return work if is_held_by(state, session) else None


def is_recorded_by_earlier_skill(state):
    """Returns whether the earlier hey-review-my-work, which read other work only, recorded the review: its files
    have no lens."""
    return any("lens" not in entry for entry in state.get("files") or [])


def load_review(work):
    """Returns review.json as a dict, None when missing, or the parse error message."""
    review_path = work / "review.json"
    if not review_path.is_file():
        return None
    try:
        return json.loads(review_path.read_text(encoding="utf-8"))
    except ValueError as error:
        return f"review.json is not valid JSON: {error}"


def list_keyed_areas(review):
    """Returns the area-keyed objects of review.json: sections, areasSkipped, labels.sections, each group's judged."""
    labels = review.get("labels") if isinstance(review.get("labels"), dict) else {}
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    keyed = [review.get("sections"), review.get("areasSkipped"), labels.get("sections")]
    keyed += [group.get("judged") for group in groups if isinstance(group, dict)]
    return [container for container in keyed if isinstance(container, dict)]


def list_area_ids(review):
    """Returns every area id review.json uses, as a key or in "areas", repeats kept."""
    ids = [area for container in list_keyed_areas(review) for area in container]
    if isinstance(review.get("areas"), list):
        ids += [area for area in review["areas"] if isinstance(area, str)]
    return ids


def list_findings(review):
    sections = review.get("sections") if isinstance(review.get("sections"), dict) else {}
    findings = []
    for content in sections.values():
        listed = content.get("findings") if isinstance(content, dict) else None
        if isinstance(listed, list):
            findings += [finding for finding in listed if isinstance(finding, dict)]
    return findings


def has_legacy_ids(review):
    """Returns whether review.json holds an area id or finding letter of the nine areas before the code areas."""
    if not isinstance(review, dict):
        return False
    if any(area in LEGACY_AREAS for area in list_area_ids(review)):
        return True
    return any(isinstance(finding.get("id"), str) and LEGACY_FINDING_ID.match(finding["id"])
               for finding in list_findings(review))


def rename_legacy_areas(review):
    """Renames old area ids in place, keeping key order; returns the old ids that were used."""
    used = set(list_area_ids(review))
    for container in list_keyed_areas(review):
        renamed = {LEGACY_AREAS.get(area, area): value for area, value in container.items()}
        container.clear()
        container.update(renamed)
    if isinstance(review.get("areas"), list):
        review["areas"] = [LEGACY_AREAS.get(area, area) for area in review["areas"]]
    return [old for old in LEGACY_AREAS if old in used]


def rename_legacy_findings(review):
    """Gives findings with an old letter the new letter, with their patch paths; returns {old id: new id}."""
    renamed = {}
    for finding in list_findings(review):
        old_id = finding.get("id")
        match = LEGACY_FINDING_ID.match(old_id) if isinstance(old_id, str) else None
        if not match:
            continue
        new_id = LEGACY_LETTERS[match.group(1)] + match.group(2)
        renamed[old_id] = new_id
        finding["id"] = new_id
        for solution in finding.get("solutions") or []:
            if isinstance(solution, dict) and solution.get("patch") == f"fixes/{old_id}.patch":
                solution["patch"] = f"fixes/{new_id}.patch"
    return renamed


def skip_added_areas(review):
    """Records the areas the nine-area list lacked as skipped, in areasSkipped and sections; returns their ids."""
    known = {LEGACY_AREAS.get(area, area) for area in LEGACY_AREA_IDS}
    skipped = review.setdefault("areasSkipped", {})
    sections = review.get("sections")
    if not isinstance(skipped, dict):
        return []
    added = [area["id"] for area in list_lens_areas("code") if area["id"] not in known and area["id"] not in skipped]
    for area in added:
        skipped[area] = ADDED_AREA_REASON
        if isinstance(sections, dict):
            sections[area] = {"applies": False, "reason": ADDED_AREA_REASON}
    return added


def upgrade_review(work):
    """Rewrites a review.json recorded with the nine old areas to the ids of the code areas and prints each
    change.

    Renames area ids and finding letters, the matching fixes/*.patch files and applied ids in state.json, records
    the added areas as skipped and sets "upgradedTriage". A review without old ids is left untouched.
    """
    review = load_review(work)
    if not has_legacy_ids(review):
        return
    with lock_state(work):
        sections = review.get("sections") if isinstance(review.get("sections"), dict) else {}
        old_integration = sections.get("integration") if isinstance(sections.get("integration"), dict) else {}
        integration_ids = [finding.get("id") for finding in old_integration.get("findings") or []
                           if isinstance(finding, dict) and isinstance(finding.get("id"), str)]
        changes = [f"area {old} is now {LEGACY_AREAS[old]}" for old in rename_legacy_areas(review)]
        renamed_ids = rename_legacy_findings(review)
        changes += [f"finding {old} is now {new}" for old, new in renamed_ids.items()]
        for old, new in renamed_ids.items():
            patch = work / "fixes" / f"{old}.patch"
            if patch.is_file():
                os.replace(patch, patch.with_name(f"{new}.patch"))
                changes.append(f"fixes/{old}.patch is now fixes/{new}.patch")
        added = skip_added_areas(review)
        if added:
            changes.append(f"{', '.join(added)} skipped: {ADDED_AREA_REASON}")
        if integration_ids:
            moved = " ".join(renamed_ids.get(finding_id, finding_id) for finding_id in integration_ids)
            changes.append(f"conventions holds the old integration findings {moved}; "
                           "refile reuse or breaking-change findings by hand")
        state = load_state(work)
        applied = [renamed_ids.get(finding_id, finding_id) for finding_id in state["applied"]]
        if applied != state["applied"]:
            state["applied"] = applied
            save_state(work, state)
        review["upgradedTriage"] = True
        # review.json is written last: a command stopped before this line leaves old ids, and the next status
        # finishes the upgrade.
        write_json_file(work / "review.json", review)
    for change in changes:
        print(f"upgrade: {change}")


def summarize_findings(review):
    if review is None:
        return "none recorded"
    if isinstance(review, str):
        return review
    statuses, severities = {}, {}
    total = 0
    for section in (review.get("sections") or {}).values():
        for finding in section.get("findings") or []:
            total += 1
            status = finding.get("status", "open")
            statuses[status] = statuses.get(status, 0) + 1
            severity = finding.get("severity", "?")
            severities[severity] = severities.get(severity, 0) + 1
    by_status = ", ".join(f"{name} {count}" for name, count in sorted(statuses.items()))
    by_severity = ", ".join(f"{name} {count}" for name, count in sorted(severities.items()))
    return f"{total} ({by_status}; {by_severity})" if total else "0"


def print_triage_record(review):
    """Prints the triage fields a resumed session rebuilds its context from; prints nothing for a missing field."""
    if not isinstance(review, dict):
        return
    task = review.get("task")
    if task:
        source = review.get("taskSource")
        print(f"task: {task}" + (f" (source: {source})" if source else ""))
    profile = review.get("profile")
    if isinstance(profile, dict) and profile:
        parts = []
        for name, value in profile.items():
            shown = ", ".join(map(str, value)) if isinstance(value, list) else value
            parts.append(f"{name} {shown}")
        print(f"profile: {'; '.join(parts)}")
    for key in ("fields", "areas"):
        if isinstance(review.get(key), list) and review[key]:
            print(f"{key}: {', '.join(map(str, review[key]))}")
    criteria_files = review.get("criteriaFiles")
    if isinstance(criteria_files, dict) and criteria_files:
        print("criteria files: " + ", ".join(f"{field} {path}" for field, path in criteria_files.items()))
    skipped = review.get("areasSkipped")
    if isinstance(skipped, dict) and skipped:
        print("areas skipped:")
        for area, reason in skipped.items():
            print(f"  {area}: {reason}")


def list_problem_paths(problems, label, paths):
    if paths:
        problems.append(f"{label} ({len(paths)}):\n  " + "\n  ".join(paths))


def is_complete_class_rule(rule):
    """Returns whether a class move or a saved class rule has a glob, a reason and a class a move may give."""
    return bool(isinstance(rule, dict) and isinstance(rule.get("glob"), str) and rule["glob"].strip()
                and rule.get("class") in MOVABLE_CLASSES and str(rule.get("reason") or "").strip())


def read_class_moves(review, paths):
    """Returns ([(compiled glob, class, glob)] of the triage's "classMoves" in their order, problems of the moves).
    A move is {"glob": "<git wildmatch pattern>", "class": "<class>", "reason": "...", "save": true or false};
    paths are the files under review, which each glob must match at least one of."""
    moves = review.get("classMoves", [])
    if not isinstance(moves, list):
        return [], [CLASS_MOVES_SHAPE]
    applied, incomplete, unmatched = [], [], []
    for index, move in enumerate(moves):
        if not is_complete_class_rule(move):
            glob = move.get("glob") if isinstance(move, dict) else None
            incomplete.append(glob if isinstance(glob, str) and glob.strip() else f"classMoves[{index}]")
            continue
        pattern = compile_glob(move["glob"])
        if not any(pattern.fullmatch(path) for path in paths):
            unmatched.append(move["glob"])
        applied.append((pattern, move["class"], move["glob"]))
    problems = []
    list_problem_paths(problems, f'class moves without "glob", a "reason" and a "class" of '
                                 f'{", ".join(MOVABLE_CLASSES)}', incomplete)
    list_problem_paths(problems, "class moves whose glob matches no file under review", unmatched)
    return applied, problems


def read_saved_class_rules(rules_path):
    """Returns the rules of a project's saved class rules file, [] when there is none. A file that is not valid
    JSON, not {"rules": [...]}, or holds an incomplete rule stops the command with the file and the rule named."""
    if not rules_path.is_file():
        return []
    try:
        saved = json.loads(rules_path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ReviewError(f"{rules_path} is not valid JSON: {error}")
    rules = saved.get("rules") if isinstance(saved, dict) else None
    if not isinstance(rules, list):
        raise ReviewError(f'{rules_path}: needs {{"rules": [{{"glob": "<pattern>", "class": "<class>", '
                          f'"reason": "...", "approved": "<date>"}}]}}')
    for index, rule in enumerate(rules):
        if not is_complete_class_rule(rule):
            raise ReviewError(f'{rules_path}: rules[{index}] needs a "glob", a "reason" and a "class" of '
                              f'{", ".join(MOVABLE_CLASSES)}')
    return rules


def save_class_rules(state, review):
    """Writes the triage's class moves marked "save" to the project's saved class rules, approved today, and prints
    how many it saved. A move replaces the saved rule with the same glob and goes last, so the rule approved latest
    wins where globs overlap."""
    moves = review.get("classMoves")
    to_save = [move for move in moves if move.get("save") is True] if isinstance(moves, list) else []
    if not to_save:
        return
    root = Path(state["root"])
    criteria_root = get_criteria_root(root, state["root_kind"])
    rules_path = criteria_root / CLASS_RULES_FILE
    rules = read_saved_class_rules(rules_path)
    approved = datetime.date.today().isoformat()
    for move in to_save:
        rules = [rule for rule in rules if rule["glob"] != move["glob"]]
        rules.append({"glob": move["glob"], "class": move["class"], "reason": move["reason"], "approved": approved})
    rules_path.parent.mkdir(parents=True, exist_ok=True)
    write_json_file(rules_path, {"rules": rules})
    shown = CLASS_RULES_FILE if criteria_root == root else str(rules_path)
    print(f"saved {len(to_save)} class {'rule' if len(to_save) == 1 else 'rules'} to {shown}")


def read_file_classes(files, review):
    """Returns ({path: (class, lens)} of every file under review after the triage's "classMoves", the later move
    winning, problems of the moves). The lens follows from the class, so a move to a never-read class leaves the
    file unread."""
    paths = [entry["path"] for entry in files]
    moves, problems = read_class_moves(review, paths)
    classes = {}
    for entry in files:
        file_class = entry.get("class")
        for pattern, moved_class, _glob in moves:
            if pattern.fullmatch(entry["path"]):
                file_class = moved_class
        classes[entry["path"]] = (file_class, get_file_lens(file_class))
    return classes, problems


def read_file_lenses(files, review):
    """Returns ({path: lens} of the files with a lens after the triage's "classMoves", problems of the moves)."""
    classes, problems = read_file_classes(files, review)
    return {path: lens for path, (_class, lens) in classes.items() if lens}, problems


def find_unconfirmed_guesses(files, review):
    """Returns the problem that lists the class guesses of init no "classMoves" glob covers, one line per class,
    evidence and rule, else None: the triage confirms or corrects every guessed file."""
    moves, _problems = read_class_moves(review, [entry["path"] for entry in files])
    unconfirmed = sorted({
        f"{entry['classRule']} ({entry['class']}, {entry['classEvidence']})"
        for entry in files
        if entry.get("classStep") == "guess"
        and not any(pattern.fullmatch(entry["path"]) for pattern, _class, _glob in moves)
    })
    problems = []
    list_problem_paths(problems, 'class guesses that no "classMoves" glob confirms or corrects; add a move per '
                                 'pattern, with the guessed class to confirm it', unconfirmed)
    return problems[0] if problems else None


def get_coverage(files, review):
    """Returns how many files of each lens the triage groups read, the excluded files and the triage problems:
    every file with a lens, after the class moves, must be in a group or excluded with a reason."""
    review = review if isinstance(review, dict) else {}
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    excluded = review.get("excluded") if isinstance(review.get("excluded"), dict) else {}
    grouped = {path for group in groups for path in list_group_files(group)}
    lenses, move_problems = read_file_lenses(files, review)

    problems = ["no reading groups recorded in review.json"] if lenses and not groups else []
    for lens, name in LENS_NAMES.items():
        list_problem_paths(problems, f"{name} files in no group and not excluded", [
            path for path, file_lens in lenses.items()
            if file_lens == lens and path not in grouped and path not in excluded
        ])
    list_problem_paths(problems, "excluded without a reason",
                       sorted(path for path, reason in excluded.items() if not str(reason or "").strip()))
    list_problem_paths(problems, "both in a group and excluded", sorted(grouped & set(excluded)))
    list_problem_paths(problems, "paths in groups or excluded that are not under review",
                       sorted((grouped | set(excluded)) - {entry["path"] for entry in files}))
    counts = {}
    for path, lens in lenses.items():
        count = counts.setdefault(lens, {"read": 0, "total": 0})
        count["read"] += path in grouped
        count["total"] += 1
    return {
        "read": sum(count["read"] for count in counts.values()),
        "total": len(lenses),
        "lenses": {lens: counts[lens] for lens in LENS_NAMES if lens in counts},
        "excluded": {path: excluded[path] for path in sorted(excluded)},
        "problems": problems + move_problems,
    }


def format_coverage(coverage):
    """Returns "read 3 of 5 files: code 2 of 3, other work 1 of 2; excluded: 2"; a lens without files is left out."""
    by_lens = ", ".join(f"{LENS_NAMES[lens]} {count['read']} of {count['total']}"
                        for lens, count in coverage["lenses"].items())
    return (f"read {coverage['read']} of {coverage['total']} files" + (f": {by_lens}" if by_lens else "")
            + f"; excluded: {len(coverage['excluded'])}")


def list_judging_areas(review):
    """Returns the recorded areas that judge each group's files: areas minus skipped ones and the test pass."""
    areas = review.get("areas") if isinstance(review.get("areas"), list) else []
    skipped = review.get("areasSkipped") if isinstance(review.get("areasSkipped"), dict) else {}
    return [area for area in areas if area not in skipped and area not in PASS_AREAS]


def list_group_files(group):
    files = group.get("files") if isinstance(group, dict) else None
    return [path for path in files if isinstance(path, str)] if isinstance(files, list) else []


def list_read_lenses(files, review):
    """Returns the set of lenses the review reads: those of the grouped files after the triage's class moves, or of
    every file with a lens while no group is recorded; an excluded file adds no lens."""
    lenses = read_file_lenses(files, review)[0]
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    grouped = {path for group in groups for path in list_group_files(group)}
    return {lens for path, lens in lenses.items() if lens and (not grouped or path in grouped)}


def list_judged_files(group, area):
    judged = group.get("judged") if isinstance(group, dict) else None
    listed = judged.get(area) if isinstance(judged, dict) else None
    return {path for path in listed if isinstance(path, str)} if isinstance(listed, list) else set()


def list_lens_areas(lens):
    """Returns the registry areas, in report order, that judge every file of the lens ("code" or "work")."""
    return [area for area in AREAS if lens in area["lenses"]]


def is_judged_by(area, lens):
    """Returns whether the area must judge a file of this lens: a registry area its own lenses, a field area the
    work lens; an unknown area every file, and a file without a lens is judged by none."""
    if lens is None:
        return False
    if area in AREA_BY_ID:
        return lens in AREA_BY_ID[area]["lenses"]
    if area.startswith(FIELD_AREA_PREFIX):
        return lens == "work"
    return True


def find_unjudged_files(group, areas, lenses):
    """Returns {area: [paths]} of the group's files that the area's "judged" list of the group leaves out, counting
    only the files whose lens the area judges. lenses: {path: lens} after the triage's class moves."""
    unjudged = {}
    for area in areas:
        judged = list_judged_files(group, area)
        missing = [path for path in list_group_files(group)
                   if is_judged_by(area, lenses.get(path)) and path not in judged]
        if missing:
            unjudged[area] = missing
    return unjudged


def get_area_coverage(files, review):
    """Returns (area, files judged, files to judge) per judging area, over the distinct files of all groups whose
    lens the area judges, and for a cross area also the files of the other lens it judged through its trigger.
    files: the state's file entries; None, when no state was given, counts every grouped file for every area."""
    groups = review.get("groups") if isinstance(review.get("groups"), list) else []
    lenses = read_file_lenses(files, review)[0] if files is not None else None
    grouped = {path for group in groups for path in list_group_files(group)}
    coverage = []
    for area in list_judging_areas(review):
        to_judge = grouped
        if lenses is not None:
            to_judge = {path for path in grouped if is_judged_by(area, lenses.get(path))}
            if area in AREA_BY_ID and AREA_BY_ID[area]["cross"]:
                to_judge |= grouped & {path for group in groups for path in list_judged_files(group, area)}
        judged = set()
        for group in groups:
            judged |= to_judge & list_judged_files(group, area)
        coverage.append((area, len(judged), len(to_judge)))
    return coverage


def format_area_coverage(area_coverage):
    return "files judged: " + ", ".join(f"{area} {count} of {total}" for area, count, total in area_coverage)


def list_done_group_sessions(state, done):
    """Returns ({group number: session number} for the done groups, the session ids in that numbering): sessions are
    numbered in the order their first group was marked, and groups marked outside a session, or without a group
    record, share one."""
    records = state.get("groups") or {}
    marking_order = list(records)
    marked = [number for number in done if f"group-{number}" in records]
    marked.sort(key=lambda number: marking_order.index(f"group-{number}"))
    marked += [number for number in done if number not in marked]
    session_ids = []
    sessions = {}
    for number in marked:
        session_id = (records.get(f"group-{number}") or {}).get("session")
        if session_id not in session_ids:
            session_ids.append(session_id)
        sessions[number] = session_ids.index(session_id) + 1
    return sessions, session_ids


def get_session_number(session_ids):
    """Returns this session's number in the numbering of list_done_group_sessions: a session that has marked no group
    comes after those that have."""
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return session_ids.index(session_id) + 1 if session_id in session_ids else len(session_ids) + 1


def read_planning_context(state):
    """Returns the context size the next group starts from: the session's context now, else its latest recorded
    point, else the median context at a review session's start."""
    context = read_session_context_tokens()
    if context is not None:
        return context
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    points = [point["context"] for point in state.get("contexts", [])
              if session_id and point["session"] == session_id and point["context"] is not None]
    return points[-1] if points else REVIEW_SESSION_START_TOKENS


def plan_sessions(state, review, groups, budget):
    """Places the reading groups in sessions with the stop rule's model: done groups keep the session they were
    marked in; the open groups follow in this session from its context now, and a group whose expected growth
    would pass the budget moves to a new session that starts at the median start context, unless the session it
    would leave holds no more than that. Returns (number, name, reading tokens, session) per group."""
    file_tokens = {entry["path"]: entry.get("tokens") for entry in state["files"]}
    done = [number for number in range(1, len(groups) + 1) if f"group-{number}" in state["steps"]]
    done_sessions, session_ids = list_done_group_sessions(state, done)
    session = get_session_number(session_ids)
    context = read_planning_context(state)
    position = get_next_group_position(state)
    planned = []
    for number, group in enumerate(groups, 1):
        tokens = sum(file_tokens.get(path) or 0 for path in group.get("files") or [])
        if number in done_sessions:
            planned.append((number, group.get("name", ""), tokens, done_sessions[number]))
            continue
        code_tokens, work_tokens = count_lens_tokens(state, review, list_group_files(group))
        growth, _label = estimate_group_growth(code_tokens, work_tokens, position)
        if context + growth > budget and context > REVIEW_SESSION_START_TOKENS:
            session, context, position = session + 1, REVIEW_SESSION_START_TOKENS, 1
            growth, _label = estimate_group_growth(code_tokens, work_tokens, position)
        planned.append((number, group.get("name", ""), tokens, session))
        context += growth
        position += 1
    return planned


def read_context_budget():
    """Returns the context size in tokens a review session stops before; raises ReviewError on a bad setting."""
    value = os.environ.get(CONTEXT_BUDGET_SETTING, str(DEFAULT_CONTEXT_BUDGET_TOKENS)).strip()
    if not value.isdigit() or int(value) == 0:
        raise ReviewError(f"{CONTEXT_BUDGET_SETTING} must be a positive whole number of tokens, not {value!r}")
    return int(value)


def estimate_group_context(code_tokens):
    """Returns the context growth in tokens expected from reviewing a group with this much code."""
    return round(GROUP_CONTEXT_BASE_TOKENS + GROUP_CONTEXT_TOKENS_PER_CODE_TOKEN * code_tokens)


def estimate_group_growth(code_tokens, work_tokens, position=1):
    """Returns (growth in tokens, model label) expected from reviewing one group with these reading sizes at this
    place in its session (1 for the first group after a session start). A group with code uses the code model over
    all its tokens: the work model is a flat median that cannot size the larger part. A group of other work only
    uses the work model's median for its place, and at least its reading size, which the median ignores."""
    if code_tokens:
        return estimate_group_context(code_tokens + work_tokens), CODE_MODEL_LABEL
    median = WORK_GROUP_GROWTH_TOKENS["first" if position <= 1 else "later"]
    return max(median, work_tokens), f"provisional, from {WORK_MODEL_RUNS} runs"


def find_session_transcript(session_id):
    """Returns the transcript of the Claude Code session with this id, or None without an id or a transcript."""
    if not session_id:
        return None
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    claude_dir = Path(configured) if configured else Path.home() / ".claude"
    matches = sorted((claude_dir / "projects").glob(f"*/{glob.escape(session_id)}.jsonl"))
    return matches[0] if matches else None


def read_session_context_tokens():
    """Returns the session's current context size in tokens, or None without a transcript or a usage entry."""
    transcript_path = find_session_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID"))
    if transcript_path is None:
        return None
    with open(transcript_path, "rb") as transcript:
        transcript.seek(0, os.SEEK_END)
        transcript.seek(max(0, transcript.tell() - TRANSCRIPT_TAIL_BYTES))
        lines = transcript.read().decode("utf-8", errors="ignore").splitlines()
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        usage = (entry.get("message") or {}).get("usage")
        if usage:
            return (usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                    + usage.get("cache_creation_input_tokens", 0))
    return None


def count_lens_tokens(state, review, paths):
    """Returns (code tokens, other-work tokens) of these files, each counted by its lens after the triage's class
    moves; a file without a lens counts in neither."""
    lenses, _ = read_file_lenses(state["files"], review)
    file_tokens = {entry["path"]: entry.get("tokens") or 0 for entry in state["files"]}
    sizes = {"code": 0, "work": 0}
    for path in paths:
        if path in lenses:
            sizes[lenses[path]] += file_tokens.get(path, 0)
    return sizes["code"], sizes["work"]


def get_next_group_position(state):
    """Returns the place the next group takes in this session: 1 + the groups marked in it, 1 outside a session."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        return 1
    points = state.get("contexts", [])
    return 1 + sum(1 for point in points if point["session"] == session and GROUP_STEP.match(point["step"]))


def print_next_group_fit(code_tokens, work_tokens, position, budget):
    growth, label = estimate_group_growth(code_tokens, work_tokens, position)
    context = read_session_context_tokens()
    if context is None:
        print(f"next group expected context growth: ~{format_tokens(growth)} tokens ({label}); "
              "context now: unknown")
        return
    verdict = "fits" if context + growth <= budget else "stop before it"
    print(f"next group expected context growth: ~{format_tokens(growth)} tokens ({label}); context now: "
          f"~{format_tokens(context)}; together ~{format_tokens(context + growth)} of ~{format_tokens(budget)}: "
          f"{verdict}")


def print_session_plan(state, review):
    groups = review.get("groups") if isinstance(review, dict) and isinstance(review.get("groups"), list) else None
    if not groups:
        return
    budget = read_context_budget()
    planned = plan_sessions(state, review, groups, budget)
    sessions = max(entry[3] for entry in planned)
    done = [number for number, *_rest in planned if f"group-{number}" in state["steps"]]
    print(f"groups: {len(done)} of {len(planned)} done; sessions planned: {sessions}")
    print(f"context budget per session: ~{format_tokens(budget)} tokens ({CONTEXT_BUDGET_SETTING})")
    print(format_coverage(get_coverage(state["files"], review)))
    area_coverage = get_area_coverage(state["files"], review)
    if area_coverage:
        print(format_area_coverage(area_coverage))
    for number, name, tokens, session in planned:
        mark = " done" if number in done else ""
        print(f"  group-{number} ~{format_tokens(tokens)} session {session}{mark}  {name}")
    pending = [entry for entry in planned if entry[0] not in done]
    if pending:
        number, name, _tokens, session = pending[0]
        print(f"next: group-{number} {name} (session {session} of {sessions})")
        code_tokens, work_tokens = count_lens_tokens(state, review, list_group_files(read_group(review, number)))
        print_next_group_fit(code_tokens, work_tokens, get_next_group_position(state), budget)


def run_now(arguments):
    """Records the step this session works on and what it does there."""
    work = find_work(arguments)
    state = load_state(work)
    step = arguments.step
    if step in state["steps"]:
        raise ReviewError(f"{step} is already marked as finished")
    group_step = GROUP_STEP.match(step)
    if arguments.activity and not group_step:
        raise ReviewError(f"only a group has an activity; run now {step}")
    require_earlier_steps(work, state, step)
    if group_step:
        read_group(load_triage(work, f"now {step}"), int(group_step.group(1)))
    now = {"step": step, "activity": arguments.activity}
    earlier = state.get("now") or {}
    if now != {name: earlier.get(name) for name in now}:
        moment = datetime.datetime.now()
        step_time = change_step(state, step, moment)
        state["now"] = {**now, "time": moment.isoformat(timespec="seconds"), "step_time": step_time}
        save_state(work, state)
    print(format_now(state))


def change_step(state, step, moment):
    """Records how long the session worked on the step it leaves; returns the time from which the total time of `step`
    counts, which leaves out the time spent on other steps since then."""
    earlier = state.get("now")
    if earlier and earlier["step"] == step:
        return get_step_time(earlier)
    step_seconds = state.setdefault("step_seconds", {})
    if earlier:
        started = datetime.datetime.fromisoformat(get_step_time(earlier))
        step_seconds[earlier["step"]] = int((moment - started).total_seconds())
    start = moment - datetime.timedelta(seconds=step_seconds.get(step, 0))
    return start.isoformat(timespec="seconds")


def get_step_time(now):
    """Returns the time from which the total time of the recorded step counts; a record without it gives the start of
    the activity."""
    return now.get("step_time", now["time"])


def format_now(state):
    now = state.get("now")
    if not now:
        return "now: not recorded"
    activity = f" {now['activity']}" if now["activity"] else ""
    return f"now: {now['step']}{activity}, since {now['time']}"


def run_progress(arguments):
    """Prints where the review of this Claude Code session stands as JSON, for the plugin: null without an open
    review whose triage is marked. Writes nothing, unlike status, so it can run at any time."""
    session = get_session_process()
    if arguments.work:
        work = find_work(arguments, allows_earlier_skill=True)
    else:
        work = read_held_pointer(session) if session else None
    print(json.dumps(describe_progress(work) if work else None))


def describe_progress(work):
    """Returns the review's steps in order with their states (done, begun, now, ahead), or None before the triage is
    marked. "begun" is an open group ahead of the one the session works on. "sessionsAhead" of an open group is the
    forecast distance to its session: 0 for this one."""
    state, review = load_state(work), load_review(work)
    groups = review.get("groups") if isinstance(review, dict) else None
    if is_recorded_by_earlier_skill(state) or "triage" not in state["steps"] or not isinstance(groups, list) or not groups:
        return None
    planned = plan_sessions(state, review, groups, read_context_budget())
    done_groups = [number for number, *_rest in planned if f"group-{number}" in state["steps"]]
    session = get_session_number(list_done_group_sessions(state, done_groups)[1])
    records = state.get("groups") or {}
    steps = [{"id": name} for name in STEPS_BEFORE_GROUPS]
    for number, name, _tokens, group_session in planned:
        step = {"id": f"group-{number}", "number": number, "name": name}
        if number in done_groups:
            step["candidates"] = (records.get(step["id"]) or {}).get("candidates")
        else:
            step["sessionsAhead"] = group_session - session
        steps.append(step)
    steps += [{"id": name} for name in STEPS_AFTER_GROUPS if name != "tests" or has_test_pass(review)]
    set_step_states(steps, state)
    session_ids = {point["session"] for point in state.get("contexts", []) if point["session"]}
    sections = count_findings_per_section(review)
    return {
        "work": str(work),
        "root": Path(state["root"]).name,
        "hasSeveralSessions": len(session_ids) > 1 or max(entry[3] for entry in planned) > 1,
        "groupsDone": len(done_groups),
        "groups": len(planned),
        "findings": sum(section["count"] for section in sections),
        "findingsPerSection": sections,
        "steps": steps,
    }


def count_findings_per_section(review):
    """Returns the report sections that have findings with their titles and counts, largest first; sections with the
    same count stay in report order."""
    titles = {area["id"]: area["title"] for area in AREAS}
    titles.update({get_field_area_id(field): field for field in review.get("fields") or []})
    order = list(titles)
    counts = [(section_id, len(section.get("findings") or []))
              for section_id, section in (review.get("sections") or {}).items()]
    counts.sort(key=lambda entry: (-entry[1], order.index(entry[0]) if entry[0] in titles else len(order)))
    return [{"name": titles.get(section_id, section_id), "count": count} for section_id, count in counts if count]


def set_step_states(steps, state):
    """Gives each step its state; the current one, the recorded one or else the first open one, also gets what the
    session does there, since when, and since when it works on the step."""
    now = state.get("now") or {}
    open_ids = [step["id"] for step in steps if step["id"] not in state["steps"]]
    current = now["step"] if now.get("step") in open_ids else next(iter(open_ids), None)
    is_before_current = True
    for step in steps:
        if step["id"] == current:
            is_before_current = False
            step["state"] = "now"
            if now.get("step") == current:
                step["activity"] = now["activity"]
                step["since"] = datetime.datetime.fromisoformat(now["time"]).timestamp()
                step["stepSince"] = datetime.datetime.fromisoformat(get_step_time(now)).timestamp()
        elif step["id"] in state["steps"]:
            step["state"] = "done"
        else:
            step["state"] = "begun" if is_before_current else "ahead"


def count_open_findings(review):
    if not isinstance(review, dict):
        return 0
    return sum(
        finding.get("status", "open") == "open"
        for section in (review.get("sections") or {}).values()
        for finding in section.get("findings") or []
    )


def get_review_state(state, review):
    if "report" not in state["steps"]:
        return "in-progress"
    return "findings-open" if count_open_findings(review) else "fixed"


def run_status(arguments):
    try:
        work = find_work(arguments, allows_earlier_skill=True)
    except NoWorkFolderError:
        print("state: none")
        print_held_reviews()
        return
    if is_recorded_by_earlier_skill(load_state(work)):
        print("state: outdated")
        print(f"work dir: {work}")
        print(f"review: {EARLIER_SKILL_NOTE}")
        return
    upgrade_review(work)
    record_session_start(work)
    state = load_state(work)
    review = load_review(work)
    print(f"state: {get_review_state(state, review)}")
    print(f"work dir: {work}")
    if Path(state["root"]) != locate_root()[0]:
        print(f"reviewed folder: {state['root']} (not the current folder)")
    print_held_reviews()
    base_text = f"{state['base_ref']} ({state['base'][:7]})" if state["base"] else "none"
    print(f"mode: {state['mode']}; base: {base_text}; created: {state['created']}")
    if state["mode"] == "mr":
        print("code since init: not compared (merge request; run init --mr again after new pushes)")
    elif state["tree_key"]:
        same = get_tree_key(state) == state["tree_key"]
        print(f"code since init: {'unchanged' if same else 'changed'}")
    print(f"steps done: {', '.join(state['steps']) or 'none'}")
    if state.get("now"):
        print(format_now(state))
    print(format_auto(read_auto(state)))
    earlier = state.get("earlier")
    if earlier:
        answer = review.get("earlier") if isinstance(review, dict) else None
        print(format_earlier(earlier, len(state["files"])) + (f"; answer: {answer}" if answer else ""))
    print_triage_record(review)
    print(f"findings: {summarize_findings(review)}")
    print_session_plan(state, review)
    patches = list_patch_ids(work)
    print(f"patches: {', '.join(patches) or 'none'}; applied: {', '.join(state['applied']) or 'none'}")
    artifact = state["artifact"]
    print(f"artifact: {artifact['slug']} version {artifact['version']}" if artifact else "artifact: none")
    worktree = state["worktree"]
    if worktree:
        print(f"worktree: {describe_worktree(state, worktree['path'], worktree['baseline'])}")
    else:
        print("worktree: none")
    base_worktree = state.get("worktree_base")
    if base_worktree:
        print(f"base worktree: {describe_worktree(state, base_worktree['path'], base_worktree['commit'])}")
    record_path = work / MUTATION_RECORD
    if record_path.is_file():
        with contextlib.suppress(ValueError, KeyError, TypeError):
            print(f"unfinished mutation: {json.loads(record_path.read_text(encoding='utf-8'))['path']}")


def record_session_start(work):
    """Records the context size at the first status of a Claude Code session: its first group's growth is measured
    from there. Does nothing outside a session or when the session has a point already."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        return
    with lock_state(work):
        state = load_state(work)
        if any(point["session"] == session for point in state.get("contexts", [])):
            return
        record_context_point(state, "status", read_session_context_tokens())
        save_state(work, state)


def describe_worktree(state, path, commit):
    """Returns the worktree path, followed by its condition when it cannot be used."""
    condition = check_worktree(Path(state["root"]), path, commit)
    return path if condition == "ok" else f"{path} ({condition})"


def run_tree_key(arguments):
    root, root_kind = locate_root()
    if root_kind != "git":
        raise ReviewError("tree keys need a git repository")
    print(get_working_tree_key(root))


def find_area_problems(review, lenses):
    """Returns the problems of the triage record's "areas", "areasSkipped" and "profile" for a review that reads
    these lenses: areas missing, empty, naming an area that is neither in the registry nor a field area, or leaving
    out a required area of a lens; a required area skipped; no profile while code is read. These are the checks
    the report makes, so a triage they pass is not refused at the report."""
    areas = review.get("areas")
    if not isinstance(areas, list) or not areas:
        return ["\"areas\": the ids of the areas that judge every group"]
    unknown = [str(area) for area in areas
               if not isinstance(area, str) or area not in AREA_BY_ID and not area.startswith(FIELD_AREA_PREFIX)]
    if unknown:
        return [f"\"areas\": unknown {', '.join(unknown)}; known: {', '.join(AREA_BY_ID)}, {FIELD_AREA_PREFIX}<name>"]
    problems = []
    missing = [area["id"] for area in AREAS
               if not area["optional"] and set(area["lenses"]) & lenses and area["id"] not in areas]
    if missing:
        problems.append(f"\"areas\": missing {', '.join(missing)}; each judges every group")
    skipped = review.get("areasSkipped")
    required = [area for area in skipped or {} if area in AREA_BY_ID and not AREA_BY_ID[area]["optional"]]
    if required:
        optional = ", ".join(area["id"] for area in AREAS if area["optional"])
        problems.append(f"\"areasSkipped\": {', '.join(required)} may not be skipped; only {optional} and field "
                        "areas may")
    if "code" in lenses and review.get("profile") is None and not review.get("upgradedTriage"):
        problems.append("\"profile\": the review profile, since the review reads code")
    return problems


def find_sessions_problems(review, state):
    """Returns the problem of a review of several reading groups that lacks the setup's Sessions answer, or answers
    `auto` while automatic sessions are off."""
    group_count = len(review["groups"]) if isinstance(review.get("groups"), list) else 0
    if group_count < 2:
        return []
    answer = review.get("sessions")
    if answer not in SESSIONS_ANSWERS:
        return [f"\"sessions\": \"manual\" or \"auto\", the answer to the Sessions question for {group_count} "
                "reading groups"]
    if answer == "auto" and not read_auto(state).get("on"):
        return ["\"sessions\": \"auto\" needs automatic sessions on; run auto on before mark triage"]
    return []


def require_triage_record(work, state):
    """Returns review.json as a dict and prints its coverage; raises ReviewError naming every part of the triage
    record that is missing or leaves a file out: task, fields when a file has the work lens, areas, field criteria
    files, the Sessions and Earlier review answers, and a group or exclusion for every file with a lens."""
    review = load_review(work)
    if review is None:
        raise ReviewError("record the triage in review.json before mark triage")
    if isinstance(review, str):
        raise ReviewError(review)
    problems = []
    if not isinstance(review.get("task"), str) or not review["task"].strip():
        problems.append("\"task\": the goal the work is checked against, from the task or the Goal question")
    lenses, _ = read_file_lenses(state["files"], review)
    fields = review.get("fields")
    has_fields = isinstance(fields, list) and all(isinstance(field, str) and field.strip() for field in fields)
    if "work" in lenses.values() and not has_fields:
        problems.append("\"fields\": the list of fields the other work belongs to, such as [\"level design\"]")
    problems += find_area_problems(review, list_read_lenses(state["files"], review))
    problems += find_criteria_problems(get_criteria_root(Path(state["root"]), state["root_kind"]), review)
    problems += find_sessions_problems(review, state)
    if state.get("earlier") and review.get("earlier") not in EARLIER_ANSWERS:
        problems.append("\"earlier\": \"fresh\" or \"recheck\", the answer to the Earlier review question; init "
                        "found an earlier review of this code with open findings")
    coverage = get_coverage(state["files"], review)
    problems += coverage["problems"]
    unconfirmed_guesses = find_unconfirmed_guesses(state["files"], review)
    if unconfirmed_guesses:
        problems.append(unconfirmed_guesses)
    if problems:
        raise ReviewError("the triage record in review.json is not complete:\n" + "\n".join(problems))
    save_class_rules(state, review)
    print(format_coverage(coverage))
    return review


def run_earlier(arguments):
    state = load_state(find_work(arguments))
    earlier = state.get("earlier")
    if not earlier:
        raise ReviewError("init found no earlier review of this code with open findings")
    review = load_review(Path(earlier["path"]))
    if not isinstance(review, dict):
        raise ReviewError(f"no readable review.json in {earlier['path']}")
    print(format_earlier(earlier, len(state["files"])))
    for section in (review.get("sections") or {}).values():
        for finding in section.get("findings") or []:
            if finding.get("status", "open") == "open":
                print(f"  {finding.get('id', '?')}  {finding.get('severity', '?')}  {finding.get('location', '?')}"
                      f"  {finding.get('title', '')}")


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
        header, criteria, problems = check_criteria(path.read_text(encoding="utf-8", errors="replace"))
        line = f"{relative}: {describe_criteria(header, criteria)}"
        if problems:
            count = f"{len(problems)} problem{'s' if len(problems) != 1 else ''}"
            line += f"; {count}, shown by: criteria {relative}"
        print(line)


def load_triage(work, command):
    """Returns review.json as a dict; raises ReviewError when it is missing, invalid or holds no groups."""
    review = load_review(work)
    if isinstance(review, str):
        raise ReviewError(review)
    if not review or not review.get("groups"):
        raise ReviewError(f"record the reading groups in review.json before {command}")
    return review


def read_group(review, number):
    groups = review["groups"] if isinstance(review["groups"], list) else []
    if not 1 <= number <= len(groups) or not isinstance(groups[number - 1], dict):
        raise ReviewError(f"review.json has no group {number}; groups recorded: {len(groups)}")
    return groups[number - 1]


def require_group_judged(work, state, number):
    review = load_triage(work, f"mark group-{number}")
    if not isinstance(review.get("areas"), list) or not review["areas"]:
        raise ReviewError(f"record \"areas\" in review.json before mark group-{number}")
    group = read_group(review, number)
    second_pass = group.get("secondPass")
    if group.get("risk") == "high" and not (isinstance(second_pass, str) and SECOND_PASS.match(second_pass)):
        raise ReviewError(f"group {number} is high-risk; record groups[{number - 1}].secondPass "
                          f"('Ran: ...' or 'Not run: <reason>') before mark group-{number}")
    lenses, _ = read_file_lenses(state["files"], review)
    unjudged = find_unjudged_files(group, list_judging_areas(review), lenses)
    if unjudged:
        problems = []
        for area, paths in unjudged.items():
            list_problem_paths(problems, area, paths)
        raise ReviewError(
            f"group {number} is not judged by every area; list the files each area judged in "
            f"groups[{number - 1}].judged.<area>. Files not judged:\n" + "\n".join(problems)
        )


def has_test_pass(review):
    """Returns True when the tests area applies: recorded in areas, not skipped, and its section not marked as
    not applying."""
    areas = review.get("areas") if isinstance(review.get("areas"), list) else []
    skipped = review.get("areasSkipped") if isinstance(review.get("areasSkipped"), dict) else {}
    sections = review.get("sections") if isinstance(review.get("sections"), dict) else {}
    section = sections.get("tests")
    is_marked_not_applying = isinstance(section, dict) and section.get("applies") is False
    return "tests" in areas and "tests" not in skipped and not is_marked_not_applying


def require_earlier_steps(work, state, step):
    """Raises ReviewError for an unknown step, or naming the steps that must be marked before it: triage, baseline,
    then every reading group in any order, seams, tests when the tests area applies, fixes and report."""
    if GROUP_STEP.match(step):
        needed = list(STEPS_BEFORE_GROUPS)
    elif step in STEPS_BEFORE_GROUPS:
        needed = list(STEPS_BEFORE_GROUPS[:STEPS_BEFORE_GROUPS.index(step)])
    elif step in STEPS_AFTER_GROUPS:
        review = load_triage(work, f"mark {step}")
        group_count = len(review["groups"]) if isinstance(review["groups"], list) else 0
        groups = [f"group-{number}" for number in range(1, group_count + 1)]
        closing = [name for name in STEPS_AFTER_GROUPS[:STEPS_AFTER_GROUPS.index(step)]
                   if name != "tests" or has_test_pass(review)]
        needed = [*STEPS_BEFORE_GROUPS, *groups, *closing]
    else:
        raise ReviewError(f"unknown step {step}; steps: {', '.join(STEPS_BEFORE_GROUPS)}, group-N, "
                          f"{', '.join(STEPS_AFTER_GROUPS)}")
    missing = [name for name in needed if name not in state["steps"]]
    if missing:
        raise ReviewError(f"mark {step} comes after {', '.join(missing)}; finish and mark them first")


def get_skill_version():
    """Returns the start of SKILL.md's SHA-256: the hub file and its installed copy give the same value."""
    return hashlib.sha256((SKILL_FOLDER / "SKILL.md").read_bytes()).hexdigest()[:12]


def record_context_point(state, step, context):
    """Appends the session's context size at a step to state["contexts"]; group records measure growth from it."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    state.setdefault("contexts", []).append({"session": session, "step": step, "context": context})


def count_criteria_tokens(state, review):
    """Returns the size in tokens of the saved criteria files the review's field areas load."""
    root = get_criteria_root(Path(state["root"]), state["root_kind"])
    files = review.get("criteriaFiles") if isinstance(review.get("criteriaFiles"), dict) else {}
    total = 0
    for path in files.values():
        if isinstance(path, str) and (root / path).is_file():
            total += estimate_tokens((root / path).stat().st_size)
    return total


def build_group_record(state, review, number, counts):
    """Returns what the session model fit needs about a reviewed group: its session and place in it, the context
    before and after, the code and other-work tokens it read (also by file class, after the class moves), the
    criteria it loaded, its candidates and proofs, the skill version and the host. The context before is the
    session's latest recorded point (mark triage, an earlier group, or the first status of the session); without a
    session id the session, position and context before are None."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    earlier = [point for point in state.get("contexts", []) if session and point["session"] == session]
    paths = list_group_files(read_group(review, number))
    entries = {entry["path"]: entry for entry in state["files"]}
    classes, _problems = read_file_classes(state["files"], review)
    class_tokens = {}
    for path in paths:
        file_class = classes.get(path, ("unknown", None))[0]
        class_tokens[file_class] = class_tokens.get(file_class, 0) + (entries.get(path, {}).get("tokens") or 0)
    code_tokens, work_tokens = count_lens_tokens(state, review, paths)
    return {
        "session": session,
        "position": get_next_group_position(state) if session else None,
        "context_before": earlier[-1]["context"] if earlier else None,
        "context_after": counts["context"],
        "code_tokens": code_tokens,
        "work_tokens": work_tokens,
        "class_tokens": class_tokens,
        "criteria_tokens": count_criteria_tokens(state, review),
        "candidates": counts["candidates"],
        "proofs": counts["proofs"],
        "skill_version": get_skill_version(),
        "host": os.environ.get("CLAUDE_CODE_ENTRYPOINT"),
    }


def run_mark(arguments):
    work = find_work(arguments)
    state = load_state(work)
    step = arguments.step
    group_step = GROUP_STEP.match(step)
    require_earlier_steps(work, state, step)
    if group_step and (arguments.candidates is None or arguments.proofs is None):
        raise ReviewError(f"mark {step} needs --candidates C --proofs P: the candidates noted in the group and the "
                          "proofs run for them")
    if group_step and arguments.candidates and not (work / CANDIDATES_FILE).is_file():
        raise ReviewError(f"mark {step} counts {arguments.candidates} candidates, but {CANDIDATES_FILE} does not "
                          "exist; write the group's candidates there first, so a later session keeps them")
    context = None
    if step == "triage":
        require_triage_record(work, state)
        record_context_point(state, step, read_session_context_tokens())
    elif step == "fixes":
        require_patches_apart(work)
    elif group_step:
        number = int(group_step.group(1))
        require_group_judged(work, state, number)
        context = read_session_context_tokens()
        # A group marked again keeps the record of its first mark, which measured the group's review.
        if step not in state.get("groups", {}):
            counts = {"context": context, "candidates": arguments.candidates, "proofs": arguments.proofs}
            state.setdefault("groups", {})[step] = build_group_record(state, load_review(work), number, counts)
            record_context_point(state, step, context)
    if step not in state["steps"]:
        state["steps"].append(step)
    if (state.get("now") or {}).get("step") == step:
        del state["now"]
    save_state(work, state)
    print(f"steps done: {', '.join(state['steps'])}")
    if context is not None:
        print(f"context at {step}: ~{format_tokens(context)} tokens")


def read_auto(state):
    return state.get("auto") or {"on": False}


def format_auto(auto):
    if not auto.get("on"):
        return "automatic sessions: off"
    return f"automatic sessions: on, {auto['sessions']} of {auto['max']} in a row"


def run_auto(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if arguments.action == "on":
        if arguments.max < 1:
            raise ReviewError(f"--max must be at least 1, not {arguments.max}")
        state["auto"] = {"on": True, "max": arguments.max, "sessions": 0,
                         "saved_at_handoff": count_saved_work(work, state)}
        save_state(work, state)
    elif arguments.action == "off":
        state["auto"] = {**read_auto(state), "on": False}
        save_state(work, state)
    print(format_auto(read_auto(state)))


SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]+$")


def get_handoff_path(session_id):
    """Returns the handoff marker of a Claude Code session; raises ReviewError for an id that is no file name."""
    if not SESSION_ID_PATTERN.match(session_id or ""):
        raise ReviewError(f"not a Claude Code session id: {session_id!r}")
    return get_cache_folder() / "handoff" / f"{session_id}.json"


def count_saved_work(work, state):
    """Returns how much of each kind of result the review has saved, so that a session that ends inside a long step
    still shows progress."""
    review = load_review(work)
    if not isinstance(review, dict):
        review = {}
    sections = [section for section in (review.get("sections") or {}).values() if isinstance(section, dict)]
    judged = [group.get("judged") or {} for group in review.get("groups") or [] if isinstance(group, dict)]
    return {
        "steps": len(state["steps"]),
        "fixes": len(list((work / "fixes").glob("*.patch"))),
        "findings": sum(len(section.get("findings") or []) for section in sections),
        "judged files": sum(len(paths) for areas in judged for paths in areas.values()),
        "test checks": sum(len(section.get("mutations") or []) for section in sections),
    }


def get_handoff_refusal(work, state):
    """Returns why the review may not go on in an automatic session, or None when it may."""
    auto = read_auto(state)
    if not auto.get("on"):
        return "automatic sessions are off"
    if "report" in state["steps"]:
        return "the review is finished"
    saved_before = auto.get("saved_at_handoff") or {}
    if all(count <= saved_before.get(kind, 0) for kind, count in count_saved_work(work, state).items()):
        return ("no step, fix, finding, judged file or test check saved since the last automatic session started; "
                "auto mode stops without progress")
    if auto["sessions"] >= auto["max"]:
        return f"{auto['max']} automatic sessions in a row; run auto on to go on"
    return None


def run_handoff(arguments):
    if arguments.action == "take":
        take_handoff(arguments)
        return
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session_id:
        raise ReviewError("handoff runs only inside a Claude Code session (no CLAUDE_CODE_SESSION_ID)")
    work = find_work(arguments)
    refusal = get_handoff_refusal(work, load_state(work))
    if refusal:
        raise ReviewError(f"no handoff: {refusal}")
    marker = {"work": str(work), "created": datetime.datetime.now().isoformat(timespec="seconds"), "stop": None}
    path = get_handoff_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    oldest = time.time() - HANDOFF_MARKER_DAYS * 24 * 3600
    for old_marker in path.parent.glob("*.json"):
        with contextlib.suppress(OSError):
            if old_marker.stat().st_mtime < oldest:
                old_marker.unlink()
    write_json_file(path, marker)
    print(f"handoff: set; when this turn ends, the plugin clears the context and runs /{SKILL_NAME} continue")


def is_recent_stop(stop):
    try:
        stopped = datetime.datetime.fromisoformat(stop.get("time")).astimezone()
    except (TypeError, ValueError):
        return False
    return (datetime.datetime.now().astimezone() - stopped).total_seconds() <= RELOAD_AGE_MAX_SECONDS


def take_handoff(arguments):
    """Prints the plugin's verdict on this session's handoff marker: none, go, held or dropped.

    `go` counts the automatic session and marks the marker as taken; `held` keeps it for a later turn end; `dropped`
    removes it and leaves the session waiting for the user. The reason `reload` means that the plugin was loaded, not
    that a turn ended: right after a turn end it counts as an answer and gets `go` also for a taken marker, since the
    plugin version that took it may have been unloaded before it acted. It leaves a held marker as it is.
    """
    if not arguments.session or not arguments.reason:
        raise ReviewError("handoff take needs --session and --reason")
    path = get_handoff_path(arguments.session)
    print(f"handoff: {decide_handoff(path, arguments.reason, arguments.empty_answer)}")


def decide_handoff(path, reason, is_answer_empty):
    """Returns the verdict that take_handoff prints and changes the marker and the session count to match."""
    if not path.is_file():
        return "none"
    marker = read_handoff_marker(path)
    if marker.get("taken"):
        return decide_used_handoff(path, marker, reason)
    if reason == "reload" and marker.get("held") and marker.get("stop") is None:
        return "none"
    refusal = get_marker_refusal(marker, reason, is_answer_empty)
    if refusal is None and marker["stop"].get("background"):
        write_json_file(path, {**marker, "stop": None, "held": True})
        return f"held ({marker['stop']['background']} background run(s) still going)"
    work = Path(marker.get("work") or "")
    if refusal is None and not (work / "state.json").is_file():
        refusal = f"no review work folder {work}"
    if refusal is None:
        with lock_state(work):
            # The other plugin version can take the marker while this one waits for the lock.
            latest_marker = read_handoff_marker(path)
            if latest_marker.get("taken"):
                return decide_used_handoff(path, latest_marker, reason)
            state = load_state(work)
            refusal = get_handoff_refusal(work, state)
            if refusal is None:
                write_json_file(path, {**marker, "taken": True})
                auto = read_auto(state)
                state["auto"] = {**auto, "sessions": auto["sessions"] + 1,
                                 "saved_at_handoff": count_saved_work(work, state)}
                save_state(work, state)
    if refusal:
        path.unlink(missing_ok=True)
        return f"dropped ({refusal})"
    return "go"


def read_handoff_marker(path):
    """Returns a handoff marker, empty when the file is missing or damaged."""
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return marker if isinstance(marker, dict) else {}


def decide_used_handoff(path, marker, reason):
    """Returns the verdict on a marker that is already taken; deletes it once no plugin version can need it."""
    if reason == "reload" and is_recent_stop(marker.get("stop") or {}):
        return "go"
    path.unlink(missing_ok=True)
    return "none"


def get_marker_refusal(marker, reason, is_answer_empty):
    """Returns why the way the turn ended rules out an automatic session, or None."""
    stop = marker.get("stop")
    if reason not in ("answer", "reload"):
        return f"the turn ended: {reason}"
    if is_answer_empty:
        return "the turn ended without an answer"
    if not isinstance(stop, dict):
        return "no Stop hook record for the turn"
    if reason == "reload" and not is_recent_stop(stop):
        return "the turn ended too long before the plugin loaded"
    return None


# Background task states that no longer run; any other state, known or not, holds the handoff.
FINISHED_TASK_STATES = {"completed", "failed", "killed", "stopped"}
# Monitors watch for events until they are stopped, such as the live-update monitors the artifacts server arms on
# every publish, so a running monitor never holds the handoff.
WATCHER_TASK_TYPES = {"monitor"}
# A plugin that loads this soon after a turn end stands in for the plugin version it replaced, which could not finish
# the handoff; a session that is opened again later never goes on by itself.
RELOAD_AGE_MAX_SECONDS = 60
HANDOFF_MARKER_DAYS = 30


def run_hook(arguments):
    """Stop hook: records in this session's handoff marker how many background runs are still going, and deletes a
    marker that an earlier turn used.

    Silent and successful in every case, so a session without a marker or with a bad input is never disturbed.
    """
    with contextlib.suppress(OSError, ValueError, UnicodeDecodeError, TypeError, AttributeError, ReviewError):
        hook_input = json.load(sys.stdin)
        session_id = hook_input.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            return
        path = get_handoff_path(session_id)
        if not path.is_file():
            return
        marker = json.loads(path.read_text(encoding="utf-8"))
        if marker.get("taken"):
            path.unlink()
            return
        tasks = hook_input.get("background_tasks") or []
        running = sum(1 for task in tasks
                      if task.get("status") not in FINISHED_TASK_STATES and task.get("type") not in WATCHER_TASK_TYPES)
        stop = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "background": running}
        write_json_file(path, {**marker, "stop": stop})


def verify_log_is_current(state, log_path):
    """Returns the log's absolute path when no file of the working state is newer than the log.

    Check-neutral files (docs, images, task folders) may be newer.
    """
    if state["mode"] == "mr":
        raise ReviewError("--log needs a review of the working state, not of a merge request")
    log_path = log_path.resolve()
    if not log_path.is_file():
        raise ReviewError(f"no log file {log_path}")
    log_time = log_path.stat().st_mtime
    root = Path(state["root"])
    names = list_working_files(state)
    classing = Classing(root, state["root_kind"])
    classing.read_attributes(names)
    newer = []
    for name in names:
        path = root / name
        if classing.is_check_neutral(name):
            continue
        if os.path.lexists(path) and path.lstat().st_mtime > log_time:
            newer.append(name)
    if newer:
        shown = ", ".join(sorted(newer)[:5]) + (" ..." if len(newer) > 5 else "")
        raise ReviewError(f"{len(newer)} file(s) changed after the log: {shown}")
    return log_path


def run_check(arguments):
    work = find_work(arguments)
    state = load_state(work)
    tree_key = get_tree_key(state)
    check_key = get_check_key(state)
    if arguments.action == "record":
        if not arguments.command or arguments.result is None:
            raise ReviewError("check record needs COMMAND and RESULT")
        check = {
            "command": arguments.command,
            "result": arguments.result,
            "tree_key": tree_key,
            "check_key": check_key,
            "recorded": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        if arguments.log:
            check["source"] = str(verify_log_is_current(state, Path(arguments.log)))
        state["checks"].append(check)
        save_state(work, state)
        print(f"recorded for tree {tree_key[:12]}")
        return
    matches = []
    work_base = work.parent.parent if work.parent.name == ARCHIVE_FOLDER else work.parent
    for folder in list_all_work_folders(work_base):
        try:
            checks = load_state(folder).get("checks", [])
        except ReviewError:
            continue
        for check in checks:
            # Records written before check keys existed match by the whole tree only.
            if check.get("check_key") == check_key or check["tree_key"] == tree_key:
                matches.append(check)
    if not matches:
        print("no recorded checks for the current code")
    for check in matches:
        source = f"  (from {check['source']})" if check.get("source") else ""
        print(f"{check['recorded']}  {check['command']}  ->  {check['result']}{source}")


def run_artifact(arguments):
    work = find_work(arguments)
    state = load_state(work)
    state["artifact"] = {"slug": arguments.slug, "version": arguments.version}
    save_state(work, state)
    print(f"artifact: {arguments.slug} version {arguments.version}")


def require_git_state(state):
    if state["root_kind"] != "git":
        raise ReviewError("worktrees, patches and history need a git repository")
    return Path(state["root"])


def run_git_without_hooks(work, folder, *args):
    hooks = work / "no-hooks"
    hooks.mkdir(exist_ok=True)
    return run_git(folder, "-c", f"core.hooksPath={hooks}", *args)


def create_snapshot_commit(root, tree):
    head = resolve_commit(root, "HEAD")
    parents = ["-p", head] if head else []
    return read_git_text(
        root, *REVIEW_IDENTITY, "commit-tree", "--no-gpg-sign", tree, *parents, "-m", f"{SKILL_NAME} snapshot",
    )


def to_anchored_pattern(relative):
    """Turns a repo-relative path into a gitignore pattern that matches only that path."""
    return "/" + re.sub(r"([*?\[\]\\!#])", r"\\\1", relative)


def reset_worktree(work, worktree):
    path = Path(worktree["path"])
    run_git_without_hooks(work, path, "reset", "--quiet", "--hard", worktree["baseline"])
    keep = [argument for link in worktree.get("links", []) for argument in ("-e", to_anchored_pattern(link))]
    run_git_without_hooks(work, path, "clean", "-fdq", *keep)


def normalize_link_path(relative, purpose="link"):
    normalized = Path(os.path.normpath(relative)).as_posix()
    if Path(relative).is_absolute() or normalized == "." or normalized.split("/")[0] == "..":
        raise ReviewError(f"{purpose} {relative}: give a path inside the repo, relative to its top folder")
    return normalized


def link_into_worktree(root, worktree, paths):
    """Symlinks helper paths (dependencies, local config) from the user's repo into the worktree."""
    links = worktree.setdefault("links", [])
    for relative in map(normalize_link_path, paths):
        source = root / relative
        target = Path(worktree["path"]) / relative
        if not os.path.lexists(source):
            raise ReviewError(f"link {relative}: not found in {root}")
        if relative in links:
            continue
        if os.path.lexists(target):
            raise ReviewError(f"link {relative}: already in the worktree")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(source, target, target_is_directory=source.is_dir())
        except OSError as error:
            raise ReviewError(
                f"link {relative}: {error}; on Windows enable Developer Mode to allow symlinks"
            ) from error
        links.append(relative)


def remove_worktree(root, worktree):
    path = Path(worktree["path"])
    run_git(root, "worktree", "remove", "--force", str(path), check=False)
    run_git(root, "worktree", "prune")
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def remove_worktrees(root, state):
    """Removes the review's worktree and base worktree and clears them in the state; the caller saves it."""
    for key in ("worktree", "worktree_base"):
        if state.get(key):
            remove_worktree(root, state[key])
            state[key] = None


def add_detached_worktree(work, root, commit, suffix="", sparse=None):
    """Adds a worktree under the user's cache folder: outside the system temp folder, whose cleaner deletes
    old files, and outside .git, which test runners such as Jest skip. With sparse, a list of repository-relative
    paths, it checks out only those; git then keeps the sparse setting in the worktree's own configuration."""
    path = get_cache_folder() / "worktrees" / f"{work.name}-{hash_root(root)}{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if sparse is None:
        run_git_without_hooks(work, root, "worktree", "add", "--quiet", "--detach", str(path), commit)
        return path
    run_git_without_hooks(work, root, "worktree", "add", "--quiet", "--no-checkout", "--detach", str(path), commit)
    set_sparse_paths(path, sparse)
    run_git_without_hooks(work, path, "reset", "--quiet", "--hard", commit)
    return path


def set_sparse_paths(path, sparse):
    """Makes the worktree check out only these repository-relative paths, each matched exactly."""
    patterns = "".join(f"{to_anchored_pattern(relative)}\n" for relative in sparse)
    run_git(path, "sparse-checkout", "set", "--no-cone", "--stdin",
            input_bytes=patterns.encode("utf-8", "surrogateescape"))


def read_sparse_paths(state, arguments):
    """Returns the paths a sparse worktree checks out: the review's files and the paths given."""
    given = [normalize_link_path(relative, "sparse path") for relative in arguments.paths]
    return sorted({entry["path"] for entry in state["files"]} | set(given))


def check_worktree(root, path, commit):
    """Returns ok, missing (no folder), unregistered (git does not list it, or lists it as prunable) or
    changed-baseline (its HEAD is no longer the commit it was made from)."""
    path = Path(path)
    if not path.is_dir():
        return "missing"
    is_prunable = list_registered_worktrees(root).get(path.resolve())
    if is_prunable is None or is_prunable:
        return "unregistered"
    if resolve_commit(path, "HEAD") != commit:
        return "changed-baseline"
    return "ok"


def list_registered_worktrees(root):
    """Returns {resolved path: True when git lists it as prunable} of the repository's worktrees."""
    listed = run_git(root, "worktree", "list", "--porcelain", "-z").stdout.decode("utf-8", "surrogateescape")
    worktrees = {}
    current = None
    for field in listed.split("\0"):
        if field.startswith("worktree "):
            current = Path(field.removeprefix("worktree ")).resolve()
            worktrees[current] = False
        elif field.startswith("prunable") and current is not None:
            worktrees[current] = True
    return worktrees


def has_worktree_edits(worktree):
    """Returns True when the worktree holds changes that patch save would keep; linked paths do not count."""
    excludes = [f":(exclude,literal){link}" for link in worktree.get("links", [])]
    return bool(read_git_text(Path(worktree["path"]), "status", "--porcelain", "--", ".", *excludes))


def is_process_running(pid):
    """Returns True while a process with this id exists."""
    if os.name == "nt":
        # os.kill with signal 0 sends CTRL_C_EVENT on Windows instead of testing the process.
        listing = subprocess.run(
            ["tasklist", "/NH", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=False,
        ).stdout
        return str(pid) in listing.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def restore_unfinished_mutation(work, worktree):
    """Puts back the worktree file of a mutate run that was killed before it could restore the file.

    Raises ReviewError while the mutate run that wrote the record still runs.
    """
    record_path = work / MUTATION_RECORD
    if not record_path.is_file():
        return
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
        original = base64.b64decode(record["original"])
        relative = record["path"]
        pid = record.get("pid")
    except (ValueError, KeyError, TypeError) as error:
        raise ReviewError(f"{record_path} is damaged ({error}); delete it and run worktree reset") from error
    if isinstance(pid, int) and pid != os.getpid() and is_process_running(pid):
        raise ReviewError(f"mutate (process {pid}) is still testing a mutation of {relative}; retry when it ends")
    (Path(worktree["path"]) / relative).write_bytes(original)
    record_path.unlink()
    print(f"restored the unfinished mutation of {relative}")


def require_worktree(work, state):
    """Returns the worktree when it can be used, after restoring a killed mutate run's file."""
    root = require_git_state(state)
    worktree = state["worktree"]
    if not worktree:
        raise ReviewError("no worktree; run worktree create")
    condition = check_worktree(root, worktree["path"], worktree["baseline"])
    if condition != "ok":
        raise ReviewError(f"the worktree at {worktree['path']} is {condition}; run worktree create")
    restore_unfinished_mutation(work, worktree)
    return worktree


def move_worktree_to_current_code(work, state, root, worktree):
    """Returns exists, or "updated to the current code" after moving an unedited worktree to the user's code."""
    if state["mode"] == "mr":
        return "exists"
    tree = get_working_tree_key(root)
    if read_git_text(root, "rev-parse", f"{worktree['baseline']}^{{tree}}") == tree:
        return "exists"
    if has_worktree_edits(worktree):
        raise ReviewError("the worktree has unsaved edits and the code changed; patch save or worktree reset first")
    worktree["baseline"] = create_snapshot_commit(root, tree)
    reset_worktree(work, worktree)
    return "updated to the current code"


def widen_sparse_worktree(worktree, sparse):
    """Adds the sparse paths to an existing worktree; refuses one that checks out the whole repository."""
    if worktree.get("sparse") is None:
        raise ReviewError(f"{worktree['path']} checks out the whole repository; run worktree remove, then worktree "
                          "create --sparse")
    paths = sorted(set(worktree["sparse"]) | set(sparse))
    if paths != worktree["sparse"]:
        set_sparse_paths(Path(worktree["path"]), paths)
        worktree["sparse"] = paths


def create_snapshot_worktree(work, state, root, sparse):
    """Makes the worktree, or brings an existing one to the current code; prints its path and what was done. A
    sparse list makes a new worktree check out only those paths and adds them to an existing sparse one."""
    worktree = state["worktree"]
    condition = check_worktree(root, worktree["path"], worktree["baseline"]) if worktree else None
    if condition == "ok":
        restore_unfinished_mutation(work, worktree)
        if sparse is not None:
            widen_sparse_worktree(worktree, sparse)
        print(f"worktree: {worktree['path']} ({move_worktree_to_current_code(work, state, root, worktree)})")
        return
    links = []
    if worktree:
        remove_worktree(root, worktree)
        (work / MUTATION_RECORD).unlink(missing_ok=True)
        links = worktree.get("links", [])
        if worktree.get("sparse") is not None:
            sparse = sorted(set(worktree["sparse"]) | set(sparse or []))
    baseline = state["head"] if state["mode"] == "mr" else create_snapshot_commit(root, get_working_tree_key(root))
    path = add_detached_worktree(work, root, baseline, sparse=sparse)
    state["worktree"] = {"path": str(path), "baseline": baseline}
    if sparse is not None:
        state["worktree"]["sparse"] = sparse
    link_into_worktree(root, state["worktree"], links)
    print(f"worktree: {path}" + (f" (recreated: was {condition})" if worktree else ""))


def create_base_worktree(work, state, root):
    base_worktree = state.get("worktree_base")
    if base_worktree:
        condition = check_worktree(root, base_worktree["path"], base_worktree["commit"])
        if condition == "ok":
            print(f"base worktree: {base_worktree['path']} (exists)")
            return
        remove_worktree(root, base_worktree)
    path = add_detached_worktree(work, root, state["base"], "-base", sparse=state["worktree"].get("sparse"))
    state["worktree_base"] = {"path": str(path), "commit": state["base"]}
    link_into_worktree(root, state["worktree_base"], state["worktree"].get("links", []))
    print(f"base worktree: {path}" + (f" (recreated: was {condition})" if base_worktree else ""))


def has_worktree_config(root):
    return run_git(root, "config", "--local", "--get", "extensions.worktreeConfig", check=False).stdout.strip() != b""


def create_worktrees(work, state, root, with_base, sparse):
    if with_base and state["base"] is None:
        raise ReviewError("a whole review has no base; run worktree create without --base")
    had_worktree_config = has_worktree_config(root)
    try:
        create_snapshot_worktree(work, state, root, sparse)
        if with_base:
            create_base_worktree(work, state, root)
    finally:
        save_state(work, state)
    paths = state["worktree"].get("sparse")
    if paths is not None:
        print(f"sparse: {len(paths)} path{'s' if len(paths) != 1 else ''} checked out; worktree create --sparse "
              "<path> adds more")
    if not had_worktree_config and has_worktree_config(root):
        print("git set extensions.worktreeConfig in the repository's .git/config, which keeps the sparse setting "
              "to the worktree; the checkout itself stays whole")


def require_git_tool():
    if not shutil.which("git"):
        raise ReviewError("fix patches outside a git repository need git installed")


def get_copy_paths(work, state):
    """Returns the folder copy a fix is made in and the untouched copy it is compared with."""
    copy = get_cache_folder() / COPY_FOLDER / f"{work.name}-{hash_root(Path(state['root']))}"
    return copy, copy.with_name(f"{copy.name}-baseline")


def copy_folder(source, target):
    shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(*SKIPPED_FOLDERS))


def diff_folder_copy(folder_copy, *options):
    """Runs git diff --no-index from the copies' parent folder, so patch paths are <copy name>/<file>."""
    copy, baseline = Path(folder_copy["path"]), Path(folder_copy["baseline"])
    return run_child(["git", "diff", "--no-index", *options, baseline.name, copy.name], cwd=copy.parent)


def has_copy_edits(folder_copy):
    return diff_folder_copy(folder_copy, "--quiet").returncode == 1


def reset_folder_copy(folder_copy):
    copy = Path(folder_copy["path"])
    remove_path(copy)
    copy_folder(Path(folder_copy["baseline"]), copy)


def remove_folder_copy(state):
    folder_copy = state.get("copy")
    if folder_copy:
        remove_path(Path(folder_copy["path"]))
        remove_path(Path(folder_copy["baseline"]))
        state["copy"] = None


def require_folder_copy(state):
    folder_copy = state.get("copy")
    if not folder_copy or not Path(folder_copy["path"]).is_dir() or not Path(folder_copy["baseline"]).is_dir():
        raise ReviewError("no folder copy; run worktree create")
    return folder_copy


def run_folder_copy(work, state, arguments):
    """Outside git: creates, resets or removes the folder copy that fixes are made in."""
    if arguments.action == "link" or arguments.base:
        raise ReviewError("worktree link and --base need a git repository; outside git, worktree create makes a "
                          "folder copy")
    if arguments.action == "create":
        require_git_tool()
        remove_folder_copy(state)
        copy, baseline = get_copy_paths(work, state)
        copy_folder(Path(state["root"]), baseline)
        copy_folder(Path(state["root"]), copy)
        state["copy"] = {"path": str(copy), "baseline": str(baseline)}
        print(f"copy: {copy}")
    elif arguments.action == "reset":
        reset_folder_copy(require_folder_copy(state))
        print("copy reset")
    else:
        remove_folder_copy(state)
        print("copy removed")
    save_state(work, state)


def run_worktree(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if state["root_kind"] != "git":
        if arguments.sparse:
            raise ReviewError("--sparse needs a git repository; outside git the folder copy holds the whole folder")
        run_folder_copy(work, state, arguments)
        return
    root = Path(state["root"])
    worktree = state["worktree"]
    if arguments.base and arguments.action != "create":
        raise ReviewError("--base goes with worktree create only")
    if arguments.sparse and arguments.action != "create":
        raise ReviewError("--sparse goes with worktree create only")
    if arguments.action == "create":
        if arguments.paths and not arguments.sparse:
            raise ReviewError("worktree create takes paths only with --sparse")
        sparse = read_sparse_paths(state, arguments) if arguments.sparse else None
        create_worktrees(work, state, root, arguments.base, sparse)
        return
    if not worktree:
        raise ReviewError("no worktree; run worktree create")
    if arguments.action == "reset":
        worktree = require_worktree(work, state)
        reset_worktree(work, worktree)
        print(f"worktree reset to {worktree['baseline'][:7]}")
        return
    if arguments.action == "link":
        if not arguments.paths:
            raise ReviewError("worktree link needs one or more paths")
        base_worktree = state.get("worktree_base")
        try:
            link_into_worktree(root, worktree, arguments.paths)
            if base_worktree:
                link_into_worktree(root, base_worktree, arguments.paths)
        finally:
            save_state(work, state)
        also_base = ", also in the base worktree" if base_worktree else ""
        print(f"linked, left out of patches: {', '.join(worktree['links'])}{also_base}")
        return
    if check_worktree(root, worktree["path"], worktree["baseline"]) == "ok":
        restore_unfinished_mutation(work, worktree)
    had_base_worktree = bool(state.get("worktree_base"))
    remove_worktrees(root, state)
    (work / MUTATION_RECORD).unlink(missing_ok=True)
    save_state(work, state)
    print("worktree removed" + (", base worktree removed" if had_base_worktree else ""))


def sort_finding_ids(ids, fields=()):
    """Returns the finding ids in report order: the registry areas' letters in their order, then the letters of
    the fields in the order given, then any other letters alphabetically; numbers ascending within one letter."""
    field_letters = [get_field_letters(field) for field in fields]

    def get_order(finding_id):
        letters, number = FINDING_ID.match(finding_id).groups()
        if len(letters) == 1 and letters in AREA_LETTERS:
            return AREA_LETTERS.index(letters), "", int(number)
        if letters in field_letters:
            return len(AREA_LETTERS) + field_letters.index(letters), "", int(number)
        return len(AREA_LETTERS) + len(field_letters), letters, int(number)
    return sorted(ids, key=get_order)


def read_review_fields(work):
    """Returns the fields of the review's triage record, an empty list while none are recorded."""
    review = load_review(work)
    fields = review.get("fields") if isinstance(review, dict) else None
    return [field for field in fields if isinstance(field, str)] if isinstance(fields, list) else []


def list_patch_ids(work):
    fixes = work / "fixes"
    if not fixes.is_dir():
        return []
    ids = [path.stem for path in fixes.glob("*.patch") if FINDING_ID.match(path.stem)]
    return sort_finding_ids(ids, read_review_fields(work))


def validate_finding_id(finding_id):
    match = FINDING_ID.match(finding_id)
    if not match or len(match.group(1)) == 1 and match.group(1) not in AREA_LETTERS:
        raise ReviewError(f"bad finding id {finding_id}; expected an area letter of {AREA_LETTERS} or a field's two "
                          "or three letters, and a number")


def list_patch_changes(patch):
    """Returns {file: [(first, end)]}: the old-side lines each change of a git patch replaces, as half-open ranges;
    an insertion is an empty range before the line it precedes, and a binary change covers the whole file. The file
    is the text after `diff --git `, the same for every patch of one file made with --no-renames."""
    changes = {}
    file_key, old_line, run_start, in_hunk = None, 0, None, False

    def close_run():
        nonlocal run_start
        if run_start is not None:
            changes[file_key].append((run_start, old_line))
            run_start = None

    # git ends a line only at "\n"; splitlines would also end one at a form feed inside the text.
    for line in patch.decode("utf-8", errors="replace").split("\n"):
        if line.startswith("diff --git "):
            close_run()
            file_key, in_hunk = line[len("diff --git "):], False
            changes.setdefault(file_key, [])
            continue
        if file_key is None:
            continue
        hunk = OLD_SIDE_HUNK.match(line)
        if hunk:
            close_run()
            old_count = int(hunk.group(2)) if hunk.group(2) is not None else 1
            old_line, in_hunk = int(hunk.group(1)) + (1 if old_count == 0 else 0), True
        elif not in_hunk:
            if line.startswith(("GIT binary patch", "Binary files ")):
                changes[file_key].append((0, math.inf))
        elif line.startswith("-"):
            run_start = old_line if run_start is None else run_start
            old_line += 1
        elif line.startswith("+"):
            run_start = old_line if run_start is None else run_start
        elif not line.startswith("\\"):
            close_run()
            old_line += 1
    close_run()
    return changes


def format_patch_file(file_key):
    """Returns the path of a `diff --git a/<path> b/<path>` file key, or the key itself in another form."""
    path_length = (len(file_key) - len("a/ b/")) // 2
    path = file_key[2:2 + path_length]
    return path if file_key == f"a/{path} b/{path}" else file_key


def find_patch_overlaps(patch, other_patches):
    """Returns (other id, file, first line, last line) for each change of patch that replaces or touches lines a
    change of another patch replaces: applied one after the other, such changes conflict. other_patches maps
    finding ids to patch bytes; all patches are against the same baseline."""
    overlaps = []
    changes = list_patch_changes(patch)
    for other_id, other_patch in other_patches.items():
        for file_key, other_ranges in list_patch_changes(other_patch).items():
            for first, end in changes.get(file_key, []):
                if any(first <= other_end and other_first <= end for other_first, other_end in other_ranges):
                    last = "the whole file" if end == math.inf else max(first, end - 1)
                    overlaps.append((other_id, format_patch_file(file_key), first, last))
    return overlaps


def format_patch_overlap(finding_id, overlap):
    other_id, path, first, last = overlap
    lines = last if isinstance(last, str) else f"line {first}" if first == last else f"lines {first}-{last}"
    return f"fixes/{finding_id}.patch and fixes/{other_id}.patch both change {path} ({lines} of the baseline)"


def read_other_patches(work, finding_id):
    return {other_id: (work / "fixes" / f"{other_id}.patch").read_bytes()
            for other_id in list_patch_ids(work) if other_id != finding_id}


def require_no_patch_overlap(work, finding_id, diff):
    """Raises ReviewError when the change to be saved for finding_id conflicts with another finding's saved patch;
    the worktree or copy keeps the change."""
    overlaps = find_patch_overlaps(diff, read_other_patches(work, finding_id))
    if overlaps:
        other_id = overlaps[0][0]
        details = "; ".join(format_patch_overlap(finding_id, overlap) for overlap in overlaps)
        raise ReviewError(
            f"not saved: {details}, so they conflict when applied one after the other. Make both fixes in one "
            f"change: git apply {work / 'fixes' / f'{other_id}.patch'} in the worktree or copy, keep this edit, run "
            f"patch save {other_id} (it replaces that patch), and set the solution patch of {finding_id} to "
            f"fixes/{other_id}.patch")


def list_shared_patch_findings(work, review):
    """Returns {finding id: patch path} for each finding without a patch of its own whose solution names another
    finding's saved patch: two fixes that change the same lines are saved as one patch."""
    own_ids = set(list_patch_ids(work))
    shared = {}
    for finding in list_findings(review) if isinstance(review, dict) else []:
        finding_id = finding.get("id")
        if not isinstance(finding_id, str) or finding_id in own_ids:
            continue
        for solution in finding.get("solutions") or []:
            patch = solution.get("patch") if isinstance(solution, dict) else None
            if isinstance(patch, str) and Path(patch) in {Path("fixes") / f"{own_id}.patch" for own_id in own_ids}:
                shared[finding_id] = work / patch
                break
    return shared


def require_patches_apart(work):
    """Raises ReviewError when two saved patches change the same lines, also patches saved without patch save."""
    details = []
    checked = {}
    for finding_id in list_patch_ids(work):
        patch = (work / "fixes" / f"{finding_id}.patch").read_bytes()
        details += [format_patch_overlap(finding_id, overlap) for overlap in find_patch_overlaps(patch, checked)]
        checked[finding_id] = patch
    if details:
        raise ReviewError(f"saved patches conflict when applied one after the other: {'; '.join(details)}. Save each "
                          "pair as one patch of the first finding and point the other finding's solution patch at it")


def save_patch(work, finding_id, diff):
    fixes = work / "fixes"
    fixes.mkdir(exist_ok=True)
    patch_path = fixes / f"{finding_id}.patch"
    patch_path.write_bytes(diff)
    return patch_path


def require_groups_marked(work, state):
    """Raises ReviewError while a reading group of the review is not marked, so that the plan panel counts the parts
    that were read before the long work on fixes starts."""
    if "triage" not in state["steps"]:
        return
    groups = load_triage(work, "patch save")["groups"]
    names = [f"group-{number}" for number in range(1, len(groups) + 1)] if isinstance(groups, list) else []
    missing = [name for name in names if name not in state["steps"]]
    if missing:
        raise ReviewError(f"patch save comes after {', '.join(missing)}; save the findings and mark the parts that "
                          "were read, then save the fix (the worktree keeps it)")


def run_patch(arguments):
    validate_finding_id(arguments.id)
    work = find_work(arguments)
    state = load_state(work)
    require_groups_marked(work, state)
    if state["root_kind"] != "git":
        require_git_tool()
        folder_copy = require_folder_copy(state)
        diff = diff_folder_copy(folder_copy, "--binary").stdout
        if not diff:
            raise ReviewError("no changes in the folder copy")
        require_no_patch_overlap(work, arguments.id, diff)
        patch_path = save_patch(work, arguments.id, diff)
        reset_folder_copy(folder_copy)
        print(f"saved {patch_path}; the folder copy is reset")
        return
    worktree = require_worktree(work, state)
    path = Path(worktree["path"])
    excludes = [f":(exclude,literal){link}" for link in worktree.get("links", [])]
    # In a sparse worktree, --sparse lets a fix add a file outside the checked-out paths.
    sparse = ["--sparse"] if worktree.get("sparse") is not None else []
    run_git_without_hooks(work, path, "add", "-A", *sparse, "--", ".", *excludes)
    diff = run_git_without_hooks(
        work, path, "diff-index", "--cached", "-p", "--binary", "--no-renames", worktree["baseline"],
    ).stdout
    if not diff:
        raise ReviewError("no changes in the worktree")
    changed = read_git_text(path, "diff-index", "--cached", "--name-only", "--no-renames", worktree["baseline"])
    require_no_patch_overlap(work, arguments.id, diff)
    patch_path = save_patch(work, arguments.id, diff)
    reset_worktree(work, worktree)
    print(f"saved {patch_path}: {', '.join(changed.splitlines())}")
    print("worktree reset to baseline")


def is_patch_applied(root, patch_path):
    return run_git(root, "apply", "--reverse", "--check", str(patch_path), check=False).returncode == 0


def apply_patch(root, patch_path):
    """Applies a saved patch to the user's files; returns None, or why it was not applied.

    A patch whose context an earlier fix changed is merged with --3way against a snapshot index, so the user's
    own index stays as it is. A merge that conflicts puts the touched files back as they were.
    """
    result = run_git(root, "apply", str(patch_path), check=False)
    if result.returncode == 0:
        return None
    numstat = run_git(root, "apply", "--numstat", "-z", str(patch_path)).stdout.decode("utf-8", "surrogateescape")
    touched = [record.split("\t", 2)[2] for record in numstat.split("\0") if record]
    before = {path: (root / path).read_bytes() if (root / path).is_file() else None for path in touched}
    with open_snapshot_index(root) as env:
        merged = run_git(root, "apply", "--3way", str(patch_path), env=env, check=False)
    if merged.returncode == 0:
        return None
    for path, content in before.items():
        if content is None:
            (root / path).unlink(missing_ok=True)
        else:
            (root / path).write_bytes(content)
    if b"with conflicts" in merged.stderr:
        return "conflicts with an earlier fix; apply by hand"
    return result.stderr.decode("utf-8", "replace").strip()


def apply_folder_patch(root, patch_path):
    """Applies a folder copy patch to the user's folder; returns None, or why it was not applied."""
    result = run_child(["git", "apply", f"-p{COPY_PATCH_STRIP}", str(patch_path)], cwd=root)
    return None if result.returncode == 0 else result.stderr.decode("utf-8", "replace").strip()


def is_folder_patch_applied(root, patch_path):
    command = ["git", "apply", f"-p{COPY_PATCH_STRIP}", "--reverse", "--check", str(patch_path)]
    return run_child(command, cwd=root).returncode == 0


def run_apply(arguments):
    work = find_work(arguments)
    state = load_state(work)
    root = Path(state["root"])
    is_git = state["root_kind"] == "git"
    if not is_git:
        require_git_tool()
    elif state["mode"] == "mr" and resolve_commit(root, "HEAD") != state["head"]:
        short = state["head"][:7]
        raise ReviewError(
            f"apply needs the merge request head {short} checked out: git checkout --detach {short}, "
            "or the request branch at that commit"
        )
    review = load_review(work)
    shared = list_shared_patch_findings(work, review)
    if arguments.ids == ["all"]:
        ids = sort_finding_ids(list_patch_ids(work) + list(shared), read_review_fields(work))
    else:
        for finding_id in arguments.ids:
            validate_finding_id(finding_id)
        ids = sort_finding_ids(arguments.ids, read_review_fields(work))
    if not ids:
        raise ReviewError("no patches to apply")

    def find_patch(finding_id):
        own = work / "fixes" / f"{finding_id}.patch"
        return own if own.is_file() else shared.get(finding_id)

    applied_before = {find_patch(finding_id) for finding_id in state["applied"]}
    applied_now = set()
    applied, skipped, failed = [], [], []
    for finding_id in ids:
        patch_path = find_patch(finding_id)
        if patch_path is None:
            failed.append((finding_id, "no saved patch"))
            continue
        if patch_path in applied_now:
            applied.append(finding_id)
            continue
        is_applied = is_patch_applied(root, patch_path) if is_git else is_folder_patch_applied(root, patch_path)
        if patch_path in applied_before and is_applied:
            skipped.append(finding_id)
            continue
        failure = apply_patch(root, patch_path) if is_git else apply_folder_patch(root, patch_path)
        if failure:
            failed.append((finding_id, failure))
        else:
            applied.append(finding_id)
            applied_now.add(patch_path)
    state["applied"] = sort_finding_ids(set(state["applied"]) | set(applied), read_review_fields(work))
    save_state(work, state)
    print(f"applied: {' '.join(applied) or 'none'}")
    if skipped:
        print(f"already applied: {' '.join(skipped)}")
    for finding_id, reason in failed:
        print(f"failed: {finding_id}: {reason}")
    if failed:
        sys.exit(1)


def load_mutation_spec(spec_path):
    try:
        entries = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ReviewError(f"mutation spec {spec_path}: {error}") from error
    if not isinstance(entries, list) or not entries:
        raise ReviewError("mutation spec must be a non-empty JSON list")
    problems = []
    for index, entry in enumerate(entries):
        entry = entry if isinstance(entry, dict) else {}
        missing = [key for key in MUTATION_KEYS if not isinstance(entry.get(key), str)]
        if missing:
            problems.append(f"entry {index}: missing text for {', '.join(missing)}")
    if problems:
        raise ReviewError("mutation spec rejected:\n" + "\n".join(problems))
    return entries


def count_occurrences(text, part):
    return len(re.findall(f"(?={re.escape(part)})", text)) if part else 0


def stop_process_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def run_mutation_command(command, folder, log_path, timeout):
    """Returns caught when the command fails, survived when it passes, or a Not run reason on timeout."""
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    if os.name == "nt":
        group_option = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        group_option = {"start_new_session": True}
    with open(log_path, "wb") as log, start_child(
        command, stop=stop_process_tree, shell=True, cwd=folder, stdin=subprocess.DEVNULL, stdout=log,
        stderr=subprocess.STDOUT, env=environment, **group_option,
    ) as process:
        try:
            exit_code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"Not run: timed out after {timeout} seconds"
    return "caught" if exit_code else "survived"


def run_unmutated_command(command, folder, log_path, timeout):
    """Returns None when the command passes on the unmutated worktree, else the Not run reason."""
    result = run_mutation_command(command, folder, log_path, timeout)
    if result == "survived":
        return None
    if result == "caught":
        return f"Not run: command fails without a mutation (log {log_path.name})"
    return result.replace("Not run: ", "Not run: without a mutation, ", 1)


def apply_mutation(work, worktree, entry, log_path, timeout):
    """Mutates one worktree file, runs the entry's command and restores the file; returns (line, result).

    The original bytes and this process id go to MUTATION_RECORD first, so the next worktree command restores the
    file when a SIGKILL stops this run before its own restore, and leaves it alone while this run lasts.
    """
    try:
        relative = normalize_link_path(entry["path"], "mutation")
    except ReviewError as error:
        return None, f"Not run: {error}"
    if any(relative == link or relative.startswith(link + "/") for link in worktree.get("links", [])):
        return None, f"Not run: {relative} is inside a linked path, the user's copy"
    path = Path(worktree["path"]) / relative
    if not path.is_file():
        return None, f"Not run: no file {relative} in the worktree"
    original = path.read_bytes()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError:
        return None, f"Not run: {relative} is not UTF-8 text"
    count = count_occurrences(text, entry["find"])
    if count != 1:
        return None, f"Not run: find text occurs {count} times in {relative}"
    line = text.count("\n", 0, text.index(entry["find"])) + 1
    record_path = work / MUTATION_RECORD
    record = {"path": relative, "original": base64.b64encode(original).decode("ascii"), "pid": os.getpid()}
    record_path.write_text(json.dumps(record), encoding="utf-8")
    try:
        path.write_bytes(text.replace(entry["find"], entry["replace"]).encode("utf-8"))
        result = run_mutation_command(entry["command"], worktree["path"], log_path, timeout)
    finally:
        path.write_bytes(original)
        record_path.unlink(missing_ok=True)
    return line, result


def find_mutation_result(results, mutation, command):
    """Returns the index of an earlier result of the same mutation and command, else the index after the last."""
    for index, result in enumerate(results):
        if result.get("mutation") == mutation and result.get("command") == command:
            return index
    return len(results)


def run_mutate(arguments):
    work = find_work(arguments)
    state = load_state(work)
    worktree = require_worktree(work, state)
    entries = load_mutation_spec(arguments.spec)
    results_path = work / "mutations.json"
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.is_file() else []
    logs = work / "mutation-logs"
    logs.mkdir(exist_ok=True)
    unmutated_reasons = {}
    for entry in entries:
        mutation = {key: entry[key] for key in ("path", "find", "replace")}
        position = find_mutation_result(results, mutation, entry["command"])
        log_path = logs / f"{position + 1}.log"
        command = entry["command"]
        if command not in unmutated_reasons:
            unmutated_log_path = logs / f"{position + 1}-unmutated.log"
            unmutated_reasons[command] = run_unmutated_command(
                command, worktree["path"], unmutated_log_path, arguments.timeout,
            )
        if unmutated_reasons[command]:
            line, result = None, unmutated_reasons[command]
        else:
            line, result = apply_mutation(work, worktree, entry, log_path, arguments.timeout)
        location = f"{entry['path']}:{line}" if line else entry["path"]
        outcome = {
            "group": entry["group"], "change": f"{location} {entry['note']}", "command": entry["command"],
            "result": result, "mutation": mutation,
        }
        if position < len(results):
            results[position] = outcome
        else:
            results.append(outcome)
        results_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        log_text = f"log {log_path.name}" if log_path.is_file() else "no log"
        print(f"{result:<9} {location} {entry['note']}  [{entry['group']}; {log_text}]")
    print(f"results: {results_path}")


def is_text(content):
    return len(content) <= LARGEST_COUNTED_FILE and not is_binary_content(content)


def read_head_text(state, path):
    """Returns the file's text at the reviewed state, or None when it is deleted there or not text."""
    content = read_reviewed_bytes(Path(state["root"]), state["mode"], state["head"], path)
    return decode_source(content) if content is not None and is_text(content) else None


def read_test_files(state, classing):
    """Returns {path: text} of the repository's test files at the reviewed state, fixture folders and generated
    files left out."""
    root = Path(state["root"])
    if state["mode"] == "mr":
        listed = run_git(root, "ls-tree", "-r", "-z", "--name-only", state["head"]).stdout
        names = [name for name in listed.decode("utf-8", "surrogateescape").split("\0") if name]
    elif state["root_kind"] == "git":
        names = [name for name in list_working_files(state) if (root / name).is_file()]
    else:
        names = [Path(os.path.relpath(path, root)).as_posix() for path in walk_folder_files(root)]
    classing.read_attributes(names)
    candidates = []
    for name in names:
        file_class = classing.classify(name)
        if file_class.name == "test" and "fixture" not in file_class.marks:
            candidates.append(name)
    tests = {}
    for name in candidates:
        text = read_head_text(state, name)
        sample = None if text is None else text[:BINARY_SAMPLE_BYTES].encode("utf-8", "surrogateescape")
        if sample is not None and classing.classify(name, sample=sample).name == "test":
            tests[name] = text
    return tests


def get_name_key(name):
    """Returns the key file names compare by: lower case without "_", "-" and ".", so a_b meets AB."""
    return NAME_KEY_SEPARATORS.sub("", name.lower())


def get_file_stem(path):
    return path.rsplit("/", 1)[-1].split(".")[0]


def get_tested_name(test_path):
    """Returns the name key a test file name points to: test_cart.py, cart_test.go, CartTests.cs give cart."""
    stem = get_file_stem(test_path)
    if stem.lower().startswith("test_"):
        stem = stem[len("test_"):]
    for ending in TEST_STEM_ENDINGS:
        if stem.endswith(ending):
            stem = stem[:-len(ending)]
            break
    return get_name_key(stem)


def read_import_words(text):
    """Returns the words of the text's import lines, such as cart and json in "from cart import json"."""
    return {word for line in text.splitlines() if IMPORT_LINE.search(line) for word in IMPORT_WORD.findall(line)}


class TestIndex:
    """The file names, import words and tested names of every test file, looked up by source file."""

    def __init__(self, tests):
        self.by_mentioned_name = collections.defaultdict(set)
        self.by_import_word = collections.defaultdict(set)
        self.by_name_key = collections.defaultdict(set)
        for test_path, text in tests.items():
            for token in MENTIONED_NAME.findall(text.lower()):
                self.by_mentioned_name[token.rstrip(".")].add(test_path)
            for word in read_import_words(text):
                self.by_import_word[word].add(test_path)
            if is_test_name(test_path.rsplit("/", 1)[-1]):
                self.by_name_key[get_tested_name(test_path)].add(test_path)

    def find_tests(self, source_path):
        """Returns [{"path": test, "signals": [...]}] of the tests that name the file, import it or are named after
        it."""
        name = source_path.rsplit("/", 1)[-1]
        stem = get_file_stem(source_path)
        signals = collections.defaultdict(list)
        for test_path in self.by_mentioned_name.get(name.lower(), ()):
            signals[test_path].append("path")
        if stem:
            importing = self.by_import_word.get(stem, set()) | self.by_import_word.get(stem.replace("-", "_"), set())
            for test_path in importing:
                signals[test_path].append("import")
            for test_path in self.by_name_key.get(get_name_key(stem), ()):
                signals[test_path].append("name")
        return [{"path": test_path, "signals": signals[test_path]} for test_path in sorted(signals)]


def link_tests(source_paths, tests, read_source_text):
    """Returns {source path: [{"path": test, "signals": [...]}]} for the source files.

    A source that a directly linked source imports also gets that source's tests it has no direct link to, with the
    signal "via <path>" of the first such importer; a stem that more than SHARED_STEM_LIMIT sources share (index,
    utils) links nothing this way. read_source_text(path) gives a source file's text.
    """
    index = TestIndex(tests)
    links = {path: index.find_tests(path) for path in source_paths}
    sources_by_stem = collections.defaultdict(list)
    for path in source_paths:
        sources_by_stem[get_file_stem(path)].append(path)
    via_signals = collections.defaultdict(dict)
    for linked_path in source_paths:
        if not links[linked_path]:
            continue
        for word in sorted(read_import_words(read_source_text(linked_path))):
            reached = sources_by_stem.get(word, [])
            if len(reached) > SHARED_STEM_LIMIT:
                continue
            for path in reached:
                direct_tests = {test["path"] for test in links[path]}
                for test in links[linked_path]:
                    if path != linked_path and test["path"] not in direct_tests:
                        via_signals[path].setdefault(test["path"], f"via {linked_path}")
    for path, signals in via_signals.items():
        links[path] = links[path] + [
            {"path": test_path, "signals": [signal]} for test_path, signal in sorted(signals.items())
        ]
    return links


def to_root_path(root, path, sources):
    """Returns a coverage file path relative to the root, or None when it lies outside."""
    candidates = [path] if os.path.isabs(path) else [os.path.join(root, path)]
    candidates += [os.path.join(root, source, path) for source in sources]
    for candidate in candidates:
        if os.path.isfile(candidate):
            relative = os.path.relpath(candidate, root)
            return None if relative.startswith("..") else Path(relative).as_posix()
    return None


def read_lcov(text):
    """Yields (path, covered) per lcov record; covered means at least one line ran."""
    path, hits = None, 0
    for line in text.splitlines():
        if line.startswith("SF:"):
            path, hits = line[3:].strip(), 0
        elif line.startswith("DA:"):
            fields = line[3:].split(",")
            if len(fields) > 1 and fields[1].strip().isdigit():
                hits += int(fields[1]) > 0
        elif line.startswith("end_of_record") and path:
            yield path, hits > 0
            path = None


def read_cobertura(text):
    """Returns (sources, [(path, covered)]) of a Cobertura XML report."""
    document = ElementTree.fromstring(text)
    sources = [source.text.strip() for source in document.iter("source") if source.text]
    files = []
    for element in document.iter("class"):
        hits = [int(line.get("hits", "0")) for line in element.iter("line") if line.get("hits", "").isdigit()]
        files.append((element.get("filename", ""), any(hits)))
    return sources, files


def read_coverage(root, coverage_paths):
    """Returns {root-relative path: covered} from lcov and Cobertura reports."""
    covered = {}
    for coverage_path in coverage_paths:
        try:
            text = Path(coverage_path).read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise ReviewError(f"cannot read coverage file {coverage_path}: {error.strerror}") from None
        if text.lstrip().startswith("<"):
            try:
                sources, files = read_cobertura(text)
            except ElementTree.ParseError as error:
                raise ReviewError(f"{coverage_path} is not valid Cobertura XML: {error}") from None
        else:
            sources, files = [], list(read_lcov(text))
        for path, ran in files:
            relative = to_root_path(str(root), path, sources)
            if relative is not None:
                covered[relative] = covered.get(relative, False) or ran
    return covered


def list_grouped_source_files(state, review):
    """Returns the grouped source files that exist at the reviewed state; files the change deletes have no tests to
    map."""
    grouped = []
    for group in review.get("groups") or []:
        grouped.extend(path for path in group.get("files") or [] if path not in grouped)
    classes = {entry["path"]: entry["class"] for entry in state["files"]}
    root = Path(state["root"])
    return [path for path in grouped if classes.get(path) == "source"
            and read_reviewed_bytes(root, state["mode"], state["head"], path) is not None]


def build_test_map(state, review, coverage_paths):
    root = Path(state["root"])
    tests = read_test_files(state, Classing(root, state["root_kind"], review))
    covered = read_coverage(root, coverage_paths)
    source_paths = list_grouped_source_files(state, review)
    links = link_tests(source_paths, tests, lambda path: read_head_text(state, path) or "")
    entries = [{"path": path, "tests": links[path], "covered": covered.get(path)} for path in source_paths]
    kinds = {os.path.splitext(path)[1] for path in tests if is_test_name(path.rsplit("/", 1)[-1])}
    kinds.update(os.path.splitext(test["path"])[1] for entry in entries for test in entry["tests"])
    for entry in entries:
        if entry["tests"] or entry["covered"]:
            entry["status"] = "referenced"
        elif os.path.splitext(entry["path"])[1] in kinds:
            entry["status"] = "unreferenced"
        else:
            entry["status"] = "no-test-kind"
    return {"tree_key": state["tree_key"], "coverage": coverage_paths, "kinds": sorted(kinds), "files": entries}


def print_test_map(test_map):
    counts = {}
    for entry in test_map["files"]:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    summary = ", ".join(f"{status} {counts.get(status, 0)}" for status in ("referenced", "unreferenced", "no-test-kind"))
    print(f"source files: {len(test_map['files'])} ({summary}); test kinds: {', '.join(test_map['kinds']) or 'none'}")
    for entry in test_map["files"]:
        references = [f"{test['path']} ({'+'.join(test['signals'])})" for test in entry["tests"]]
        if entry["covered"] is not None:
            references.append("coverage: ran" if entry["covered"] else "coverage: not run")
        print(f"  {entry['status']:<12} {entry['path']}" + (f"  <- {'; '.join(references)}" if references else ""))


def run_test_map(arguments):
    work = find_work(arguments)
    state = load_state(work)
    review = load_triage(work, "test-map")
    coverage_paths = [str(Path(path).resolve()) for path in arguments.coverage]
    state["test_map"] = build_test_map(state, review, coverage_paths)
    save_state(work, state)
    print_test_map(state["test_map"])


def list_diff_lines(diff, sign):
    """Yields (line number, text) of the added ("+") or deleted ("-") lines of a one-file diff made with -U0.

    Added lines carry their head line number, deleted lines their base line number.
    """
    side = 2 if sign == "+" else 1
    line_number = None
    for line in map(decode_source_line, diff.split(b"\n")):
        header = HUNK_HEADER.match(line)
        if header:
            line_number = int(header.group(side))
        elif line_number is not None and line.startswith(sign):
            yield line_number, line[1:]
            line_number += 1


def list_listing_paths(work, state, group_number):
    """Returns the code-lens text files under review, only those of group n when a number is given."""
    paths = [entry["path"] for entry in state["files"] if entry["class"] in CODE_CLASSES and not entry["binary"]]
    if group_number is None:
        return paths
    group_files = list_group_files(read_group(load_triage(work, f"--group {group_number}"), group_number))
    return [path for path in paths if path in group_files]


def run_git_grep(root, *arguments, env=None):
    """Returns the output lines of git grep; no match gives no lines, a failure raises ReviewError."""
    result = run_git(root, *GREP_PINNED, "grep", "--no-color", *arguments, env=env, check=False)
    if result.returncode > 1:
        raise ReviewError(f"git grep failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout.decode("utf-8", "surrogateescape").split("\n")


def get_head_tree(state, env):
    """Returns the tree of the reviewed state: the pushed head of a merge request, else the snapshot index in env."""
    if state["mode"] == "mr":
        return state["head"]
    return read_git_text(Path(state["root"]), "write-tree", env=env)


def list_tree_blobs(root, tree, classes, classing):
    """Returns ([(object id, path)], left out) of the regular files of the tree whose class is listed.

    Files over LARGEST_COUNTED_FILE are left out as well. left out counts the files skipped, by "<class> files"
    and by OVER_SIZE_LABEL.
    """
    listing = run_git(root, "ls-tree", "-r", "-l", "-z", "--full-tree", tree).stdout
    files = []
    for entry in filter(None, listing.split(b"\0")):
        details, raw_path = entry.split(b"\t", 1)
        mode, kind, object_id, size = details.split()
        if kind == b"blob" and mode.decode() not in FILE_KINDS:
            files.append((object_id, raw_path.decode("utf-8", "surrogateescape"), size))
    classing.read_attributes(path for _object_id, path, _size in files)
    blobs = []
    left_out = collections.Counter()
    for object_id, path, size in files:
        file_class = classing.classify(path).name
        if file_class not in classes:
            left_out[f"{file_class} files"] += 1
        elif int(size) > LARGEST_COUNTED_FILE:
            left_out[OVER_SIZE_LABEL] += 1
        else:
            blobs.append((object_id.decode(), path))
    return blobs, left_out


def stream_blobs(root, blobs):
    """Yields (path, content) of the text blobs of [(object id, path)], read by one git cat-file --batch.

    A blob git counts as binary is skipped; UTF-16 text comes as UTF-8, and a UTF-8 byte order mark is dropped.
    """
    # The ids come from a file, not a pipe: written to a pipe up front they would fill git's input while git waits
    # for this loop to read its output, and a writer thread can leave a lock broken when a signal stops review.py.
    with tempfile.TemporaryFile() as id_file:
        id_file.write("".join(f"{object_id}\n" for object_id, _path in blobs).encode())
        id_file.seek(0)
        command = ["git", "-C", str(root), *CAT_FILE_LIMITS, "cat-file", "--batch"]
        with start_child(
            command, stdin=id_file, stdout=subprocess.PIPE, env=get_git_environment(), preexec_fn=CHILD_SETUP,
        ) as batch:
            for _object_id, path in blobs:
                header = batch.stdout.readline().split()
                if len(header) != 3:
                    raise ReviewError(f"git cat-file gave no content for {format_path(path)}")
                content = batch.stdout.read(int(header[2]))
                batch.stdout.read(1)
                text_bytes = to_utf8_text(content)
                if text_bytes is not None:
                    yield path, text_bytes


def to_utf8_text(content):
    """Returns the bytes of a text file as UTF-8 without a byte order mark, or None when they are binary."""
    if is_binary_content(content):
        return None
    if content.startswith(UTF16_MARKS):
        content = decode_source(content).encode("utf-8")
    return content.removeprefix(codecs.BOM_UTF8)


def list_head_sources(state, env, classes, classing):
    """Returns (iterable of (path, UTF-8 bytes), left out) of the text files of the reviewed state whose class is
    listed: the head tree of a git review, the files on disk of a folder review.

    env is the snapshot index of a git review outside merge request mode. left out is that of list_tree_blobs; the
    files whose content shows a class that is not listed are added to it as the iterable reads them.
    """
    root = Path(state["root"])
    if state["root_kind"] == "git":
        blobs, left_out = list_tree_blobs(root, get_head_tree(state, env), classes, classing)
        return refine_sources(stream_blobs(root, blobs), classes, classing, left_out), left_out
    paths = []
    left_out = collections.Counter()
    for path in list_working_files(state):
        file_class = classing.classify(path).name
        if file_class not in classes:
            left_out[f"{file_class} files"] += 1
        elif (root / path).stat().st_size > LARGEST_COUNTED_FILE:
            left_out[OVER_SIZE_LABEL] += 1
        else:
            paths.append(path)
    return refine_sources(read_folder_sources(root, paths), classes, classing, left_out), left_out


def refine_sources(sources, classes, classing, left_out):
    """Yields the (path, UTF-8 bytes) of sources whose class, corrected by their content, is still one of classes,
    and counts the others in left out by "<class> files" as they are read."""
    for path, content in sources:
        file_class = classing.classify(path, sample=content).name
        if file_class in classes:
            yield path, content
        else:
            left_out[f"{file_class} files"] += 1


def read_folder_sources(root, paths):
    for path in paths:
        text_bytes = to_utf8_text((root / path).read_bytes())
        if text_bytes is not None:
            yield path, text_bytes


def find_name_tokens(content, word_names, sigil_names):
    """Returns the names of both sets that occur as whole tokens in the bytes."""
    found = word_names.intersection(content.translate(NON_WORD_TO_SPACE).split())
    if sigil_names:
        found |= sigil_names.intersection(content.translate(NON_NAME_TO_SPACE).split())
    return found


def find_words(root, tree, names, classing, classes=SEARCHED_CLASSES, with_lines=False):
    """Returns ({name: [(path, line number), ...]}, left out) for the names that occur as whole words in the tree.

    A word is a run of ASCII letters, digits, "_" and non-ASCII bytes, so an ASCII name matches where git grep -w
    matches it; a name holding "$" or "#" matches a whole run of those characters and word bytes. Without
    with_lines, each file holding a name is one place with line number None. left out is that of list_tree_blobs,
    plus the files whose content shows a class that is not listed.
    """
    if not names:
        return {}, collections.Counter()
    blobs, left_out = list_tree_blobs(root, tree, classes, classing)
    sources = refine_sources(stream_blobs(root, blobs), classes, classing, left_out)
    return search_words(sources, names, with_lines), left_out


def find_head_words(state, env, names, classes, classing, with_lines=False):
    """Returns find_words for the reviewed state: the head tree of a git review, the files of a folder review.

    env is the snapshot index of a git review outside merge request mode.
    """
    if not names:
        return {}, collections.Counter()
    sources, left_out = list_head_sources(state, env, classes, classing)
    return search_words(sources, names, with_lines), left_out


def split_name_keys(names):
    """Returns ({UTF-8 key: name}, word keys, sigil keys) for find_name_tokens."""
    keys = {name.encode("utf-8", "surrogateescape"): name for name in names}
    word_names = {key for key in keys if key.translate(NON_WORD_TO_SPACE) == key}
    return keys, word_names, keys.keys() - word_names


def search_words(sources, names, with_lines):
    """Returns the places of find_words in the (path, UTF-8 bytes) sources."""
    keys, word_names, sigil_names = split_name_keys(names)
    places = {}
    for path, content in sources:
        found = find_name_tokens(content, word_names, sigil_names)
        if not found:
            continue
        if not with_lines:
            for key in found:
                places.setdefault(keys[key], []).append((path, None))
            continue
        found_words, found_sigils = found & word_names, found & sigil_names
        for number, line in enumerate(content.split(b"\n"), 1):
            for key in find_name_tokens(line, found_words, found_sigils):
                places.setdefault(keys[key], []).append((path, number))
    return places


def print_left_out(left_out):
    """Prints the line that names the files a word search left out; nothing when it searched every file."""
    if left_out:
        labels = sorted(left_out, key=lambda label: (label == OVER_SIZE_LABEL, label))
        print("not searched: " + ", ".join(f"{label} ({left_out[label]})" for label in labels))


def build_code_pattern(syntax, hash_bracket_is_attribute):
    """Returns the regex that finds, in code, the next token that opens a comment, a string or another literal.

    Each alternative is a named group, in the order that settles two tokens starting at one place.
    """
    groups = []
    if syntax.form == "php":
        if hash_bracket_is_attribute:
            groups.append(("attribute", re.escape("#[")))
        groups.append(("heredoc", PHP_HEREDOC.pattern))
    if syntax.form == "rust":
        groups.append(("character", RUST_CHARACTER.pattern))
    openings = sorted((opening for opening, _closing in syntax.blocks), key=len, reverse=True)
    groups.append(("block", "|".join(map(re.escape, openings))))
    groups.append(("line", "|".join(map(re.escape, syntax.line_markers))))
    if syntax.form == "python":
        groups.append(("docstring", "\"\"\"|'''"))
    if syntax.form == "triple":
        groups.append(("raw", '"""'))
    if syntax.form == "csharp":
        groups.append(("raw", CSHARP_RAW_QUOTES.pattern))
        groups.append(("verbatim", re.escape('$@"') + "|" + re.escape('@$"') + "|" + re.escape('@"')))
    groups.append(("quote", "|".join(map(re.escape, syntax.quotes))))
    groups.append(("spanning", "|".join(map(re.escape, syntax.spanning_quotes))))
    groups.append(("rawquote", "|".join(map(re.escape, syntax.raw_quotes))))
    if syntax.form == "script":
        groups.extend([("template", "`"), ("slash", "/"), ("brace", "[{}]")])
    return re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in groups if pattern))


@functools.lru_cache(maxsize=None)
def get_code_pattern(syntax, hash_bracket_is_attribute):
    return build_code_pattern(syntax, hash_bracket_is_attribute)


@functools.lru_cache(maxsize=None)
def get_closing_pattern(closing, escapes, doubled):
    """Returns the regex that finds the end of a string or comment: its closing text, or an escape to skip."""
    alternatives = [re.escape(closing)]
    if doubled:
        alternatives.insert(0, re.escape(closing * 2))
    if escapes:
        alternatives.insert(0, r"\\.")
    return re.compile("|".join(alternatives))


@functools.lru_cache(maxsize=None)
def get_nested_block_pattern(opening, closing):
    return re.compile(f"{re.escape(opening)}|{re.escape(closing)}")


TEMPLATE_PART = re.compile(r"\\.|`|\$\{")


class OpenSpan:
    """A comment, string, heredoc, template literal or template interpolation that may run past its line."""

    def __init__(self, kind, closing="", opening="", escapes=True, doubled=False, spans=True, comment=False):
        self.kind = kind
        self.closing = closing
        self.opening = opening
        self.escapes = escapes
        self.doubled = doubled
        self.spans = spans
        self.comment = comment
        self.depth = 1


def find_regex_end(line, position):
    """Returns the position after the "/" that closes a regex literal whose body starts at position, else None."""
    in_class = False
    while position < len(line):
        character = line[position]
        if character == "\\":
            position += 2
            continue
        if character == "[":
            in_class = True
        elif character == "]":
            in_class = False
        elif character == "/" and not in_class:
            return position + 1
        position += 1
    return None


class SourceScanner:
    """Splits the lines of one source file into code and comment; comments and strings carry over lines."""

    def __init__(self, syntax, hash_bracket_is_attribute=True):
        self.syntax = syntax
        self.code_pattern = get_code_pattern(syntax, hash_bracket_is_attribute)
        self.block_closings = dict(syntax.blocks)
        self.open_spans = []
        self.code = []
        self.literals = []
        self.comments = []
        self.holds_comment = False
        self.starts_in_comment = False

    def scan_line(self, line):
        """Returns (code, holds a comment) of the next line: the code without comments and string contents.

        Afterwards, literals holds the line's string, template, heredoc and regex contents that the code leaves out,
        comments the line's comment parts with their markers, and starts_in_comment tells whether the line begins
        inside a block comment or docstring opened on an earlier line.
        """
        self.code, self.literals, self.comments, self.holds_comment, position = [], [], [], False, 0
        self.starts_in_comment = bool(self.open_spans) and self.open_spans[-1].comment
        if self.open_spans and self.open_spans[-1].kind == "heredoc":
            position = self.close_heredoc(line)
            if position is None:
                self.literals.append(line)
        while position is not None and position < len(line):
            span = self.open_spans[-1] if self.open_spans else None
            if span is None or span.kind == "interpolation":
                position = self.read_code(line, position)
            elif span.kind == "block":
                position = self.read_block(line, position, span)
            elif span.kind == "string":
                position = self.read_string(line, position, span)
            else:
                position = self.read_template(line, position)
        if self.open_spans and self.open_spans[-1].kind == "string" and not self.open_spans[-1].spans:
            self.open_spans.pop()
        return "".join(self.code), self.holds_comment

    def read_code(self, line, position):
        match = self.code_pattern.search(line, position)
        if not match:
            self.code.append(line[position:])
            return None
        self.code.append(line[position:match.start()])
        return self.open_token(line, match)

    def open_token(self, line, match):
        """Acts on a token the code pattern found; returns where reading goes on, or None at the line end."""
        kind, token, end = match.lastgroup, match.group(), match.end()
        if kind == "line":
            self.holds_comment = True
            self.comments.append(line[match.start():])
            return None
        if kind == "block":
            return self.open_comment(token, self.block_closings[token], end)
        if kind == "docstring" and not "".join(self.code).strip():
            return self.open_comment(token, token, end)
        if kind == "slash":
            return self.read_slash(line, match.start(), end)
        if kind == "brace":
            self.count_brace(token)
        elif kind == "template":
            self.open_spans.append(OpenSpan("template"))
        elif kind == "heredoc":
            self.open_spans.append(OpenSpan("heredoc", closing=match.group("heredoc_name")))
            token = '"'
        elif kind in ("docstring", "spanning"):
            self.open_spans.append(OpenSpan("string", closing=token))
        elif kind == "quote":
            self.open_spans.append(OpenSpan("string", closing=token, spans=False))
        elif kind in ("raw", "rawquote"):
            self.open_spans.append(OpenSpan("string", closing=token.lstrip("$"), escapes=False))
        elif kind == "verbatim":
            self.open_spans.append(OpenSpan("string", closing='"', escapes=False, doubled=True))
        self.code.append(token)
        return end

    def open_comment(self, opening, closing, end):
        self.holds_comment = True
        self.code.append(" ")
        self.comments.append(opening)
        self.open_spans.append(OpenSpan("block", closing=closing, opening=opening, comment=True))
        return end

    def read_slash(self, line, start, end):
        """Drops a regex literal's body; a "/" that divides stays code."""
        if REGEX_LITERAL_AFTER.search("".join(self.code)):
            regex_end = find_regex_end(line, end)
            if regex_end is not None:
                while regex_end < len(line) and line[regex_end].isalpha():
                    regex_end += 1
                self.code.append('""')
                self.literals.append(line[end:regex_end])
                return regex_end
        self.code.append(line[start:end])
        return end

    def count_brace(self, brace):
        span = self.open_spans[-1] if self.open_spans else None
        if span is None or span.kind != "interpolation":
            return
        span.depth += 1 if brace == "{" else -1
        if span.depth == 0:
            self.open_spans.pop()

    def read_block(self, line, position, span):
        self.holds_comment = self.holds_comment or span.comment
        if not self.syntax.nested_blocks:
            end = line.find(span.closing, position)
            if end < 0:
                self.comments.append(line[position:])
                return None
            self.open_spans.pop()
            self.comments.append(line[position:end + len(span.closing)])
            return end + len(span.closing)
        for match in get_nested_block_pattern(span.opening, span.closing).finditer(line, position):
            span.depth += 1 if match.group() == span.opening else -1
            if span.depth == 0:
                self.open_spans.pop()
                self.comments.append(line[position:match.end()])
                return match.end()
        self.comments.append(line[position:])
        return None

    def read_string(self, line, position, span):
        pattern = get_closing_pattern(span.closing, span.escapes, span.doubled)
        for match in pattern.finditer(line, position):
            if match.group() == span.closing:
                self.open_spans.pop()
                self.code.append(span.closing)
                self.literals.append(line[position:match.start()])
                return match.end()
        self.literals.append(line[position:])
        return None

    def read_template(self, line, position):
        for match in TEMPLATE_PART.finditer(line, position):
            if match.group() == "`":
                self.open_spans.pop()
                self.code.append("`")
                self.literals.append(line[position:match.start()])
                return match.end()
            if match.group() == "${":
                self.open_spans.append(OpenSpan("interpolation"))
                self.code.append("${")
                self.literals.append(line[position:match.start()])
                return match.end()
        self.literals.append(line[position:])
        return None

    def close_heredoc(self, line):
        """Returns the position after a heredoc's closing identifier at the line start, else None."""
        closing = self.open_spans[-1].closing
        stripped = line.lstrip()
        after = stripped[len(closing):len(closing) + 1]
        if not stripped.startswith(closing) or after.isalnum() or after == "_":
            return None
        self.open_spans.pop()
        self.code.append('"')
        return len(line) - len(stripped) + len(closing)


def scan_source_lines(path, text, hash_bracket_is_attribute=True):
    """Yields (line number, code, holds a comment) for each line of a source file.

    The code drops every comment and the content of string, template and regex literals; a Python docstring counts
    as a comment. hash_bracket_is_attribute tells whether "#[" opens a PHP 8 attribute rather than a comment.
    """
    scanner = make_scanner(path, hash_bracket_is_attribute)
    for number, line in enumerate(text.split("\n"), 1):
        code, holds_comment = scanner.scan_line(line)
        yield number, code, holds_comment


def make_scanner(path, hash_bracket_is_attribute=True):
    """Returns a SourceScanner for the language of the path's suffix."""
    suffix = os.path.splitext(path)[1].lower()
    return SourceScanner(SOURCE_SYNTAX.get(suffix, UNKNOWN_SYNTAX), hash_bracket_is_attribute)


def read_php_major_version(composer_text):
    """Returns the lowest PHP major version that a composer.json requires, or None when it names none."""
    with contextlib.suppress(json.JSONDecodeError, AttributeError, TypeError):
        version = PHP_VERSION.search(json.loads(composer_text).get("require", {}).get("php", ""))
        return int(version.group()) if version else None
    return None


def has_php_attributes(state, path, folder_answers):
    """Tells whether "#[" opens an attribute in the PHP file: its nearest composer.json allows PHP below 8, or not.

    Without a composer.json, or one that names no PHP version, PHP 8 is assumed. folder_answers caches the answer
    per folder across calls.
    """
    folder = get_folder(path)
    walked = []
    answer = True
    while folder not in folder_answers:
        walked.append(folder)
        composer = read_head_text(state, posixpath.join(folder, "composer.json").removeprefix("./"))
        major = read_php_major_version(composer) if composer is not None else None
        if composer is not None or folder == ".":
            answer = major is None or major >= 8
            break
        folder = get_folder(folder)
    else:
        answer = folder_answers[folder]
    folder_answers.update(dict.fromkeys(walked, answer))
    return answer


def scan_head_lines(state, path, text, folder_answers):
    """Yields scan_source_lines of a file at the reviewed state, with the PHP version of its project."""
    yield from scan_source_lines(path, text, reads_hash_bracket_as_attribute(state, path, folder_answers))


def reads_hash_bracket_as_attribute(state, path, folder_answers):
    """Tells whether "#[" opens an attribute in the file: in every file but PHP below version 8."""
    return has_php_attributes(state, path, folder_answers) if path.lower().endswith(".php") else True


def find_matching_parenthesis(tokens, start, step):
    """Returns the index of the parenthesis that closes (step 1) or opens (step -1) the one at start, else the end."""
    depth = 0
    position = start
    while 0 <= position < len(tokens):
        depth += {"(": step, ")": -step}.get(tokens[position], 0)
        if depth == 0:
            return position
        position += step
    return position


def find_arrow_parameters_end(tokens, arrow):
    """Returns the index of the ")" that closes the parameters of the arrow function at index arrow, else None.

    A TypeScript return type may stand between them: `(input: string): number =>`.
    """
    for position in range(arrow - 1, -1, -1):
        token = tokens[position]
        if token == ")" and (position == arrow - 1 or tokens[position + 1] == ":"):
            return position
        if token in ("=", ";", "{", "=>"):
            return None
    return None


def list_parameter_names(tokens, words=LANGUAGE_WORDS):
    """Returns the parameter names in the parentheses after a defining word or before "=>"."""
    names = []
    for index, token in enumerate(tokens):
        if token in DEFINING_WORDS and "(" in tokens[index:]:
            opening = tokens.index("(", index)
            closing = find_matching_parenthesis(tokens, opening, 1)
        elif token == "=>" and index and find_arrow_parameters_end(tokens, index) is not None:
            closing = find_arrow_parameters_end(tokens, index)
            opening = find_matching_parenthesis(tokens, closing, -1)
        else:
            continue
        depth = 0
        for position in range(max(opening + 1, 1), min(closing, len(tokens) - 1)):
            name = tokens[position]
            depth += {"(": 1, ")": -1}.get(name, 0)
            is_name = WORD_TOKEN.fullmatch(name) and name not in words
            if depth == 0 and is_name and tokens[position - 1] in PARAMETER_OPENERS \
                    and tokens[position + 1] in PARAMETER_ENDS:
                names.append(name)
    return names


def is_declared_at(tokens, index, code):
    """Tells whether the name token at index sits where a declaration puts the name it declares."""
    name = tokens[index]
    before = tokens[index - 1] if index else None
    earlier = tokens[index - 2] if index > 1 else None
    after = tokens[index + 1] if index + 1 < len(tokens) else None
    if before in (None, ";", "{"):
        return after in ("=", ":=") or (before is None and after == ":")
    if after == "=" and (before == "." and earlier in ("self", "this") or before == ">" and earlier == "-"
                         and index > 2 and tokens[index - 3] == "$this"):
        return True
    if before == "as":
        return name.startswith("$")
    if WORD_TOKEN.fullmatch(before) and not before.startswith("$"):
        return before in DECLARING_WORDS or before not in LANGUAGE_WORDS
    if after == "=>":
        return before != "."
    if after not in DECLARATION_ENDS:
        return False
    if before == ">":
        return re.search(r"\w<", code) is not None
    if before == "]":
        return earlier == "["
    return before == "?" and re.search(rf"\w\?\s+{re.escape(name)}\b", code) is not None


@functools.cache
def is_word_token(token):
    """Tells whether a code token is a word; cached, since a file asks about the same few tokens again and again."""
    return WORD_TOKEN.fullmatch(token) is not None


def is_name_token(token, words):
    return token is not None and is_word_token(token) and token not in words


def is_type_end(tokens, words):
    """Tells whether the tokens end with a type, so that a name after them is declared (C# `List<int> items`)."""
    last = tokens[-1] if tokens else None
    if last is None:
        return False
    if WORD_TOKEN.fullmatch(last):
        return not last.startswith("$") and (last not in words or last in CSHARP_TYPE_WORDS)
    if last == ">":
        return "<" in tokens
    if last == "]":
        return len(tokens) > 1 and tokens[-2] == "["
    return last == "?" and len(tokens) > 1 and WORD_TOKEN.fullmatch(tokens[-2]) is not None


class OpenBlock:
    """A "{" still open: its kind and the parenthesis depth to restore when it closes."""

    def __init__(self, kind, parenthesis_depth):
        self.kind = kind
        self.parenthesis_depth = parenthesis_depth


class DeclarationReader:
    """Finds the names the lines of one source file declare, with the kind of each declaration.

    Kinds: type, function, method, parameter, field, constant, variable. Brace languages keep a stack of the open
    blocks with their kind: member (class, interface or type body), enum, literal (object literal, array or
    initializer), pattern (destructuring), namespace and code. Python keeps the indents of open class bodies.
    """

    def __init__(self, path):
        self.language = LANGUAGE_BY_SUFFIX.get(os.path.splitext(path)[1].lower(), "other")
        self.words = WORDS_BY_LANGUAGE[self.language]
        self.blocks = []
        self.statement = []
        self.pending_block = None
        self.parenthesis_depth = 0
        self.parameter_depth = None
        self.python_classes = []

    def read_line(self, code):
        """Returns [(name, kind), ...] of the names one line of code declares, each name once."""
        tokens = CODE_TOKEN.findall(code)
        if self.language == "python":
            found = self.read_python_line(code, tokens)
            found += [(name, "parameter") for name in list_parameter_names(tokens, self.words)]
        elif self.language != "script" and code.lstrip().startswith("#"):
            found = []
        else:
            found = self.read_brace_line(tokens, code)
        kinds = {}
        for name, kind in found:
            if kind in ("variable", "field") and ALL_CAPITALS.fullmatch(name):
                kind = "constant"
            kinds.setdefault(name, kind)
        return list(kinds.items())

    def read_python_line(self, code, tokens):
        depth_at_start = self.parenthesis_depth
        self.parenthesis_depth = max(0, depth_at_start + sum(OPENING_BRACKETS.get(token, 0) for token in tokens))
        if not tokens:
            return []
        found = []
        if depth_at_start == 0:
            is_member = self.enter_python_line(len(code) - len(code.lstrip()), tokens[0])
            found += self.read_python_statement(tokens, is_member)
        return found + self.read_python_bindings(tokens)

    def enter_python_line(self, indent, first_token):
        """Follows the open class bodies; tells whether the line sits directly in a class body."""
        while self.python_classes and indent <= self.python_classes[-1][0]:
            self.python_classes.pop()
        is_member = False
        if self.python_classes:
            body = self.python_classes[-1]
            if body[1] is None:
                body[1] = indent
            is_member = indent == body[1]
        if first_token == "class":
            self.python_classes.append([indent, None])
        return is_member

    def read_python_statement(self, tokens, is_member):
        """Returns the names a Python statement declares: class, def, type alias or assignment targets."""
        start = 1 if tokens[0] == "async" and len(tokens) > 1 else 0
        first = tokens[start]
        name = tokens[start + 1] if len(tokens) > start + 1 else None
        if first == "class" and is_name_token(name, self.words):
            return [(name, "type")]
        if first == "def" and is_name_token(name, self.words):
            return [(name, "method" if is_member else "function")]
        if first == "type" and is_name_token(name, self.words) and tokens[start + 2:start + 3] in (["="], ["["]):
            return [(name, "type")]
        if first in self.words and first != "self":
            return []
        target_kind = "field" if is_member else "variable"
        found = []
        for target in split_assignment_targets(tokens):
            if len(target) == 3 and target[:2] == ["self", "."]:
                found.append((target[2], "field"))
            else:
                found += [(name, target_kind) for name in list_target_names(target, self.words)]
        return found

    def read_python_bindings(self, tokens):
        """Returns the names bound anywhere in a line: for targets, as targets, := targets, lambda parameters."""
        found = []
        for index, token in enumerate(tokens):
            if token == "for" and "in" in tokens[index:]:
                target = tokens[index + 1:tokens.index("in", index)]
                found += [(name, "variable") for name in list_target_names(target, self.words)]
            elif token == "as" and index + 1 < len(tokens) and is_name_token(tokens[index + 1], self.words):
                found.append((tokens[index + 1], "variable"))
            elif token == ":=" and index and is_name_token(tokens[index - 1], self.words):
                found.append((tokens[index - 1], "variable"))
            elif token == "lambda" and ":" in tokens[index:]:
                parameters = tokens[index + 1:tokens.index(":", index)]
                found += [(name, "parameter") for name in list_target_names(parameters, self.words)]
        return found

    def read_brace_line(self, tokens, code):
        found = []
        arrow_parameters = set(list_parameter_names(tokens, self.words))
        for index, token in enumerate(tokens):
            after = tokens[index + 1] if index + 1 < len(tokens) else None
            if token == "{":
                self.open_block()
            elif token == "}":
                self.close_block()
            elif token == ";" and self.parenthesis_depth == 0:
                self.end_statement()
            else:
                if is_name_token(token, self.words):
                    if token in arrow_parameters:
                        kind = "parameter"
                    elif self.language == "other":
                        kind = self.find_other_kind(tokens, index, code)
                    else:
                        kind = self.find_kind(token, after)
                    if kind:
                        found.append((token, kind))
                self.follow_token(token, after)
        return found

    def follow_token(self, token, after):
        """Keeps the parenthesis depth, the parameter list and the kind of the next block up to date."""
        previous = self.statement[-1] if self.statement else None
        if token in ("(", "["):
            self.parenthesis_depth += 1
        elif token in (")", "]"):
            self.parenthesis_depth = max(0, self.parenthesis_depth - 1)
            if self.parameter_depth and self.parenthesis_depth < self.parameter_depth:
                self.parameter_depth = None
        if token in TYPE_WORDS and previous not in (":", ",", "."):
            self.pending_block = "enum" if token == "enum" else "member"
        elif token == "type" and self.language == "script" and self.statement in SCRIPT_STATEMENT_PREFIXES \
                and is_name_token(after, set()):
            self.pending_block = "member"
        elif token in ("namespace", "module") and not self.statement:
            self.pending_block = "namespace"
        self.statement.append(token)

    def open_block(self):
        previous = self.statement[-1] if self.statement else None
        context = self.blocks[-1].kind if self.blocks else None
        if self.pending_block:
            kind = self.pending_block
        elif self.language == "script" and (previous in DECLARATORS or context == "pattern" and previous in
                                            ("{", ",", ":")):
            kind = "pattern"
        elif previous in LITERAL_OPENERS or (self.language != "script" and "new" in self.statement) \
                or (self.language == "script" and self.statement[:1] in (["import"], ["export"])
                    and previous in MODULE_LIST_OPENERS):
            kind = "literal"
        elif previous == ":" and self.language == "script":
            # A type literal after an annotation, unless the colon ends a case label or a literal key.
            if self.statement[:1] in (["case"], ["default"]):
                kind = "code"
            else:
                kind = "literal" if context == "literal" else "member"
        else:
            kind = "code"
        self.blocks.append(OpenBlock(kind, self.parenthesis_depth))
        self.pending_block = None
        if kind in ("literal", "pattern"):
            self.statement.append("{")
        else:
            self.statement = []
            self.parenthesis_depth = 0

    def close_block(self):
        block = self.blocks.pop() if self.blocks else OpenBlock("code", 0)
        if block.kind in ("literal", "pattern"):
            self.statement.append("}")
            return
        self.parenthesis_depth = block.parenthesis_depth
        self.end_statement()

    def end_statement(self):
        self.statement = []
        self.pending_block = None
        self.parameter_depth = None

    def start_parameter_list(self):
        self.parameter_depth = self.parenthesis_depth + 1

    def find_kind(self, name, after):
        """Returns the kind of declaration the name token makes in C#, TypeScript or PHP, else None."""
        statement = self.statement
        previous = statement[-1] if statement else None
        context = self.blocks[-1].kind if self.blocks else None
        if after == "=" and (statement[-2:] in (["this", "."], ["self", "."]) or statement[-3:] == ["$this", "-", ">"]):
            return "field"
        if previous in (".", "::") or statement[-2:] == ["-", ">"]:
            return None
        if self.is_directive(context):
            return "variable" if previous == "as" and self.language == "script" else None
        if previous in TYPE_WORDS and statement[-2:-1] not in ([":"], [","], ["."]):
            return "type"
        if self.language == "script" and previous == "type" and statement[:-1] in SCRIPT_STATEMENT_PREFIXES:
            return "type"
        if previous in DEFINING_WORDS or statement[-2:] == ["function", "*"]:
            if after == "(":
                self.start_parameter_list()
            return "method" if context == "member" else "function"
        if self.parameter_depth and self.parenthesis_depth >= self.parameter_depth:
            return "parameter" if self.is_parameter(name, previous, after) else None
        if after == "=>" and self.language != "php" and previous in (None, "(", ",", "=", "async", "return"):
            return "parameter"
        if context == "literal":
            return self.find_literal_method(previous, after)
        if context == "enum":
            return "constant" if previous in (None, ",") and after in ("=", ",", "}", None) else None
        if self.language == "php":
            return self.find_php_kind(name, previous, after, context)
        if self.language == "script":
            return self.find_script_kind(name, previous, after, context)
        return self.find_csharp_kind(after, context)

    def find_literal_method(self, previous, after):
        """Object literal keys declare nothing, except a method written in the literal: `start(controller) {`."""
        is_method = self.language == "script" and after == "(" and previous in ("{", ",", "async", "get", "set")
        if not is_method:
            return None
        self.start_parameter_list()
        return "method"

    def is_directive(self, context):
        """Tells whether the statement imports or names a namespace rather than declaring something."""
        first = self.statement[0] if self.statement else None
        if self.language == "script":
            return first in ("import", "export") and ("from" in self.statement or first == "import")
        return first in DIRECTIVE_WORDS and context in (None, "namespace", "member")

    def is_parameter(self, name, previous, after):
        if after not in PARAMETER_ENDS:
            return False
        if previous in PARAMETER_OPENERS or previous in SCRIPT_MEMBER_MODIFIERS:
            return True
        if self.language == "php":
            return name.startswith("$")
        return self.language == "csharp" and is_type_end(self.statement, self.words)

    def find_script_kind(self, name, previous, after, context):
        statement = self.statement
        if context == "member" and all(token in SCRIPT_MEMBER_MODIFIERS for token in statement):
            if after == "(":
                self.start_parameter_list()
            if name == "constructor":
                return None
            if after in ("(", "<"):
                return "method"
            return "field" if after in ("?", ":", "=", ";", "!", ",", None) else None
        declarators = [index for index, token in enumerate(statement) if token in DECLARATORS]
        if declarators:
            rest = statement[declarators[-1] + 1:]
            if not rest:
                return "constant" if statement[declarators[-1]] == "const" and not self.blocks else "variable"
            if context == "pattern" or rest[0] == "[":
                in_pattern = previous in ("{", ",", "[", ":", "...") and after in (",", "}", "]", "=", None)
                return "variable" if in_pattern and "=" not in rest else None
            balance = sum(OPENING_BRACKETS.get(token, 0) for token in rest)
            return "variable" if previous == "," and balance == 0 and after in ("=", ",", ";", ":", None) else None
        if previous == "(" and statement[-2:-1] == ["catch"]:
            return "variable"
        return None

    def find_php_kind(self, name, previous, after, context):
        if previous == "const":
            return "constant"
        if not name.startswith("$"):
            return None
        if previous == "as" or (previous == "=>" and "as" in self.statement):
            return "variable"
        is_member = context == "member" and "function" not in self.statement
        if after == "=":
            return "field" if is_member else "variable"
        if is_member and after in (";", ",") and all(token in PHP_MEMBER_MODIFIERS or is_name_token(token, set())
                                                     for token in self.statement):
            return "field"
        if after == ")" and "catch" in self.statement and is_type_end(self.statement, self.words):
            return "variable"
        return None

    def find_csharp_kind(self, after, context):
        is_constructor = all(token in self.words and token not in CSHARP_TYPE_WORDS for token in self.statement)
        if context == "member" and after == "(" and is_constructor:
            self.start_parameter_list()
            return None
        if not is_type_end(self.statement, self.words) or after not in DECLARATION_ENDS | {"<"}:
            return None
        if after in ("(", "<"):
            if after == "(":
                self.start_parameter_list()
            return "method" if context == "member" else "function"
        if "const" in self.statement:
            return "constant"
        return "field" if context == "member" else "variable"

    def find_other_kind(self, tokens, index, code):
        """Returns the kind of a declaration in a language without rules of its own, by the shared pattern."""
        if not is_declared_at(tokens, index, code):
            return None
        previous = tokens[index - 1] if index else None
        context = self.blocks[-1].kind if self.blocks else None
        if previous in TYPE_WORDS:
            return "type"
        if previous in DEFINING_WORDS:
            return "method" if context == "member" else "function"
        return "field" if context == "member" else "variable"


def split_assignment_targets(tokens):
    """Returns the target token lists of a Python assignment line (`a, b = c = value`), or of an annotation."""
    targets, start, depth = [], 0, 0
    for index, token in enumerate(tokens):
        depth += OPENING_BRACKETS.get(token, 0)
        is_assignment = token == "=" and depth == 0 and (not index or tokens[index - 1] not in AUGMENTING_OPERATORS)
        if is_assignment:
            targets.append(tokens[start:index])
            start = index + 1
    if not targets and len(tokens) > 1 and tokens[1] == ":":
        targets.append(tokens[:1])
    return [target[:target.index(":")] if ":" in target else target for target in targets]


def list_target_names(target, words):
    """Returns the bare names of a target list such as `a, *b` or `a, (b, [c])`; `a.b` and `a[i]` bind no name."""
    names = []
    # One entry per open bracket: True for a nested target list, False for a subscript or call.
    groups = []
    for index, token in enumerate(target):
        left = target[index - 1] if index else None
        right = target[index + 1] if index + 1 < len(target) else None
        if token in ("(", "["):
            groups.append(left in TARGET_LIST_STARTS)
        elif token in (")", "]"):
            if groups:
                groups.pop()
        elif all(groups) and is_name_token(token, words) and left in TARGET_LIST_STARTS + ("**",) \
                and right in (None, ")", "]", ","):
            names.append(token)
    return names


def list_declared_names(path, scanned_lines):
    """Yields (line number, name, kind) of the declarations in the scanned lines of one source file.

    scanned_lines are the (line number, code, holds a comment) tuples of scan_source_lines.
    """
    reader = DeclarationReader(path)
    for number, code, _holds_comment in scanned_lines:
        for name, kind in reader.read_line(code):
            yield number, name, kind


def find_declared_names(state, paths):
    """Returns {(name, kind): ["path:line", ...]} of the declarations in the files at the reviewed state."""
    names = {}
    php_folder_answers = {}
    for path in paths:
        text = read_head_text(state, path) or ""
        for number, name, kind in list_declared_names(path, scan_head_lines(state, path, text, php_folder_answers)):
            names.setdefault((name, kind), []).append(format_place(path, number))
    return names


def read_changed_sides(state, paths, sign, env):
    """Yields (path, side path, text, changed line numbers) of each file with added ("+") or deleted ("-") lines.

    Added lines are read in the reviewed state; deleted lines in the base, under the old path of a renamed file.
    env is the snapshot index of a diff review, or None.
    """
    root = Path(state["root"])
    renames = get_rename_sources(state)
    for path in paths:
        diff = read_line_diff(root, state["mode"], state["base"], state["head"], path, env, renames.get(path))
        changed = {number for number, _line in list_diff_lines(diff, sign)}
        if not changed:
            continue
        if sign == "+":
            yield path, path, read_head_text(state, path) or "", changed
        else:
            side_path = renames.get(path, path)
            yield path, side_path, read_blob_text(root, f"{state['base']}:{side_path}", env), changed


def find_changed_declarations(state, paths, sign, env):
    """Returns {(name, kind): ["path:line", ...]} of the declarations on the added ("+") or deleted ("-") lines.

    Each file is scanned whole, so a line keeps the string and comment state of the lines above it.
    """
    php_folder_answers = {}
    names = {}
    for path, side_path, text, changed in read_changed_sides(state, paths, sign, env):
        for number, name, kind in list_declared_names(path, scan_head_lines(state, path, text, php_folder_answers)):
            if number in changed:
                names.setdefault((name, kind), []).append(format_place(side_path, number))
    return names


def find_deleted_literals(state, paths, env):
    """Returns the string literals on deleted lines of STALE_LITERAL_MIN_LENGTH or more characters, a word
    character among them and no whitespace, each once, in the order found; literals with whitespace are prose
    that prose comments repeat by chance."""
    literals = {}
    php_folder_answers = {}
    for path, _side_path, text, changed in read_changed_sides(state, paths, "-", env):
        scanner = make_scanner(path, reads_hash_bracket_as_attribute(state, path, php_folder_answers))
        for number, line in enumerate(text.split("\n"), 1):
            scanner.scan_line(line)
            if number not in changed:
                continue
            for literal in scanner.literals:
                is_word_like = re.search(r"\w", literal) and not re.search(r"\s", literal)
                if len(literal) >= STALE_LITERAL_MIN_LENGTH and is_word_like:
                    literals.setdefault(literal, None)
    return list(literals)


def list_diff_hunks(diff):
    """Returns [(deleted, added, head start)] per hunk of a one-file diff made with -U0.

    deleted and added are the (line number, text) lists of the hunk's lines, deleted lines with base numbers and
    added lines with head numbers. head start is the head number in the hunk header: for a hunk without added
    lines, the head line after which the lines were deleted.
    """
    hunks = []
    numbers = None
    for line in map(decode_source_line, diff.split(b"\n")):
        header = HUNK_HEADER.match(line)
        if header:
            numbers = {"-": int(header.group(1)), "+": int(header.group(2))}
            hunks.append(([], [], numbers["+"]))
        elif numbers is not None and line[:1] in numbers:
            sign = line[0]
            hunks[-1][0 if sign == "-" else 1].append((numbers[sign], line[1:]))
            numbers[sign] += 1
    return hunks


def pair_renamed_lines(deleted, added):
    """Yields (old name, new name, added line number) for each deleted line that pairs with an added line of the
    same hunk: equal token count, and the only difference one name token replaced by another name token."""
    added_by_length = {}
    for number, text in added:
        tokens = CODE_TOKEN.findall(text)
        added_by_length.setdefault(len(tokens), []).append((number, tokens))
    used = set()
    for _number, text in deleted:
        old_tokens = CODE_TOKEN.findall(text)
        for number, new_tokens in added_by_length.get(len(old_tokens), []):
            if number in used:
                continue
            changes = {(old, new) for old, new in zip(old_tokens, new_tokens) if old != new}
            if len(changes) != 1:
                continue
            old, new = changes.pop()
            if is_name_token(old, LANGUAGE_WORDS) and is_name_token(new, LANGUAGE_WORDS):
                used.add(number)
                yield old, new, number
                break


def find_renamed_names(state, paths, env):
    """Returns {old name: (new name, [(path, line number), ...])} of the names that pair_renamed_lines renames
    in the files under review, kept only when every pair renames the old name to the same new name."""
    root = Path(state["root"])
    renames = get_rename_sources(state)
    new_names = {}
    for path in paths:
        diff = read_line_diff(root, state["mode"], state["base"], state["head"], path, env, renames.get(path))
        for deleted, added, _head_start in list_diff_hunks(diff):
            for old, new, number in pair_renamed_lines(deleted, added):
                new_names.setdefault(old, {}).setdefault(new, []).append((path, number))
    return {old: next(iter(news.items())) for old, news in new_names.items() if len(news) == 1}


def count_uses(declared, head_places, classing):
    """Returns {name: (lines, lines in test files)} of the head lines that hold each name, the lines that declare
    it left out; declared is that of find_changed_declarations or find_declared_names."""
    declaration_places = {}
    for (name, _kind), places in declared.items():
        declaration_places.setdefault(name, set()).update(places)
    uses = {}
    for name, places in head_places.items():
        use_paths = [path for path, number in places if format_place(path, number) not in declaration_places[name]]
        test_count = sum(classing.classify(path).name == "test" for path in use_paths)
        uses[name] = (len(use_paths), test_count)
    return uses


def format_uses(kind, uses):
    """Returns the uses column of a name line: empty for parameters and variables, whose uses stay in one unit."""
    if kind not in UNIT_KINDS:
        return ""
    count, test_count = uses
    return f"  uses {count}, {test_count} in tests" if count else "  uses 0"


def find_function_extents(path, text, hash_bracket_is_attribute=True):
    """Returns a FunctionExtent per function or method of one source file whose body could be found.

    A Python body runs from the def line to the last line indented deeper; a brace body from the line of the
    name to its closing brace, or to the ";" of an expression body after "=>". A declaration without a body is
    left out.
    """
    scanned = list(scan_source_lines(path, text, hash_bracket_is_attribute))
    codes = [code for _number, code, _holds_comment in scanned]
    declarations = list(list_declared_names(path, scanned))
    is_python = LANGUAGE_BY_SUFFIX.get(os.path.splitext(path)[1].lower()) == "python"
    extents = []
    for start, name, kind in declarations:
        if kind not in ("function", "method"):
            continue
        body = find_python_body(codes, start) if is_python else find_brace_body(codes, start, name)
        if body is None:
            continue
        header_end, end = body
        parameters = [found for line, found, found_kind in declarations
                      if found_kind == "parameter" and start <= line <= header_end]
        inside = {}
        for line, found, found_kind in declarations:
            if header_end < line <= end:
                inside.setdefault(found, (line, found, found_kind))
        extents.append(FunctionExtent(start, end, name, list(dict.fromkeys(parameters)), list(inside.values())))
    return extents


def find_python_body(codes, start):
    """Returns (last header line, last body line) of the def on line start; codes are the scanned code lines."""
    first = codes[start - 1]
    indent = len(first) - len(first.lstrip())
    depth = 0
    header_end = start
    for header_end in range(start, len(codes) + 1):
        depth += sum(OPENING_BRACKETS.get(token, 0) for token in CODE_TOKEN.findall(codes[header_end - 1]))
        if depth <= 0:
            break
    end = header_end
    for line in range(header_end + 1, len(codes) + 1):
        code = codes[line - 1]
        if not code.strip():
            continue
        if len(code) - len(code.lstrip()) <= indent:
            break
        end = line
    return header_end, end


def find_brace_body(codes, start, name):
    """Returns (line of the body opening, last body line) of the function named on line start, or None when the
    declaration ends in ";" without "=>" or the name is not on the line."""
    tokens = CODE_TOKEN.findall(codes[start - 1])
    if name not in tokens:
        return None
    parenthesis_depth = 0
    brace_depth = 0
    header_end = None
    arrow_line = None
    following = tokens[tokens.index(name) + 1:]
    for line in range(start, len(codes) + 1):
        for token in following:
            if header_end is not None:
                brace_depth += {"{": 1, "}": -1}.get(token, 0)
                if brace_depth == 0:
                    return header_end, line
            elif token in ("(", "["):
                parenthesis_depth += 1
            elif token in (")", "]"):
                parenthesis_depth -= 1
            elif parenthesis_depth == 0 and token == "=>":
                arrow_line = line
            elif parenthesis_depth == 0 and token == ";":
                return (arrow_line, line) if arrow_line else None
            elif parenthesis_depth == 0 and token == "{":
                header_end = line
                brace_depth = 1
        following = CODE_TOKEN.findall(codes[line]) if line < len(codes) else []
    return None


def list_changed_functions(state, paths, env):
    """Returns [(path, FunctionExtent, added line numbers)] of the functions in the reviewed state that hold an
    added line or the place of a deletion."""
    root = Path(state["root"])
    renames = get_rename_sources(state)
    php_folder_answers = {}
    functions = []
    for path in paths:
        diff = read_line_diff(root, state["mode"], state["base"], state["head"], path, env, renames.get(path))
        hunks = list_diff_hunks(diff)
        added = {number for _deleted, lines, _head_start in hunks for number, _text in lines}
        changed = added | {max(head_start, 1) for _deleted, lines, head_start in hunks if not lines}
        if not changed:
            continue
        text = read_head_text(state, path) or ""
        hash_bracket_is_attribute = reads_hash_bracket_as_attribute(state, path, php_folder_answers)
        for extent in find_function_extents(path, text, hash_bracket_is_attribute):
            if any(extent.start <= number <= extent.end for number in changed):
                functions.append((path, extent, added))
    return functions


def print_changed_functions(functions):
    print(f"changed functions: {len(functions)}")
    for path, extent, added in functions:
        changed = sum(extent.start <= number <= extent.end for number in added)
        size = extent.end - extent.start + 1
        print(f"  {format_path(path)}:{extent.start}-{extent.end}  {extent.name}({', '.join(extent.parameters)})  "
              f"changed {changed} of {size} lines")
        for number, name, kind in extent.inside:
            if number not in added:
                print(f"    {name}  {kind}")


def open_review_index(state):
    """Returns the snapshot index context of a git review outside merge request mode, else a context of None."""
    if state["root_kind"] == "git" and state["mode"] != "mr":
        return open_snapshot_index(Path(state["root"]))
    return contextlib.nullcontext()


def print_renamed(renamed, file_renames):
    """Prints the renamed names and files, nothing when there are none."""
    if not renamed and not file_renames:
        return
    print(f"renamed: {len(renamed)} names, {len(file_renames)} files")
    for old, (new, places) in renamed.items():
        print(f"  {old} -> {new}  ({len(places)} lines)  {format_place(*places[0])}")
    for path, old_path in file_renames.items():
        print(f"  {format_path(old_path)} -> {format_path(path)}")


def print_over_size(left_out):
    """Prints the "not searched" line for the files over 2 MB only, when the other classes were left out by choice."""
    print_left_out({label: count for label, count in left_out.items() if label == OVER_SIZE_LABEL})


def run_new_names(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if arguments.nearby and state["mode"] == "whole":
        raise ReviewError("a whole review has no changed lines; leave out --nearby")
    paths = list_listing_paths(work, state, arguments.group)
    classing = create_review_classing(work, state)
    renamed = {}
    with open_review_index(state) as env:
        if arguments.nearby:
            print_changed_functions(list_changed_functions(state, paths, env))
            return
        if state["mode"] == "whole":
            declared = find_declared_names(state, paths)
        else:
            declared = find_changed_declarations(state, paths, "+", env)
            renamed = find_renamed_names(state, paths, env)
        unit_names = {name for name, kind in declared if kind in UNIT_KINDS}
        head_places, head_left_out = find_head_words(state, env, unit_names, CODE_CLASSES, classing,
                                                     with_lines=True)
    uses = count_uses(declared, head_places, classing)
    if state["mode"] == "whole":
        print(f"declared names: {len(declared)} in {len(paths)} files")
        for (name, kind), places in declared.items():
            print(f"  {name}  {kind}{format_uses(kind, uses.get(name, (0, 0)))}  {format_places(places)}")
        print_over_size(head_left_out)
        return
    names = {name for name, _kind in declared}
    base_places, left_out = find_words(Path(state["root"]), state["base"], names, classing)
    print(f"new names: {len(declared)} declared on added lines, {len(names - base_places.keys())} new words")
    for (name, kind), places in declared.items():
        base_files = len(base_places.get(name, []))
        mark = f"word in base ({base_files} files)" if base_files else "new word"
        print(f"  {name}  {kind}  {mark}{format_uses(kind, uses.get(name, (0, 0)))}  {format_places(places)}")
    print_renamed(renamed, {path: old for path, old in get_rename_sources(state).items() if path in paths})
    print_left_out(left_out)


def list_comment_units(path, text, hash_bracket_is_attribute=True):
    """Returns the CommentUnits of one source file in line order.

    A unit is one block comment or docstring, or a run of consecutive lines that hold only a line comment; a line
    comment after code is a unit of its own. Its text is the stripped source line of its first line that holds
    comment text besides markers, or of its first line when none does.
    """
    scanner = make_scanner(path, hash_bracket_is_attribute)
    lines = text.split("\n")
    units = []
    open_run = None
    for number, line in enumerate(lines, 1):
        code, holds_comment = scanner.scan_line(line)
        if not holds_comment:
            open_run = None
            continue
        comment = "".join(scanner.comments)
        is_line_comment = comment.startswith(scanner.syntax.line_markers) if scanner.syntax.line_markers else False
        is_comment_only = not code.strip()
        if scanner.starts_in_comment and units:
            unit = units[-1]
        elif is_line_comment and is_comment_only and open_run is not None and open_run[1] == number - 1:
            unit = open_run
        else:
            unit = [number, number, [], None]
            units.append(unit)
        unit[1] = number
        unit[2].append(comment)
        if unit[3] is None and strip_comment_markers(comment):
            unit[3] = number
        open_run = unit if is_line_comment and is_comment_only else None
    return [
        CommentUnit(path, first, last, categorize_comment(texts, index == 0), lines[(text_line or first) - 1].strip())
        for index, (first, last, texts, text_line) in enumerate(units)
    ]


def categorize_comment(texts, is_first_unit):
    """Returns the category of a comment unit from its comment texts, first match winning: directive (one-line
    lint and compiler controls, or annotations alone such as `@dataProvider cases`), license (copyright, licence
    or generated-file words in the first unit of a file), code (commented-out code), task, doc (doc comment forms),
    inline."""
    joined = "\n".join(texts)
    content = [line for line in map(strip_comment_markers, texts) if line]
    if len(texts) == 1 and DIRECTIVE_COMMENT.search(joined):
        return "directive"
    if content and all(ANNOTATION_LINE.fullmatch(line) for line in content):
        return "directive"
    if is_first_unit and LICENSE_COMMENT.search(joined):
        return "license"
    if content and all(map(is_code_comment_line, content)):
        return "code"
    if TASK_COMMENT.search(joined):
        return "task"
    if texts[0].lstrip().startswith(DOC_COMMENT_OPENINGS):
        return "doc"
    return "inline"


def strip_comment_markers(text):
    """Returns a comment text without its opening and closing markers and surrounding whitespace."""
    return COMMENT_MARKERS.fullmatch(text).group(1)


def is_code_comment_line(line):
    """Tells whether a comment line reads as code: it ends like a statement or a call, or starts with a language
    word and holds an operator or bracket, and it holds no run of 4 or more plain words."""
    if PLAIN_WORD_RUN.search(line):
        return False
    if line.endswith((";", "{", "}")) or line.endswith(")") and CALL_OPENING.search(line):
        return True
    first_word = WORD_TOKEN.match(line)
    return bool(first_word and first_word.group() in LANGUAGE_WORDS and CODE_PUNCTUATION.search(line))


def find_comment_units(state, paths, env):
    """Returns the CommentUnits of the files under review; outside a whole review only those touching an added
    line."""
    php_folder_answers = {}
    units = []
    for path in paths:
        text = read_head_text(state, path) or ""
        file_units = list_comment_units(path, text, reads_hash_bracket_as_attribute(state, path, php_folder_answers))
        if state["mode"] != "whole":
            added = list_added_line_numbers(state, path, env)
            file_units = [unit for unit in file_units if not added.isdisjoint(range(unit.first, unit.last + 1))]
        units += file_units
    return units


def format_comment_unit(unit):
    lines = f"-{unit.last}" if unit.last > unit.first else ""
    more = f" (+{unit.last - unit.first} lines)" if unit.last > unit.first else ""
    return f"  {format_path(unit.path)}:{unit.first}{lines}  {unit.category}  {unit.text}{more}"


def print_comment_units(state, paths, units, list_all):
    scope = "" if state["mode"] == "whole" else " on added lines"
    counts = collections.Counter(unit.category for unit in units)
    summary = ", ".join(f"{category} {counts[category]}" for category in COMMENT_CATEGORIES)
    file_count = len({unit.path for unit in units})
    print(f"comments{scope}: {len(units)} units in {file_count} of {len(paths)} files ({summary})")
    for category in COMMENT_CATEGORIES:
        if list_all or category not in COUNTED_ONLY_CATEGORIES:
            for unit in units:
                if unit.category == category:
                    print(format_comment_unit(unit))


def print_nearby_comments(state, paths, env):
    """Prints the comment units off the added lines that sit inside or directly above a changed function; directive
    and license units are only counted."""
    functions = list_changed_functions(state, paths, env)
    php_folder_answers = {}
    near = []
    for path in dict.fromkeys(path for path, _extent, _added in functions):
        text = read_head_text(state, path) or ""
        units = list_comment_units(path, text, reads_hash_bracket_as_attribute(state, path, php_folder_answers))
        extents = [(extent, added) for function_path, extent, added in functions if function_path == path]
        for unit in units:
            for extent, added in extents:
                is_inside = extent.start <= unit.first and unit.last <= extent.end
                is_on_added = not added.isdisjoint(range(unit.first, unit.last + 1))
                if (is_inside or unit.last == extent.start - 1) and not is_on_added:
                    near.append(unit)
                    break
    listed = [unit for unit in near if unit.category not in COUNTED_ONLY_CATEGORIES]
    print(f"comments near changed functions: {len(listed)} units in {len(functions)} functions "
          f"({len(near) - len(listed)} directive or license units not listed)")
    for unit in listed:
        print(format_comment_unit(unit))


def find_stale_names(state, paths, env, classing):
    """Returns (names, literals, hits, left out) for the comments of the head code files: source, test and
    configuration.

    names are the names declared on deleted lines or renamed, and literals the string literals of deleted lines,
    that no head code line holds, a string literal included. hits are (name or quoted literal, path, line number,
    line text) of the comment lines that still hold one of them, in the order of names, then literals. left out
    is that of list_head_sources.
    """
    declared = find_changed_declarations(state, paths, "-", env)
    renamed = find_renamed_names(state, paths, env)
    names = list(dict.fromkeys([name for name, _kind in declared] + list(renamed)))
    literals = find_deleted_literals(state, paths, env)
    keys, word_names, sigil_names = split_name_keys(names)
    literal_keys = {literal.encode("utf-8", "surrogateescape"): literal for literal in literals}
    sources, left_out = list_head_sources(state, env, CODE_CLASSES, classing)
    names_in_code = set()
    literals_in_code = set()
    # (shown name or literal, path, line number, line text); filtered at the end, when every code use is known.
    comment_places = []
    php_folder_answers = {}
    for path, content in sources:
        # A file is scanned only for keys that no code line has held so far.
        found = find_name_tokens(content, word_names, sigil_names) - names_in_code
        found_words, found_sigils = found & word_names, found & sigil_names
        found_literals = [key for key in literal_keys.keys() - literals_in_code if key in content]
        if not found and not found_literals:
            continue
        scanner = make_scanner(path, reads_hash_bracket_as_attribute(state, path, php_folder_answers))
        for number, line in enumerate(content.decode("utf-8", "surrogateescape").split("\n"), 1):
            code, _holds_comment = scanner.scan_line(line)
            code_bytes = " ".join([code, *scanner.literals]).encode("utf-8", "surrogateescape")
            comment_bytes = "".join(scanner.comments).encode("utf-8", "surrogateescape")
            names_in_code.update(find_name_tokens(code_bytes, found_words, found_sigils))
            literals_in_code.update(key for key in found_literals if key in code_bytes)
            for key in find_name_tokens(comment_bytes, found_words, found_sigils):
                comment_places.append((key, False, path, number, line.strip()))
            for key in found_literals:
                if key in comment_bytes:
                    comment_places.append((key, True, path, number, line.strip()))
    stale_names = [name for key, name in keys.items() if key not in names_in_code]
    stale_literals = [literal for key, literal in literal_keys.items() if key not in literals_in_code]
    order = {(key, False): index for index, key in enumerate(keys)}
    order.update({(key, True): len(order) + index for index, key in enumerate(literal_keys)})
    hits = []
    for key, is_literal, path, number, line_text in sorted(comment_places, key=lambda place: order[place[:2]]):
        if is_literal and key not in literals_in_code:
            hits.append((f'"{literal_keys[key]}"', path, number, line_text))
        elif not is_literal and key not in names_in_code:
            hits.append((keys[key], path, number, line_text))
    return stale_names, stale_literals, hits, left_out


def print_stale_names(names, literals, hits, left_out):
    found = len({hit[0] for hit in hits})
    print(f"stale names: {found} of {len(names) + len(literals)} found in comments ({len(names)} removed or renamed "
          f"names, {len(literals)} literals)")
    for shown, path, number, text in hits:
        print(f"  {shown}  {format_place(path, number)}  {text}")
    print_over_size(left_out)


def run_comments(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if state["mode"] == "whole" and (arguments.nearby or arguments.stale_names):
        option = "--nearby" if arguments.nearby else "--stale-names"
        raise ReviewError(f"a whole review has no changed lines; leave out {option}")
    paths = list_listing_paths(work, state, arguments.group)
    with open_review_index(state) as env:
        if arguments.stale_names:
            classing = create_review_classing(work, state)
            print_stale_names(*find_stale_names(state, paths, env, classing))
        elif arguments.nearby:
            print_nearby_comments(state, paths, env)
        else:
            print_comment_units(state, paths, find_comment_units(state, paths, env), arguments.all)


def format_places(places):
    more = f" (+{len(places) - 1} more)" if len(places) > 1 else ""
    return places[0] + more


def run_removed_names(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if state["mode"] == "whole":
        raise ReviewError("a whole review has no base; no name is removed")
    root = Path(state["root"])
    searched = SEARCHED_CLASSES | {"data"} if arguments.data else SEARCHED_CLASSES
    paths = list_listing_paths(work, state, None)
    classing = create_review_classing(work, state)
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        declared = find_changed_declarations(state, paths, "-", env)
        renamed = find_renamed_names(state, paths, env)
        names = {name for name, _kind in declared}
        head_places, left_out = find_words(root, get_head_tree(state, env), names, classing, searched,
                                           with_lines=True)
    removed = {}
    for (name, kind), places in declared.items():
        classes = {}
        for path, line_number in head_places.get(name, []):
            classes.setdefault(classing.classify(path).name, []).append(format_place(path, line_number))
        if not classes.keys() & CODE_USE_CLASSES:
            references = [place for file_class in ("prose", "config", "data") for place in classes.get(file_class, [])]
            removed[(name, kind)] = (places, references)
    print(f"removed names: {len(removed)} of {len(declared)} declared on deleted lines")
    for (name, kind), (places, references) in removed.items():
        new_name = f"  renamed to {renamed[name][0]}" if name in renamed else ""
        still_named = f"  still in docs, config or data: {format_places(references)}" if references else ""
        print(f"  {name}  {kind}  {format_places(places)}{new_name}{still_named}")
    print_left_out(left_out)


def to_review_path(path, roots):
    """Returns the root-relative POSIX path of a path a tool printed, or None when it lies outside the review.

    A relative path counts as relative to the root; an absolute one is taken relative to the first of roots (the
    absolute folders of checkouts of the reviewed code) that holds it.
    """
    path = path.strip().replace("\\", "/")
    if not os.path.isabs(path):
        relative = posixpath.normpath(path)
        return None if relative == ".." or relative.startswith("../") else relative
    for root in roots:
        with contextlib.suppress(ValueError):
            relative = Path(os.path.relpath(path, root)).as_posix()
            if relative != ".." and not relative.startswith("../"):
                return relative
    return None


def get_object(value, key):
    """Returns value[key] when value is a JSON object and that member is an object too, else an empty object."""
    member = value.get(key) if isinstance(value, dict) else None
    return member if isinstance(member, dict) else {}


def read_sarif_place(result, base_uris):
    """Returns (path, line, column) of a SARIF result's first location, or None when it names no file and line.

    base_uris maps the run's originalUriBaseIds to their URIs; a relative URI without a known base stays relative.
    """
    locations = result.get("locations")
    if not isinstance(locations, list) or not locations:
        return None
    physical = get_object(locations[0], "physicalLocation")
    artifact = get_object(physical, "artifactLocation")
    region = get_object(physical, "region")
    uri, line = artifact.get("uri"), region.get("startLine")
    if not isinstance(uri, str) or not isinstance(line, int):
        return None
    base = base_uris.get(artifact.get("uriBaseId"), "")
    parts = urllib.parse.urlsplit(urllib.parse.urljoin(base, uri) if base else uri)
    column = region.get("startColumn")
    return urllib.parse.unquote(parts.path), line, column if isinstance(column, int) else None


def read_sarif(document, roots):
    """Returns ([ToolWarning], unread) of a SARIF 2.1.0 document; unread counts results without a file place."""
    warnings, unread = [], 0
    for run in document["runs"]:
        bases = {name: value.get("uri", "") for name, value in get_object(run, "originalUriBaseIds").items()
                 if isinstance(value, dict)}
        results = run.get("results") if isinstance(run, dict) else None
        for result in results if isinstance(results, list) else []:
            place = read_sarif_place(result, bases) if isinstance(result, dict) else None
            if place is None:
                unread += 1
                continue
            path, line, column = place
            rule = result.get("ruleId") or get_object(result, "rule").get("id") or ""
            message = get_object(result, "message").get("text") or ""
            warnings.append(ToolWarning(to_review_path(path, roots), line, column, str(rule), str(message)))
    return warnings, unread


def split_warning_text(text):
    """Returns (rule, message) of a text warning: its first [rule], (rule) or code, and the text without it."""
    text = MSBUILD_PROJECT_SUFFIX.sub("", text.strip())
    match = WARNING_RULE.search(text)
    if not match:
        return "", text
    rule = next(group for group in match.groups() if group)
    rest = " ".join((text[:match.start()] + text[match.end():]).split())
    return rule, re.sub(r"\s+:", ":", rest).strip(" :")


def read_warning_lines(text, roots):
    """Returns ([ToolWarning], unread) of text warning lines; unread counts the lines of neither form."""
    warnings, unread = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        match = WARNING_COLON_LINE.match(line) or WARNING_PARENTHESIS_LINE.match(line)
        if not match:
            unread += 1
            continue
        rule, message = split_warning_text(match.group("text"))
        column = int(match.group("column")) if match.group("column") else None
        warnings.append(ToolWarning(to_review_path(match.group("path"), roots), int(match.group("line")), column,
                                    rule, message))
    return warnings, unread


def read_warning_file(file_path, roots):
    """Returns ([ToolWarning], unread count, unread label) of a SARIF file or a file of text warning lines."""
    try:
        text = Path(file_path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise ReviewError(f"cannot read warning file {file_path}: {error.strerror}") from None
    if not text.lstrip().startswith("{"):
        return (*read_warning_lines(text, roots), "unread lines")
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ReviewError(f"{file_path} is not valid JSON: {error}") from None
    if not isinstance(document, dict) or not isinstance(document.get("runs"), list):
        raise ReviewError(f"{file_path} is not SARIF: it has no runs list")
    return (*read_sarif(document, roots), "unplaced results")


def make_warning_key(warning, path, line_text):
    """Returns the key that finds one warning on both sides: path, rule, message without numbers, line text."""
    return path, warning.rule, re.sub(r"[0-9]+", "#", warning.message), " ".join(line_text.split())


class SideLines:
    """Reads the lines of files on one side of the review, each file once."""

    def __init__(self, read_text):
        self.read_text = read_text
        self.files = {}

    def get_line(self, path, number):
        """Returns line number of the file, or an empty string when the file or the line is missing."""
        if path not in self.files:
            self.files[path] = split_text_lines(self.read_text(path) or "")
        lines = self.files[path]
        return lines[number - 1] if 0 < number <= len(lines) else ""


def list_added_line_numbers(state, path, env):
    """Returns the head numbers of the added lines of one file under review."""
    renames = get_rename_sources(state)
    diff = read_line_diff(Path(state["root"]), state["mode"], state["base"], state["head"], path, env,
                          renames.get(path))
    return {number for number, _line in list_diff_lines(diff, "+")}


def select_filtered_warnings(state, warnings, filter_name, env):
    """Returns the warnings that pass the filter: on added lines, or in files under review ("file", whole)."""
    text_paths = {entry["path"] for entry in state["files"] if not entry["binary"]}
    kept = [warning for warning in warnings if warning.path in text_paths]
    if filter_name != "added":
        return kept
    added = {}
    for path in {warning.path for warning in kept}:
        added[path] = list_added_line_numbers(state, path, env)
    return [warning for warning in kept if warning.line in added[warning.path]]


def run_new_warnings(arguments):
    work = find_work(arguments)
    state = load_state(work)
    is_whole = state["mode"] == "whole"
    if is_whole and arguments.filter:
        raise ReviewError("a whole review has no changed lines; leave out --filter")
    if is_whole and arguments.base:
        raise ReviewError("a whole review has no base; leave out --base")
    root = Path(state["root"])
    snapshot_checkout = (state.get("worktree") or {}).get("path")
    base_checkout = (state.get("worktree_base") or {}).get("path")
    head_roots = [str(root)] + ([snapshot_checkout] if snapshot_checkout else [])
    base_roots = ([base_checkout] if base_checkout else []) + [str(root)]
    head_warnings, unread, unread_label = read_warning_file(arguments.head, head_roots)
    base_warnings = read_warning_file(arguments.base, base_roots)[0] if arguments.base else []
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        kept = select_filtered_warnings(state, head_warnings, "file" if is_whole else arguments.filter or "added", env)
        head_lines = SideLines(lambda path: read_head_text(state, path))
        base_lines = SideLines(lambda path: read_blob_text(root, f"{state['base']}:{path}", env))
        head_paths = {old: new for new, old in get_rename_sources(state).items()}
        base_keys = collections.Counter(
            make_warning_key(warning, head_paths.get(warning.path, warning.path),
                             base_lines.get_line(warning.path, warning.line))
            for warning in base_warnings if warning.path is not None
        )
    new = []
    for warning in sorted(kept, key=lambda warning: (warning.path, warning.line, warning.column or 0)):
        key = make_warning_key(warning, warning.path, head_lines.get_line(warning.path, warning.line))
        if base_keys[key]:
            base_keys[key] -= 1
        else:
            new.append(warning)
    also_in_base = len(kept) - len(new)
    print(f"new warnings: {len(new)} of {len(head_warnings)} head entries ({len(head_warnings) - len(kept)} outside "
          f"the filter, {also_in_base} also in base, {unread} {unread_label})")
    for warning in new:
        column = f":{warning.column}" if warning.column else ""
        print(f"  {format_place(warning.path, warning.line)}{column}  {warning.rule or '-'}  {warning.message}")


def normalise_code_line(code, literals, renamed):
    """Returns the key that compares one scanned line: its code without whitespace and its literal contents.

    renamed drops the literal contents and writes "$" for each identifier and "0" for each number, so code that
    differs only in names and values compares equal.
    """
    if not renamed:
        exact = "".join(code.split())
        return f"{exact}\0{literals}" if literals else exact
    parts = []
    for token in CODE_TOKEN.findall(code):
        if token[0].isdigit():
            parts.append("0")
        elif WORD_TOKEN.fullmatch(token) and token not in LANGUAGE_WORDS:
            parts.append("$")
        else:
            parts.append(token)
    return "".join(parts)


def list_code_lines(state, path, text, folder_answers, renamed):
    """Returns a CodeLine per line of a source file that holds code other than imports and namespace or package
    lines, comments left out; text is the key of normalise_code_line.

    A line is distinctive with 3 or more words or 12 or more code characters without whitespace, so runs of braces
    and "break;" do not make a copy. words are the code's word tokens as bytes, for the quick check of a file.
    """
    name = posixpath.basename(path)
    import_patterns = [rule.pattern for rule in DEPENDENCY_RULES
                       if rule.kind in COPY_SKIPPED_DEPENDENCY_KINDS and name.endswith(rule.suffixes)]
    scanner = make_scanner(path, reads_hash_bracket_as_attribute(state, path, folder_answers))
    lines = []
    for number, line in enumerate(text.split("\n"), 1):
        code, _holds_comment = scanner.scan_line(line)
        code_characters = len("".join(code.split()))
        is_import = any(pattern.search(line) for pattern in import_patterns)
        if not code_characters or is_import or PACKAGE_LINE.match(code):
            continue
        words = frozenset(code.encode("utf-8", "surrogateescape").translate(NON_WORD_TO_SPACE).split())
        is_distinctive = len(WORD_TOKEN.findall(code)) >= 3 or code_characters >= 12
        if renamed:
            words = words & LANGUAGE_WORD_BYTES
        text_key = normalise_code_line(code, "".join(scanner.literals), renamed)
        lines.append(CodeLine(number, text_key, is_distinctive, words))
    return lines


def list_added_blocks(state, paths, env, renamed):
    """Returns [(path, [CodeLine])]: each run of 5 or more code lines among consecutive added lines; in a whole
    review, each file with 5 or more code lines."""
    blocks = []
    folder_answers = {}
    for path in paths:
        code_lines = list_code_lines(state, path, read_head_text(state, path) or "", folder_answers, renamed)
        if state["mode"] == "whole":
            runs = [code_lines]
        else:
            added = list_added_line_numbers(state, path, env)
            runs = []
            last_added = None
            for line in code_lines:
                if line.number not in added:
                    continue
                if last_added is None or any(number not in added for number in range(last_added + 1, line.number)):
                    runs.append([])
                runs[-1].append(line)
                last_added = line.number
        blocks.extend((path, run) for run in runs if len(run) >= COPY_MIN_LINES)
    return blocks


def find_copy_runs(block, block_path, other, other_path):
    """Returns [(block first, block last, other first, other last, code lines)] of the runs of 5 or more equal code
    lines, 3 of them distinctive, that a block shares with a file; a run of the block with itself is left out."""
    positions = {}
    for index, line in enumerate(other):
        if line.is_distinctive:
            positions.setdefault(line.text, []).append(index)
    covered = set()
    runs = []
    for start, line in enumerate(block):
        for other_start in positions.get(line.text, []) if line.is_distinctive else []:
            if (start, other_start) in covered:
                continue
            first, other_first = start, other_start
            while first > 0 and other_first > 0 and block[first - 1].text == other[other_first - 1].text:
                first, other_first = first - 1, other_first - 1
            length = 0
            while (first + length < len(block) and other_first + length < len(other)
                   and block[first + length].text == other[other_first + length].text):
                covered.add((first + length, other_first + length))
                length += 1
            lines = block[first:first + length]
            numbers = (lines[0].number, lines[-1].number, other[other_first].number,
                       other[other_first + length - 1].number)
            is_self = block_path == other_path and numbers[0] <= numbers[3] and numbers[2] <= numbers[1]
            distinctive = sum(line.is_distinctive for line in lines)
            if length >= COPY_MIN_LINES and distinctive >= COPY_MIN_DISTINCTIVE_LINES and not is_self:
                runs.append((*numbers, length))
    return runs


def may_hold_copy(block, words):
    """Tells whether a file's words cover the words of 3 distinctive block lines, which every copy needs."""
    covered = sum(line.is_distinctive and line.words <= words for line in block)
    return covered >= COPY_MIN_DISTINCTIVE_LINES


def run_copies(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if state["mode"] == "whole" and arguments.group is None:
        raise ReviewError("a whole review compares group files: give --group N")
    paths = list_listing_paths(work, state, arguments.group)
    root = Path(state["root"])
    uses_index = state["root_kind"] == "git" and state["mode"] != "mr"
    index = open_snapshot_index(root) if uses_index else contextlib.nullcontext()
    copies = {}
    folder_answers = {}
    with index as env:
        blocks = list_added_blocks(state, paths, env, arguments.renamed)
        sources, left_out = list_head_sources(state, env, CODE_CLASSES, create_review_classing(work, state))
        for other_path, content in sources if blocks else []:
            words = set(content.translate(NON_WORD_TO_SPACE).split())
            candidates = [number for number, (_path, block) in enumerate(blocks) if may_hold_copy(block, words)]
            if not candidates:
                continue
            other = list_code_lines(state, other_path, decode_source(content), folder_answers, arguments.renamed)
            for number in candidates:
                block_path, block = blocks[number]
                for run in find_copy_runs(block, block_path, other, other_path):
                    copies.setdefault(number, []).append((other_path, run))
    print(f"copies: {len(copies)} of {len(blocks)} blocks have copies ({COPY_MIN_LINES}+ equal code lines)")
    for number in sorted(copies):
        block_path = blocks[number][0]
        places = sorted(copies[number], key=lambda place: (-place[1][4], place[0], place[1][2]))
        other_path, (first, last, other_first, other_last, length) = places[0]
        more = f" +{len(places) - 1} more places" if len(places) > 1 else ""
        print(f"  {format_path(block_path)}:{first}-{last}  copy at {format_path(other_path)}:{other_first}-"
              f"{other_last} ({length} lines){more}")
    print_over_size(left_out)


def get_folder(path):
    return posixpath.dirname(path) or "."


def mark_external(name):
    return f"{name} (external)"


def is_external(module):
    return module.endswith(" (external)")


def is_path_suffix(path, tail):
    return path == tail or path.endswith("/" + tail)


def group_by_lowercase_name(paths):
    groups = {}
    for path in sorted(paths):
        groups.setdefault(posixpath.basename(path).lower(), []).append(path)
    return groups


class DependencyLayout:
    """Files, folders and declared namespaces of one tree, used to map a dependency target to its module folder."""

    def __init__(self, paths, declarations):
        self.files = set(paths)
        self.folders = {"."}
        for path in self.files:
            folder = get_folder(path)
            while folder not in self.folders:
                self.folders.add(folder)
                folder = get_folder(folder)
        self.files_by_name = group_by_lowercase_name(self.files)
        self.folders_by_name = group_by_lowercase_name(self.folders - {"."})
        self.namespace_folders = {}
        self.go_modules = {}
        for (kind, name, folder), _count in collections.Counter(sorted(declarations)).most_common():
            owners = self.go_modules if kind == "go" else self.namespace_folders
            owners.setdefault(name, folder)

    def find_exact(self, path):
        path = posixpath.normpath(path)
        if path == ".." or path.startswith("../"):
            return None
        for extension in RESOLVED_EXTENSIONS:
            if path + extension in self.files:
                return get_folder(path + extension)
        return path if path in self.folders else None

    def find_script_source(self, path):
        """Returns the folder of the TypeScript source a compiled name such as `lib/b.js` stands for, or None."""
        stem, suffix = posixpath.splitext(posixpath.normpath(path))
        for source_suffix in SCRIPT_SOURCE_SUFFIXES.get(suffix, ()):
            if stem + source_suffix in self.files:
                return get_folder(stem + source_suffix)
        return None

    def find_by_suffix(self, path):
        tail = posixpath.normpath(re.sub(r"^(\.\.?/)+", "", path)).lower()
        name = posixpath.basename(tail)
        for extension in RESOLVED_EXTENSIONS:
            for candidate in self.files_by_name.get(name + extension, []):
                if is_path_suffix(candidate.lower(), tail + extension):
                    return get_folder(candidate)
        for candidate in self.folders_by_name.get(name, []):
            if is_path_suffix(candidate.lower(), tail):
                return candidate
        return None

    def find_nearest_folder(self, path):
        path = posixpath.normpath(path)
        while path not in self.folders:
            path = get_folder(path)
        return path


def find_longest_prefix(segments, find):
    """Returns the module of the longest leading run of segments that find resolves, or None."""
    for count in range(len(segments), 0, -1):
        module = find("/".join(segments[:count]))
        if module:
            return module
    return None


def find_crate_source(layout, folder):
    crate = folder
    while crate != "." and posixpath.join(crate, "Cargo.toml") not in layout.files:
        crate = get_folder(crate)
    source = posixpath.normpath(posixpath.join(crate, "src"))
    return source if source in layout.folders else crate


def resolve_rust_target(layout, target, source_path):
    segments = [segment for segment in target.split("::") if segment]
    folder = get_folder(source_path)
    if segments[0] == "crate":
        start = find_crate_source(layout, folder)
    elif segments[0] in ("self", "super"):
        stem = posixpath.splitext(posixpath.basename(source_path))[0]
        own = folder if stem in ("mod", "lib", "main") else posixpath.join(folder, stem)
        start = own if segments[0] == "self" else get_folder(own)
    else:
        return mark_external(segments[0])
    module = find_longest_prefix(segments[1:], lambda part: layout.find_exact(posixpath.join(start, part)))
    return module or layout.find_nearest_folder(start)


def resolve_python_target(layout, target, source_path):
    rest = target.lstrip(".")
    dots = len(target) - len(rest)
    segments = [segment for segment in rest.split(".") if segment]
    if not dots:
        found = find_longest_prefix(segments, lambda part: layout.find_exact(part) or layout.find_by_suffix(part))
        return found or mark_external(segments[0])
    start = get_folder(source_path)
    for _level in range(dots - 1):
        start = get_folder(start)
    module = find_longest_prefix(segments, lambda part: layout.find_exact(posixpath.join(start, part)))
    return module or start


def resolve_go_target(layout, target):
    for module_path, folder in sorted(layout.go_modules.items(), key=lambda item: -len(item[0])):
        if target == module_path or target.startswith(module_path + "/"):
            return posixpath.normpath(posixpath.join(folder, target[len(module_path):].lstrip("/")))
    return mark_external(target)


def resolve_dependency(layout, rule, target, source_path):
    """Returns the module of a dependency target: a folder of the tree, or "<name> (external)"."""
    folder = get_folder(source_path)
    if rule.kind == "namespace":
        segments = [segment for segment in target.split(rule.option) if segment]
        for count in range(len(segments), 0, -1):
            module = layout.namespace_folders.get(".".join(segments[:count]))
            if module:
                return module
        return mark_external(rule.option.join(segments))
    if rule.kind == "path":
        target = target.lstrip("/")
        found = layout.find_exact(posixpath.join(folder, target)) or layout.find_exact(target)
        return found or layout.find_by_suffix(target) or mark_external(target)
    if rule.kind == "loader":
        prefix, suffix = rule.option
        return layout.find_by_suffix(prefix + target + suffix) or mark_external(target)
    if rule.kind == "script":
        if target.startswith("."):
            path = posixpath.join(folder, target)
            return layout.find_exact(path) or layout.find_script_source(path) or mark_external(target)
        parts = target.split("/")
        return mark_external("/".join(parts[:2]) if target.startswith("@") else parts[0])
    if rule.kind == "python":
        return resolve_python_target(layout, target, source_path)
    if rule.kind == "go":
        return resolve_go_target(layout, target)
    return resolve_rust_target(layout, target, source_path)


def has_dependency_rules(path):
    name = posixpath.basename(path)
    return any(name.endswith(rule.suffixes) for rule in DEPENDENCY_RULES + DECLARATION_RULES)


def read_declarations(path, text):
    name = posixpath.basename(path)
    for rule in DECLARATION_RULES:
        match = rule.pattern.match(text) if name.endswith(rule.suffixes) else None
        if not match:
            continue
        if rule.separator is None:
            yield "go", match.group(1), get_folder(path)
        else:
            yield "namespace", match.group(1).replace(rule.separator, ".").strip("."), get_folder(path)


def read_dependency_targets(path, text):
    name = posixpath.basename(path)
    for rule in DEPENDENCY_RULES:
        if not name.endswith(rule.suffixes):
            continue
        for match in rule.pattern.finditer(text):
            for target in match.group(1).split(","):
                if target.strip():
                    yield rule, target.strip()


def build_dependency_layout(paths, lines):
    declarations = [found for path, _number, text in lines for found in read_declarations(path, text)]
    return DependencyLayout(paths, declarations)


def collect_dependency_edges(layout, lines, type_uses=None):
    """Returns {(source module, target module): ["path:line", ...]} and the count of dependencies inside one module.

    type_uses, a CSharpTypeUses, adds its type uses as dependencies. A C# `using` of a namespace the tree declares
    adds none: a C# file depends on the types it names, which type_uses holds, and such a namespace may also hold
    types of an outside library.
    """
    dependencies = []
    for path, line_number, text in lines:
        for rule, target in read_dependency_targets(path, text):
            module = resolve_dependency(layout, rule, target, path)
            if rule.pattern is CSHARP_USING and CSHARP_USING_NAMESPACE.match(text) and not is_external(module):
                continue
            dependencies.append((path, line_number, module))
    if type_uses:
        dependencies.extend(type_uses.uses)
    edges = {}
    inside = 0
    for path, line_number, module in dependencies:
        source = get_folder(path)
        if module == source:
            inside += 1
        else:
            edges.setdefault((source, module), []).append(f"{path}:{line_number}")
    return edges, inside


def count_dependency_edges(edges):
    return collections.Counter({edge: len(places) for edge, places in edges.items()})


def select_dependency_lines(path, text, scanned_lines, numbers=None):
    """Returns the (path, line, text) lines whose code may hold a dependency, among numbers when given.

    The code of a scanned line has no comments and empty string literals, so an import inside a comment or a
    docstring is left out; the line's text, which keeps the import's string, is what the rules read.
    """
    text_lines = text.split("\n")
    return [
        (path, number, text_lines[number - 1]) for number, code, _holds_comment in scanned_lines
        if (numbers is None or number in numbers) and DEPENDENCY_CODE_FILTER.search(code)
    ]


def list_tree_objects(root, commit):
    """Returns {path: object id} of every entry of the commit tree."""
    listing = run_git(root, "ls-tree", "-r", "-z", commit).stdout.decode("utf-8", "surrogateescape")
    object_ids = {}
    for entry in filter(None, listing.split("\0")):
        details, path = entry.split("\t", 1)
        object_ids[path] = details.split()[2]
    return object_ids


def read_base_dependency_lines(root, commit):
    """Returns every file path of the commit tree and the (path, line, text) lines that may hold a dependency."""
    object_ids = list_tree_objects(root, commit)
    suffixes = sorted({suffix for rule in DEPENDENCY_RULES + DECLARATION_RULES for suffix in rule.suffixes})
    found = run_git_grep(
        root, "-I", "-n", "--null", "-E", "-e", DEPENDENCY_LINE_FILTER, commit, "--",
        *(f"*{suffix}" for suffix in suffixes),
    )
    hit_numbers = {}
    for line in found:
        parts = line.split("\0", 2)
        if len(parts) == 3:
            hit_numbers.setdefault(parts[0].removeprefix(f"{commit}:"), set()).add(int(parts[1]))
    blobs = [(object_ids[path], path) for path in sorted(hit_numbers) if path in object_ids]
    lines = []
    for path, content in stream_blobs(root, blobs):
        text = decode_source_line(content)
        lines.extend(select_dependency_lines(path, text, scan_source_lines(path, text), hit_numbers[path]))
    return list(object_ids), lines


def read_changed_dependency_lines(state, paths):
    """Returns the added and the deleted (path, line, text) lines of the given changed files, and the numbers of
    all their added and deleted lines as {path: (added numbers, deleted numbers)}.

    Each side's file is scanned whole, so a line keeps the comment and string state of the lines above it.
    """
    root = Path(state["root"])
    added, deleted = [], []
    changed_numbers = {}
    renames = get_rename_sources(state)
    php_folder_answers = {}
    index = open_snapshot_index(root) if state["mode"] == "diff" else contextlib.nullcontext()
    with index as env:
        for path in paths:
            diff = read_line_diff(root, state["mode"], state["base"], state["head"], path, env, renames.get(path))
            added_numbers = {number for number, _line in list_diff_lines(diff, "+")}
            deleted_numbers = {number for number, _line in list_diff_lines(diff, "-")}
            changed_numbers[path] = (added_numbers, deleted_numbers)
            if added_numbers:
                text = read_head_text(state, path) or ""
                scanned = scan_head_lines(state, path, text, php_folder_answers)
                added.extend(select_dependency_lines(path, text, scanned, added_numbers))
            if deleted_numbers:
                text = read_blob_text(root, f"{state['base']}:{renames.get(path, path)}", env)
                scanned = scan_head_lines(state, path, text, php_folder_answers)
                deleted.extend(select_dependency_lines(path, text, scanned, deleted_numbers))
    return added, deleted, changed_numbers


def read_whole_dependency_lines(state, entries):
    root = Path(state["root"])
    php_folder_answers = {}
    lines = []
    for entry in entries:
        if entry["binary"] or not has_dependency_rules(entry["path"]):
            continue
        text = decode_source((root / entry["path"]).read_bytes())
        scanned = scan_head_lines(state, entry["path"], text, php_folder_answers)
        lines.extend(select_dependency_lines(entry["path"], text, scanned))
    return lines


CSharpDeclarations = collections.namedtuple("CSharpDeclarations", "types usings")
CSharpTypeUses = collections.namedtuple("CSharpTypeUses", "uses ambiguous")


def read_csharp_lines(path, text):
    """Yields (line number, code, code tokens, namespace, is a using or namespace directive) for each line of a C#
    file.

    The namespace follows file-scoped and block declarations, nested blocks joined with "."; "" is the global
    namespace.
    """
    open_namespaces = []  # [name, brace depth before its block (-1 when file-scoped), block opened]
    depth = 0
    for number, code, _holds_comment in scan_source_lines(path, text):
        tokens = CODE_TOKEN.findall(code)
        namespace_match = CSHARP_NAMESPACE.match(code)
        if namespace_match:
            is_file_scoped = code.rstrip().endswith(";")
            open_namespaces.append([namespace_match.group(1), -1 if is_file_scoped else depth, False])
        namespace = ".".join(entry[0] for entry in open_namespaces)
        yield number, code, tokens, namespace, bool(namespace_match or CSHARP_USING.match(code))
        depth += tokens.count("{") - tokens.count("}")
        for entry in open_namespaces:
            entry[2] = entry[2] or depth > entry[1]
        while open_namespaces and open_namespaces[-1][2] and depth <= open_namespaces[-1][1]:
            open_namespaces.pop()


def is_delegate_declaration(tokens, name):
    """Tells whether a line's tokens declare name as a delegate type (`delegate void Done(...)`)."""
    if "delegate" not in tokens or name not in tokens:
        return False
    keyword = tokens.index("delegate")
    return keyword < tokens.index(name) and tokens[keyword + 1] not in ("(", "{")


def read_csharp_declarations(path, text):
    """Returns the CSharpDeclarations of a C# file: its declared types as (name, namespace), counting class,
    struct, interface, enum, record and delegate, and the namespaces of its using directives, each taken for the
    whole file."""
    reader = DeclarationReader(path)
    types, usings = [], set()
    for _number, code, tokens, namespace, _is_directive in read_csharp_lines(path, text):
        for name, kind in reader.read_line(code):
            if kind == "type" or (kind in ("function", "method") and is_delegate_declaration(tokens, name)):
                types.append((name, namespace))
        using_match = CSHARP_USING_NAMESPACE.match(code)
        if using_match:
            usings.add(using_match.group(1))
    return CSharpDeclarations(types, usings)


def read_qualifier(tokens, index):
    """Returns the dotted words written before the name at index: "A.B" for `A.B.C`, "" when no dot stands before
    it, None for a member of an expression such as `call().C`."""
    if index == 0 or tokens[index - 1] != ".":
        return ""
    words = []
    position = index - 1
    while position >= 1 and tokens[position] == "." and WORD_TOKEN.fullmatch(tokens[position - 1]):
        words.insert(0, tokens[position - 1])
        position -= 2
    if not words or (position >= 0 and tokens[position] == "."):
        return None
    return ".".join(words)


def list_enclosing_namespaces(namespace):
    """Returns a namespace and each namespace around it, innermost first: "A.B" gives ["A.B", "A"]."""
    parts = namespace.split(".") if namespace else []
    return [".".join(parts[:count]) for count in range(len(parts), 0, -1)]


class CSharpTypeIndex:
    """The C# types declared in one tree: for each type name, its namespaces and their declaring folders."""

    def __init__(self, declarations):
        self.folders = {}
        for path, found in declarations.items():
            for name, namespace in found.types:
                self.folders.setdefault(name, {}).setdefault(namespace, set()).add(get_folder(path))

    def resolve(self, name, namespace, qualifier, usings):
        """Returns the folders that declare the type a name stands for.

        namespace is where the name is written, qualifier the dotted words before it ("" for none), usings the
        file's using namespaces. The lookup follows C# (specification, Basic concepts, "Namespace and type names"):
        the enclosing namespaces from the innermost out, then the global namespace, then the using namespaces; the
        first scope that declares the name wins, and a qualifier is looked up through the enclosing namespaces the
        same way. More than one folder means the name is ambiguous; none means it names no type of the tree.
        """
        declared = self.folders.get(name)
        if not declared:
            return set()
        enclosing = list_enclosing_namespaces(namespace)
        if qualifier:
            scopes = [[f"{outer}.{qualifier}"] for outer in enclosing] + [[qualifier]]
        else:
            scopes = [[outer] for outer in enclosing] + [[""], sorted(usings)]
        for scope in scopes:
            found = [declared[candidate] for candidate in scope if candidate in declared]
            if found:
                return set().union(*found)
        return set()


def link_csharp_type_uses(index, texts, declarations, numbers=None):
    """Returns the CSharpTypeUses of C# files against an index of declared types.

    texts is {path: text} and declarations {path: CSharpDeclarations} of the same files. uses are (path, line,
    declaring folder), each folder once per line; ambiguous the (path, name) pairs whose type more than one folder
    declares. numbers, {path: line numbers}, keeps both to those lines.
    """
    uses, ambiguous = [], set()
    for path, text in texts.items():
        kept_numbers = None if numbers is None else numbers.get(path, set())
        usings = declarations[path].usings
        for number, _code, tokens, namespace, is_directive in read_csharp_lines(path, text):
            if is_directive or (kept_numbers is not None and number not in kept_numbers):
                continue
            line_folders = set()
            for position, token in enumerate(tokens):
                if token not in index.folders:
                    continue
                qualifier = read_qualifier(tokens, position)
                if qualifier is None:
                    continue
                folders = index.resolve(token, namespace, qualifier, usings)
                if len(folders) > 1:
                    ambiguous.add((path, token))
                else:
                    line_folders |= folders
            uses.extend((path, number, folder) for folder in sorted(line_folders))
    return CSharpTypeUses(uses, ambiguous)


def read_changed_csharp_type_uses(root, state, changed_numbers):
    """Returns the CSharpTypeUses of the base tree, of the added lines and of the deleted lines of C# files.

    changed_numbers is the {path: (added numbers, deleted numbers)} of read_changed_dependency_lines. Added lines
    resolve against the types the head declares, base and deleted lines against the base's; deleted lines carry
    the head path of a renamed file.
    """
    object_ids = list_tree_objects(root, state["base"])
    blobs = [(object_id, path) for path, object_id in object_ids.items() if path.endswith(".cs")]
    base_texts = {path: decode_source_line(content) for path, content in stream_blobs(root, blobs)}
    base_declarations = {path: read_csharp_declarations(path, text) for path, text in base_texts.items()}
    head_declarations = dict(base_declarations)
    head_texts = {}
    renames = get_rename_sources(state)
    for entry in state["files"]:
        path = entry["path"]
        if path.endswith(".cs"):
            head_declarations.pop(renames.get(path, path), None)
            text = read_head_text(state, path)
            if text is not None:
                head_texts[path] = text
                head_declarations[path] = read_csharp_declarations(path, text)
    added_texts, deleted_texts, deleted_declarations = {}, {}, {}
    for path in changed_numbers:
        if not path.endswith(".cs"):
            continue
        base_path = renames.get(path, path)
        if path in head_texts:
            added_texts[path] = head_texts[path]
        if base_path in base_texts:
            deleted_texts[path] = base_texts[base_path]
            deleted_declarations[path] = base_declarations[base_path]
    base_index = CSharpTypeIndex(base_declarations)
    head_index = CSharpTypeIndex(head_declarations)
    added_numbers = {path: numbers[0] for path, numbers in changed_numbers.items()}
    deleted_numbers = {path: numbers[1] for path, numbers in changed_numbers.items()}
    return (
        link_csharp_type_uses(base_index, base_texts, base_declarations),
        link_csharp_type_uses(head_index, added_texts, head_declarations, added_numbers),
        link_csharp_type_uses(base_index, deleted_texts, deleted_declarations, deleted_numbers),
    )


def read_whole_csharp_type_uses(state):
    """Returns the CSharpTypeUses of every C# file of the review, against the types those files declare."""
    root = Path(state["root"])
    texts = {
        entry["path"]: decode_source((root / entry["path"]).read_bytes())
        for entry in state["files"] if entry["path"].endswith(".cs") and not entry["binary"]
    }
    declarations = {path: read_csharp_declarations(path, text) for path, text in texts.items()}
    return link_csharp_type_uses(CSharpTypeIndex(declarations), texts, declarations)


def compute_instability(counts):
    """Returns {module: outgoing / (incoming + outgoing)} over the distinct module edges inside the tree."""
    outgoing = collections.defaultdict(set)
    incoming = collections.defaultdict(set)
    for (source, target), count in counts.items():
        if count > 0 and not is_external(target):
            outgoing[source].add(target)
            incoming[target].add(source)
    modules = set(outgoing) | set(incoming)
    return {module: len(outgoing[module]) / (len(incoming[module]) + len(outgoing[module])) for module in modules}


def find_module_path(following, start, goal):
    """Returns the modules of a shortest path from start to goal, both included, or None."""
    previous = {start: None}
    queue = collections.deque([start])
    while queue:
        module = queue.popleft()
        if module == goal:
            path = []
            while module is not None:
                path.append(module)
                module = previous[module]
            return path[::-1]
        for target in sorted(following.get(module, ())):
            if target not in previous:
                previous[target] = module
                queue.append(target)
    return None


def find_module_cycles(edges, base_counts, head_counts):
    """Returns the cycles through the listed edges that the base did not have, each as a closed module list."""
    following = collections.defaultdict(set)
    for (source, target), count in head_counts.items():
        if count > 0 and not is_external(target):
            following[source].add(target)
    cycles = {}
    for source, target in edges:
        if is_external(target) or base_counts[(source, target)]:
            continue
        path = find_module_path(following, target, source)
        if path:
            cycles.setdefault(frozenset(path), [source, *path])
    return list(cycles.values())


def print_dependency_edges(edges, counts, instability, label):
    def format_instability(module):
        value = instability.get(module)
        return "-" if value is None else f"{value:.2f}"

    for (source, target), places in edges.items():
        text = f"{label}: {counts[(source, target)]} forward"
        if not is_external(target):
            text += (f", {counts[(target, source)]} back; "
                     f"I {format_instability(source)} -> {format_instability(target)}")
        print(f"  {source} -> {target}  {text}  {format_places(places)}")


DependencyScan = collections.namedtuple("DependencyScan", "edges inside counts base_counts head_counts ambiguous")


def count_ambiguous_names(type_uses):
    return len({name for _path, name in type_uses.ambiguous})


def scan_whole_dependencies(root, state, grouped_paths):
    """Lists the dependencies of the grouped files, counted against every file of the review."""
    lines = read_whole_dependency_lines(state, state["files"])
    type_uses = read_whole_csharp_type_uses(state)
    grouped_type_uses = type_uses._replace(
        uses=[use for use in type_uses.uses if use[0] in grouped_paths],
        ambiguous={pair for pair in type_uses.ambiguous if pair[0] in grouped_paths},
    )
    layout = build_dependency_layout([entry["path"] for entry in state["files"]], lines)
    counts = count_dependency_edges(collect_dependency_edges(layout, lines, type_uses)[0])
    grouped_lines = [line for line in lines if line[0] in grouped_paths]
    edges, inside = collect_dependency_edges(layout, grouped_lines, grouped_type_uses)
    return DependencyScan(
        edges, inside, counts, collections.Counter(), counts, count_ambiguous_names(grouped_type_uses),
    )


def scan_new_dependencies(root, state, grouped_paths):
    """Lists the dependencies the change adds to the grouped files, counted against the base tree."""
    base_paths, base_lines = read_base_dependency_lines(root, state["base"])
    added, deleted, changed_numbers = read_changed_dependency_lines(state, grouped_paths)
    base_types, added_types, deleted_types = read_changed_csharp_type_uses(root, state, changed_numbers)
    changed_paths = [entry["path"] for entry in state["files"]]
    layout = build_dependency_layout(base_paths + changed_paths, base_lines + added)
    base_counts = count_dependency_edges(collect_dependency_edges(layout, base_lines, base_types)[0])
    edges, inside = collect_dependency_edges(layout, added, added_types)
    deleted_counts = count_dependency_edges(collect_dependency_edges(layout, deleted, deleted_types)[0])
    head_counts = base_counts + count_dependency_edges(edges) - deleted_counts
    return DependencyScan(
        edges, inside, base_counts, base_counts, head_counts, count_ambiguous_names(added_types),
    )


def run_new_imports(arguments):
    state = load_state(find_work(arguments))
    root = Path(state["root"])
    grouped_paths = [
        entry["path"] for entry in state["files"] if entry["class"] in CODE_CLASSES and not entry["binary"]
    ]
    is_whole = state["mode"] == "whole"
    if is_whole:
        scan = scan_whole_dependencies(root, state, set(grouped_paths))
    else:
        scan = scan_new_dependencies(root, state, grouped_paths)
    scope = "" if is_whole else "new "
    dependency_count = scan.inside + sum(len(places) for places in scan.edges.values())
    ambiguous = f"; C# type names declared in several folders, not listed: {scan.ambiguous}" if scan.ambiguous else ""
    print(f"{scope}dependencies: {dependency_count} ({scan.inside} inside one module, not listed), "
          f"in {len(scan.edges)} module edges{ambiguous}")
    print_dependency_edges(scan.edges, scan.counts, compute_instability(scan.counts), "lines" if is_whole else "base")
    cycles = find_module_cycles(scan.edges, scan.base_counts, scan.head_counts)
    print(f"{scope}module cycles: {len(cycles)}")
    for cycle in cycles:
        print("  " + " -> ".join(cycle))


def read_commit_file_lists(root, commit, since):
    """Returns the changed paths of each non-merge commit reachable from commit since the given date."""
    output = run_git(
        root, "log", "-z", "--no-merges", "--no-renames", "--name-only", "--format=%x01", f"--since={since}",
        commit,
    ).stdout.decode("utf-8", "surrogateescape")
    commits = []
    for token in output.split("\0"):
        token = token.strip("\n")
        if token == "\x01":
            commits.append([])
        elif token and commits:
            commits[-1].append(token)
    return commits


def get_co_change_min_shared(used_commits):
    return CO_CHANGE_MIN_SHARED_SHORT if used_commits < CO_CHANGE_SHORT_HISTORY else CO_CHANGE_MIN_SHARED


def find_co_change_partners(commits, targets, existing_paths, min_shared):
    """Returns (target, partner, shared commits, degree percent) for partners above the co-change thresholds.

    Degree is shared commits over the average commit count of both files; commits of more than
    CO_CHANGE_MAX_FILES files are left out.
    """
    revisions = collections.Counter()
    shared = collections.defaultdict(collections.Counter)
    target_set = set(targets)
    for files in commits:
        if len(files) > CO_CHANGE_MAX_FILES:
            continue
        revisions.update(files)
        for target in target_set.intersection(files):
            shared[target].update(path for path in files if path != target)
    partners = []
    for target in targets:
        for partner, count in shared[target].most_common():
            if count < min_shared:
                break
            degree = count * 200 / (revisions[target] + revisions[partner])
            if degree >= CO_CHANGE_MIN_DEGREE and partner in existing_paths:
                partners.append((target, partner, count, degree))
    return partners


def run_co_change(arguments):
    state = load_state(find_work(arguments))
    root = require_git_state(state)
    commit = state["base"] or state["head"]
    if commit is None:
        raise ReviewError("co-change needs a commit history")
    is_whole = state["mode"] == "whole"
    if is_whole:
        targets = [entry["path"] for entry in state["files"] if entry["class"] in CODE_CLASSES]
    else:
        targets = [entry["path"] for entry in state["files"]]
    commits = read_commit_file_lists(root, commit, arguments.since)
    listing = run_git(root, "ls-tree", "-r", "-z", "--name-only", commit).stdout.decode("utf-8", "surrogateescape")
    used = sum(1 for files in commits if len(files) <= CO_CHANGE_MAX_FILES)
    min_shared = get_co_change_min_shared(used)
    partners = find_co_change_partners(commits, targets, set(listing.split("\0")), min_shared)
    with_partners = len({target for target, _partner, _count, _degree in partners})
    threshold = f"shared {min_shared} or more"
    if min_shared == CO_CHANGE_MIN_SHARED_SHORT:
        threshold += f" (history under {CO_CHANGE_SHORT_HISTORY} commits)"
    print(f"co-change partners: {len(partners)} for {with_partners} of {len(targets)} files; "
          f"{used} of {len(commits)} commits since {arguments.since} used; {threshold}")
    changed = {entry["path"] for entry in state["files"]}
    for target, partner, count, degree in partners:
        mark = "" if is_whole else ("  touched" if partner in changed else "  untouched")
        print(f"  {target} -> {partner}  shared {count}, degree {degree:.0f} %{mark}")


def count_argument(text):
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"{text} is not a count (0 or more)")
    return int(text)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", help="work folder; default: the review this Claude Code session holds, else the "
                        "newest review of this checkout no other running session holds")
    commands = parser.add_subparsers(dest="command_name", required=True)

    init = commands.add_parser("init", help="create a work folder and list the changed files")
    target = init.add_mutually_exclusive_group()
    target.add_argument("--base", help="review changes since the merge base with REF")
    target.add_argument("--since", metavar="TREEISH", help="review changes since exactly this commit or tree")
    target.add_argument("--mr", type=int, help="review GitHub pull request or GitLab merge request N")
    target.add_argument("--whole", action="store_true", help="review every file as new work")
    init.add_argument("--remote", default="origin", help="remote of the merge request")
    init.add_argument("--path", nargs="+", default=[], help="limit the review to these paths")
    init.set_defaults(handler=run_init)

    estimate = commands.add_parser("estimate", help="size a review of the target without starting one")
    estimate_target = estimate.add_mutually_exclusive_group()
    estimate_target.add_argument("--base", help="size the changes since the merge base with REF")
    estimate_target.add_argument(
        "--since", metavar="TREEISH", help="size the changes since exactly this commit or tree",
    )
    estimate_target.add_argument("--whole", action="store_true", help="size every file as new work")
    estimate.add_argument("--path", nargs="+", default=[], help="limit the estimate to these paths")
    estimate.set_defaults(handler=run_estimate, mr=None, remote="origin")

    commands.add_parser("list", help="list the files of the review again").set_defaults(handler=run_list)
    criteria = commands.add_parser("criteria", help="list the project's saved field criteria, or check one file")
    criteria.add_argument("file", nargs="?", help="a criteria file to check")
    criteria.add_argument("--draft", action="store_true", help="the file is a draft, not approved yet")
    criteria.set_defaults(handler=run_criteria)

    commands.add_parser("status", help="show the state of the review").set_defaults(handler=run_status)
    commands.add_parser("tree-key", help="print the hash of the working state").set_defaults(handler=run_tree_key)

    commands.add_parser(
        "earlier", help="list the open findings of the earlier review init found"
    ).set_defaults(handler=run_earlier)
    commands.add_parser(
        "finish", help="archive the review to _done/ without its worktrees and scratch files"
    ).set_defaults(handler=run_finish)
    commands.add_parser(
        "take", help="make this Claude Code session the holder of a review another session holds"
    ).set_defaults(handler=run_take)

    mark = commands.add_parser("mark", help="record a finished step")
    mark.add_argument("step", help="triage, baseline, group-N, seams, tests, fixes or report")
    mark.add_argument("--candidates", type=count_argument, help="group-N: candidates noted in the group")
    mark.add_argument("--proofs", type=count_argument, help="group-N: proofs run for them")
    mark.set_defaults(handler=run_mark, changes_state=True)

    now = commands.add_parser("now", help="record the step the session works on, for the plan panel")
    now.add_argument("step", help="group-N, seams, tests, fixes or report")
    now.add_argument("activity", nargs="?", choices=ACTIVITIES, help="group-N: what the session does there")
    now.set_defaults(handler=run_now, changes_state=True)
    commands.add_parser(
        "progress", help="print where this session's review stands as JSON, for the plugin; changes nothing"
    ).set_defaults(handler=run_progress)

    auto = commands.add_parser("auto", help="show or switch automatic sessions for this review")
    auto.add_argument("action", nargs="?", choices=["on", "off", "show"], default="show")
    auto.add_argument("--max", type=int, default=AUTO_SESSIONS_MAX, help="on: automatic sessions in a row")
    auto.set_defaults(handler=run_auto, changes_state=True)

    handoff = commands.add_parser("handoff", help="let the plugin start the next session when this turn ends")
    handoff.add_argument("action", nargs="?", choices=["set", "take"], default="set")
    handoff.add_argument("--session", help="take: the Claude Code session id")
    handoff.add_argument("--reason", help="take: why the turn ended (answer, aborted, refusal, error), or reload"
                                          " when the plugin was loaded")
    handoff.add_argument("--empty-answer", action="store_true", help="take: the turn ended without answer text")
    handoff.set_defaults(handler=run_handoff)

    hook = commands.add_parser("hook", help="Claude Code hook: record running background work for a handoff")
    hook.add_argument("event", choices=["stop"])
    hook.set_defaults(handler=run_hook)

    check = commands.add_parser("check", help="record or list check results for the current code")
    check.add_argument("action", choices=["record", "list"])
    check.add_argument("command", nargs="?")
    check.add_argument("result", nargs="?")
    check.add_argument(
        "--log", help="reuse a check that ran outside the review: refused when a file is newer than this log "
        "(a file deleted after the log goes unseen)",
    )
    check.set_defaults(handler=run_check, changes_state=True)

    artifact = commands.add_parser("artifact", help="record the published report")
    artifact.add_argument("slug")
    artifact.add_argument("version")
    artifact.set_defaults(handler=run_artifact, changes_state=True)

    worktree = commands.add_parser(
        "worktree", help="manage the snapshot worktree and the base worktree, or outside git the folder copy",
    )
    worktree.add_argument("action", choices=["create", "reset", "link", "remove"])
    worktree.add_argument("paths", nargs="*", help="link: repository-relative paths to symlink from the user's "
                                                   "repository; create --sparse: paths to check out besides the "
                                                   "review's files")
    worktree.add_argument(
        "--base", action="store_true",
        help="create: also a worktree at the base commit, for checks on both sides; remove clears both",
    )
    worktree.add_argument(
        "--sparse", action="store_true",
        help="create: check out only the review's files and the paths given, for a large repository; run again "
             "with more paths to add them",
    )
    worktree.set_defaults(handler=run_worktree, changes_state=True)

    patch = commands.add_parser("patch", help="save the worktree or folder copy changes as a fix patch")
    patch.add_argument("action", choices=["save"])
    patch.add_argument("id")
    patch.set_defaults(handler=run_patch, changes_state=True)

    apply = commands.add_parser("apply", help="apply saved fix patches to the user's files")
    apply.add_argument("ids", nargs="+", metavar="ID")
    apply.set_defaults(handler=run_apply, changes_state=True)

    mutate = commands.add_parser("mutate", help="run mutations in the worktree and record caught or survived")
    mutate.add_argument("spec", help="JSON list of {group, path, find, replace, command, note}")
    mutate.add_argument("--timeout", type=int, default=600, help="seconds per command (default 600)")
    mutate.set_defaults(handler=run_mutate)

    test_map = commands.add_parser("test-map", help="map each grouped source file to the tests that refer to it")
    test_map.add_argument("--coverage", nargs="+", default=[], help="lcov or Cobertura XML coverage reports")
    test_map.set_defaults(handler=run_test_map, changes_state=True)

    new_names = commands.add_parser(
        "new-names", help="list the declarations on added lines, each marked new word or word in base; "
        "in a whole review, the names the files declare",
    )
    new_names.add_argument("--group", type=int, help="only the files of reading group N")
    new_names.add_argument(
        "--nearby", action="store_true",
        help="list instead the functions holding a changed line, with their parameters and untouched names",
    )
    new_names.set_defaults(handler=run_new_names)
    comments = commands.add_parser(
        "comments", help="list comment units by category: on added lines, or every one in a whole review",
    )
    comments.add_argument("--group", type=int, help="only the files of reading group N")
    listing = comments.add_mutually_exclusive_group()
    listing.add_argument("--all", action="store_true", help="also list directive and license comments")
    listing.add_argument(
        "--nearby", action="store_true", help="list instead the unchanged comments in and above changed functions",
    )
    listing.add_argument(
        "--stale-names", action="store_true",
        help="list instead the comments that still name removed or renamed names or removed literals",
    )
    comments.set_defaults(handler=run_comments)
    commands.add_parser(
        "new-imports", help="list dependency lines the change adds, with module edge counts and new cycles",
    ).set_defaults(handler=run_new_imports)
    removed_names = commands.add_parser(
        "removed-names", help="list the declarations on deleted lines whose name the head code no longer contains",
    )
    removed_names.add_argument(
        "--data", action="store_true", help="also search data files up to 2 MB for the names (slower)",
    )
    removed_names.set_defaults(handler=run_removed_names)
    new_warnings = commands.add_parser(
        "new-warnings", help="list the warnings of a linter, type checker or analyser run that the base run lacks",
    )
    new_warnings.add_argument("--head", required=True, help="SARIF or text warnings of the run on the head")
    new_warnings.add_argument("--base", help="SARIF or text warnings of the run on the base")
    new_warnings.add_argument(
        "--filter", choices=["added", "file"],
        help="keep warnings on added lines (default) or anywhere in the changed files; refused in a whole review",
    )
    new_warnings.set_defaults(handler=run_new_warnings)
    copies = commands.add_parser(
        "copies", help="list added code blocks with 5 or more code lines equal to code elsewhere in the head",
    )
    copies.add_argument("--group", type=int, help="only the files of reading group N; needed in a whole review")
    copies.add_argument("--renamed", action="store_true", help="also count copies whose names and numbers differ")
    copies.set_defaults(handler=run_copies)
    co_change = commands.add_parser(
        "co-change", help="list files that changed together with each changed file in the history",
    )
    co_change.add_argument("--since", default="2 years ago", help="history window (default: 2 years ago)")
    co_change.set_defaults(handler=run_co_change)
    return parser


def install_signal_handlers():
    for signal_number in STOP_SIGNALS:
        signal.signal(signal_number, stop_on_signal)


def end_by_signal(signal_number):
    """Ends review.py by the signal that stopped it, so its caller sees a death by that signal, not an exit code."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError):
            stream.flush()
    if os.name == "nt":
        sys.exit(128 + signal_number)
    signal.signal(signal_number, signal.SIG_DFL)
    os.kill(os.getpid(), signal_number)


def main():
    with contextlib.suppress(AttributeError):
        sys.stdout.reconfigure(errors="replace")
    install_signal_handlers()
    try:
        arguments = build_parser().parse_args()
        if getattr(arguments, "changes_state", False):
            with lock_state(find_work(arguments)):
                arguments.handler(arguments)
        else:
            arguments.handler(arguments)
    except ReviewError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(2)
    except StopSignal as stop:
        end_by_signal(stop.signal_number)


if __name__ == "__main__":
    main()
