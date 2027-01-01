import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from script_case import ScriptCase
from test_workflow_facts import make_assistant, make_attachment, make_prompt, make_result

PLAN = """# Task

## Phases

1. [x] research — reading
   - 1.1 [x] read the code — Claude ~12 min — check: notes written, run ~1 min
2. [ ] build — the change
   - 2.1 [ ] write the code — check: tests pass, about 30 min
"""


def at(clock):
    return f"2026-12-02T{clock}.000Z"


def with_cwd(record, cwd):
    record["cwd"] = str(cwd)
    return record


def make_text(text, time):
    return {"type": "assistant", "timestamp": time,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def append_command(step, log_path=".claude/tasks/t1/LOG.md"):
    return {"command": f"printf '%s\\n' \"2026-12-02 | {step} | work | done | -\" >> {log_path}"}


class EstimateFactsTest(ScriptCase):
    script = "estimate_facts.py"

    def setUp(self):
        super().setUp()
        self.repository = self.home / "repository"
        self.task = self.repository / ".claude" / "tasks" / "t1"
        self.task.mkdir(parents=True)
        (self.task / "PLAN.md").write_text(PLAN, encoding="utf-8")
        self.output = self.home / "estimates.md"

    def write_sessions(self):
        cwd = self.repository
        self.write_transcript([with_cwd(record, cwd) for record in [
            make_prompt("start step 1.1", time=at("10:00:00")),
            make_assistant([("b1", "Bash", append_command("1.1"))], time=at("10:04:00")),
            make_result("b1", "", time=at("10:04:10")),
            make_text("- **1.1 Read the code** (about 30 min)\n- **2.1 Write the code** (about 24 min)",
                      time=at("10:04:20")),
            make_prompt("go on", time=at("10:30:00")),
            make_assistant([("e1", "Edit", {
                "file_path": str(self.task / "LOG.md"),
                "old_string": "2026-12-02 | 1.1 | work | done | -",
                "new_string": "2026-12-02 | 1.1 | work | done | -\n2026-12-02 | 2 | planning gate | awaiting | -",
            })], time=at("10:36:00")),
            make_result("e1", "ok", time=at("10:36:05")),
        ]], session="10000000-0000")
        self.write_transcript([with_cwd(record, cwd) for record in [
            make_prompt("start step 2.1", time=at("11:00:00")),
            make_attachment({"type": "deferred_tools_record"}, time=at("11:03:00")),
            make_assistant([("b2", "Bash", append_command("2.1"))], time=at("11:06:00")),
            make_result("b2", "", time=at("11:06:10")),
            make_assistant([("b3", "Bash", append_command("1.1", ".claude/tasks/gone/LOG.md"))], time=at("11:07:00")),
            make_result("b3", "", time=at("11:07:10")),
        ]], session="20000000-0000")

    def read_section(self, heading):
        lines = self.output.read_text(encoding="utf-8").splitlines()
        start = lines.index(heading)
        end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith("## ")), len(lines))
        return [line for line in lines[start + 1:end] if line]

    def test_step_times_are_grouped_by_phase_kind(self):
        self.write_sessions()

        self.run_script("--output", str(self.output))

        self.assertEqual(self.read_section("## Per hey-lets-work step, by phase kind"), [
            "| Kind | Steps | Median | 80% of steps under | Longest |",
            "|---|---|---|---|---|",
            "| research | 1 | 4 min | 4 min | 4 min |",
            "| build | 1 | 6 min | 6 min | 6 min |",
            "| phase lines | 1 | 6 min | 6 min | 6 min |",
            "`phase lines`: planning gates, approvals and phase closes logged without a step id.",
        ])

    def test_session_times_leave_out_waits_for_the_user(self):
        self.write_sessions()

        self.run_script("--output", str(self.output))

        # Session 1: 10:00-10:04:20 and 10:30-10:36:05 of work, 10.4 min; session 2: 11:00-11:07:10, 7.2 min.
        self.assertEqual(self.read_section("## Per session"), ["2 sessions: median 9 min, 80% under 10 min."])

    def test_estimates_from_plan_and_reply_are_compared_with_measured_time(self):
        self.write_sessions()

        self.run_script("--output", str(self.output))

        self.assertEqual(self.read_section("## Plan estimates against measured time"), [
            "Last 2 steps: the estimate was 3.5 times the measured time (median). All 2 steps: 3.5 times. Divide a new "
            "estimate that is not taken from the tables above by the first number.",
            "The latest steps. Source: `Claude` the plan's current format, `about` its older one, `reply` the planning "
            "gate reply.",
            "| Task | Step | Estimate | Source | Measured |",
            "|---|---|---|---|---|",
            "| t1 | 1.1 | 12 min | Claude | 4 min |",
            "| t1 | 2.1 | 24 min | reply | 6 min |",
        ])

    def test_the_recent_ratio_is_that_of_the_last_30_steps(self):
        plan = ["1. [ ] build — the change", *(f"   - 1.{step} [x] part — Claude ~12 min" for step in range(1, 71))]
        (self.task / "PLAN.md").write_text("\n".join(plan), encoding="utf-8")
        records = []
        # The first 40 steps take 1 minute each, the last 30 take 4.
        minute = 0
        for step in range(1, 71):
            records.append(make_prompt("go on", time=at(f"{10 + minute // 60}:{minute % 60:02}:00")))
            minute += 1 if step <= 40 else 4
            time = at(f"{10 + minute // 60}:{minute % 60:02}:00")
            records.append(make_assistant([(f"b{step}", "Bash", append_command(f"1.{step}"))], time=time))
        self.write_transcript([with_cwd(record, self.repository) for record in records])

        self.run_script("--output", str(self.output))

        self.assertEqual(self.read_section("## Plan estimates against measured time")[0],
                         "Last 30 steps: the estimate was 3.0 times the measured time (median). All 70 steps: 12.0 "
                         "times. Divide a new estimate that is not taken from the tables above by the first number.")

    def close_step_from(self, cwd, log_folder):
        """Writes a session in cwd that closes step 1.1 after 5 minutes of work, with its line in log_folder."""
        line = "2026-12-02 | 1.1 | 5 min | read the code | notes written | uncommitted"
        log_folder.mkdir(parents=True, exist_ok=True)
        (log_folder / "LOG.md").write_text(f"# Log\n\n{line}\n", encoding="utf-8")
        self.write_transcript([with_cwd(record, cwd) for record in [
            make_prompt("start step 1.1", time=at("10:00:00")),
            make_assistant([("b1", "Bash", {"command": "python3 taskview.py step close 1.1"})], time=at("10:04:50")),
            make_result("b1", f"closed step 1.1, logged: {line}\nPosition: phase 1", time=at("10:05:00")),
        ]])

    def test_a_step_closed_through_taskview_is_measured(self):
        worktree = self.home / "worktree"
        worktree.mkdir()
        (worktree / ".git").write_text(f"gitdir: {self.repository}/.git/worktrees/worktree\n", encoding="utf-8")
        for name, cwd in (("repository", self.repository), ("folder inside it", self.task), ("worktree", worktree)):
            with self.subTest(name):
                self.close_step_from(cwd, self.task)

                self.run_script("--output", str(self.output))

                self.assertIn("| t1 | 1.1 | 12 min | Claude | 5 min |",
                              self.read_section("## Plan estimates against measured time"))

    def test_a_step_closed_in_a_finished_task_is_measured(self):
        done = self.task.parent / "_done" / "t1"
        done.parent.mkdir()
        self.task.rename(done)
        self.close_step_from(self.repository, done)

        self.run_script("--output", str(self.output))

        self.assertIn("| t1 | 1.1 | 12 min | Claude | 5 min |",
                      self.read_section("## Plan estimates against measured time"))

    def test_a_closed_step_that_no_log_holds_is_left_out(self):
        self.close_step_from(self.repository, self.task)
        (self.task / "LOG.md").write_text("# Log\n", encoding="utf-8")

        self.run_script("--output", str(self.output))

        self.assertEqual(self.read_section("## Plan estimates against measured time"),
                         ["No step with a plan estimate yet."])

    def test_wait_for_answer_to_question_is_not_counted(self):
        self.write_transcript([with_cwd(record, self.repository) for record in [
            make_prompt("start", time=at("10:00:00")),
            make_assistant([("q1", "AskUserQuestion", {"questions": []})], time=at("10:01:00")),
            make_result("q1", "answer", time=at("10:20:00")),
            make_assistant([("b1", "Bash", append_command("1.1"))], time=at("10:21:00")),
        ]])

        self.run_script("--output", str(self.output))

        self.assertIn("| research | 1 | 2 min | 2 min | 2 min |", self.read_section("## Per hey-lets-work step, by phase kind"))

    def test_without_transcripts_sections_say_no_data(self):
        self.run_script("--output", str(self.output))

        self.assertEqual(self.read_section("## Per session"), ["No sessions with Claude work in the window."])
        self.assertEqual(self.read_section("## Plan estimates against measured time"), ["No step with a plan estimate yet."])


if __name__ == "__main__":
    unittest.main()
