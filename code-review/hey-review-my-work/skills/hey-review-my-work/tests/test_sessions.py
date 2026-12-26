"""Tests for review_tool/sessions.py: python3 -m unittest discover -s tests"""
import hashlib
import json
import os
import unittest
from unittest import mock

from review_case import (
    BOTH_LENS_AREAS, CODE_PROFILE, GROUP_COUNTS, LEVEL_DESIGN_CRITERIA, LEVEL_DESIGN_PATH, SCRIPT, OtherWorkTriageBase,
    RepositoryTestCase, judge_by_all,
)
from review_tool import sessions
from review_tool.scope import BYTES_PER_TOKEN
from review_tool.sessions import (
    WORK_GROUP_GROWTH_TOKENS, estimate_group_context, estimate_group_growth, get_next_group_position,
)


class SessionPlanTest(RepositoryTestCase):
    def test_status_keeps_a_done_group_in_the_session_that_marked_it(self):
        work = self.write_two_group_review(40_000)
        self.write_session_transcript(100_000)
        self.review("mark", "group-1", *GROUP_COUNTS)
        self.env["CLAUDE_CODE_SESSION_ID"] = "second-session"

        status = self.review("status")

        groups = json.loads((work / "review.json").read_text())["groups"]
        self.assertIn("groups: 1 of 2 done; sessions planned: 2\n", status)
        self.assertIn(f"  group-1 ~40.0k session 1 done  {groups[0]['name']}\n", status)
        self.assertIn(f"next: group-2 {groups[1]['name']} (session 2 of 2)\n", status)

    def test_status_plans_the_next_group_where_the_stop_rule_puts_it(self):
        # A 40k-token group grows the context ~156.8k; a new session starts at ~53.0k.
        cases = ((100_000, "fits", 1, 2), (200_000, "stop before it", 2, 3))
        for context_tokens, verdict, next_session, sessions in cases:
            with self.subTest(context_tokens=context_tokens):
                self.write_two_group_review(40_000)
                self.write_session_transcript(context_tokens)

                status = self.review("status")

                self.assertIn(f"sessions planned: {sessions}\n", status)
                self.assertRegex(status, rf"next: group-1 .* \(session {next_session} of {sessions}\)\n")
                self.assertIn(f": {verdict}\n", status)

    def test_status_prints_context_budget_from_guard_setting(self):
        for setting, expected in ((None, "~350.0k"), ("420000", "~420.0k")):
            with self.subTest(setting=setting):
                self.env.pop("CONTEXT_GUARD_FIRST_WARNING", None)
                if setting is not None:
                    self.env["CONTEXT_GUARD_FIRST_WARNING"] = setting
                self.write_one_group_review()
                status = self.review("status")
                self.assertIn(f"context budget per session: {expected} tokens (CONTEXT_GUARD_FIRST_WARNING)\n",
                              status)

    def test_status_rejects_bad_context_budget_setting(self):
        for value in ("350k", "0"):
            with self.subTest(value=value):
                self.env["CONTEXT_GUARD_FIRST_WARNING"] = value
                self.write_one_group_review()
                error = self.read_review_error("status")
                self.assertIn(f"CONTEXT_GUARD_FIRST_WARNING must be a positive whole number of tokens, not '{value}'",
                              error)

    def write_session_transcript(self, context_tokens):
        """Writes a transcript whose last main-loop assistant entry holds context_tokens, split over usage fields."""
        session_id = "0b9e1c2d-session"
        claude_dir = self.top / "claude config"
        transcript = claude_dir / "projects" / "-some-project" / f"{session_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        main_usage = {"input_tokens": 1_000, "cache_read_input_tokens": context_tokens - 3_000,
                      "cache_creation_input_tokens": 2_000}
        entries = [
            {"type": "assistant", "message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": 10}}},
            {"type": "assistant", "message": {"usage": main_usage}},
            {"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 999_999}}},
            {"type": "user", "message": {"content": "next"}},
        ]
        transcript.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        self.env["CLAUDE_CONFIG_DIR"] = str(claude_dir)
        self.env["CLAUDE_CODE_SESSION_ID"] = session_id

    def test_status_says_whether_next_group_fits_the_context_budget(self):
        # A 40k-token group is expected to grow the context by 136k + 0.52 × 40k = 156.8k.
        cases = (
            (100_000, "context now: ~100.0k; together ~256.8k of ~350.0k: fits"),
            (193_200, "context now: ~193.2k; together ~350.0k of ~350.0k: fits"),
            (200_000, "context now: ~200.0k; together ~356.8k of ~350.0k: stop before it"),
        )
        for context_tokens, expected in cases:
            with self.subTest(context_tokens=context_tokens):
                self.write_two_group_review(40_000)
                self.write_session_transcript(context_tokens)

                status = self.review("status")

                self.assertIn(f"next group expected context growth: ~156.8k tokens (from code reviews); {expected}\n",
                              status)

    def test_status_gives_expected_growth_with_unknown_context_outside_a_session(self):
        self.write_two_group_review(40_000)

        status = self.review("status")

        self.assertIn("next group expected context growth: ~156.8k tokens (from code reviews); context now: unknown\n",
                      status)

    def test_mark_group_records_context_size_from_session_transcript(self):
        work = self.write_two_group_review(40_000)
        self.write_session_transcript(123_456)

        output = self.review("mark", "group-1", *GROUP_COUNTS)

        self.assertIn("context at group-1: ~123.5k tokens\n", output)
        record = json.loads((work / "state.json").read_text())["groups"]["group-1"]
        self.assertEqual(record["context_after"], 123_456)

    def test_mark_group_records_no_context_outside_a_session(self):
        work = self.write_two_group_review(40_000)

        output = self.review("mark", "group-1", *GROUP_COUNTS)

        self.assertNotIn("context at", output)
        record = json.loads((work / "state.json").read_text())["groups"]["group-1"]
        self.assertEqual(record["context_after"], None)

    def test_status_gives_oversized_first_group_session_one(self):
        # With a 150k budget, a 90k-token group (growth ~182.8k) passes the budget even from a session's start.
        self.env["CONTEXT_GUARD_FIRST_WARNING"] = "150000"
        work, state = self.init_review("--whole")
        files = state["files"][:2]
        for entry, tokens in zip(files, [90_000, 10_000]):
            entry["tokens"] = tokens
        (work / "state.json").write_text(json.dumps(state))
        groups = [{"name": f"part {entry['path']}", "files": [entry["path"]]} for entry in files]
        (work / "review.json").write_text(json.dumps({"groups": groups}))
        status = self.review("status")
        self.assertIn("sessions planned: 2\n", status)
        self.assertIn("group-1 ~90.0k session 1  ", status)
        self.assertIn("group-2 ~10.0k session 2  ", status)


