"""A scanner for the code, comments and strings of many languages, and the names they declare."""
import collections
import contextlib
import functools
import json
import keyword
import os
import posixpath
import re

from review_tool.file_classes import SCRIPT_SUFFIXES
from review_tool.listings.sources import get_folder
from review_tool.scope import format_place, read_head_text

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
