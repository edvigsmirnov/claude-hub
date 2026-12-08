import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import setup_facts
from test_setup_inventory import FixtureSetup, write, write_json, write_skill

SESSION = "11111111-2222-3333-4444-555555555555"
OTHER_SESSION = "66666666-7777-8888-9999-000000000000"


def get_time(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


RECENT = get_time(1)
OLD = get_time(40)


def make_prompt(text, time=RECENT):
    return {"type": "user", "timestamp": time, "message": {"role": "user", "content": text}}


def make_command(name, time=RECENT):
    return make_prompt(f"<command-message>x</command-message>\n<command-name>{name}</command-name>", time)


def make_local_command(name, time=RECENT):
    return {"type": "system", "subtype": "local_command", "timestamp": time,
            "content": f"<command-name>{name}</command-name>\n<command-args></command-args>"}


def make_calls(*calls, time=RECENT):
    content = [{"type": "tool_use", "id": f"call-{index}", "name": name, "input": arguments}
               for index, (name, arguments) in enumerate(calls)]
    return {"type": "assistant", "timestamp": time, "message": {"role": "assistant", "content": content}}


def make_hook_success(event, tool, call_id, command, time=RECENT):
    return {"type": "attachment", "timestamp": time, "attachment": {
        "type": "hook_success", "hookName": f"{event}:{tool}", "hookEvent": event, "toolUseID": call_id,
        "command": command, "exitCode": "0"}}


def make_hook_block(event, tool, call_id, command=None, time=RECENT):
    error = {"blockingError": "blocked", "command": command} if command else "blocked"
    return {"type": "attachment", "timestamp": time, "attachment": {
        "type": "hook_blocking_error", "hookName": f"{event}:{tool}", "hookEvent": event, "toolUseID": call_id,
        "blockingError": error}}


def make_hook_context(hook_name, call_id, time=RECENT):
    return {"type": "attachment", "timestamp": time, "attachment": {
        "type": "hook_additional_context", "hookName": hook_name, "hookEvent": hook_name.partition(":")[0],
        "toolUseID": call_id, "content": ["text"]}}


def make_stop_summary(commands, errors=(), time=RECENT):
    return {"type": "system", "subtype": "stop_hook_summary", "timestamp": time,
            "hookInfos": [{"command": command, "durationMs": 5} for command in commands],
            "hookErrors": list(errors), "preventedContinuation": False}


class SetupFactsCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.setup = FixtureSetup(Path(self.folder.name))
        self.guard = "python3 ~/.claude/hooks/guard.py"
        self.hub_guard = f"python3 {self.setup.claude}/hooks/hey-guard/guard.py"
        self.plugin_stop = "python3 ${CLAUDE_PLUGIN_ROOT}/stop.py"

    def tearDown(self):
        self.folder.cleanup()

    def write_transcript(self, records, session=SESSION, subagent=None):
        folder = self.setup.claude / "projects" / "-work-app"
        path = folder / session / "subagents" / f"{subagent}.jsonl" if subagent else folder / f"{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")

    def collect(self, *transcripts):
        for records in transcripts:
            self.write_transcript(records)
        items, facts = setup_facts.collect_facts(30, self.setup.claude, self.setup.managed, self.setup.agents)
        return items, facts

    def find(self, items, kind, name):
        found = [item for item in items if item["kind"] == kind and item["name"] == name]
        self.assertEqual(len(found), 1, f"{kind} {name}")
        return found[0]


class CommandUsageTest(SetupFactsCase):
    def test_command_runs_count_for_commands_and_skills(self):
        items, facts = self.collect([make_command("/group:deploy"), make_command("/group:deploy"),
                                     make_command("/own-skill"), make_local_command("/clear")])
        deploy = self.find(items, "command", "group:deploy")
        self.assertEqual((deploy["uses"], deploy["sessions"], deploy["last"]), (2, 1, RECENT[:10]))
        self.assertEqual(self.find(items, "skill", "own-skill")["uses"], 1)
        self.assertEqual(self.find(items, "command", "port-next")["uses"], 0)
        self.assertIn("/clear (1)", facts["unmatched_usage"]["command"])

    def test_plugin_command_with_prefix(self):
        items, _ = self.collect([make_command("/tools:tool-command")])
        self.assertEqual(self.find(items, "command", "tool-command")["uses"], 1)


