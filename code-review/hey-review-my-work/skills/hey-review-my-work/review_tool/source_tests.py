"""The tests that refer to each source file, with coverage reports when given."""
import collections
import os
import re
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import TEST_STEM_ENDINGS, Classing, is_test_name
from review_tool.git import BINARY_SAMPLE_BYTES, list_working_files, run_git, walk_folder_files
from review_tool.scope import read_head_text, read_reviewed_bytes
from review_tool.work_folder import find_work, load_state, load_triage, save_state

IMPORT_LINE = re.compile(
    r"^\s*(#\s*include|@?import|from|use|using|require\w*|include\w*|load|source)\b"
    r"|\b(require|import|import_module)\s*\("
)
IMPORT_WORD = re.compile(r"[\w-]+")
MENTIONED_NAME = re.compile(r"[\w.-]+")
NAME_KEY_SEPARATORS = re.compile(r"[-_.]")
SHARED_STEM_LIMIT = 3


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
