"""Inventory of the Claude Code setup: settings, permissions, servers, plugins, skills, commands, agents, hooks
and instruction files, each with its layer and origin."""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from transcripts import get_claude_dir

KINDS = ("settings", "permission", "env", "status-line", "mcp-server", "marketplace", "plugin", "skill", "command",
         "agent", "hook", "instructions", "memory")
LAYERS = ("managed", "user", "project", "local", "plugin")
PERMISSION_LISTS = ("allow", "ask", "deny")
HUB_RECORD = "hub-installed.json"
SKILL_LOCK = ".skill-lock.json"
IMPORT_LINE = re.compile(r"^@(\S+)\s*$")
HOOK_TEXT_LIMIT = 200
TEST_FILE_PATTERNS = ("test_*.py", "*_test.py", "*.test.*")


def make_item(kind, name, file, layer, origin="own", **details):
    item = {"kind": kind, "name": name, "file": str(file) if file else None, "layer": layer, "origin": origin}
    item.update(details)
    return item


def read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def get_global_config_path(claude_dir):
    """`~/.claude.json` for the default folder, `<dir>/.claude.json` for a `CLAUDE_CONFIG_DIR` folder."""
    if claude_dir.name == ".claude":
        return claude_dir.parent / ".claude.json"
    return claude_dir / ".claude.json"


def get_managed_dir():
    if sys.platform == "darwin":
        return Path("/Library/Application Support/ClaudeCode")
    if sys.platform.startswith("win"):
        return Path("C:/Program Files/ClaudeCode")
    return Path("/etc/claude-code")


