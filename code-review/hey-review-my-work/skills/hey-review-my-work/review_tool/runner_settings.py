"""Which files a project's test runner settings declare as tests."""
import collections
import configparser
import glob
import json
import posixpath
import re
import xml.etree.ElementTree as ElementTree

from review_tool.git import list_working_files
from review_tool.globs import compile_glob

try:
    import tomllib
except ImportError:  # Python before 3.11: TOML test settings are not read.
    tomllib = None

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
TEST_FOLDERS = {
    "test", "tests", "spec", "specs", "__tests__", "testing", "functionaltests", "unittests", "integrationtests",
    "acceptancetests", "e2e",
}
TEST_FOLDER_ENDINGS = ("_tests", "-tests", ".tests", "_test", "-test", ".test")

# A folder such as EditorTests: "Tests" after a lower-case letter, so "Latests" stays a plain folder.
COMPOUND_TEST_FOLDER = re.compile(r"[a-z]Tests$")

# go's folder of test data inside a module, which the go tool ignores as a package.
GO_TEST_DATA = re.compile(r"(?:.*/)?testdata/.*")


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


def is_test_folder(name):
    lower = name.lower()
    return lower in TEST_FOLDERS or lower.endswith(TEST_FOLDER_ENDINGS) or bool(COMPOUND_TEST_FOLDER.search(name))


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
