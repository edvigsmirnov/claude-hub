"""Git wildmatch patterns as regular expressions."""
import re

GROUP_CLOSINGS = {"{": "}", "(": ")"}

# Extended glob groups as micromatch reads them, each a format for the regular expression of its parts.
EXTGLOB_FORMS = {"?": "{}?", "*": "{}*", "+": "{}+", "@": "{}", "!": "(?!{})[^/]*"}


def compile_glob(pattern, braces=False, extglob=False):
    """Returns a regular expression that full-matches the paths a git wildmatch pattern names, relative to the root:
    "**/" matches any folders, "/**" everything inside a folder, "*" and "?" stay inside one name, "[...]" is a
    character class ("!" or "^" negates). A pattern without "/" matches a name at any depth; one ending in "/" matches
    everything inside the folder. With braces, "{a,b}" matches one of its comma-separated parts, as in EditorConfig
    section names. With extglob, "?(a|b)", "*(...)", "+(...)" and "@(...)" match zero or one, any number, one or
    more, or exactly one of their parts, and "!(...)" a name part that does not start with one, as in the globs
    jest and vitest read."""
    pattern = pattern.strip()
    if pattern.endswith("/"):
        pattern += "**"
    if "/" not in pattern.rstrip("/"):
        pattern = "**/" + pattern
    return re.compile(translate_glob(pattern.lstrip("/"), braces, extglob))


def translate_glob(pattern, braces, extglob=False):
    parts = []
    index = 0
    while index < len(pattern):
        if (extglob and pattern[index] in EXTGLOB_FORMS and pattern.startswith("(", index + 1)
                and find_group_end(pattern, index + 1) is not None):
            end = find_group_end(pattern, index + 1)
            choices = split_group_choices(pattern[index + 2:end], "|")
            group = "(?:" + "|".join(translate_glob(choice, braces, extglob) for choice in choices) + ")"
            parts.append(EXTGLOB_FORMS[pattern[index]].format(group))
            index = end + 1
        elif pattern.startswith("**/", index) and (index == 0 or pattern[index - 1] == "/"):
            parts.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            parts.append(".*")
            index += 2
        elif pattern[index] == "*":
            parts.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            parts.append("[^/]")
            index += 1
        elif pattern[index] == "[" and find_set_end(pattern, index) is not None:
            end = find_set_end(pattern, index)
            parts.append(translate_set(pattern[index + 1:end]))
            index = end + 1
        elif braces and pattern[index] == "{" and find_group_end(pattern, index) is not None:
            end = find_group_end(pattern, index)
            choices = split_group_choices(pattern[index + 1:end], ",")
            parts.append("(?:" + "|".join(translate_glob(choice, braces, extglob) for choice in choices) + ")")
            index = end + 1
        else:
            parts.append(re.escape(pattern[index]))
            index += 1
    return "".join(parts)


def find_set_end(pattern, start):
    """Returns the index of the "]" that closes the character class opened at start, else None; a "]" in the first
    place, after a negation if there is one, is a member of the class."""
    first = start + (2 if pattern.startswith(("!", "^"), start + 1) else 1)
    end = pattern.find("]", first + 1)
    return end if end >= 0 else None


def translate_set(text):
    """Returns the regular expression of the character class that holds text, as git reads it: no class matches "/",
    and a range that ends before it starts, such as the "r-i" of "[user-id]", matches only its first character."""
    negated = text.startswith(("!", "^"))
    members = text[negated:]
    parts = []
    index = 0
    while index < len(members):
        first, last = members[index], members[index + 2:index + 3]
        is_range = last and members[index + 1] == "-"
        parts.append(f"{re.escape(first)}-{re.escape(last)}" if is_range and first <= last else re.escape(first))
        index += 3 if is_range else 1
    return f"(?!/)[{'^' if negated else ''}{''.join(parts)}]"


def find_group_end(pattern, start):
    """Returns the index of the bracket that closes the "{" or "(" at start, else None."""
    opening = pattern[start]
    closing = GROUP_CLOSINGS[opening]
    depth = 0
    for index in range(start, len(pattern)):
        if pattern[index] == opening:
            depth += 1
        elif pattern[index] == closing:
            depth -= 1
            if depth == 0:
                return index
    return None


def split_group_choices(text, separator):
    """Returns the parts of a group's text between separators, separators inside nested groups kept."""
    choices = [""]
    depth = 0
    for character in text:
        if character == separator and depth == 0:
            choices.append("")
            continue
        if character in GROUP_CLOSINGS:
            depth += 1
        elif character in GROUP_CLOSINGS.values():
            depth -= 1
        choices[-1] += character
    return choices
