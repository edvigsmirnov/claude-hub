"""Links between the source files of a tree, found by path, import line and declared name, and what they show about
its structure: central files, folders that use each other, circles, and what a change adds.

No rule belongs to one language: a reference counts when it names a file of the tree. The caller splits each file
into code and string contents, without comments, and passes the lines to read_file_references; find_links then
resolves the references of all files against each other.
"""
import collections
import posixpath
import re

# string contents of a line are in literals; its code keeps only their quotes.
SourceLine = collections.namedtuple("SourceLine", "number code literals")
# target is a file, or a folder when an import names a folder without an entry file, as Go packages do.
Link = collections.namedtuple("Link", "source target line")
# files_by_family is {family: [path]}; ambiguous_names holds the names that files of several folders declare;
# outside_imports is {imported name: [(path, line)]} of the imports that name nothing in the tree.
LinkSearch = collections.namedtuple("LinkSearch", "links files_by_family ambiguous_names outside_imports")
# references is {Reference: first line}, names {(qualifier or None, name): first line}, declared the names of the
# types and members that the file declares. types is {type name: is nested in another type}, namespaces the parts of
# each namespace or package line.
FileReferences = collections.namedtuple("FileReferences", "path references names types declared namespaces")
# parts are the path segments, "." and ".." included. kind: "package" for a dotted name, whose last parts may name
# something inside the file; "path" for a quoted path of an import; "file" for a path anywhere that has a file
# suffix or starts at the own folder; "namespace" for a name with backslashes, whose last part may name something
# inside the file; "stem" for a quoted name that a loader call takes, followed by the name of the call; "library" for
# a quoted import of one word, which names no file.
Reference = collections.namedtuple("Reference", "kind parts")

