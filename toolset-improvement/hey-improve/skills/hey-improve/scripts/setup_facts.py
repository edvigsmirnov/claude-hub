"""Setup inventory joined with its use in the transcripts of a window, written to setup-facts.json.

Usage: setup_facts.py [--days N] [--claude-dir PATH] [--output PATH]
"""
import argparse
import json
import re
import shlex
from collections import Counter, defaultdict
from pathlib import Path

from setup_inventory import collect_inventory, count_items
from transcripts import (estimate_tokens, get_claude_dir, get_since, get_text, list_parts, list_transcripts,
                         read_records)
from workflow_facts import COMMAND_NAME, estimate_json_tokens, format_facts

DEFAULT_DAYS = 30
ALL_TRANSCRIPTS = "*/**/*.jsonl"
STOP_EVENTS = ("Stop", "SubagentStop")
INTERNAL_HOOK = "callback"
SYNCED_SKILL_PREFIX = "anthropic-skills"
STOP_ERROR_COMMAND = re.compile(r"^\[(.+?)\]:")
COMMIT_HASH = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b")
USAGE_KINDS = ("command", "skill", "agent", "mcp", "hook-run", "hook-block")
AGENT_TOOLS = ("Agent", "Task")
UNMATCHED_LIMIT = 15
NAME_LIMIT = 150
UNUSED_KINDS = ("skill", "command", "agent", "mcp-server")
BUILT_IN_COMMANDS = frozenset((
    "add-dir", "agents", "bashes", "btw", "bug", "checkpoint", "clear", "code-review", "compact", "config", "context",
    "cost", "doctor", "effort", "exit", "export", "fast", "feedback", "help", "hooks", "ide", "init", "insights",
    "install-github-app", "keybindings", "login", "logout", "loop", "mcp", "memory", "model", "output-style",
    "permissions", "plan", "plugin", "pr-comments", "privacy-settings", "release-notes", "reload-plugins",
    "remote-control", "rename", "resume", "review", "rewind", "sandbox", "schedule", "security-review", "simplify",
    "skills", "status", "statusline", "subtask", "tasks", "terminal-setup", "theme", "todos", "undo", "upgrade",
    "usage", "vim", "workflows",
))
BLOCK_LIMIT = 10
PROMPT_HOOK_TOKEN_LIMIT = 50
INSTRUCTIONS_CHARACTER_LIMIT = 40000
SKILL_LINE_LIMIT = 500
DESCRIPTION_LIMIT = 1024
OVERLAP_LIMIT = 0.35
OVERLAP_PAIRS = 10
DESCRIPTION_WORD = re.compile(r"[^\W\d_]{4,}")
COMMON_SHARE = 0.2
COMMON_MIN_DESCRIPTIONS = 5
SCRIPT_SUFFIXES = (".py", ".sh", ".js", ".mjs", ".ts", ".rb", ".pl")
PATH_VARIABLE = re.compile(r"\$\{?(HOME|CLAUDE_PLUGIN_ROOT|CLAUDE_PROJECT_DIR)\}?")


class Usage:
    """Count, sessions, last date and added characters per kind and key."""

    def __init__(self):
        self.entries = defaultdict(lambda: {"count": 0, "sessions": set(), "last": "", "characters": 0})

    def add(self, kind, key, session, time, characters=0):
        entry = self.entries[(kind, key)]
        entry["count"] += 1
        entry["characters"] += characters
        entry["sessions"].add(session)
        entry["last"] = max(entry["last"], (time or "")[:10])

    def get(self, kind, key):
        return self.entries.get((kind, key))

    def list_keys(self, kind):
        return [key for entry_kind, key in self.entries if entry_kind == kind]


def get_session_id(path):
    return path.parent.parent.name if path.parent.name == "subagents" else path.stem