class SkillUsageTest(SetupFactsCase):
    def test_skill_calls_by_plain_plugin_and_synced_name(self):
        items, facts = self.collect([make_calls(("Skill", {"skill": "own-skill"}),
                                                ("Skill", {"skill": "tools:tool-skill"}),
                                                ("Skill", {"skill": "anthropic-skills:docs"}),
                                                ("Skill", {"skill": "removed-skill"}))])
        self.assertEqual(self.find(items, "skill", "own-skill")["uses"], 1)
        self.assertEqual(self.find(items, "skill", "tool-skill")["uses"], 1)
        self.assertEqual(self.find(items, "skill", "docs")["uses"], 1)
        self.assertEqual(self.find(items, "skill", "hey-main")["uses"], 0)
        self.assertEqual(facts["unmatched_usage"]["skill"], ["removed-skill (1)"])

    def test_plugin_uses_sum_its_content(self):
        items, _ = self.collect([make_calls(("Skill", {"skill": "tool-skill"})), make_command("/tools:tool-command")])
        plugin = self.find(items, "plugin", "tools@market")
        self.assertEqual(plugin["uses"], 2)
        self.assertEqual(self.find(items, "plugin", "gone@market")["uses"], 0)

    def test_zero_use_rows_come_first(self):
        _, facts = self.collect([make_calls(("Skill", {"skill": "own-skill"}))])
        rows = facts["items"]["skill"]
        self.assertTrue(rows[-1].startswith("own-skill | user, own | 1 uses in 1 sessions, last "), rows[-1])
        self.assertIn(" | 0 uses in 0 sessions | ", rows[0])
        self.assertIn("user-invocable only, tests", rows[-1])
        self.assertNotIn("Does own things", rows[-1])


class AgentUsageTest(SetupFactsCase):
    def test_agent_calls_by_subagent_type(self):
        items, facts = self.collect([make_calls(("Agent", {"subagent_type": "reviewer", "prompt": "x"}),
                                                ("Task", {"subagent_type": "tools:tool-agent"}),
                                                ("Agent", {"prompt": "no type"}),
                                                ("Agent", {"subagent_type": "general-purpose"}))])
        self.assertEqual(self.find(items, "agent", "reviewer")["uses"], 1)
        self.assertEqual(self.find(items, "agent", "tool-agent")["uses"], 1)
        self.assertEqual(self.find(items, "agent", "porter")["uses"], 0)
        self.assertEqual(facts["unmatched_usage"]["agent"], ["general-purpose (1)"])


class McpUsageTest(SetupFactsCase):
    def test_server_calls_by_server_and_plugin_name(self):
        items, facts = self.collect([make_calls(("mcp__search__find", {}), ("mcp__search__get", {}),
                                                ("mcp__plugin_tools_tools-server__run", {}),
                                                ("mcp__claude_ai_Notion__search", {}))])
        self.assertEqual(self.find(items, "mcp-server", "search")["uses"], 2)
        self.assertEqual(self.find(items, "mcp-server", "tools-server")["uses"], 1)
        self.assertEqual(self.find(items, "mcp-server", "company")["uses"], 0)
        self.assertEqual(facts["unmatched_usage"]["mcp"], ["claude_ai_Notion (1)"])