FAMILY_SUFFIXES = (
    (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"),
    (".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx", ".m", ".mm"),
    (".hlsl", ".shader", ".cginc", ".compute", ".glsl", ".vert", ".frag"),
    (".java", ".kt", ".kts", ".scala"),
    (".css", ".scss", ".sass", ".less"),
    (".sh", ".bash", ".zsh"),
)
FAMILIES = {suffix: suffixes[0] for suffixes in FAMILY_SUFFIXES for suffix in suffixes}
# Languages whose imports name a folder of files, never one file.
FOLDER_IMPORT_FAMILIES = {".go"}
# Kinds of references that can name an outside library, with what joins their parts.
OUTSIDE_KINDS = {"package": ".", "namespace": "\\", "path": "/", "library": ""}
ENTRY_STEMS = {"index", "__init__", "mod"}
# First parts that stand for a folder of the tree the text does not name.
ALIAS_PARTS = {"@", "~", "#", "crate", "self", "super"}

IMPORT_LINE = re.compile(
    r"^\s*(?:(?:pub(?:\([^)]*\))?|public|global)\s+)?[#@]?\s*"
    r"(?:import|from(?=.*\bimport\b)|use|using|include|require|mod(?=.*;)|open|alias)\b(?!\.|\s*[=:\[(])"
    r"(?P<statement>.*)"
)
# A resource that "using" holds until the end of its block, as in "using var reader = new Reader(path)".
USING_RESOURCE = re.compile(r"^\s*using\s+(?:[\w.<>\[\],?]+\s+\w+\s*=|\w+\s*=.*\w\()")
IMPORT_BLOCK_OPENING = re.compile(r"^\s*import\s*\(\s*$")
# A method of an object, such as app.use("/users") or query->from("a/b"), imports nothing; $this->load does.
IMPORT_WORD = re.compile(r"(?<![.>])\b(?:from|use|using)\b|(?<!\.)\b(?:import|include\w*|require\w*|load)\b")
LOADER_WORD = re.compile(r"\b(?:load|include\w*|require_relative)\b")
QUOTED_IMPORT = re.compile(r"\b(?:from|import|require)\s*\(?\s*[\"']")
# What follows the path of an import, as in: with { type: "json" }.
IMPORT_ATTRIBUTES = re.compile(r"\b(?:with|assert)\s*\{")
# A line of a Go import block.
QUOTED_LINE = re.compile(r"^\s*(?:[\w.]+\s+)?\"\"\s*$")
CALLED_NAME = re.compile(r"(\w+)\s*\(")
ANGLE_PATH = re.compile(r"<([\w./+-]+)>")
STATEMENT_TOKEN = re.compile(
    r"(?:::|\\|\.)\s*[{(]|\\?\w+(?:(?:\.|\\|::)\w+)*|\.+(?:\w+(?:\.\w+)*)?|=(?!>)|[,;{}()]"
)
IMPORT_MODIFIERS = {"static", "type", "function", "const", "unsafe", "qualified", "namespace"}
PACKAGE_SEPARATOR = re.compile(r"\.|\\+|::")
NAMESPACE_LINE = re.compile(r"^\s*(?:namespace|package)\s+(\w+(?:(?:\.|\\|::)\w+)*)\s*[;{]?\s*$")
BACKSLASH_NAME = re.compile(r"\\?\w+(?:\\\w+)+")
PATH_TEXT = re.compile(r"[\w@~#.$+\-/\\]+")
STEM_TEXT = re.compile(r"[\w-]+")
# A name before "=" is assigned to, so it names a member.
NAME_CHAIN = re.compile(r"(?P<member>\??\.|::|->)?(?P<names>[\w$]+(?:(?:\??\.|::|->|\\)[\w$]+)*)(?![\w$]|\s*=(?![=>]))")
CHAIN_SEPARATOR = re.compile(r"\??\.|::|->|\\")
TYPE_NAME = re.compile(r"[A-Z]\w+")
# A name declared with another type before it, such as "float Speed" or "List<int> Items". "Color Color" is left
# out, since the name also stands for the type there.
MEMBER_DECLARATION = re.compile(
    r"(?:\b(?!(?P<type>[A-Z]\w*)\s+(?P=type)\b)"
    r"(?:[A-Z]\w*|void|bool|byte|char|short|int|long|float|double|decimal|string|object|dynamic)"
    r"|\w>|\w\?|\[\])\s+(?P<name>[A-Z]\w+)"
)
TYPE_DECLARATION = re.compile(
    r"\b(?:class|struct|interface|enum|record|trait|protocol|union|type|mixin|extension|object)\s+"
    r"(?:class\s+|struct\s+)?([A-Z]\w+)"
    r"|\bdelegate\s+[\w<>\[\],.?\s]+?\s([A-Z]\w+)\s*[(<]"
)


def match_import(code):
    """Returns the IMPORT_LINE match of a line that starts an import, else None."""
    return None if USING_RESOURCE.match(code) else IMPORT_LINE.match(code)


def is_import_line(code):
    """Tells whether a line of code, its strings emptied, is an import, namespace or package line."""
    if NAMESPACE_LINE.match(code) or QUOTED_IMPORT.search(code) or QUOTED_LINE.match(code):
        return True
    return bool(match_import(code)) and not ("=" in code and "(" in code)


def get_family(path):
    """Returns the name of the group of suffixes whose files can use each other, such as ".ts" for a .jsx file."""
    suffix = posixpath.splitext(path)[1].lower()
    return FAMILIES.get(suffix, suffix)


class ImportStatement:
    """Reads the dotted names of an import statement, which may run over several lines.

    names holds the (line number, name) pairs read so far, each member joined to its package. is_open tells whether
    a bracket of the statement is still open, so that the next line belongs to it.
    """

    def __init__(self):
        self.names = []
        self.is_open = False
        self.package = ""
        self.outer_packages = []
        self.last_name = ""
        self.expects_name = True

    def read(self, line_number, text):
        for token in STATEMENT_TOKEN.findall(text):
            # A bracket right after a name holds no names of the import: PHP "use Loggable { ... }".
            if token == ";" or (token in ("{", "(") and self.last_name):
                self.outer_packages.clear()
                break
            if token in ("}", ")"):
                self.package = self.outer_packages.pop() if self.outer_packages else ""
                self.last_name = ""
            elif token in (",", "{", "(", "=", "import") or token[-1] in "{(":
                self.start_name(token)
            elif self.expects_name and token not in IMPORT_MODIFIERS:
                self.last_name = self.join_to_package(token)
                self.names.append((line_number, self.last_name))
                self.expects_name = False
        self.is_open = bool(self.outer_packages)
        if self.package and not self.names and not self.is_open:
            self.names.append((line_number, self.package))

    def start_name(self, token):
        """Prepares for the name after a comma, an opening bracket, "=" or "import"."""
        if token[-1] in "{(":
            self.outer_packages.append(self.package)
        if token not in (",", "{", "(") and self.last_name:
            # The name before is the package of what follows or, before "=", an alias: no import of its own.
            self.names.pop()
            if token != "=":
                self.package = self.last_name
        self.last_name = ""
        self.expects_name = True

    def join_to_package(self, name):
        if not self.package or self.package.endswith("."):
            return self.package + name
        separator = "\\" if "\\" in self.package else "."
        return f"{self.package}{separator}{name}"


def make_name_reference(name):
    """Returns the Reference of a dotted name; leading dots count folders upwards, as in Python."""
    rest = name.lstrip(".")
    dots = len(name) - len(rest)
    leading = (".", *[".."] * (dots - 1)) if dots else ()
    parts = (*leading, *(part for part in PACKAGE_SEPARATOR.split(rest) if part))
    return Reference("namespace" if "\\" in name else "package", parts)


def split_path(text):
    return tuple(part for part in re.split(r"[/\\]+", text) if part)


def read_path_references(texts, is_import, suffixes):
    """Yields the references of the paths written in string contents or in other text."""
    for text in texts:
        if "/" not in text and "\\" not in text and "." not in text:
            continue
        if "://" in text:
            continue
        for word in PATH_TEXT.findall(text):
            parts = split_path(word)
            if not parts or parts == (".",) and not is_import:
                continue
            has_suffix = posixpath.splitext(parts[-1])[1].lower() in suffixes
            if has_suffix or (parts[0] in (".", "..") and len(parts) > 1):
                yield Reference("file", parts)
            elif is_import and (len(parts) > 1 or parts[0] in (".", "..")):
                yield Reference("path", parts)


def read_type_names(code, known_chains):
    """Yields (qualifier or None, name) for each capitalised name; the qualifier is the word before its dot, "" for
    a member of an expression. known_chains, a set, gains the dotted names read; one it holds is read no more."""
    for chain in NAME_CHAIN.findall(code):
        if chain in known_chains:
            continue
        known_chains.add(chain)
        member, names_text = chain
        qualifier = "" if member else None
        for name in CHAIN_SEPARATOR.split(names_text):
            if TYPE_NAME.fullmatch(name):
                yield qualifier, name
            qualifier = name


class ImportReader:
    """Reads the references of a file's lines to other files, one line after the other."""

    def __init__(self, suffixes):
        self.suffixes = suffixes
        self.statement = None
        self.in_block = False

    def read(self, line):
        """Returns the (line number, Reference) pairs of a line. The names of an import that runs over lines come
        with its last line, since a path there says that they are no modules: import { a } from "./b"."""
        found = [(line.number, reference) for reference in self.read_paths(line, self.read_import(line))]
        if self.statement and (line.literals or not self.statement.is_open):
            if not line.literals:
                found.extend((number, make_name_reference(name)) for number, name in self.statement.names)
            self.statement = None
        return found

    def read_import(self, line):
        """Follows the import statement or block the line belongs to and tells whether the line is part of one."""
        if self.in_block:
            self.in_block = ")" not in line.code
            return True
        if self.statement:
            self.statement.read(line.number, line.code)
            return True
        self.in_block = bool(IMPORT_BLOCK_OPENING.match(line.code))
        match = match_import(line.code)
        if match and not line.literals and not ANGLE_PATH.search(line.code):
            self.statement = ImportStatement()
            self.statement.read(line.number, match["statement"])
        return bool(match or self.in_block or IMPORT_WORD.search(line.code))

    def read_paths(self, line, is_import):
        """Yields the references the line writes as a path, a quoted name or a name with backslashes."""
        code, literals = line.code, line.literals
        if match_import(code) and not literals:
            yield from read_path_references(ANGLE_PATH.findall(code), True, self.suffixes)
        yield from read_path_references(literals, is_import, self.suffixes)
        if QUOTED_IMPORT.search(code) or (is_import and QUOTED_LINE.match(code)):
            for literal in literals[:1] if IMPORT_ATTRIBUTES.search(code) else literals:
                if STEM_TEXT.fullmatch(literal):
                    yield Reference("library", (literal,))
        if LOADER_WORD.search(code):
            called = CALLED_NAME.findall(code)
            for literal in literals:
                if STEM_TEXT.fullmatch(literal):
                    yield Reference("stem", (literal, called[-1] if called else ""))
        if "/" in code:
            for reference in read_path_references([code], False, self.suffixes):
                if len(reference.parts) > 1:
                    yield reference
        if "\\" in code:
            yield from map(make_name_reference, BACKSLASH_NAME.findall(code))


def read_file_references(path, lines, suffixes):
    """Returns the FileReferences of one file.

    lines are its SourceLines in order. suffixes are the lower-case file suffixes of the tree, which tell a file
    name such as "tools/run.py" from other text with a dot.
    """
    references, names, types, members = {}, {}, {}, set()
    namespaces = []
    type_indent = None
    known_chains = set()
    import_reader = ImportReader(suffixes)
    for line in lines:
        code = line.code
        namespace_match = NAMESPACE_LINE.match(code)
        if namespace_match:
            namespaces.append(tuple(PACKAGE_SEPARATOR.split(namespace_match[1])))
            continue
        for number, reference in import_reader.read(line):
            if reference.parts:
                references.setdefault(reference, number)
        for match in TYPE_DECLARATION.finditer(code):
            indent = len(code) - len(code.lstrip())
            type_indent = indent if type_indent is None else min(type_indent, indent)
            types.setdefault(match[1] or match[2], indent > type_indent)
        members.update(match["name"] for match in MEMBER_DECLARATION.finditer(code))
        if not match_import(code):
            for name in read_type_names(code, known_chains):
                names.setdefault(name, line.number)
    return FileReferences(path, references, names, types, types.keys() | members, namespaces)


def get_folder(path):
    return posixpath.dirname(path) or "."


def count_shared_folders(path, other):
    shared = 0
    for part, other_part in zip(posixpath.dirname(path).split("/"), posixpath.dirname(other).split("/")):
        if part != other_part:
            break
        shared += 1
    return shared


def choose_nearest(candidates, source):
    """Returns the file of the (spoken path, file) candidates that shares the most folders with the source, of
    several the one with the shortest spoken path in folders, or None when that leaves several."""
    def get_rank(candidate):
        spoken, path = candidate
        return -count_shared_folders(path, source), spoken.count("/")

    ranked = sorted(candidates, key=get_rank)
    if not ranked or (len(ranked) > 1 and get_rank(ranked[0]) == get_rank(ranked[1])):
        return None
    return ranked[0][1]


def list_spoken_paths(path):
    """Returns the paths a text may use for a file: with and without its suffix, and the folder of an entry file."""
    stem_path = posixpath.splitext(path)[0]
    folder = posixpath.dirname(path)
    is_entry = posixpath.basename(stem_path) in ENTRY_STEMS and folder
    return [path, stem_path, folder] if is_entry else [path, stem_path]


def find_base_folder(target, tail):
    """Returns the folder of the tree that a target's path has before tail."""
    for spoken in list_spoken_paths(target):
        if f"/{spoken}".lower().endswith(f"/{tail}".lower()):
            return spoken[:-len(tail)].rstrip("/") or "."
    return get_folder(target)


class PathIndex:
    """The files and folders of a tree, found by the end of the path that a text names. Letter case is ignored."""

    def __init__(self, files):
        self.files = collections.defaultdict(list)
        self.folders = collections.defaultdict(list)
        self.folder_families = collections.defaultdict(set)
        # {leading parts: folders}: what the parts left out before a match of two or more parts stand for, such as a
        # package name.
        self.prefix_folders = collections.defaultdict(set)
        self.files_by_full_name = {}
        self.resolved = {}
        for file in sorted(files, key=lambda file: file.path):
            path = file.path
            stem_path = posixpath.splitext(path)[0]
            if file.namespaces:
                full_name = (*file.namespaces[0], posixpath.basename(stem_path))
                self.files_by_full_name.setdefault((get_family(path), full_name), path)
            folder = posixpath.dirname(path)
            for name in dict.fromkeys(list_spoken_paths(path)):
                self.files[posixpath.basename(name).lower()].append((f"/{name.lower()}", path))
            self.folder_families[folder or "."].add(get_family(path))
            while folder:
                if folder not in self.folders[posixpath.basename(folder).lower()]:
                    self.folders[posixpath.basename(folder).lower()].append(folder)
                folder = posixpath.dirname(folder)

    def find_loaded_file(self, stem, called_name, source):
        """Returns the file a loader call names: "x_model" in load.model("x_model"), "url" in load.helper("url").

        The called name may end the file name ("url_helper") or name its folder ("helpers"); a folder of that name
        wins over others.
        """
        for spoken in (stem, f"{stem}_{called_name}"):
            folder_start = f"/{called_name[:-1].lower()}" if len(called_name) > 2 else "/"
            in_folder = [
                (name, path) for name, path in self.files.get(spoken.lower(), ())
                if folder_start in posixpath.dirname(name) and get_family(path) == get_family(source) and path != source
            ]
            target = choose_nearest(in_folder, source) or self.find_file(spoken, source)
            if target:
                return target
        return None

    def find_file(self, tail, source, is_exact=False):
        """Returns the file whose path ends with tail, or is tail when is_exact.

        With several, those of the source's family come first, then the one choose_nearest picks. The source itself
        is never the answer.
        """
        for spoken in dict.fromkeys((tail.lower(), posixpath.splitext(tail)[0].lower())):
            found = [
                (name, path) for name, path in self.files.get(posixpath.basename(spoken), ())
                if path != source and (name == f"/{spoken}" if is_exact else name.endswith(f"/{spoken}"))
            ]
            found = [found_file for found_file in found if get_family(found_file[1]) == get_family(source)] or found
            if not found:
                continue
            return found[0][1] if is_exact else choose_nearest(found, source)
        return None

    def find_folder(self, tail):
        """Returns the one folder whose path ends with tail, or None."""
        found = [
            folder for folder in self.folders.get(posixpath.basename(tail).lower(), ())
            if f"/{folder.lower()}".endswith(f"/{tail.lower()}")
        ]
        return found[0] if len(found) == 1 else None

    def is_part_of_tree(self, parts, namespaces):
        """Tells whether an unresolved import still names something of the tree: a relative path, a declared
        namespace or a folder."""
        return parts[0] in (".", "..", *ALIAS_PARTS) or parts in namespaces or parts[:-1] in namespaces or (
            self.find_folder("/".join(parts)) is not None
        )

    def is_package_folder(self, folder, source):
        return folder is not None and get_family(source) in self.folder_families.get(folder, ())

    def find_target(self, path, reference, source, is_exact):
        """Returns the file, or for a quoted import the folder of files, at a path or, when not is_exact, at its
        end."""
        folder = None
        if reference.kind == "path":
            folder = path if is_exact else self.find_folder(path)
            folder = folder if self.is_package_folder(folder, source) else None
        if folder is not None and get_family(source) in FOLDER_IMPORT_FAMILIES:
            return folder
        return self.find_file(path, source, is_exact) or folder

    def resolve_relative(self, reference, source):
        path = posixpath.normpath(posixpath.join(posixpath.dirname(source), *reference.parts))
        return self.find_target(path, reference, source, is_exact=True)

    def resolve_prefixed(self, reference, source, start):
        """Returns the target of a name whose parts before start stand for one known folder of the tree."""
        rest = reference.parts[start:]
        found = {
            self.find_target(posixpath.normpath(posixpath.join(folder, *rest)), reference, source, is_exact=True)
            for folder in self.prefix_folders.get(reference.parts[:start], ())
        }
        found.discard(None)
        return found.pop() if len(found) == 1 else None

    def resolve_tail(self, reference, source, is_shortened):
        """Returns the target whose path ends with the parts, the leading ones left out as far as needed.

        One part alone matches after others only when the ones before it stand for a folder of the tree; in a name
        shortened at its end, only after an alias, since one word left of the middle says too little.
        """
        parts = reference.parts
        for start in range(len(parts)):
            tail = "/".join(parts[start:])
            is_last_part = start and start == len(parts) - 1
            is_alias = start and (parts[start - 1] in ALIAS_PARTS or "$" in parts[start - 1])
            if is_last_part and is_shortened and not is_alias:
                return None
            target = self.resolve_prefixed(reference, source, start)
            if target or (is_last_part and not is_alias):
                break
            target = self.find_target(tail, reference, source, is_exact=False)
            if target:
                if start and not is_last_part:
                    self.prefix_folders[parts[:start]].add(find_base_folder(target, tail))
                break
            if reference.kind in ("package", "namespace") and self.find_folder(tail):
                return None
        return target or self.resolve_prefixed(reference, source, len(parts))

    def resolve(self, reference, source):
        """Returns the file or folder a reference of the source file names, or None."""
        if reference.kind == "library":
            return None
        # Files of one folder and family share the answer, except where the source's own name plays a part.
        if any(posixpath.basename(name).lower() in map(str.lower, reference.parts)
               for name in list_spoken_paths(source)):
            return self.find_named_target(reference, source)
        key = (reference, posixpath.dirname(source), get_family(source))
        if key not in self.resolved:
            self.resolved[key] = self.find_named_target(reference, source)
        return self.resolved[key]

    def find_named_target(self, reference, source):
        parts = reference.parts
        if reference.kind == "stem":
            return self.find_loaded_file(*parts, source)
        shortest = {"package": 1, "namespace": min(2, len(parts))}.get(reference.kind, len(parts))
        for count in range(len(parts), shortest - 1, -1):
            part_reference = Reference(reference.kind, parts[:count])
            target = self.files_by_full_name.get((get_family(source), parts[:count]))
            target = target or self.resolve_relative(part_reference, source)
            if not target and parts[0] not in (".", ".."):
                target = self.resolve_tail(part_reference, source, is_shortened=count < len(parts))
            if target:
                is_same_family = get_family(target) == get_family(source) or target in self.folder_families
                return target if reference.kind == "file" or is_same_family else None
        return None


def resolve_references(index, files):
    """Returns {(source, target): line} of the references that name a file or folder of the tree, and
    {imported name: [(path, line)]} of the imports that name none."""
    namespaces = {namespace[:depth] for file in files for namespace in file.namespaces
                  for depth in range(1, len(namespace) + 1)}
    # The first round only finds the folders that package names stand for.
    for _round in range(2):
        index.resolved.clear()
        links = {}
        outside_imports = collections.defaultdict(list)
        for file in files:
            for reference, line in file.references.items():
                target = index.resolve(reference, file.path)
                if target is not None:
                    pair = (file.path, target)
                    links[pair] = min(line, links.get(pair, line))
                elif reference.kind in OUTSIDE_KINDS and not index.is_part_of_tree(reference.parts, namespaces):
                    outside_imports[OUTSIDE_KINDS[reference.kind].join(reference.parts)].append((file.path, line))
    return links, outside_imports


def list_visible_namespaces(file):
    """Returns {namespace parts: depth} of the namespaces whose types a file names without a qualifier: its own and
    those around it with their depth, and the imported ones with depth 0."""
    visible = {(): 0}
    for reference in file.references:
        if reference.kind in ("package", "namespace"):
            visible[reference.parts] = 0
            visible.setdefault(reference.parts[:-1], 0)
    for namespace in file.namespaces:
        for depth in range(1, len(namespace) + 1):
            visible[namespace[:depth]] = depth
    return visible


def is_named_by(owner, name, qualifier, visible):
    """Tells whether a type name with the qualifier before it, or None, can stand for the type the owner file
    declares.

    Library types and members share names with types of the tree, so a plain name needs a visible namespace, and a
    nested or qualified one needs the type, file, folder or namespace that holds it as its qualifier.
    """
    if qualifier is None:
        return not owner.types[name] and (
            not owner.namespaces or any(namespace in visible for namespace in owner.namespaces)
        )
    if qualifier in owner.types:
        return owner.types[name]
    holders = posixpath.splitext(owner.path)[0].split("/")
    return qualifier in holders or any(qualifier in namespace for namespace in owner.namespaces)


def choose_owner(name, owners, visible):
    """Returns the path of the file that declares the type, or None when files of several folders may.

    The innermost namespace around the use wins. A type declared in several files of one folder stands for the file
    of its name.
    """
    def get_depth(owner):
        return max((visible.get(namespace, 0) for namespace in owner.namespaces), default=0)

    deepest = max(map(get_depth, owners))
    paths = [owner.path for owner in owners if get_depth(owner) == deepest]
    if len({posixpath.dirname(path) for path in paths}) > 1:
        return None
    return next((path for path in paths if posixpath.splitext(posixpath.basename(path))[0] == name), paths[0])


def resolve_type_names(files):
    """Returns ({(source, target): line}, ambiguous names) of the uses of types that the files declare."""
    declaring = collections.defaultdict(list)
    for file in sorted(files, key=lambda file: file.path):
        for name in file.types:
            declaring[name].append(file)
    links, ambiguous = {}, set()
    for file in files:
        visible = list_visible_namespaces(file)
        for (qualifier, name), line in file.names.items():
            if name not in declaring or name in file.declared:
                continue
            owners = [owner for owner in declaring[name] if is_named_by(owner, name, qualifier, visible)]
            if not owners:
                continue
            target = choose_owner(name, owners, visible)
            if target is None:
                ambiguous.add(name)
            else:
                pair = (file.path, target)
                links[pair] = min(line, links.get(pair, line))
    return links, ambiguous


def find_links(files):
    """Returns the LinkSearch of a tree from the FileReferences of its files.

    Declared names count only in a family where fewer than half of the files hold a link by path or import: where
    imports are written out, a type name without one is another thing with the same name.
    """
    files = list(files)
    index = PathIndex(files)
    links, outside_imports = resolve_references(index, files)
    families = collections.defaultdict(list)
    for file in files:
        families[get_family(file.path)].append(file)
    linked = {source for source, target in links if get_family(source) == get_family(target) or
              target in index.folder_families}
    ambiguous_names = set()
    for members in families.values():
        if 2 * sum(file.path in linked for file in members) >= len(members):
            continue
        type_links, ambiguous = resolve_type_names(members)
        ambiguous_names |= ambiguous
        for pair, line in type_links.items():
            links.setdefault(pair, line)
    return LinkSearch(
        [Link(source, target, line) for (source, target), line in sorted(links.items())],
        {family: sorted(file.path for file in members) for family, members in sorted(families.items())},
        ambiguous_names,
        dict(sorted(outside_imports.items())),
    )


# What a tree of files is made of: search is its LinkSearch, line_counts {path: lines}, test_paths its test files.
Tree = collections.namedtuple("Tree", "search line_counts test_paths")

LISTED_FOLDERS = 40
LISTED_FILES = 10
LISTED_CIRCLES = 10
LISTED_MEMBERS = 20
LISTED_EDGES = 60
# A file is listed as central with at least this many files on both sides, or used from this many folders.
CENTRAL_FILE_LINKS = 8
WIDE_FILE_FOLDERS = 4


def get_link_folders(link, tree):
    """Returns the folder of a link's source and of its target; a target that is a folder stands for itself."""
    target = get_folder(link.target) if link.target in tree.line_counts else link.target
    return get_folder(link.source), target


def select_family_links(tree):
    """Returns the links inside one family; a path between languages is a mention, which closes no circle."""
    return [
        link for link in tree.search.links
        if link.target not in tree.line_counts or get_family(link.source) == get_family(link.target)
    ]


def group_folder_links(links, tree):
    """Returns {(source folder, target folder): [Link]} of the links between two folders."""
    edges = collections.defaultdict(list)
    for link in links:
        source, target = get_link_folders(link, tree)
        if source != target:
            edges[source, target].append(link)
    return dict(edges)


def group_following(edges):
    following = collections.defaultdict(set)
    for source, target in edges:
        following[source].add(target)
    return following


def find_shortest_path(following, start, goal, members=None):
    """Returns the nodes of a shortest path from start to goal, both included, or None; members, when given, are the
    only nodes it may pass."""
    previous = {start: None}
    queue = collections.deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            path = []
            while node is not None:
                path.append(node)
                node = previous[node]
            return path[::-1]
        for target in sorted(following.get(node, ())):
            if target not in previous and (members is None or target in members):
                previous[target] = node
                queue.append(target)
    return None


def find_circles(edges):
    """Returns the groups of nodes that all reach each other over the edges, the largest first, each sorted."""
    following = group_following(edges)
    order, lowest, on_stack, stack, circles = {}, {}, set(), [], []
    for root in sorted(following):
        if root in order:
            continue
        # Tarjan's algorithm with its own stack, since a long chain of links exceeds Python's recursion limit.
        visits = [(root, iter(sorted(following[root])))]
        order[root] = lowest[root] = len(order)
        stack.append(root)
        on_stack.add(root)
        while visits:
            node, targets = visits[-1]
            target = next(targets, None)
            if target is None:
                visits.pop()
                if visits:
                    lowest[visits[-1][0]] = min(lowest[visits[-1][0]], lowest[node])
                if lowest[node] == order[node]:
                    start = stack.index(node)
                    if len(stack) - start > 1:
                        circles.append(sorted(stack[start:]))
                    on_stack.difference_update(stack[start:])
                    del stack[start:]
            elif target not in order:
                order[target] = lowest[target] = len(order)
                stack.append(target)
                on_stack.add(target)
                visits.append((target, iter(sorted(following.get(target, ())))))
            elif target in on_stack:
                lowest[node] = min(lowest[node], order[target])
    return sorted(circles, key=lambda circle: (-len(circle), circle))


def find_shortest_circle(edges, members):
    """Returns the nodes of a shortest closed path among the members, its first node repeated at the end."""
    following = group_following(edges)
    members = set(members)
    shortest = None
    for source in sorted(members):
        for target in sorted(following[source] & members):
            path = find_shortest_path(following, target, source, members)
            if path and (shortest is None or len(path) + 1 < len(shortest)):
                shortest = [source, *path]
            if len(shortest or ()) == 3:
                return shortest
    return shortest


def find_new_circles(edges, base_edges):
    """Returns the circles that edges missing in base_edges close, each as a closed path of nodes."""
    following = group_following(edges)
    circles = {}
    for source, target in sorted(edges.keys() - base_edges.keys()):
        path = find_shortest_path(following, target, source)
        if path:
            circles.setdefault(frozenset(path), [source, *path])
    return list(circles.values())


def compute_instability(edges):
    """Returns {folder: outgoing / (incoming + outgoing)} over the distinct folder edges."""
    outgoing = collections.Counter(source for source, _target in edges)
    incoming = collections.Counter(target for _source, target in edges)
    return {folder: outgoing[folder] / (outgoing[folder] + incoming[folder]) for folder in outgoing | incoming}


def limit_lines(lines, limit):
    return [*lines[:limit], f"  +{len(lines) - limit} more"] if len(lines) > limit else lines


def format_links(links, format_path):
    more = f" (+{len(links) - 1} more)" if len(links) > 1 else ""
    return f"{format_path(links[0].source)}:{links[0].line}{more}"


def format_edges(edges, counted_edges, label, format_path):
    """Returns a line per edge: its links in counted_edges both ways, the instability of both ends, its place."""
    instability = compute_instability(counted_edges)

    def format_instability(folder):
        return f"{instability[folder]:.2f}" if folder in instability else "-"

    return [
        f"  {format_path(source)} -> {format_path(target)}  {label}: {len(counted_edges.get((source, target), ()))} "
        f"forward, {len(counted_edges.get((target, source), ()))} back; "
        f"I {format_instability(source)} -> {format_instability(target)}  {format_links(links, format_path)}"
        for (source, target), links in sorted(edges.items())
    ]


def format_circle(circle, edges, format_path):
    return [
        f"    {format_path(source)} -> {format_path(target)}  {format_links(edges[source, target], format_path)}"
        for source, target in zip(circle, circle[1:])
    ]


def format_circles(title, edges, format_path):
    """Returns the lines of all circles over the edges: the members of each and the links of a shortest one."""
    circles = find_circles(edges)
    lines = [f"circles of {title}: {len(circles)}"]
    for members in circles[:LISTED_CIRCLES]:
        more = f" (+{len(members) - LISTED_MEMBERS} more)" if len(members) > LISTED_MEMBERS else ""
        lines.append(f"  {len(members)} {title}: " + ", ".join(map(format_path, members[:LISTED_MEMBERS])) + more)
        lines.extend(format_circle(find_shortest_circle(edges, members), edges, format_path))
    if len(circles) > LISTED_CIRCLES:
        lines.append(f"  +{len(circles) - LISTED_CIRCLES} more")
    return lines


def format_new_circles(title, edges, base_edges, format_path):
    circles = find_new_circles(edges, base_edges)
    lines = [f"new circles of {title}: {len(circles)}"]
    for circle in circles[:LISTED_CIRCLES]:
        lines.append("  " + " -> ".join(map(format_path, circle)))
        lines.extend(format_circle(circle, edges, format_path))
    if len(circles) > LISTED_CIRCLES:
        lines.append(f"  +{len(circles) - LISTED_CIRCLES} more")
    return lines


def format_coverage(tree):
    """Returns the lines that say how many files of each language were read and hold or receive a link. A language of
    several files without any link was not checked: its links are written in a way the search does not know."""
    linked = {path for link in tree.search.links for path in (link.source, link.target)}
    lines, unchecked = [], []
    for family, paths in tree.search.files_by_family.items():
        count = sum(path in linked for path in paths)
        name = family or "without a suffix"
        if count or len(paths) == 1:
            lines.append(f"{name} {len(paths)} files, {count} linked")
        else:
            unchecked.append(f"not checked: no link found in {len(paths)} files {name}")
    return [*(["read: " + "; ".join(lines)] if lines else []), *unchecked]


def format_ambiguous(tree):
    names = tree.search.ambiguous_names
    return f"; type names declared in several folders, not listed: {len(names)}" if names else ""


def format_folders(tree, format_path):
    counts = collections.Counter(map(get_folder, tree.line_counts))
    lines = collections.Counter()
    for path, line_count in tree.line_counts.items():
        lines[get_folder(path)] += line_count
    listed = [
        f"  {format_path(folder)}: {counts[folder]} files, {line_count} lines"
        for folder, line_count in sorted(lines.items(), key=lambda item: (-item[1], item[0]))
    ]
    return [f"folders: {len(counts)}, by lines", *limit_lines(listed, LISTED_FOLDERS)]


def format_central_files(tree, format_path):
    """Returns the lines of the largest files, of the files that many others use and that use many, and of those used
    from the most folders. What test files use does not count, since a test uses whatever it checks."""
    users, used, folders = collections.Counter(), collections.Counter(), collections.defaultdict(set)
    for link in tree.search.links:
        if link.source in tree.test_paths or link.target not in tree.line_counts:
            continue
        users[link.target] += 1
        used[link.source] += 1
        if get_folder(link.source) != get_folder(link.target):
            folders[link.target].add(get_folder(link.source))
    largest = sorted(tree.line_counts.items(), key=lambda item: (-item[1], item[0]))
    central = sorted(
        (path for path in users if min(users[path], used[path]) >= CENTRAL_FILE_LINKS),
        key=lambda path: (-users[path] * used[path], path),
    )
    wide = sorted(
        (path for path in folders if len(folders[path]) >= WIDE_FILE_FOLDERS),
        key=lambda path: (-len(folders[path]), path),
    )
    return [
        "largest files:",
        *(f"  {format_path(path)}: {line_count} lines" for path, line_count in largest[:LISTED_FILES]),
        f"files that {CENTRAL_FILE_LINKS} or more use and that use {CENTRAL_FILE_LINKS} or more: {len(central)}",
        *limit_lines([f"  {format_path(path)}: used by {users[path]}, uses {used[path]}" for path in central],
                     LISTED_FILES),
        f"files used from {WIDE_FILE_FOLDERS} or more other folders: {len(wide)}",
        *limit_lines([f"  {format_path(path)}: {len(folders[path])} folders" for path in wide], LISTED_FILES),
    ]


def format_structure(tree, shows_edges, format_path):
    """Returns the lines that describe a whole tree. Without shows_edges, many folder edges are only counted."""
    family_links = select_family_links(tree)
    edges = group_folder_links(tree.search.links, tree)
    family_edges = group_folder_links(family_links, tree)
    file_edges = {(link.source, link.target): [link] for link in family_links if link.target in tree.line_counts}
    pairs = sorted(
        (pair for pair in family_edges if pair[0] < pair[1] and pair[::-1] in family_edges),
        key=lambda pair: (-min(len(family_edges[pair]), len(family_edges[pair[::-1]])), pair),
    )
    is_long = len(edges) > LISTED_EDGES and not shows_edges
    return [
        f"structure: {len(tree.line_counts)} files, {sum(tree.line_counts.values())} lines, "
        f"{len(tree.search.links)} links{format_ambiguous(tree)}",
        *format_coverage(tree),
        *format_folders(tree, format_path),
        *format_central_files(tree, format_path),
        f"links between folders: {len(edges)}" + (", listed with --edges" if is_long else ""),
        *([] if is_long else format_edges(edges, edges, "links", format_path)),
        f"folders that use each other: {len(pairs)}",
        *limit_lines([
            f"  {format_path(first)} <-> {format_path(second)}  "
            f"{len(family_edges[first, second])} forward {format_links(family_edges[first, second], format_path)}, "
            f"{len(family_edges[second, first])} back {format_links(family_edges[second, first], format_path)}"
            for first, second in pairs
        ], LISTED_FOLDERS),
        *format_circles("folders", family_edges, format_path),
        *format_circles("files", file_edges, format_path),
    ]


def map_moved_folders(base_paths, head_paths, moved_files):
    """Returns {base folder: head folder} of the folders whose kept files all moved to one other folder.

    moved_files is {base path: head path}; a file in neither it nor head_paths was deleted and counts for nothing.
    """
    destinations = collections.defaultdict(set)
    for path in base_paths:
        if path in moved_files or path in head_paths:
            destinations[get_folder(path)].add(get_folder(moved_files.get(path, path)))
    return {
        folder: next(iter(targets)) for folder, targets in destinations.items()
        if len(targets) == 1 and folder not in targets
    }


def format_change(base, head, renames, format_path):
    """Returns the lines that say which links, outside imports and circles the head tree has and the base lacks.

    renames is {head path: base path}; a link of a renamed file is not new, nor one to a folder whose files moved
    together.
    """
    head_paths = {old: new for new, old in renames.items()}
    head_paths.update(map_moved_folders(base.line_counts, head.line_counts, head_paths))
    base_links = [
        link._replace(source=head_paths.get(link.source, link.source), target=head_paths.get(link.target, link.target))
        for link in base.search.links
    ]
    base_tree = base._replace(
        search=base.search._replace(links=base_links),
        line_counts={head_paths.get(path, path): count for path, count in base.line_counts.items()},
    )
    base_pairs = {(link.source, link.target) for link in base_links}
    new_links = [link for link in head.search.links if (link.source, link.target) not in base_pairs]
    new_edges = group_folder_links(new_links, head)
    outside = [
        f"  {name}  {format_path(places[0][0])}:{places[0][1]}"
        for name, places in head.search.outside_imports.items() if name not in base.search.outside_imports
    ]
    inside_count = len(new_links) - sum(map(len, new_edges.values()))
    lines = [
        f"new links: {len(new_links)} ({inside_count} inside one folder, not listed), in {len(new_edges)} folder "
        f"edges{format_ambiguous(head)}",
        *format_edges(new_edges, group_folder_links(base_links, base_tree), "base", format_path),
        f"new outside imports: {len(outside)}",
        *limit_lines(outside, LISTED_FOLDERS),
    ]
    head_family_links, base_family_links = select_family_links(head), select_family_links(base_tree)
    lines.extend(format_new_circles(
        "folders", group_folder_links(head_family_links, head), group_folder_links(base_family_links, base_tree),
        format_path,
    ))
    file_edges, base_file_edges = (
        {(link.source, link.target): [link] for link in links if link.target in tree.line_counts}
        for links, tree in ((head_family_links, head), (base_family_links, base_tree))
    )
    lines.extend(format_new_circles("files", file_edges, base_file_edges, format_path))
    return [*lines, *format_coverage(head)]
