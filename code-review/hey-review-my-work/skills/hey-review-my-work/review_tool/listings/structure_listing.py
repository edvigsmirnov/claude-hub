"""The structure command: links between files in the head and the base."""
import collections
import posixpath
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import create_review_classing
from review_tool.git import decode_source_line, run_git, split_text_lines
from review_tool.listings import structure
from review_tool.listings.scanner import make_scanner, reads_hash_bracket_as_attribute
from review_tool.listings.sources import (
    CODE_USE_CLASSES, get_head_tree, is_program_text, list_head_sources, list_tree_blobs, open_review_index,
    print_over_size, refine_sources, stream_blobs,
)
from review_tool.scope import format_path, get_rename_sources
from review_tool.work_folder import find_work, load_state


def list_tree_objects(root, commit):
    """Returns {path: object id} of every entry of the commit tree."""
    listing = run_git(root, "ls-tree", "-r", "-z", commit).stdout.decode("utf-8", "surrogateescape")
    object_ids = {}
    for entry in filter(None, listing.split("\0")):
        details, path = entry.split("\t", 1)
        object_ids[path] = details.split()[2]
    return object_ids


def read_source_file(state, path, text, suffixes, folder_answers):
    """Returns the structure.FileReferences of a source file, with the PHP version of its project."""
    scanner = make_scanner(path, reads_hash_bracket_as_attribute(state, path, folder_answers))

    def split_lines():
        for number, line in enumerate(text.split("\n"), 1):
            code, _holds_comment = scanner.scan_line(line)
            yield structure.SourceLine(number, code, scanner.literals)

    return structure.read_file_references(path, split_lines(), suffixes)


def read_program_texts(sources):
    texts = ((path, decode_source_line(content)) for path, content in sources)
    return {path: text for path, text in texts if is_program_text(path, text)}


def build_structure_tree(files, line_counts, classing):
    test_paths = {path for path in line_counts if classing.classify(path).name == "test"}
    return structure.Tree(structure.find_links(files), line_counts, test_paths)


def read_structure_trees(state, env, classing):
    """Returns the structure.Tree of the reviewed state and, unless the review is whole, that of its base."""
    root = Path(state["root"])
    sources, left_out = list_head_sources(state, env, CODE_USE_CLASSES, classing)
    texts = read_program_texts(sources)
    base_texts = {}
    unchanged = {}
    if state["mode"] != "whole":
        head_ids = list_tree_objects(root, get_head_tree(state, env))
        base_ids = list_tree_objects(root, state["base"])
        blobs, _left_out = list_tree_blobs(root, state["base"], CODE_USE_CLASSES, classing)
        unchanged = {path for _object_id, path in blobs if head_ids.get(path) == base_ids[path] and path in texts}
        changed = [blob for blob in blobs if blob[1] not in unchanged]
        base_sources = refine_sources(stream_blobs(root, changed), CODE_USE_CLASSES, classing, collections.Counter())
        base_texts = read_program_texts(base_sources)
    suffixes = {posixpath.splitext(path)[1].lower() for path in (*texts, *base_texts)} - {""}
    folder_answers = {}
    files = {path: read_source_file(state, path, text, suffixes, folder_answers) for path, text in texts.items()}
    line_counts = {path: len(split_text_lines(text)) for path, text in texts.items()}
    head = build_structure_tree(files.values(), line_counts, classing)
    if state["mode"] == "whole":
        return head, None, left_out
    base_files = [files[path] for path in unchanged] + [
        read_source_file(state, path, text, suffixes, folder_answers) for path, text in base_texts.items()
    ]
    base_line_counts = {path: line_counts[path] for path in unchanged}
    base_line_counts.update((path, len(split_text_lines(text))) for path, text in base_texts.items())
    return head, build_structure_tree(base_files, base_line_counts, classing), left_out


def run_structure(arguments):
    work = find_work(arguments)
    state = load_state(work)
    if arguments.edges and state["mode"] != "whole":
        raise ReviewError("--edges is for a whole review; this review lists every folder link the change adds")
    with open_review_index(state) as env:
        head, base, left_out = read_structure_trees(state, env, create_review_classing(work, state))
    if base is None:
        lines = structure.format_structure(head, arguments.edges, format_path)
    else:
        lines = structure.format_change(base, head, get_rename_sources(state), format_path)
    print("\n".join(lines))
    print_over_size(left_out)
