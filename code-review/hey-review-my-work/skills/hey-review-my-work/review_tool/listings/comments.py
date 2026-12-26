"""Comment units by category, and comments that name what a change removed."""
import collections
import re

from review_tool.errors import ReviewError
from review_tool.file_classes import CODE_CLASSES, create_review_classing
from review_tool.listings.names import (
    find_changed_declarations, find_deleted_literals, find_renamed_names, list_changed_functions,
    print_unchecked_functions, print_unchecked_languages, print_unchecked_names,
)
from review_tool.listings.scanner import (
    LANGUAGE_WORDS, SOURCE_SYNTAX, WORD_TOKEN, make_scanner, reads_hash_bracket_as_attribute,
)
from review_tool.listings.sources import (
    find_name_tokens, list_added_line_numbers, list_head_sources, list_listing_paths, open_review_index,
    print_over_size, split_name_keys,
)
from review_tool.scope import format_path, format_place, read_head_text
from review_tool.work_folder import find_work, load_state

CommentUnit = collections.namedtuple("CommentUnit", "path first last category text")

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


def print_unchecked_comments(state, paths, env):
    print_unchecked_languages(state, paths, env, "comment", SOURCE_SYNTAX.keys(), list_comment_units)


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
            print_unchecked_names(state, paths, env)
        elif arguments.nearby:
            print_nearby_comments(state, paths, env)
            print_unchecked_functions(state, paths, env)
        else:
            print_comment_units(state, paths, find_comment_units(state, paths, env), arguments.all)
        print_unchecked_comments(state, paths, env)