def read_frontmatter(path):
    """Top-level `key: value` pairs of a Markdown frontmatter, folded and literal values joined into one line."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    if not lines or lines[0].strip() != "---":
        return {}
    fields = {}
    key = None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", line)
        if match:
            key, value = match.groups()
            fields[key] = "" if value in (">", "|", ">-", "|-") else value.strip().strip("\"'")
        elif key and line.startswith((" ", "\t")):
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields


def get_hook_text(hook):
    if hook.get("type", "command") == "command":
        parts = [hook.get("command", "")] + [str(argument) for argument in hook.get("args") or []]
        return " ".join(part for part in parts if part)
    return " ".join(str(hook.get("prompt", "")).split())[:HOOK_TEXT_LIMIT]


def list_hook_items(hooks, file, layer, origin, **details):
    items = []
    if not isinstance(hooks, dict):
        return items
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            if not isinstance(group, dict):
                continue
            for hook in group.get("hooks") or []:
                if isinstance(hook, dict):
                    items.append(make_item("hook", get_hook_text(hook), file, layer, origin, event=event,
                                           matcher=group.get("matcher", ""), type=hook.get("type", "command"),
                                           **details))
    return items


def list_settings_items(path, layer, project=None):
    """Items of one settings file, and its `enabledPlugins` map."""
    settings = read_json(path)
    if settings is None:
        return [], {}
    details = {"project": str(project)} if project else {}
    items = [make_item("settings", path.name, path, layer, keys=sorted(settings), **details)]
    permissions = settings.get("permissions") if isinstance(settings.get("permissions"), dict) else {}
    for decision in PERMISSION_LISTS:
        for rule in permissions.get(decision) or []:
            items.append(make_item("permission", f"{decision} {rule}", path, layer, decision=decision, rule=rule,
                                   **details))
    for name in settings.get("env") or {}:
        items.append(make_item("env", name, path, layer, **details))
    status_line = settings.get("statusLine")
    if isinstance(status_line, dict):
        items.append(make_item("status-line", status_line.get("command", ""), path, layer, **details))
    for name, source in (settings.get("extraKnownMarketplaces") or {}).items():
        items.append(make_item("marketplace", name, path, layer, source=source, **details))
    items += list_hook_items(settings.get("hooks"), path, layer, "own", **details)
    enabled = settings.get("enabledPlugins") if isinstance(settings.get("enabledPlugins"), dict) else {}
    return items, enabled


def list_server_items(servers, file, layer, origin="own", **details):
    if not isinstance(servers, dict):
        return []
    items = []
    for name, config in servers.items():
        transport = config.get("type", "stdio") if isinstance(config, dict) else "stdio"
        items.append(make_item("mcp-server", name, file, layer, origin, transport=transport, **details))
    return items


def get_skill_details(skill_file):
    fields = read_frontmatter(skill_file)
    folder = skill_file.parent
    text = skill_file.read_text(encoding="utf-8", errors="replace")
    return {"description": fields.get("description", ""), "size": skill_file.stat().st_size,
            "lines": text.count("\n"), "has_scripts": any(folder.glob("**/*.py")) or any(folder.glob("**/*.sh")),
            "model_invocation": fields.get("disable-model-invocation", "").lower() != "true",
            "has_tests": has_tests(folder)}


def has_tests(folder):
    if any(path.is_dir() for path in folder.glob("**/tests")):
        return True
    return any(any(folder.glob(f"**/{pattern}")) for pattern in TEST_FILE_PATTERNS)


def list_markdown_items(kind, folder, layer, origin="own", **details):
    """Commands or agents: every Markdown file under the folder, named by its relative path joined with colons."""
    items = []
    if not folder.is_dir():
        return items
    for path in sorted(folder.rglob("*.md")):
        name = ":".join(path.relative_to(folder).with_suffix("").parts)
        fields = read_frontmatter(path)
        items.append(make_item(kind, name, path, layer, origin, description=fields.get("description", ""),
                               size=path.stat().st_size, **details))
    return items


def count_modules(plugin_root):
    return len((read_json(plugin_root / "hooks" / "hooks.json") or {}).get("modules") or [])


def list_plugin_content(root, plugin, layer, origin, **details):
    """Skills, commands, agents, hooks and servers inside one plugin folder."""
    items = []
    for skill_file in sorted(root.glob("skills/*/SKILL.md")):
        items.append(make_item("skill", skill_file.parent.name, skill_file, layer, origin, plugin=plugin,
                               **get_skill_details(skill_file), **details))
    items += list_markdown_items("command", root / "commands", layer, origin, plugin=plugin, **details)
    items += list_markdown_items("agent", root / "agents", layer, origin, plugin=plugin, **details)
    hooks_file = root / "hooks" / "hooks.json"
    hooks_config = read_json(hooks_file) or {}
    items += list_hook_items(hooks_config.get("hooks"), hooks_file, layer, origin, plugin=plugin, **details)
    manifest = read_json(root / ".claude-plugin" / "plugin.json") or {}
    servers = dict(read_json(root / ".mcp.json") or {}).get("mcpServers") or {}
    if isinstance(manifest.get("mcpServers"), dict):
        servers = {**servers, **manifest["mcpServers"]}
    items += list_server_items(servers, root, layer, origin, plugin=plugin, **details)
    return items


def read_hub_parts(claude_dir):
    """Installed part folders recorded by the hub, mapped to their item path."""
    parts = {}
    for item_path, entry in (read_json(claude_dir / HUB_RECORD) or {}).items():
        if not isinstance(entry, dict):
            continue
        target = Path(entry.get("target") or claude_dir).expanduser()
        for part in entry.get("parts") or []:
            name = Path(part).name
            parts[str(target / "skills" / name)] = item_path
            parts[str(target / part)] = item_path
    return parts


def get_skill_origin(folder, hub_parts, locked_skills, agents_dir):
    if str(folder) in hub_parts:
        return f"hub:{hub_parts[str(folder)]}"
    if folder.name in locked_skills and folder.is_symlink():
        target = folder.resolve()
        if agents_dir.resolve() in target.parents:
            return f"skill-lock:{locked_skills[folder.name].get('source', '')}"
    return "own"


def list_skill_folder(skills_dir, layer, hub_parts, locked_skills, agents_dir, **details):
    """Plain skills and skills-directory plugins in one `skills/` folder."""
    items = []
    if not skills_dir.is_dir():
        return items
    for folder in sorted(skills_dir.iterdir()):
        if folder.name == "synced" or not (folder.is_dir() or folder.is_symlink()):
            continue
        origin = get_skill_origin(folder, hub_parts, locked_skills, agents_dir)
        link = {"link": str(Path(folder.readlink())), "link_exists": folder.exists()} if folder.is_symlink() else {}
        manifest_file = folder / ".claude-plugin" / "plugin.json"
        if manifest_file.is_file():
            plugin = f"{folder.name}@skills-dir"
            items.append(make_item("plugin", plugin, manifest_file, layer, origin, installed=True, enabled=True,
                                   modules=count_modules(folder), **details))
            items += list_plugin_content(folder, plugin, layer, origin, **details)
        elif (folder / "SKILL.md").is_file():
            items.append(make_item("skill", folder.name, folder / "SKILL.md", layer, origin, **link,
                                   **get_skill_details(folder / "SKILL.md"), **details))
        elif link and not folder.exists():
            items.append(make_item("skill", folder.name, folder, layer, origin, **link, **details))
    return items


def list_synced_skills(skills_dir):
    items = []
    for skill_file in sorted(skills_dir.glob("synced/*/*/SKILL.md")):
        items.append(make_item("skill", skill_file.parent.name, skill_file, "user", "synced",
                               **get_skill_details(skill_file)))
    return items


def list_plugins(claude_dir, enabled_by_layer, skills_directory_plugins):
    """Marketplace plugins with their content, and enabled plugins that are not installed."""
    items = []
    known = read_json(claude_dir / "plugins" / "known_marketplaces.json") or {}
    for name, entry in known.items():
        items.append(make_item("marketplace", name, claude_dir / "plugins" / "known_marketplaces.json", "user",
                               source=(entry or {}).get("source")))
    record_file = claude_dir / "plugins" / "installed_plugins.json"
    installed = (read_json(record_file) or {}).get("plugins") or {}
    installed_names = set(skills_directory_plugins) | set(installed)
    for plugin, entries in installed.items():
        marketplace = plugin.partition("@")[2]
        for entry in entries if isinstance(entries, list) else []:
            layer = entry.get("scope", "user")
            project = entry.get("projectPath")
            details = {"project": project} if project else {}
            enabled = enabled_by_layer.get((layer, project), {}).get(plugin)
            root = Path(entry.get("installPath", ""))
            items.append(make_item("plugin", plugin, root, layer, f"marketplace:{marketplace}", installed=True,
                                   enabled=enabled, version=entry.get("version"), modules=count_modules(root),
                                   **details))
            if root.is_dir():
                items += list_plugin_content(root, plugin, "plugin", f"marketplace:{marketplace}", **details)
    for (layer, project), enabled in enabled_by_layer.items():
        for plugin, value in enabled.items():
            if value and plugin not in installed_names:
                details = {"project": project} if project else {}
                items.append(make_item("plugin", plugin, None, layer, f"marketplace:{plugin.partition('@')[2]}",
                                       installed=False, enabled=True, **details))
    return items


def list_instruction_files(path, layer, seen, imported_by=None, **details):
    """One instruction file and the files it imports with `@path` lines."""
    path = Path(path).expanduser()
    key = str(path.resolve()) if path.exists() else str(path)
    if key in seen or not path.is_file():
        return []
    seen.add(key)
    extra = {"imported_by": imported_by} if imported_by else {}
    items = [make_item("instructions", path.name, path, layer, size=path.stat().st_size, **extra, **details)]
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = IMPORT_LINE.match(line.strip())
        if match:
            target = Path(match.group(1)).expanduser()
            target = target if target.is_absolute() else path.parent / target
            items += list_instruction_files(target, layer, seen, imported_by=str(path), **details)
    return items


def list_rule_files(folder, layer, seen, **details):
    items = []
    if folder.is_dir():
        for path in sorted(folder.rglob("*.md")):
            items += list_instruction_files(path, layer, seen, **details)
    return items


def mark_hub_hooks(items, hub_parts):
    """Settings hooks whose command runs a file of a hub part, as the fallback install writes them."""
    for item in items:
        if item["kind"] != "hook" or item["origin"] != "own":
            continue
        for part_path, item_path in hub_parts.items():
            if part_path + "/" in item["name"]:
                item["origin"] = f"hub:{item_path}"
                break


def list_projects(global_config, claude_dir):
    """Project folders known to Claude Code that still exist, without the folder whose `.claude` is the user one."""
    projects = []
    for name in (global_config.get("projects") or {}):
        folder = Path(name)
        if folder.is_dir() and (folder / ".claude").resolve() != claude_dir.resolve():
            projects.append(folder)
    return projects


def get_mcp_json_state(name, project_settings):
    """True or False when settings approve or reject a `.mcp.json` server, None when nothing decides."""
    for settings in project_settings:
        if name in (settings.get("disabledMcpjsonServers") or []):
            return False
    for settings in project_settings:
        if settings.get("enableAllProjectMcpServers") or name in (settings.get("enabledMcpjsonServers") or []):
            return True
    return None


def list_project_items(project, project_entry, claude_dir, hub_parts, locked_skills, agents_dir, seen, enabled):
    details = {"project": str(project)}
    items = []
    settings_files = (("project", project / ".claude" / "settings.json"),
                      ("local", project / ".claude" / "settings.local.json"))
    project_settings = [project_entry]
    for layer, path in settings_files:
        settings_items, enabled[(layer, str(project))] = list_settings_items(path, layer, project)
        items += settings_items
        project_settings.append(read_json(path) or {})
    items += list_server_items(project_entry.get("mcpServers"), get_global_config_path(claude_dir), "local",
                               **details)
    mcp_file = project / ".mcp.json"
    for server in list_server_items((read_json(mcp_file) or {}).get("mcpServers"), mcp_file, "project", **details):
        server["enabled"] = get_mcp_json_state(server["name"], project_settings)
        items.append(server)
    items += list_skill_folder(project / ".claude" / "skills", "project", hub_parts, locked_skills, agents_dir,
                               **details)
    items += list_markdown_items("command", project / ".claude" / "commands", "project", **details)
    items += list_markdown_items("agent", project / ".claude" / "agents", "project", **details)
    items += list_instruction_files(project / "CLAUDE.md", "project", seen, **details)
    items += list_instruction_files(project / ".claude" / "CLAUDE.md", "project", seen, **details)
    items += list_instruction_files(project / "CLAUDE.local.md", "local", seen, **details)
    items += list_rule_files(project / ".claude" / "rules", "project", seen, **details)
    return items


def collect_inventory(claude_dir=None, managed_dir=None, agents_dir=None):
    claude_dir = Path(claude_dir or get_claude_dir())
    managed_dir = Path(managed_dir or get_managed_dir())
    agents_dir = Path(agents_dir or Path.home() / ".agents")
    global_config_path = get_global_config_path(claude_dir)
    global_config = read_json(global_config_path) or {}
    hub_parts = read_hub_parts(claude_dir)
    locked_skills = (read_json(agents_dir / SKILL_LOCK) or {}).get("skills") or {}
    seen = set()
    enabled = {}
    items = []

    managed_files = [managed_dir / "managed-settings.json", *sorted(managed_dir.glob("managed-settings.d/*.json")),
                     claude_dir / "remote-settings.json"]
    for path in managed_files:
        settings_items, managed_enabled = list_settings_items(path, "managed")
        items += [item for item in settings_items if item["kind"] != "settings" or item["keys"]]
        enabled[("managed", None)] = {**enabled.get(("managed", None), {}), **managed_enabled}
    items += list_server_items((read_json(managed_dir / "managed-mcp.json") or {}).get("mcpServers"),
                               managed_dir / "managed-mcp.json", "managed")
    items += list_instruction_files(managed_dir / "CLAUDE.md", "managed", seen)

    for name in ("settings.json", "settings.local.json"):
        settings_items, user_enabled = list_settings_items(claude_dir / name, "user")
        items += settings_items
        enabled[("user", None)] = {**enabled.get(("user", None), {}), **user_enabled}
    items += list_server_items(global_config.get("mcpServers"), global_config_path, "user")
    items += list_skill_folder(claude_dir / "skills", "user", hub_parts, locked_skills, agents_dir)
    items += list_synced_skills(claude_dir / "skills")
    items += list_markdown_items("command", claude_dir / "commands", "user")
    items += list_markdown_items("agent", claude_dir / "agents", "user")
    items += list_instruction_files(claude_dir / "CLAUDE.md", "user", seen)
    items += list_rule_files(claude_dir / "rules", "user", seen)

    for project in list_projects(global_config, claude_dir):
        project_entry = global_config["projects"].get(str(project)) or {}
        items += list_project_items(project, project_entry, claude_dir, hub_parts, locked_skills, agents_dir, seen,
                                    enabled)

    skills_directory_plugins = [item["name"] for item in items if item["kind"] == "plugin"]
    items += list_plugins(claude_dir, enabled, skills_directory_plugins)
    mark_hub_hooks(items, hub_parts)
    for path in sorted(claude_dir.glob("projects/*/memory/*.md")):
        items.append(make_item("memory", path.name, path, "local", project_folder=path.parent.parent.name,
                               size=path.stat().st_size))
    return items


def count_items(items):
    return Counter((item["kind"], item["layer"]) for item in items)


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claude-dir", type=Path, help="Claude Code folder; default $CLAUDE_CONFIG_DIR or ~/.claude")
    parser.add_argument("--output", type=Path, help="write the inventory as JSON to this file")
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    items = collect_inventory(arguments.claude_dir)
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(json.dumps(items, indent=1), encoding="utf-8")
    counts = count_items(items)
    for kind in KINDS:
        per_layer = ", ".join(f"{layer} {counts[(kind, layer)]}" for layer in LAYERS if counts[(kind, layer)])
        print(f"{kind}: {sum(counts[(kind, layer)] for layer in LAYERS)} ({per_layer or 'none'})")


if __name__ == "__main__":
    main()
