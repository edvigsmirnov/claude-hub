# List tasks

Run `taskview.py list` (path in the helper line of `SKILL.md`) and show its output: every task folder of the repository's store, one line each with `(active)` when `ACTIVE` names it, its holder (`held by pid <pid>`, `this session`, `idle: pid <pid> since <time>` or `free`), the worktree it is worked in, the `STATUS.md` updated time and phase line. The list is the same from every worktree of the repository.

It flags a task whose phases are all ticked but which is not finished, a `STATUS.md` older than 5 days, an `ACTIVE` that is empty or names a missing folder, a `PLAN.md` over 30 KB, and a `NOTES.md` or `notes/` file over 60 KB. A task folder left in a linked worktree's own `.claude/tasks/` gets a `! move: mv <from> <to>` line: show it and run it only when the user asks.
