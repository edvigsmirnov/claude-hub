"""Declarations on added and deleted lines: the new-names and removed-names commands."""
import collections
import contextlib
import os
import posixpath
import re
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import CODE_CLASSES, create_review_classing
from review_tool.git import decode_source_line, open_snapshot_index, read_blob_text, read_line_diff
from review_tool.listings.scanner import (
    CODE_TOKEN, LANGUAGE_BY_SUFFIX, LANGUAGE_WORDS, OPENING_BRACKETS, find_declared_names, is_name_token,
    list_declared_names, make_scanner, reads_hash_bracket_as_attribute, scan_head_lines, scan_source_lines,
)
from review_tool.listings.sources import (
    CODE_USE_CLASSES, HUNK_HEADER, SEARCHED_CLASSES, find_head_words, find_words, get_head_tree, is_program_text,
    list_diff_lines, list_listing_paths, open_review_index, print_left_out, print_over_size,
)
from review_tool.scope import format_path, format_place, format_places, get_rename_sources, read_head_text
from review_tool.work_folder import find_work, load_state

FunctionExtent = collections.namedtuple("FunctionExtent", "start end name parameters inside")

# Kinds that other code reaches, so a count of their uses tells whether anything calls them.
UNIT_KINDS = {"function", "method", "type", "field", "constant"}
STALE_LITERAL_MIN_LENGTH = 4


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


def print_renamed(renamed, file_renames):
    """Prints the renamed names and files, nothing when there are none."""
    if not renamed and not file_renames:
        return
    print(f"renamed: {len(renamed)} names, {len(file_renames)} files")
    for old, (new, places) in renamed.items():
        print(f"  {old} -> {new}  ({len(places)} lines)  {format_place(*places[0])}")
    for path, old_path in file_renames.items():
        print(f"  {format_path(old_path)} -> {format_path(path)}")


def print_unchecked_languages(state, paths, env, subject, known_suffixes, find_items):
    """Prints a "not checked" line per file suffix whose files, read whole, show none of the items a listing looks
    for: its zero would say that the scan does not know the language, not that the files hold none.

    known_suffixes are those the scan has rules for. find_items(path, text) returns the items of one file. A file the
    change deletes is read in the base.
    """
    root = Path(state["root"])
    renames = get_rename_sources(state)
    counts, found_suffixes = collections.Counter(), set()
    for path in paths:
        suffix = posixpath.splitext(path)[1].lower()
        if suffix in known_suffixes or suffix in found_suffixes:
            continue
        text = read_head_text(state, path)
        if text is None and state["mode"] != "whole":
            text = read_blob_text(root, f"{state['base']}:{renames.get(path, path)}", env)
        if not text or not is_program_text(path, text):
            continue
        counts[suffix] += 1
        if find_items(path, text):
            found_suffixes.add(suffix)
    for suffix in sorted(counts.keys() - found_suffixes):
        print(f"not checked: no {subject} found in {counts[suffix]} files {suffix or 'without a suffix'}")


def print_unchecked_names(state, paths, env):
    print_unchecked_languages(
        state, paths, env, "declared name", LANGUAGE_BY_SUFFIX.keys(),
        lambda path, text: list(list_declared_names(path, scan_source_lines(path, text))),
    )


def print_unchecked_functions(state, paths, env):
    print_unchecked_languages(state, paths, env, "function", LANGUAGE_BY_SUFFIX.keys(), find_function_extents)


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
            print_unchecked_functions(state, paths, env)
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
        print_unchecked_names(state, paths, None)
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
    print_unchecked_names(state, paths, None)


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
    print_unchecked_names(state, paths, None)
