"""Added code blocks that equal code elsewhere."""
import collections
import contextlib
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.file_classes import CODE_CLASSES, create_review_classing
from review_tool.git import decode_source, open_snapshot_index
from review_tool.listings import structure
from review_tool.listings.scanner import (
    CODE_TOKEN, LANGUAGE_WORDS, WORD_TOKEN, make_scanner, reads_hash_bracket_as_attribute,
)
from review_tool.listings.sources import (
    NON_WORD_TO_SPACE, list_added_line_numbers, list_head_sources, list_listing_paths, print_over_size,
)
from review_tool.scope import format_path, read_head_text
from review_tool.work_folder import find_work, load_state

CodeLine = collections.namedtuple("CodeLine", "number text is_distinctive words")
COPY_MIN_LINES = 5
COPY_MIN_DISTINCTIVE_LINES = 3
LANGUAGE_WORD_BYTES = frozenset(word.encode().translate(NON_WORD_TO_SPACE).strip() for word in LANGUAGE_WORDS)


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
    scanner = make_scanner(path, reads_hash_bracket_as_attribute(state, path, folder_answers))
    lines = []
    for number, line in enumerate(text.split("\n"), 1):
        code, _holds_comment = scanner.scan_line(line)
        code_characters = len("".join(code.split()))
        # Imports repeat across files by necessity (PMD CPD's --ignore-usings).
        if not code_characters or structure.is_import_line(code):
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