class GroupRecordTest(OtherWorkTriageBase):
    """mark group-N records what the work model is fitted from (session, position, context growth, sizes)."""

    def setUp(self):
        super().setUp()
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        design, level = ["docs/design.md"], ["data/level 1.json"]
        self.write_review(groups=[
            {"name": "Design", "files": design, "judged": judge_by_all(design)},
            {"name": "Level 1", "files": level, "judged": judge_by_all(level)},
        ], sessions="manual")

    def enter_session(self, session_id, context_tokens):
        """Points CLAUDE_CODE_SESSION_ID at a transcript whose last main-loop entry holds context_tokens."""
        claude_dir = self.top / "claude config"
        transcript = claude_dir / "projects" / "-work-repo" / f"{session_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        usage = {"input_tokens": 1_000, "cache_read_input_tokens": context_tokens - 1_000}
        transcript.write_text(json.dumps({"type": "assistant", "message": {"usage": usage}}) + "\n")
        self.env["CLAUDE_CONFIG_DIR"] = str(claude_dir)
        self.env["CLAUDE_CODE_SESSION_ID"] = session_id

    def read_group_records(self):
        return json.loads((self.work / "state.json").read_text())["groups"]

    def file_tokens(self, path):
        return next(entry["tokens"] for entry in self.state["files"] if entry["path"] == path)

    def test_group_with_candidates_is_refused_until_candidates_file_exists(self):
        self.mark_in_order("triage", "baseline")

        result = self.mark("group-1", candidates=2, proofs=0)

        self.assertEqual((result.returncode, result.stderr.strip()), (2, (
            "error: mark group-1 counts 2 candidates, but candidates.md does not exist; write the group's "
            "candidates there first, so a later session keeps them")))

    def test_group_without_candidates_needs_no_candidates_file(self):
        self.mark_in_order("triage", "baseline")

        result = self.mark("group-1", candidates=0, proofs=0)

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_groups_of_one_session_record_position_and_growth_from_the_previous_mark(self):
        self.enter_session("session-a", 40_000)
        self.run_review("status")
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage", "baseline")
        (self.work / "candidates.md").write_text("- level 1 wave 3: unit cap\n")
        self.enter_session("session-a", 120_000)
        first = self.mark("group-1", candidates=3, proofs=2)
        self.enter_session("session-a", 170_000)
        second = self.mark("group-2", candidates=1, proofs=1)

        self.assertEqual((first.returncode, second.returncode), (0, 0), first.stderr + second.stderr)
        records = self.read_group_records()
        skill_version = hashlib.sha256((SCRIPT.parent / "SKILL.md").read_bytes()).hexdigest()[:12]
        design_tokens = self.file_tokens("docs/design.md")
        self.assertEqual(records["group-1"], {
            "session": "session-a", "position": 1, "context_before": 50_000, "context_after": 120_000,
            "code_tokens": 0, "work_tokens": design_tokens, "class_tokens": {"prose": design_tokens},
            "criteria_tokens": 0, "candidates": 3, "proofs": 2, "skill_version": skill_version, "host": "cli",
        })
        self.assertEqual({key: records["group-2"][key] for key in ("position", "context_before", "context_after")},
                         {"position": 2, "context_before": 120_000, "context_after": 170_000})

    def test_first_group_of_a_new_session_grows_from_its_first_status(self):
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage", "baseline", "group-1")
        self.enter_session("session-b", 30_000)
        self.run_review("status")
        self.enter_session("session-b", 90_000)

        self.mark_in_order("group-2")

        record = self.read_group_records()["group-2"]
        self.assertEqual({key: record[key] for key in ("session", "position", "context_before", "context_after")},
                         {"session": "session-b", "position": 1, "context_before": 30_000, "context_after": 90_000})

    def test_group_marked_again_keeps_the_record_of_its_first_mark(self):
        self.enter_session("session-a", 50_000)
        self.mark_in_order("triage", "baseline")
        self.enter_session("session-a", 120_000)
        self.mark_in_order("group-1")
        self.enter_session("session-a", 125_000)

        self.mark_in_order("group-1")

        record = self.read_group_records()["group-1"]
        self.assertEqual({key: record[key] for key in ("position", "context_before", "context_after")},
                         {"position": 1, "context_before": 50_000, "context_after": 120_000})

    def test_group_outside_a_session_records_sizes_without_context(self):
        self.mark_in_order("triage", "baseline")

        self.mark_in_order("group-2")

        record = self.read_group_records()["group-2"]
        self.assertEqual({key: record[key] for key in ("session", "position", "context_before", "context_after",
                                                       "work_tokens")},
                         {"session": None, "position": None, "context_before": None, "context_after": None,
                          "work_tokens": self.file_tokens("data/level 1.json")})

    def test_mixed_group_records_code_and_other_work_tokens_by_lens_after_moves(self):
        files = ["docs/design.md", "tools/build.py"]
        design, tool = self.file_tokens("docs/design.md"), self.file_tokens("tools/build.py")
        cases = [("classes as read", [], (tool, design), "source"),
                 ("tool moved to data", [{"glob": "tools/build.py", "class": "data", "reason": "a level script"}],
                  (0, design + tool), "data")]
        for name, moves, (code_tokens, work_tokens), tool_class in cases:
            with self.subTest(name):
                self.work, self.state = self.init_work("--whole")
                self.write_review(groups=[{"name": "Mixed", "files": files,
                                           "judged": judge_by_all(files, BOTH_LENS_AREAS)},
                                          {"name": "Level 1", "files": ["data/level 1.json"],
                                           "judged": judge_by_all(["data/level 1.json"])}],
                                  areas=BOTH_LENS_AREAS, profile=CODE_PROFILE, sessions="manual", excluded={},
                                  classMoves=moves)
                self.mark_in_order("triage", "baseline")

                self.mark_in_order("group-1")

                record = self.read_group_records()["group-1"]
                self.assertEqual({key: record[key] for key in ("code_tokens", "work_tokens", "class_tokens")},
                                 {"code_tokens": code_tokens, "work_tokens": work_tokens,
                                  "class_tokens": {"prose": design, tool_class: tool}})

    def test_field_criteria_size_is_recorded(self):
        self.write(self.repo, LEVEL_DESIGN_PATH, LEVEL_DESIGN_CRITERIA)
        review = json.loads((self.work / "review.json").read_text())
        review["areas"].append("field-level-design")
        review["criteriaFiles"] = {"level design": LEVEL_DESIGN_PATH}
        for group in review["groups"]:
            group["judged"]["field-level-design"] = group["files"]
        (self.work / "review.json").write_text(json.dumps(review))
        self.mark_in_order("triage", "baseline")

        self.mark_in_order("group-1")

        self.assertEqual(self.read_group_records()["group-1"]["criteria_tokens"],
                         -(-len(LEVEL_DESIGN_CRITERIA.encode()) // BYTES_PER_TOKEN))

    def test_group_mark_without_counts_is_refused(self):
        self.mark_in_order("triage", "baseline")

        result = self.run_review("mark", "group-1")

        self.assertEqual((result.returncode, result.stderr), (2, "error: mark group-1 needs --candidates C --proofs "
                                                                 "P: the candidates noted in the group and the proofs "
                                                                 "run for them\n"))


class GroupModelTest(unittest.TestCase):
    """A group's growth: the code model when it has code, else the work model's median for its place in the
    session, and at least the group's reading size."""

    def test_recorded_medians_apply_by_place_in_the_session(self):
        for position, growth in [(1, 60_000), (2, 25_000), (5, 25_000)]:
            with self.subTest(position=position), \
                    mock.patch.dict(WORK_GROUP_GROWTH_TOKENS, {"first": 60_000, "later": 25_000}), \
                    mock.patch.object(sessions, "WORK_MODEL_RUNS", 3):
                self.assertEqual(estimate_group_growth(0, 9_500, position),
                                 (growth, "provisional, from 3 runs"))

    def test_work_group_larger_than_the_median_grows_by_its_reading_size(self):
        cases = [(1, 60_000, 60_000), (1, 60_001, 60_001), (2, 200_000, 200_000)]
        for position, work_tokens, growth in cases:
            with self.subTest(position=position, work_tokens=work_tokens), \
                    mock.patch.dict(WORK_GROUP_GROWTH_TOKENS, {"first": 60_000, "later": 25_000}):
                self.assertEqual(estimate_group_growth(0, work_tokens, position)[0], growth)

    def test_group_with_code_uses_the_code_model_over_all_its_tokens(self):
        with mock.patch.dict(WORK_GROUP_GROWTH_TOKENS, {"first": 60_000, "later": 25_000}):
            result = estimate_group_growth(4_000, 9_500, 2)

        self.assertEqual(result, (estimate_group_context(13_500), "from code reviews"))

    def test_next_group_position_counts_the_groups_marked_in_this_session(self):
        state = {"contexts": [
            {"session": "a", "step": "triage", "context": 1}, {"session": "a", "step": "group-1", "context": 2},
            {"session": "b", "step": "status", "context": 3}, {"session": "b", "step": "group-2", "context": 4},
            {"session": "b", "step": "group-3", "context": 5},
        ]}
        cases = [("a", 2), ("b", 3), ("c", 1), (None, 1)]
        for session, position in cases:
            environment = {"CLAUDE_CODE_SESSION_ID": session} if session else {}
            with self.subTest(session=session), mock.patch.dict(os.environ, environment, clear=True):
                self.assertEqual(get_next_group_position(state), position)


if __name__ == "__main__":
    unittest.main()
