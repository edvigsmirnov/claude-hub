"""What the listings share: the source texts they read, their words and changed lines, and what they left out."""
import codecs
import collections
import contextlib
import posixpath
import re
import string
import subprocess
import tempfile
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import CODE_CLASSES, CONFIG_SUFFIXES, CONVERTED_SUFFIXES, DATA_SUFFIXES, DOC_SUFFIXES
from review_tool.git import (
    CHILD_SETUP, FILE_KINDS, LARGEST_COUNTED_FILE, UTF16_MARKS, decode_source, decode_source_line, get_git_environment,
    is_binary_content, list_working_files, open_snapshot_index, read_git_text, read_line_diff, run_git,
)
from review_tool.processes import start_child
from review_tool.record import list_group_files
from review_tool.scope import format_path, get_rename_sources
from review_tool.work_folder import load_triage, read_group

OVER_SIZE_LABEL = "files over 2 MB"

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

# The classes a name search reads by default: code and documents.
SEARCHED_CLASSES = CODE_CLASSES | {"prose"}

# The classes whose mention of a name counts as a use of it; configuration only refers to it.
CODE_USE_CLASSES = {"source", "test"}
HUNK_HEADER = re.compile(r"^@@ -([0-9]+)(?:,[0-9]+)? \+([0-9]+)")

# What the structure listing leaves out of the code classes: files that hold no program text.
STRUCTURE_SKIPPED_SUFFIXES = {
    *DATA_SUFFIXES, *(CONFIG_SUFFIXES - {".gradle"}), *DOC_SUFFIXES, *CONVERTED_SUFFIXES, ".meta", ".html", ".htm",
    ".patch", ".diff", ".cache", ".up2date",
}
NON_PROGRAM_START = re.compile(r"\s*(?:\{\s*[\"}]|%YAML|<\?xml|version https://git-lfs)")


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


def open_review_index(state):
    """Returns the snapshot index context of a git review outside merge request mode, else a context of None."""
    if state["root_kind"] == "git" and state["mode"] != "mr":
        return open_snapshot_index(Path(state["root"]))
    return contextlib.nullcontext()


def list_added_line_numbers(state, path, env):
    """Returns the head numbers of the added lines of one file under review."""
    renames = get_rename_sources(state)
    diff = read_line_diff(Path(state["root"]), state["mode"], state["base"], state["head"], path, env,
                          renames.get(path))
    return {number for number, _line in list_diff_lines(diff, "+")}


def list_listing_paths(work, state, group_number):
    """Returns the code-lens text files under review, only those of group n when a number is given."""
    paths = [entry["path"] for entry in state["files"] if entry["class"] in CODE_CLASSES and not entry["binary"]]
    if group_number is None:
        return paths
    group_files = list_group_files(read_group(load_triage(work, f"--group {group_number}"), group_number))
    return [path for path in paths if path in group_files]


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


def print_over_size(left_out):
    """Prints the "not searched" line for the files over 2 MB only, when the other classes were left out by choice."""
    print_left_out({label: count for label, count in left_out.items() if label == OVER_SIZE_LABEL})


def get_folder(path):
    return posixpath.dirname(path) or "."


def is_program_text(path, text):
    """Tells whether a file of a code class holds program text: not data by its suffix, JSON or YAML by its start, nor
    the pointer Git LFS stores in place of a large file."""
    suffix = posixpath.splitext(path)[1].lower()
    return suffix not in STRUCTURE_SKIPPED_SUFFIXES and not NON_PROGRAM_START.match(text)
