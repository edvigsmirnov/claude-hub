# Finish a task

1. Confirm every done-when check in `PLAN.md`, with the commands that prove it. Every phase and step must be `[x]`, or `[-]` with a date and the user's reason; otherwise list the open items and stop. An open review phase the user skips is marked `[-]` with the user's reason.
2. Move durable knowledge (architecture, pitfalls, conventions) from `NOTES.md` and `notes/` into the repository's `CLAUDE.md` or `.claude/docs/`, and tools from the task folder into the repository. Grep the repository outside `.claude/tasks/` for paths into the task folder: none may remain.
3. Delete large scratch (captures, screenshots, logs) unless the user keeps it.
4. Move the folder to `.claude/tasks/_done/<slug>/` and delete `ACTIVE` if it names this task. Never move a task out of `_done/`.