class HookUsageTest(SetupFactsCase):
    def test_runs_by_command_and_stop_summary(self):
        items, _ = self.collect([make_hook_success("PreToolUse", "Bash", "t1", self.guard),
                                 make_hook_success("PreToolUse", "Bash", "t2", self.guard),
                                 make_stop_summary([self.plugin_stop, "callback"])])
        self.assertEqual(self.find(items, "hook", self.guard)["uses"], 2)
        self.assertEqual(self.find(items, "hook", self.plugin_stop)["uses"], 1)
        self.assertEqual(self.find(items, "hook", "tools-start")["uses"], 0)

    def test_block_goes_to_the_matching_hook_that_did_not_succeed(self):
        items, _ = self.collect([make_hook_success("PreToolUse", "Bash", "t1", self.hub_guard),
                                 make_hook_block("PreToolUse", "Bash", "t1")])
        self.assertEqual(self.find(items, "hook", self.guard)["blocks"], 1)
        self.assertNotIn("blocks", self.find(items, "hook", self.hub_guard))

    def test_block_with_command_goes_to_that_hook(self):
        items, _ = self.collect([make_hook_block("PreToolUse", "Bash", "t1", self.hub_guard)])
        self.assertEqual(self.find(items, "hook", self.hub_guard)["blocks"], 1)
        self.assertNotIn("blocks", self.find(items, "hook", self.guard))

    def test_added_context_counts_a_silent_run_once(self):
        items, _ = self.collect([make_hook_context("UserPromptSubmit", "hook-1"),
                                 make_hook_context("UserPromptSubmit", "hook-2"),
                                 make_hook_success("SessionStart", "startup", "s1", "tools-start"),
                                 make_hook_context("SessionStart", "SessionStart")])
        self.assertEqual(self.find(items, "hook", "Check the reply")["uses"], 2)
        self.assertEqual(self.find(items, "hook", "tools-start")["uses"], 1)

    def test_hook_rows_name_runs_with_output(self):
        _, facts = self.collect([make_hook_success("PreToolUse", "Bash", "t1", self.guard)])
        self.assertIn(" | 1 runs with output in 1 sessions, last ", "\n".join(facts["items"]["hook"]))

    def test_ambiguous_block_stays_unresolved(self):
        _, facts = self.collect([make_hook_block("PreToolUse", "Bash", "t9")])
        self.assertEqual(facts["unmatched_usage"]["hook-block"], ["unresolved PreToolUse:Bash (1)"])

    def test_commit_hash_change_still_matches(self):
        settings_file = self.setup.claude / "settings.json"
        settings = json.loads(settings_file.read_text(encoding="utf-8"))
        hook = {"type": "command", "command": "uvx --from git+ssh://host/tool.git@d3166ef4e7 tool hook stop"}
        settings["hooks"]["Stop"] = [{"hooks": [hook]}]
        settings_file.write_text(json.dumps(settings), encoding="utf-8")
        items, _ = self.collect([make_stop_summary(["uvx --from git+ssh://host/tool.git@fcbce40fc7 tool hook stop"])])
        self.assertEqual(self.find(items, "hook", "uvx --from git+ssh://host/tool.git@d3166ef4e7 tool hook stop")["uses"], 1)

    def test_stop_errors_name_their_command(self):
        items, _ = self.collect([make_stop_summary([self.plugin_stop, "other"], [f"[{self.plugin_stop}]: fix it"]),
                                 make_stop_summary([self.plugin_stop], ["fix it"])])
        self.assertEqual(self.find(items, "hook", self.plugin_stop)["blocks"], 2)


class WindowTest(SetupFactsCase):
    def test_old_records_are_skipped_and_subagents_counted(self):
        self.write_transcript([make_calls(("Skill", {"skill": "own-skill"}))], subagent="agent-1")
        items, facts = self.collect([make_calls(("Skill", {"skill": "own-skill"}), time=OLD),
                                     make_calls(("Skill", {"skill": "hey-main"}))])
        self.assertEqual(self.find(items, "skill", "own-skill")["uses"], 1)
        self.assertEqual(self.find(items, "skill", "own-skill")["sessions"], 1)
        self.assertEqual(facts["window"]["sessions"], 1)

    def test_other_sessions_count_separately(self):
        self.write_transcript([make_command("/group:deploy")], session=OTHER_SESSION)
        items, facts = self.collect([make_command("/group:deploy")])
        self.assertEqual(self.find(items, "command", "group:deploy")["sessions"], 2)
        self.assertEqual(facts["window"]["sessions"], 2)


