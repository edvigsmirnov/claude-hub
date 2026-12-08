# List tasks

Run `taskview.py list` (path in the helper line of `SKILL.md`) and show its output: `.claude/tasks/*/` with each `STATUS.md` phase line and updated time. It flags a task whose phases are all ticked but which is not finished, a `STATUS.md` older than 5 days, an `ACTIVE` that is empty or names a missing folder, a `PLAN.md` over 30 KB, and a `NOTES.md` or `notes/` file over 60 KB.
