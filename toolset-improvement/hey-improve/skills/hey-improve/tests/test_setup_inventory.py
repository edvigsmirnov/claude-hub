import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import setup_inventory


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_json(path, value):
    return write(path, json.dumps(value))


def write_skill(folder, description, extra=""):
    return write(folder / "SKILL.md", f"---\nname: {folder.name}\ndescription: {description}\n{extra}---\n\nBody\n")


class FixtureSetup:
    """A home folder with one item of every kind in every layer that holds it."""

    def __init__(self, root):
        self.home = root / "home"
        self.claude = self.home / ".claude"
        self.agents = self.home / ".agents"
        self.managed = root / "managed"
        self.project = root / "work" / "app"
        self.plugin_root = self.claude / "plugins" / "cache" / "market" / "tools" / "1.0.0"
        self.write_user()
        self.write_managed()
        self.write_project()
        self.write_plugins()

    def write_user(self):
        hook = {"type": "command", "command": "python3 ~/.claude/hooks/guard.py"}
        hub_hook = {"type": "command", "command": f"python3 {self.claude}/hooks/hey-guard/guard.py"}
        write_json(self.claude / "settings.json", {
            "env": {"GUARD_LIMIT": "5"},
            "permissions": {"allow": ["Bash(git status)"], "deny": ["Read(./.env)"]},
            "statusLine": {"type": "command", "command": "bash ~/.claude/statusline.sh"},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook, hub_hook]}],
                      "UserPromptSubmit": [{"hooks": [{"type": "prompt", "prompt": "Check  the\nreply"}]}]},
            "enabledPlugins": {"tools@market": True, "gone@market": True, "hey-plugin@skills-dir": True},
            "extraKnownMarketplaces": {"local": {"source": {"source": "directory", "path": "/somewhere"}}},
        })
        write_json(self.home / ".claude.json", {
            "mcpServers": {"search": {"type": "http", "url": "http://localhost:1"}},
            "projects": {str(self.project): {"mcpServers": {"database": {"command": "db-server"}},
                                             "enabledMcpjsonServers": ["editor"]},
                         str(self.home): {},
                         "/missing/project": {}},
        })
        write_skill(self.claude / "skills" / "own-skill", "Does own things.",
                    "disable-model-invocation: true\n")
        (self.claude / "skills" / "own-skill" / "tests").mkdir()
        write_skill(self.claude / "skills" / "hey-main", ">\n  Folded\n  description.")
        write_json(self.claude / "skills" / "hey-plugin" / ".claude-plugin" / "plugin.json", {"name": "hey-plugin"})
        write_json(self.claude / "skills" / "hey-plugin" / "hooks" / "hooks.json", {
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 ${CLAUDE_PLUGIN_ROOT}/stop.py"}]}]},
            "modules": ["./register.tsx"],
        })
        write_skill(self.agents / "skills" / "locked", "Locked skill.")
        write_json(self.agents / ".skill-lock.json", {"skills": {"locked": {"source": "owner/repository"}}})
        (self.claude / "skills" / "locked").symlink_to(self.agents / "skills" / "locked")
        (self.claude / "skills" / "dangling").symlink_to(self.agents / "skills" / "removed")
        write_skill(self.claude / "skills" / "synced" / "organization" / "docs", "Synced docs.")
        write_json(self.claude / "skills" / "synced" / "organization" / "manifest.json", {"skills": []})
        write(self.claude / "commands" / "group" / "deploy.md", "---\ndescription: Deploys.\n---\nRun it.\n")
        write(self.claude / "agents" / "reviewer.md", "---\nname: reviewer\ndescription: Reviews.\n---\n")
        write(self.claude / "CLAUDE.md", "# Rules\n@RULES-EXTRA.md\n@~/missing.md\n")
        write(self.claude / "RULES-EXTRA.md", "Extra\n@CLAUDE.md\n")
        write(self.claude / "rules" / "style.md", "Style\n")
        write(self.claude / "projects" / "-work-app" / "memory" / "fact.md", "fact\n")
        write_json(self.claude / "hub-installed.json", {"projects/hey": {
            "commit": "abc", "target": str(self.claude),
            "parts": ["skills/hey-main", "plugins/hey-plugin", "hooks/hey-guard"]}})

    def write_managed(self):
        write_json(self.managed / "managed-settings.json", {"permissions": {"deny": ["WebFetch"]},
                                                            "enabledPlugins": {"policy@market": True}})
        write_json(self.managed / "managed-mcp.json", {"mcpServers": {"company": {"type": "sse"}}})
        write(self.managed / "CLAUDE.md", "Company rules\n")
        write_json(self.claude / "remote-settings.json", {})

    def write_project(self):
        settings = self.project / ".claude"
        write_json(settings / "settings.json", {"permissions": {"allow": ["Bash(git status)"]}})
        write_json(settings / "settings.local.json", {"permissions": {"ask": ["Bash(rm:*)"]},
                                                      "enabledPlugins": {"helper@market": True}})
        write_json(self.project / ".mcp.json", {"mcpServers": {"editor": {"type": "http"}, "other": {}}})
        write_skill(settings / "skills" / "port", "Ports code.")
        write(settings / "commands" / "port-next.md", "Next\n")
        write(settings / "agents" / "porter.md", "Porter\n")
        write(self.project / "CLAUDE.md", "Project\n")
        write(self.project / "CLAUDE.local.md", "Mine\n")
        write(settings / "rules" / "tests.md", "Tests\n")

    def write_plugins(self):
        write_json(self.claude / "plugins" / "known_marketplaces.json", {"market": {"source": {"source": "github"}}})
        write_json(self.claude / "plugins" / "installed_plugins.json", {"version": 2, "plugins": {
            "tools@market": [{"scope": "user", "installPath": str(self.plugin_root), "version": "1.0.0"}],
            "helper@market": [{"scope": "local", "projectPath": str(self.project),
                               "installPath": str(self.claude / "plugins" / "cache" / "market" / "helper")}],
        }})
        write_json(self.plugin_root / ".claude-plugin" / "plugin.json", {
            "name": "tools", "mcpServers": {"tools-server": {"command": "serve"}}})
        write_skill(self.plugin_root / "skills" / "tool-skill", "Tool skill.")
        write(self.plugin_root / "commands" / "tool-command.md", "Command\n")
        write(self.plugin_root / "agents" / "tool-agent.md", "Agent\n")
        write_json(self.plugin_root / "hooks" / "hooks.json", {"hooks": {"SessionStart": [
            {"matcher": "startup", "hooks": [{"type": "command", "command": "tools-start"}]}]}})


class InventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.setup = FixtureSetup(Path(cls.folder.name))
        cls.items = setup_inventory.collect_inventory(cls.setup.claude, cls.setup.managed, cls.setup.agents)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def find(self, kind, name, **details):
        found = [item for item in self.items if item["kind"] == kind and item["name"] == name
                 and all(item.get(key) == value for key, value in details.items())]
        self.assertEqual(len(found), 1, f"{kind} {name} {details}: {found}")
        return found[0]

    def test_every_kind_is_found(self):
        self.assertEqual({item["kind"] for item in self.items}, set(setup_inventory.KINDS))
        self.assertTrue({item["layer"] for item in self.items} <= set(setup_inventory.LAYERS))

    def test_settings_layers(self):
        self.find("settings", "managed-settings.json", layer="managed")
        self.find("settings", "settings.json", layer="user")
        self.find("settings", "settings.json", layer="project", project=str(self.setup.project))
        self.find("settings", "settings.local.json", layer="local")
        self.assertFalse([item for item in self.items if item["name"] == "remote-settings.json"])

    def test_permission_rules_keep_their_layer(self):
        self.find("permission", "deny WebFetch", layer="managed")
        self.find("permission", "allow Bash(git status)", layer="user")
        self.find("permission", "allow Bash(git status)", layer="project")
        self.find("permission", "ask Bash(rm:*)", layer="local", decision="ask", rule="Bash(rm:*)")

    def test_env_and_status_line(self):
        self.find("env", "GUARD_LIMIT", layer="user")
        self.find("status-line", "bash ~/.claude/statusline.sh", layer="user")

    def test_mcp_servers_per_layer(self):
        self.find("mcp-server", "company", layer="managed")
        self.find("mcp-server", "search", layer="user", transport="http")
        self.find("mcp-server", "database", layer="local", transport="stdio")
        self.assertTrue(self.find("mcp-server", "editor", layer="project")["enabled"])
        self.assertIsNone(self.find("mcp-server", "other", layer="project")["enabled"])
        self.find("mcp-server", "tools-server", layer="plugin", plugin="tools@market")

    def test_marketplaces(self):
        self.find("marketplace", "market", layer="user")
        self.find("marketplace", "local", layer="user", file=str(self.setup.claude / "settings.json"))

    def test_plugins_with_state_and_origin(self):
        tools = self.find("plugin", "tools@market")
        self.assertEqual((tools["layer"], tools["origin"], tools["enabled"], tools["modules"]),
                         ("user", "marketplace:market", True, 0))
        helper = self.find("plugin", "helper@market")
        self.assertEqual((helper["layer"], helper["project"], helper["enabled"]), ("local", str(self.setup.project), True))
        self.assertFalse(self.find("plugin", "gone@market")["installed"])
        self.assertFalse(self.find("plugin", "policy@market", layer="managed")["installed"])
        skills_plugin = self.find("plugin", "hey-plugin@skills-dir")
        self.assertEqual((skills_plugin["origin"], skills_plugin["modules"]), ("hub:projects/hey", 1))

    def test_plugin_content(self):
        self.find("skill", "tool-skill", layer="plugin", plugin="tools@market")
        self.find("command", "tool-command", layer="plugin")
        self.find("agent", "tool-agent", layer="plugin")
        self.find("hook", "tools-start", layer="plugin", event="SessionStart", matcher="startup")
        self.find("hook", "python3 ${CLAUDE_PLUGIN_ROOT}/stop.py", origin="hub:projects/hey")

    def test_skills_with_origin_and_details(self):
        own = self.find("skill", "own-skill", layer="user", origin="own")
        self.assertEqual((own["description"], own["model_invocation"], own["has_tests"]), ("Does own things.", False, True))
        hub = self.find("skill", "hey-main", origin="hub:projects/hey")
        self.assertEqual(hub["description"], "Folded description.")
        locked = self.find("skill", "locked", origin="skill-lock:owner/repository")
        self.assertTrue(locked["link_exists"])
        self.assertFalse(self.find("skill", "dangling")["link_exists"])
        self.find("skill", "docs", origin="synced")
        self.find("skill", "port", layer="project")

    def test_commands_and_agents(self):
        self.find("command", "group:deploy", layer="user", description="Deploys.")
        self.find("command", "port-next", layer="project")
        self.find("agent", "reviewer", layer="user")
        self.find("agent", "porter", layer="project")

    def test_settings_hooks(self):
        self.find("hook", "python3 ~/.claude/hooks/guard.py", event="PreToolUse", matcher="Bash", origin="own")
        self.find("hook", f"python3 {self.setup.claude}/hooks/hey-guard/guard.py", origin="hub:projects/hey")
        self.find("hook", "Check the reply", type="prompt")

    def test_instruction_files_and_imports(self):
        self.find("instructions", "CLAUDE.md", layer="managed")
        self.find("instructions", "CLAUDE.md", layer="user")
        extra = self.find("instructions", "RULES-EXTRA.md", layer="user")
        self.assertEqual(extra["imported_by"], str(self.setup.claude / "CLAUDE.md"))
        self.find("instructions", "style.md", layer="user")
        self.find("instructions", "CLAUDE.md", layer="project")
        self.find("instructions", "CLAUDE.local.md", layer="local")
        self.find("instructions", "tests.md", layer="project")

    def test_memory_files(self):
        self.find("memory", "fact.md", layer="local", project_folder="-work-app")

    def test_home_project_and_missing_projects_are_skipped(self):
        projects = {item.get("project") for item in self.items}
        self.assertNotIn(str(self.setup.home), projects)
        self.assertNotIn("/missing/project", projects)

    def test_counts_per_kind_and_layer(self):
        counts = setup_inventory.count_items(self.items)
        self.assertEqual(counts[("permission", "project")], 1)
        self.assertEqual(counts[("skill", "plugin")], 1)


class GlobalConfigPathTest(unittest.TestCase):
    def test_default_folder_uses_home_file(self):
        self.assertEqual(setup_inventory.get_global_config_path(Path("/srv/account/.claude")),
                         Path("/srv/account/.claude.json"))

    def test_config_dir_folder_uses_inner_file(self):
        self.assertEqual(setup_inventory.get_global_config_path(Path("/opt/claude-config")),
                         Path("/opt/claude-config/.claude.json"))


if __name__ == "__main__":
    unittest.main()