class RulesTest(SetupFactsCase):
    def setUp(self):
        super().setUp()
        home = mock.patch.dict(os.environ, {"HOME": str(self.setup.home)})
        home.start()
        self.addCleanup(home.stop)

    def get_hits(self, items, kind, name):
        return self.find(items, kind, name).get("hits", [])

    def test_unused(self):
        items, facts = self.collect([make_calls(("Skill", {"skill": "own-skill"}))])
        self.assertIn("unused: no use in the window", self.get_hits(items, "skill", "hey-main"))
        self.assertEqual(self.get_hits(items, "skill", "own-skill"), [])
        self.assertIn("unused: no use in the window", self.get_hits(items, "mcp-server", "other"))
        self.assertEqual(len([hit for hit in self.get_hits(items, "plugin", "tools@market") if "unused" in hit]), 1)
        self.assertEqual(self.get_hits(items, "permission", "deny WebFetch"), [])
        self.assertGreater(facts["hits"]["unused"], 5)

    def test_rejected_project_server_is_not_unused(self):
        write_json(self.setup.project / ".claude" / "settings.json", {"disabledMcpjsonServers": ["other"]})
        items, _ = self.collect([])
        self.assertEqual(self.get_hits(items, "mcp-server", "other"), [])

    def test_redundant_permission_and_names(self):
        write_skill(self.setup.claude / "skills" / "review", "Reviews.")
        write_skill(self.setup.project / ".claude" / "skills" / "own-skill", "Project copy.")
        items, _ = self.collect([])
        user_rule = [item for item in items if item["name"] == "allow Bash(git status)" and item["layer"] == "user"][0]
        self.assertEqual(user_rule["hits"], [f"redundant: same rule in {self.setup.project}/.claude/settings.json"])
        self.assertIn("redundant: same name as the built-in command /review", self.get_hits(items, "skill", "review"))
        own = [item for item in items if item["name"] == "own-skill"]
        self.assertTrue(all(any(hit.startswith("redundant: same name in ") for hit in item["hits"]) for item in own))

    def test_overlapping_descriptions_skip_pairs_inside_one_plugin(self):
        text = "Deploys container images to the staging cluster and checks rollout health"
        write_skill(self.setup.claude / "skills" / "deploy-one", text)
        write_skill(self.setup.claude / "skills" / "deploy-two", text + " quickly")
        write_skill(self.setup.plugin_root / "skills" / "deploy-three", text)
        write_skill(self.setup.plugin_root / "skills" / "deploy-four", text)
        _, facts = self.collect([])
        pairs = facts["findings"]["overlapping_descriptions"]
        self.assertTrue(any(pair.startswith("deploy-one (own) and deploy-two (own): ") for pair in pairs), pairs)
        self.assertFalse(any("deploy-three" in pair and "deploy-four" in pair for pair in pairs))

    def test_overlap_ignores_words_most_descriptions_share_in_any_language(self):
        lead = "Verwende diese Fähigkeit immer dann, wenn "
        texts = {
            "rechnung-pdf": lead + "Rechnungen als PDF erstellt und per Mail an Kunden versendet werden",
            "rechnung-check": lead + "Rechnungen als PDF für Kunden erstellt und Beträge geprüft werden",
            "kalender": lead + "Termine im Kalender eingetragen werden",
            "wetter": lead + "das Wetter für morgen gefragt ist",
            "uebersetzen": lead + "Texte übersetzt werden sollen",
            "notizen": lead + "Notizen gesucht werden",
        }
        items = [{"kind": "skill", "name": name, "origin": "own", "description": text} for name, text in texts.items()]
        word_sets = [setup_facts.get_description_words(text) for text in texts.values()]
        self.assertEqual(setup_facts.list_common_words(word_sets), {"verwende", "diese", "fähigkeit", "immer", "dann",
                                                                   "wenn", "werden"})
        pairs = setup_facts.list_overlapping_descriptions(items)
        self.assertEqual(len(pairs), 1, pairs)
        self.assertTrue(pairs[0].startswith("rechnung-pdf (own) and rechnung-check (own): "), pairs)

    def test_harmful_blocks_prompt_text_and_large_instructions(self):
        write(self.setup.project / "CLAUDE.md", "x" * 40001)
        blocks = [make_hook_block("PreToolUse", "Bash", f"t{index}", self.guard) for index in range(10)]
        prompt_texts = [make_hook_context("UserPromptSubmit", f"hook-{index}") for index in range(2)]
        for record in prompt_texts:
            record["attachment"]["content"] = ["y" * 400]
        items, facts = self.collect(blocks + prompt_texts)
        self.assertIn("harmful: 10 blocks in 1 of 1 sessions", self.get_hits(items, "hook", self.guard))
        self.assertIn("harmful: adds about 100 tokens to each of 2 prompts",
                      self.get_hits(items, "hook", "Check the reply"))
        project_instructions = [item for item in items if item["kind"] == "instructions" and item["layer"] == "project"
                                and item["name"] == "CLAUDE.md"][0]
        self.assertTrue(project_instructions["hits"][0].startswith("harmful: 40001 B, over the 40000 characters"))
        self.assertEqual(facts["hits"]["harmful"], 3)

    def test_broken_links_plugins_servers_and_hook_scripts(self):
        write_json(self.setup.claude / "mcp-needs-auth-cache.json", {"search": {}, "claude.ai Notion": {}})
        write(self.setup.claude / "hooks" / "guard.py", "")
        items, facts = self.collect([])
        dangling = self.get_hits(items, "skill", "dangling")
        self.assertEqual(len(dangling), 1)
        self.assertTrue(dangling[0].startswith("broken: link target "), dangling)
        self.assertIn("broken: enabled but not installed", self.get_hits(items, "plugin", "gone@market"))
        self.assertIn("broken: waiting for authentication", self.get_hits(items, "mcp-server", "search"))
        self.assertEqual(facts["findings"]["connectors_needing_auth"], ["claude.ai Notion"])
        self.assertFalse(any(hit.startswith("broken") for hit in self.get_hits(items, "hook", self.guard)))
        self.assertIn("broken: ~/.claude/hooks/hey-guard/guard.py is missing",
                      self.get_hits(items, "hook", self.hub_guard))
        self.assertIn("broken: ~/.claude/skills/hey-plugin/stop.py is missing",
                      self.get_hits(items, "hook", self.plugin_stop))
        self.assertEqual(self.get_hits(items, "hook", "tools-start"), [])

    def test_own_skill_size_description_and_tests(self):
        write_skill(self.setup.claude / "skills" / "long-skill", "d" * 1025, "x: y\n" * 500)
        write(self.setup.claude / "skills" / "long-skill" / "scripts" / "tool.py", "")
        write_skill(self.setup.claude / "skills" / "tested-skill", "Tested.")
        write(self.setup.claude / "skills" / "tested-skill" / "bin" / "tool.py", "")
        write(self.setup.claude / "skills" / "tested-skill" / "bin" / "tool_test.py", "")
        items, _ = self.collect([])
        hits = self.get_hits(items, "skill", "long-skill")
        self.assertIn("own: SKILL.md has 506 lines; the skill guide keeps it under 500", hits)
        self.assertIn("own: description over the 1024-character limit", hits)
        self.assertIn("own: scripts without tests", hits)
        self.assertFalse(any(hit.startswith("own") for hit in self.get_hits(items, "skill", "tested-skill")))
        self.assertFalse(any(hit.startswith("own") for hit in self.get_hits(items, "skill", "tool-skill")))

    def test_rows_carry_hits_and_rows_with_hits_come_first(self):
        _, facts = self.collect([make_calls(("Skill", {"skill": "own-skill"}))])
        rows = facts["items"]["skill"]
        self.assertIn(" | hits broken: link target ", rows[0])
        self.assertIn(" | hits unused: no use in the window", rows[1])
        self.assertNotIn(" | hits ", rows[-1])


if __name__ == "__main__":
    unittest.main()
