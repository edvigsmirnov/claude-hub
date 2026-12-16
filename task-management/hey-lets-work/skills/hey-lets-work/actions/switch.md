# Switch task

Pins this session to another task of the repository. The pin holds through `/clear` and compaction, and other
sessions in the same folder keep their own tasks.

1. Without a slug, run `taskview.py list --pick`. With `no open tasks`, say so and offer `/hey-lets-work-start`.
   Otherwise ask one AskUserQuestion with one option per printed line (label: the slug; description: its phase and
   holder), the most recently saved first, and "Other" for a typed slug.
2. Run `taskview.py switch <slug>`. When it exits with `No task <slug>`, show `taskview.py list` and go back to step 1.
3. When the output has a `Held by:` line, another session is running a turn on the task now. Ask through AskUserQuestion:
   "Work on it here too" (recommended only when the user named this task) or "Pick another task" (back to step 1).
   Only the user knows whether the other session is still in use.
4. Run § Continue of `SKILL.md` without a slug: the pin now resolves the task. The hook renames the tab title to the
   slug at the next prompt, and § Continue renames a desktop app session, unless the user named the session.
