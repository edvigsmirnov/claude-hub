import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import transcripts
import workflow_facts

SINCE = "2026-12-01T00:00"
SESSION = "11111111-2222-3333-4444-555555555555"


def make_prompt(text, time="2026-12-02T10:00:00.000Z"):
    return {"type": "user", "timestamp": time, "message": {"role": "user", "content": text}}


def make_assistant(calls=(), context=1000, time="2026-12-02T10:00:01.000Z"):
    content = [{"type": "tool_use", "id": call_id, "name": name, "input": arguments}
               for call_id, name, arguments in calls]
    usage = {"input_tokens": context, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    return {"type": "assistant", "timestamp": time, "message": {"role": "assistant", "content": content, "usage": usage}}


def make_result(call_id, content, is_error=False, time="2026-12-02T10:00:02.000Z"):
    part = {"type": "tool_result", "tool_use_id": call_id, "content": content, "is_error": is_error}
    return {"type": "user", "timestamp": time, "message": {"role": "user", "content": [part]}}


def make_attachment(attachment, time="2026-12-02T10:00:00.500Z"):
    return {"type": "attachment", "timestamp": time, "attachment": attachment}


class TranscriptCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.projects = Path(self.folder.name) / "projects"

    def tearDown(self):
        self.folder.cleanup()

    def write_transcript(self, records, project="-home-someone-work-app", session=SESSION, raw_lines=()):
        path = self.projects / project / f"{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(record) for record in records] + list(raw_lines)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def collect(self, records, **options):
        self.write_transcript(records, **options)
        scans = workflow_facts.collect_scans(SINCE, projects_dir=self.projects)
        return workflow_facts.build_facts(scans, SINCE, 14, None)


class ReaderTest(TranscriptCase):
    def test_skips_api_request_lines_and_broken_lines(self):
        path = self.write_transcript([make_prompt("hello")], raw_lines=[
            '{"type":"api-request-blob","message":{"content":[{"type":"tool_use","id":"x","name":"Edit"}]}}',
            "{not json",
        ])
        self.assertEqual([record["type"] for record in transcripts.read_records(path)], ["user"])

    def test_filters_project_and_modification_time(self):
        kept = self.write_transcript([make_prompt("a")], project="-home-someone-work-app")
        other = self.write_transcript([make_prompt("b")], project="-home-someone-other")
        old = self.write_transcript([make_prompt("c")], project="-home-someone-work-app", session="old")
        os.utime(old, (0, 0))
        found = list(transcripts.list_transcripts(SINCE, "work-app", self.projects))
        self.assertEqual(found, [kept])
        self.assertNotIn(other, found)

    def test_evidence_excerpt_is_capped_and_single_line(self):
        evidence = transcripts.make_evidence("s", {"timestamp": "2026-12-02T10:00:00Z"}, "a\nb " * 400)
        self.assertEqual(evidence["time"], "2026-12-02T10:00")
        self.assertLessEqual(len(evidence["excerpt"]), transcripts.EXCERPT_LIMIT)
        self.assertNotIn("\n", evidence["excerpt"])

    def test_sessions_starting_before_window_are_left_out(self):
        facts = self.collect([make_prompt("old", time="2026-11-20T10:00:00Z"), make_assistant()])
        self.assertEqual(facts["sessions"], 0)


class ContextSignalTest(TranscriptCase):
    def test_first_peak_compaction_and_start_cost(self):
        facts = self.collect([
            make_attachment({"type": "skill_listing", "content": "x" * 400, "isInitial": True}),
            make_attachment({"type": "hook_additional_context", "hookEvent": "SessionStart", "content": ["y" * 80]}),
            make_attachment({"type": "instructions", "files": [{"path": "CLAUDE.md", "content": "z" * 200}]}),
            make_prompt("start work"),
            make_assistant(context=5000),
            make_assistant(context=90000),
            {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-12-02T11:00:00Z",
             "compactMetadata": {"trigger": "auto", "preTokens": 90000}},
            make_attachment({"type": "skill_listing", "content": "x" * 4000, "isInitial": False}),
            make_assistant(context=20000),
        ])
        context = facts["context"]
        self.assertEqual(context["first_turn_tokens"]["median"], 5000)
        self.assertEqual(context["peak_tokens"]["max"], 90000)
        self.assertEqual(context["compactions"], 1)
        self.assertIn("auto compaction at 90000 tokens", context["compaction_evidence"][0]["excerpt"])
        self.assertEqual(context["start_cost_tokens"]["skills"]["median"], 100)
        self.assertEqual(context["start_cost_tokens"]["session start hooks"]["median"], 20)
        self.assertEqual(context["start_cost_tokens"]["instructions"]["median"], 50)
        self.assertEqual(context["largest_sessions"][0]["excerpt"], "start work")


class ResultSignalTest(TranscriptCase):
    def test_large_results_rereads_and_reading_before_edit(self):
        read = {"file_path": "/work/app/main.py"}
        facts = self.collect([
            make_prompt("fix it"),
            make_assistant([("r1", "Read", read)]),
            make_result("r1", "x" * 30000),
            make_assistant([("r2", "Read", read)]),
            make_result("r2", "small"),
            make_assistant([("e1", "Edit", {"file_path": "/work/app/main.py"})]),
            make_result("e1", "ok"),
            make_assistant([("r3", "Read", read)]),
            make_result("r3", "small"),
        ])
        results = facts["results"]
        self.assertEqual(results["large_results"], 1)
        self.assertIn("Read /work/app/main.py", results["large_result_evidence"][0]["excerpt"])
        self.assertEqual(results["rereads"], 1)
        self.assertEqual(results["top_rereads"][0]["path"], "/work/app/main.py")
        self.assertGreater(results["tokens_read_before_first_edit"]["median"], 7000)


class RefusalSignalTest(TranscriptCase):
    def test_kinds_and_shapes(self):
        texts = {
            "a": "Permission for this action was denied by the Claude Code auto mode classifier. Reason: x",
            "b": "The user doesn't want to proceed with this tool use. The tool use was rejected",
            "c": "PreToolUse:Edit hook error: Comment rules violated",
            "d": "The server-side auto mode classifier gave no verdict for Bash: a hook changed this call's input",
        }
        records = [make_prompt("go")]
        for call_id, text in texts.items():
            name = "Edit" if call_id == "c" else "Bash"
            records.append(make_assistant([(call_id, name, {"command": "cd /x && git push origin main"})]))
            records.append(make_result(call_id, text, is_error=True))
        refusals = self.collect(records)["refusals"]
        self.assertEqual(set(refusals), {"auto mode denied", "user rejected", "hook blocked", "auto mode no verdict"})
        self.assertEqual(refusals["auto mode denied"]["shapes"], {"Bash git compound": 1})
        self.assertEqual(refusals["hook blocked"]["shapes"], {"Edit": 1})


class ShellEditSignalTest(TranscriptCase):
    def test_source_task_state_and_file_tools(self):
        facts = self.collect([
            make_prompt("go"),
            make_assistant([
                ("s1", "Bash", {"command": "sed -i 's/a/b/' src/main.py"}),
                ("s2", "Bash", {"command": "echo done >> .claude/tasks/x/LOG.md"}),
                ("s3", "Bash", {"command": "ls src"}),
                ("w1", "Write", {"file_path": "src/new.py"}),
            ]),
        ])
        edits = facts["shell_edits"]
        self.assertEqual(edits["source"], 1)
        self.assertEqual(edits["kinds"]["in-place"], 1)
        self.assertEqual(edits["task_state"], 1)
        self.assertEqual(edits["file_tools"], 1)
        self.assertEqual(edits["source_share_percent"], 50.0)


class ToolErrorSignalTest(TranscriptCase):
    def test_errors_grouped_by_tool_and_normalized_line(self):
        records = [make_prompt("go")]
        for index, code in enumerate((1, 2)):
            call_id = f"b{index}"
            records.append(make_assistant([(call_id, "Bash", {"command": "LANG=C make test"})]))
            records.append(make_result(call_id, f"Exit code {code}\nfailed", is_error=True))
        records.append(make_assistant([("e1", "Edit", {"file_path": "a.py"})]))
        records.append(make_result("e1", "<tool_use_error>File has not been read yet.</tool_use_error>", True))
        records.append(make_assistant([("i1", "Bash", {"command": "sleep 9"})]))
        records.append(make_result("i1", "[Request interrupted by user for tool use]", is_error=True))
        errors = self.collect(records)["tool_errors"]
        self.assertEqual(errors["count"], 3)
        self.assertEqual(errors["top"][0]["error"], "Bash make: Exit code N")
        self.assertEqual(errors["top"][0]["count"], 2)
        self.assertEqual(errors["top"][1]["error"], "Edit: File has not been read yet.")


class PromptHookSignalTest(TranscriptCase):
    def test_text_per_prompt(self):
        records = []
        for index in range(3):
            records.append(make_attachment({"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                                            "content": ["Reply style reminder " + "w" * 180]}))
            records.append(make_prompt(f"prompt {index}"))
            records.append(make_assistant())
        hooks = self.collect(records)["prompt_hooks"]
        self.assertEqual(hooks["prompts"], 3)
        self.assertEqual(hooks["hooks"][0]["count"], 3)
        self.assertEqual(hooks["hooks"][0]["tokens_each"], 50)
        self.assertEqual(hooks["hooks"][0]["tokens_total"], 150)


def make_reply(text, time="2026-12-02T10:00:01.000Z"):
    return {"type": "assistant", "timestamp": time, "message": {"role": "assistant", "content": [
        {"type": "text", "text": text}]}}


class CorrectionSignalTest(TranscriptCase):
    def test_corrections_and_interrupts(self):
        facts = self.collect([
            make_prompt("add the button"),
            make_assistant(),
            make_reply("I moved the whole menu."),
            make_prompt("No, I said only the button"),
            make_prompt("[Request interrupted by user]"),
            make_assistant([("b1", "Bash", {"command": "sleep 60"})]),
            make_result("b1", "[Request interrupted by user for tool use]", is_error=True),
            make_prompt("<task-notification> done again </task-notification>"),
        ])
        corrections = facts["corrections"]
        self.assertEqual(corrections["correction_prompts"], 1)
        self.assertEqual(corrections["sample"][0]["previous_reply"], "I moved the whole menu.")
        self.assertEqual(corrections["interrupts"], 2)
        self.assertEqual(facts["prompt_hooks"]["prompts"], 2)


class RepeatSignalTest(TranscriptCase):
    def test_prompts_and_sequences_in_three_sessions(self):
        steps = [("c1", "Bash", {"command": "git status"}), ("c2", "Bash", {"command": "git diff --stat"}),
                 ("c3", "Bash", {"command": "cd /x && make test"})]
        for index in range(3):
            records = [make_prompt(f"Run the checks for build {index}"), make_assistant(steps)]
            self.write_transcript(records, session=f"{index}-session")
        self.write_transcript([make_prompt("other"), make_assistant(steps[:2])], session="other-session")
        scans = workflow_facts.collect_scans(SINCE, projects_dir=self.projects)
        facts = workflow_facts.build_facts(scans, SINCE, 14, None)
        self.assertEqual(facts["repeated_prompts"][0]["prompt"], "run the checks for build N")
        self.assertEqual(facts["repeated_prompts"][0]["sessions"], 3)
        self.assertEqual(facts["repeated_command_sequences"][0]["steps"], "git status ; git diff ; make test")
        self.assertEqual(facts["repeated_command_sequences"][0]["sessions"], 3)


class DecisionReplySignalTest(TranscriptCase):
    def test_headings_question_mark_and_next_prompt(self):
        facts = self.collect([
            make_prompt("plan it"),
            make_assistant(),
            make_reply("Plan ready.\n\n## Open questions\n\n- Which database?"),
            make_prompt("Postgres"),
            make_reply("Done.\n\nDecisions for you:\n- keep the old API"),
            make_prompt("keep it"),
            make_reply("**Open questions for ops**\n- none yet"),
            make_reply("There are no open questions left, and the decisions for you are recorded."),
        ])
        replies = facts["decision_replies"]
        self.assertEqual(replies["replies"], 3)
        self.assertEqual(replies["without_question_mark"], 2)
        self.assertEqual(replies["evidence"][2]["next_prompt"], "Postgres")
        self.assertEqual(replies["evidence"][0]["next_prompt"], "")


class BaselineTest(TranscriptCase):
    def test_metrics_are_rates_and_compare_gives_change(self):
        facts = self.collect([
            make_prompt("No, do not do that again"),
            make_assistant([("e1", "Edit", {"file_path": "a.py"})], context=4000),
            make_result("e1", "<tool_use_error>File has not been read yet.</tool_use_error>", True),
        ])
        current = workflow_facts.build_baseline(facts)
        self.assertEqual(current["sessions"], 1)
        self.assertEqual(current["first_turn_tokens_median"], 4000)
        self.assertEqual(current["tool_errors_per_session"], 1.0)
        self.assertEqual(current["corrections_per_session"], 1.0)
        previous = dict(current, tool_errors_per_session=3.0, removed_metric=1)
        compared = workflow_facts.compare_baselines(previous, current)
        self.assertEqual(compared["tool_errors_per_session"], {"previous": 3.0, "current": 1.0, "change": -2.0})
        self.assertEqual(compared["sessions"]["change"], 0)
        self.assertNotIn("removed_metric", compared)

    def test_previous_baseline_is_newest_of_same_project(self):
        reports = Path(self.folder.name) / "reports"
        reports.mkdir()
        files = {
            "2026-12-01-workflow.json": {"date": "2026-12-01", "project": None, "metrics": {}},
            "2026-12-03-workflow.json": {"date": "2026-12-03", "project": None, "metrics": {}},
            "2026-12-05-workflow-app.json": {"date": "2026-12-05", "project": "app", "metrics": {}},
        }
        for name, baseline in files.items():
            (reports / name).write_text(json.dumps(baseline), encoding="utf-8")
        (reports / "2026-12-06-workflow.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(workflow_facts.find_previous_baseline(reports, None)["date"], "2026-12-03")
        self.assertEqual(workflow_facts.find_previous_baseline(reports, "app")["date"], "2026-12-05")
        self.assertIsNone(workflow_facts.find_previous_baseline(reports, "other"))

    def test_report_stem_names_project(self):
        self.assertEqual(workflow_facts.get_report_stem("2026-12-07", None), "2026-12-07-workflow")
        self.assertEqual(workflow_facts.get_report_stem("2026-12-07", "-work app/"), "2026-12-07-workflow-work-app")


class FormatFactsTest(unittest.TestCase):
    def test_lists_are_cut_until_text_fits(self):
        facts = {"window": {}, "items": [{"text": "x" * 400} for _ in range(40)]}
        text = workflow_facts.format_facts(facts, cap_characters=4000)
        trimmed = json.loads(text)
        self.assertEqual(trimmed["window"]["list_limit"], 5)
        self.assertEqual(len(trimmed["items"]), 5)

    def test_small_facts_stay_whole(self):
        text = workflow_facts.format_facts({"window": {}, "items": [1, 2, 3]}, cap_characters=4000)
        self.assertEqual(json.loads(text)["window"]["list_limit"], None)


if __name__ == "__main__":
    unittest.main()
