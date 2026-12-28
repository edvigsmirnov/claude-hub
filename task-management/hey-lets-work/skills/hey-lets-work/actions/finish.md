# Finish a task

1. Confirm every done-when check in `PLAN.md`, with the commands that prove it. Every phase and step must be `[x]`, or `[-]` with a date and the user's reason; otherwise list the open items and stop. An open review phase the user skips is marked `[-]` with the user's reason. Items left in `notes/for-user.md` are shown first (§ For the user of `SKILL.md`), since nobody reads the list in an archived task.
2. Change no file that git tracks: the steps already wrote what outlives the task (`SKILL.md` § Step end), and an edit here would need a commit after the work is reviewed and committed. Check `NOTES.md` and `notes/` for a lasting fact or tool that the repository lacks, and grep the repository outside `.claude/tasks/` for paths into the task folder. Name each hit in the report, with the file it belongs in, and edit only when the user asks.
3. Delete large scratch (captures, screenshots, logs) unless the user keeps it.
4. Move the folder to `.claude/tasks/_done/<slug>/` and delete `ACTIVE` if it names this task. Never move a task out of `_done/`.