def get_server_key(name):
    """Server part of `mcp__<server>__<tool>` tool names."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def match_hook_matcher(matcher, tool):
    if matcher in ("", "*") or not tool:
        return True
    try:
        return re.fullmatch(matcher, tool) is not None
    except re.error:
        return matcher == tool


class HookRecordResolver:
    """Names the hook behind a block or added context that the transcript records without its command."""

    def __init__(self, hooks):
        self.hooks = hooks
        self.successes = defaultdict(set)
        self.success_seconds = set()
        self.pending = []

    def add_success(self, event, call_id, command, time):
        self.successes[(event, call_id)].add(get_hook_key(command))
        self.success_seconds.add((event, time[:19]))

    def add_unnamed(self, usage_kind, hook_name, call_id, session, time, characters=0):
        self.pending.append((usage_kind, hook_name, call_id, session, time, characters))

    def list_candidates(self, hook_name):
        event, _, tool = hook_name.partition(":")
        return {get_hook_key(hook["name"]) for hook in self.hooks
                if hook["event"] == event and match_hook_matcher(hook["matcher"], tool)}

    def resolve(self, usage):
        """A block goes to the one matching hook that did not succeed on the call; added context goes to the one
        matching hook unless a success record of the same event and call or second already counted the run."""
        for usage_kind, hook_name, call_id, session, time, characters in self.pending:
            event = hook_name.partition(":")[0]
            succeeded = self.successes.get((event, call_id), set())
            if usage_kind == "hook-run" and (succeeded or (event, time[:19]) in self.success_seconds):
                continue
            candidates = self.list_candidates(hook_name) - succeeded
            key = candidates.pop() if len(candidates) == 1 else f"unresolved {hook_name}"
            usage.add(usage_kind, key, session, time, characters)


def get_hook_key(command):
    """Hook command with commit hashes replaced, so a pinned command still matches after its pin moves."""
    return COMMIT_HASH.sub("<hash>", command)


def scan_stop_summary(record, usage, session):
    time = record.get("timestamp")
    commands = [info.get("command", "") for info in record.get("hookInfos") or [] if isinstance(info, dict)]
    commands = [get_hook_key(command) for command in commands if command and command != INTERNAL_HOOK]
    for command in commands:
        usage.add("hook-run", command, session, time)
    for error in record.get("hookErrors") or []:
        match = STOP_ERROR_COMMAND.match(str(error))
        if match:
            key = get_hook_key(match.group(1))
        elif len(commands) == 1:
            key = commands[0]
        else:
            key = "unresolved Stop"
        usage.add("hook-block", key, session, time)


def scan_transcript(path, since, usage, hooks):
    session = get_session_id(path)
    resolver = HookRecordResolver(hooks)
    for record in read_records(path):
        time = record.get("timestamp") or ""
        if time[:16] < since:
            continue
        kind = record.get("type")
        if kind == "user" and not record.get("isMeta"):
            content = record.get("message", {}).get("content")
            for name in COMMAND_NAME.findall(get_text(content) if isinstance(content, list) else content or ""):
                usage.add("command", name.strip(), session, time)
        elif kind == "system" and record.get("subtype") == "local_command":
            for name in COMMAND_NAME.findall(record.get("content") or ""):
                usage.add("command", name.strip(), session, time)
        elif kind == "system" and record.get("subtype") == "stop_hook_summary":
            scan_stop_summary(record, usage, session)
        elif kind == "assistant":
            for call in list_parts(record, "tool_use"):
                name = call.get("name") or ""
                arguments = call.get("input") or {}
                if name == "Skill":
                    usage.add("skill", str(arguments.get("skill", "")), session, time)
                elif name in AGENT_TOOLS and arguments.get("subagent_type"):
                    usage.add("agent", str(arguments["subagent_type"]), session, time)
                elif name.startswith("mcp__"):
                    usage.add("mcp", name.split("__")[1], session, time)
        elif kind == "attachment":
            scan_hook_attachment(record.get("attachment") or {}, usage, resolver, session, time)
    resolver.resolve(usage)


def scan_hook_attachment(attachment, usage, resolver, session, time):
    kind = attachment.get("type")
    event = attachment.get("hookEvent")
    hook_name = attachment.get("hookName") or ""
    call_id = attachment.get("toolUseID")
    if kind == "hook_success" and event not in STOP_EVENTS:
        command = attachment.get("command") or ""
        usage.add("hook-run", get_hook_key(command), session, time)
        resolver.add_success(event, call_id, command, time)
    elif kind == "hook_blocking_error":
        error = attachment.get("blockingError")
        if isinstance(error, dict) and error.get("command"):
            usage.add("hook-block", get_hook_key(error["command"]), session, time)
        else:
            resolver.add_unnamed("hook-block", hook_name, call_id, session, time)
    elif kind == "hook_additional_context":
        characters = len(get_text(attachment.get("content")))
        resolver.add_unnamed("hook-run", hook_name, call_id, session, time, characters)


def collect_usage(since, projects_dir, hooks):
    usage = Usage()
    sessions = set()
    for path in list_transcripts(since, projects_dir=projects_dir, pattern=ALL_TRANSCRIPTS):
        sessions.add(get_session_id(path))
        scan_transcript(path, since, usage, hooks)
    return usage, len(sessions)


def get_plugin_short_name(item):
    return (item.get("plugin") or "").partition("@")[0]


def list_usage_keys(item):
    """Usage kinds and keys that count as a use of one inventory item."""
    kind, name = item["kind"], item["name"]
    prefixes = [get_plugin_short_name(item)] if item.get("plugin") else []
    if item["origin"] == "synced":
        prefixes.append(SYNCED_SKILL_PREFIX)
    names = [name] + [f"{prefix}:{name}" for prefix in prefixes]
    if kind == "skill":
        return [("skill", key) for key in names] + [("command", f"/{key}") for key in names]
    if kind == "command":
        return [("command", f"/{key}") for key in names]
    if kind == "agent":
        return [("agent", key) for key in names]
    if kind == "mcp-server":
        server = get_server_key(name)
        keys = [server] + [f"plugin_{get_server_key(prefix)}_{server}" for prefix in prefixes]
        return [("mcp", key) for key in keys]
    if kind == "hook":
        return [("hook-run", get_hook_key(name)), ("hook-block", get_hook_key(name))]
    return []


def join_usage(items, usage):
    """Adds `uses`, `sessions` and `last` to every item that can be used; returns the matched usage keys."""
    matched = set()
    for item in items:
        keys = list_usage_keys(item)
        if not keys:
            continue
        entries = []
        for usage_kind, key in keys:
            entry = usage.get(usage_kind, key)
            if entry:
                matched.add((usage_kind, key))
                if usage_kind == "hook-block":
                    item["blocks"] = entry["count"]
                    item["block_sessions"] = len(entry["sessions"])
                else:
                    entries.append(entry)
        item["uses"] = sum(entry["count"] for entry in entries)
        item["added_characters"] = sum(entry["characters"] for entry in entries)
        item["sessions"] = len(set().union(*(entry["sessions"] for entry in entries)))
        item["last"] = max((entry["last"] for entry in entries), default="")
    for plugin in (item for item in items if item["kind"] == "plugin"):
        content = [item for item in items if item.get("plugin") == plugin["name"] and "uses" in item]
        plugin["uses"] = sum(item["uses"] for item in content)
        plugin["content_items"] = len(content)
    return matched


def add_hit(item, category, text):
    item.setdefault("hits", []).append(f"{category}: {text}")


def apply_unused_rule(items):
    for item in items:
        loadable = item.get("enabled") is not False and item.get("link_exists") is not False
        if item["kind"] in UNUSED_KINDS and item.get("uses") == 0 and loadable:
            add_hit(item, "unused", "no use in the window")
        elif item["kind"] == "plugin" and item.get("content_items") and item.get("uses") == 0:
            add_hit(item, "unused", "none of its skills, commands, agents, servers or hooks used")


def apply_redundant_rules(items):
    rules = defaultdict(list)
    for item in items:
        if item["kind"] == "permission":
            rules[item["name"]].append(item)
    for same_rule in rules.values():
        for item in same_rule:
            others = sorted({shorten_home(other["file"]) for other in same_rule if other["file"] != item["file"]})
            if others:
                add_hit(item, "redundant", "same rule in " + ", ".join(others))
    names = defaultdict(list)
    for item in items:
        if item["kind"] in ("skill", "command") and not item.get("plugin"):
            names[item["name"]].append(item)
    for name, same_name in names.items():
        for item in same_name:
            if name in BUILT_IN_COMMANDS:
                add_hit(item, "redundant", f"same name as the built-in command /{name}")
            others = [other for other in same_name if other is not item]
            if others:
                add_hit(item, "redundant", "same name in " + ", ".join(
                    f"{other['layer']} {shorten_home(other['file'])}" for other in others))


def get_description_words(description):
    return set(DESCRIPTION_WORD.findall(description.lower()))


def list_common_words(word_sets):
    """Words in so many descriptions that they say nothing about one of them, in any language."""
    counts = Counter(word for words in word_sets for word in words)
    limit = max(COMMON_MIN_DESCRIPTIONS, COMMON_SHARE * len(word_sets))
    return {word for word, count in counts.items() if count >= limit}


def list_overlapping_descriptions(items):
    """Skill and agent pairs whose descriptions share many words, as candidates for a closer look."""
    described = [(item, get_description_words(item.get("description") or "")) for item in items
                 if item["kind"] in ("skill", "agent") and item.get("description")]
    common = list_common_words([words for _, words in described])
    described = [(item, words - common) for item, words in described]
    pairs = []
    for index, (first, first_words) in enumerate(described):
        for second, second_words in described[index + 1:]:
            if first.get("plugin") and first.get("plugin") == second.get("plugin"):
                continue
            union = first_words | second_words
            overlap = len(first_words & second_words) / len(union) if union else 0
            if overlap >= OVERLAP_LIMIT:
                pairs.append((overlap, f"{first['name']} ({first['origin']}) and {second['name']} "
                                       f"({second['origin']}): {overlap:.2f}"))
    pairs.sort(reverse=True)
    return [text for _, text in pairs[:OVERLAP_PAIRS]]


def apply_harmful_rules(items, session_count):
    for item in items:
        if item.get("blocks", 0) >= BLOCK_LIMIT:
            add_hit(item, "harmful", f"{item['blocks']} blocks in {item['block_sessions']} of {session_count} "
                                     f"sessions")
        if item["kind"] == "hook" and item.get("event") == "UserPromptSubmit" and item.get("added_characters"):
            tokens = estimate_tokens(item["added_characters"] // max(item["uses"], 1))
            if tokens >= PROMPT_HOOK_TOKEN_LIMIT:
                add_hit(item, "harmful", f"adds about {tokens} tokens to each of {item['uses']} prompts")
        if item["kind"] in ("instructions", "memory") and item.get("size", 0) > INSTRUCTIONS_CHARACTER_LIMIT:
            add_hit(item, "harmful", f"{item['size']} B, over the {INSTRUCTIONS_CHARACTER_LIMIT} characters at "
                                     f"which Claude Code warns about a large instruction file")


def list_script_paths(item):
    """Absolute script paths a hook command runs, with `$HOME`, plugin root and project folder filled in."""
    try:
        words = shlex.split(item["name"])
    except ValueError:
        return []
    values = {"HOME": str(Path.home())}
    if item.get("plugin") and item.get("file"):
        values["CLAUDE_PLUGIN_ROOT"] = str(Path(item["file"]).parent.parent)
    if item.get("project"):
        values["CLAUDE_PROJECT_DIR"] = item["project"]
    paths = []
    for index, word in enumerate(words):
        if not (word.endswith(SCRIPT_SUFFIXES) or (index == 0 and word.startswith(("/", "~", "$")))):
            continue
        variables = PATH_VARIABLE.findall(word)
        if any(variable not in values for variable in variables):
            continue
        path = PATH_VARIABLE.sub(lambda match: values[match.group(1)], word)
        path = str(Path(path).expanduser())
        if Path(path).is_absolute() and "$" not in path:
            paths.append(Path(path))
    return paths


def apply_broken_rules(items, servers_needing_auth):
    for item in items:
        if item.get("link_exists") is False:
            add_hit(item, "broken", f"link target {item['link']} is missing")
        if item["kind"] == "plugin" and item.get("installed") is False:
            add_hit(item, "broken", "enabled but not installed")
        if item["kind"] == "mcp-server" and item["name"] in servers_needing_auth:
            add_hit(item, "broken", "waiting for authentication")
        if item["kind"] == "hook" and item.get("type") == "command":
            for path in list_script_paths(item):
                if not path.exists():
                    add_hit(item, "broken", f"{shorten_home(str(path))} is missing")


def apply_own_item_rules(items):
    for item in items:
        if item["kind"] != "skill" or not (item["origin"] == "own" or item["origin"].startswith("hub:")):
            continue
        if item.get("lines", 0) > SKILL_LINE_LIMIT:
            add_hit(item, "own", f"SKILL.md has {item['lines']} lines; the skill guide keeps it under "
                                 f"{SKILL_LINE_LIMIT}")
        if len(item.get("description") or "") > DESCRIPTION_LIMIT:
            add_hit(item, "own", f"description over the {DESCRIPTION_LIMIT}-character limit")
        if item.get("has_scripts") and not item.get("has_tests"):
            add_hit(item, "own", "scripts without tests")


def read_servers_needing_auth(claude_dir):
    try:
        cache = json.loads((Path(claude_dir) / "mcp-needs-auth-cache.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return set(cache) if isinstance(cache, dict) else set()


def apply_rules(items, session_count, servers_needing_auth):
    """Tags every item with the rules it hits; returns the findings that belong to no single item."""
    apply_unused_rule(items)
    apply_redundant_rules(items)
    apply_harmful_rules(items, session_count)
    apply_broken_rules(items, servers_needing_auth)
    apply_own_item_rules(items)
    server_names = {item["name"] for item in items if item["kind"] == "mcp-server"}
    return {
        "overlapping_descriptions": list_overlapping_descriptions(items),
        "connectors_needing_auth": sorted(servers_needing_auth - server_names),
    }


def list_unmatched(usage, matched):
    """Used names with no inventory item: built-in and mod commands, removed skills, account connectors."""
    unmatched = {}
    for usage_kind in USAGE_KINDS:
        rows = [(usage.get(usage_kind, key)["count"], key) for key in usage.list_keys(usage_kind)
                if (usage_kind, key) not in matched]
        rows.sort(reverse=True)
        unmatched[usage_kind] = [f"{shorten_home(key[:NAME_LIMIT])} ({count})" for count, key in rows[:UNMATCHED_LIMIT]]
    return unmatched


def list_row_details(item):
    kind = item["kind"]
    details = [f"plugin {item['plugin']}"] if item.get("plugin") else []
    if kind == "hook":
        details.append(f"{item['event']}:{item['matcher']}" if item.get("matcher") else item["event"])
        if item.get("type") != "command":
            details.append(f"{item['type']} hook")
        if item.get("blocks"):
            details.append(f"{item['blocks']} blocks")
    elif kind == "plugin":
        details.append("installed" if item.get("installed") else "not installed")
        details.append({True: "enabled", False: "disabled"}.get(item.get("enabled"), "enabled state unknown"))
        details.append(f"{item.get('content_items', 0)} content items, {item.get('modules', 0)} mod modules")
    elif kind == "mcp-server":
        details.append(item.get("transport", "stdio"))
        if "enabled" in item:
            details.append({True: "approved", False: "rejected"}.get(item["enabled"], "approval unknown"))
    elif kind == "settings":
        details.append("keys " + " ".join(item.get("keys") or []))
    elif kind == "marketplace":
        details.append(f"source {(item.get('source') or {}).get('source', 'unknown')}")
    if "size" in item:
        details.append(f"{item['size']} B")
    if item.get("description"):
        details.append(f"description {len(item['description'])} characters")
    if item.get("model_invocation") is False:
        details.append("user-invocable only")
    if item.get("has_tests"):
        details.append("tests")
    if "link" in item:
        details.append(("link to " if item.get("link_exists") else "dangling link to ") + item["link"])
    if item.get("imported_by"):
        details.append(f"imported by {item['imported_by']}")
    if item.get("project_folder"):
        details.append(f"memory of {item['project_folder']}")
    return details


def format_row(item):
    """One line per item: name, layer and origin, usage, kind-specific details."""
    source = f"{item['layer']}, {item['origin']}"
    if item.get("project"):
        source += f", {item['project']}"
    parts = [item["name"][:NAME_LIMIT], source]
    if "uses" in item:
        label = "runs with output" if item["kind"] == "hook" else "uses"
        last = f", last {item['last']}" if item.get("last") else ""
        parts.append(f"{item['uses']} {label} in {item['sessions']} sessions{last}" if "sessions" in item
                     else f"{item['uses']} {label}")
    details = list_row_details(item)
    if details:
        parts.append(", ".join(details))
    if item.get("hits"):
        parts.append("hits " + "; ".join(item["hits"]))
    return shorten_home(" | ".join(parts))


def shorten_home(text):
    return text.replace(str(Path.home()), "~")


def count_hits(items):
    return dict(Counter(hit.partition(":")[0] for item in items for hit in item.get("hits", [])))


def build_facts(items, usage, matched, since, days, session_count, findings):
    counts = count_items(items)
    by_kind = defaultdict(list)
    for item in sorted(items, key=lambda entry: (-len(entry.get("hits", [])), entry.get("uses", -1), entry["name"])):
        by_kind[item["kind"]].append(format_row(item))
    return {
        "window": {"since": since, "days": days, "sessions": session_count},
        "counts": {f"{kind} {layer}": count for (kind, layer), count in sorted(counts.items())},
        "hits": count_hits(items),
        "findings": findings,
        "items": dict(by_kind),
        "unmatched_usage": list_unmatched(usage, matched),
    }


def collect_facts(days, claude_dir, managed_dir=None, agents_dir=None):
    since = get_since(days)
    items = collect_inventory(claude_dir, managed_dir, agents_dir)
    hooks = [item for item in items if item["kind"] == "hook"]
    usage, session_count = collect_usage(since, Path(claude_dir) / "projects", hooks)
    matched = join_usage(items, usage)
    findings = apply_rules(items, session_count, read_servers_needing_auth(claude_dir))
    return items, build_facts(items, usage, matched, since, days, session_count, findings)


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--claude-dir", type=Path, default=get_claude_dir(),
                        help="Claude Code folder to inventory and read transcripts from")
    parser.add_argument("--output", type=Path, default=get_claude_dir() / "hey-improve" / "setup-facts.json")
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    output = arguments.output
    items, facts = collect_facts(arguments.days, arguments.claude_dir)
    text = format_facts(facts)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    unused = sorted(item["name"] for item in items if item["kind"] == "skill" and item.get("uses") == 0)
    print(f"{output}: {len(text)} characters, about {estimate_json_tokens(text)} tokens, "
          f"{len(items)} items, {facts['window']['sessions']} sessions since {facts['window']['since']}")
    print(f"skills with zero uses ({len(unused)}): {', '.join(unused)}")


if __name__ == "__main__":
    main()
