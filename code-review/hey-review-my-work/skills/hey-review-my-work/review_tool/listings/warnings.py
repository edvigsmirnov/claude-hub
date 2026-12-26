"""The warnings of an analyser run that the base run lacks."""
import collections
import contextlib
import json
import os
import posixpath
import re
import urllib.parse
from pathlib import Path

from review_tool.errors import ReviewError
from review_tool.git import open_snapshot_index, read_blob_text, split_text_lines
from review_tool.listings.sources import list_added_line_numbers
from review_tool.scope import format_place, get_rename_sources, read_head_text
from review_tool.work_folder import find_work, load_state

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
