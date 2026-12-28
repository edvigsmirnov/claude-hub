hey-lets-work files: what a task keeps in .claude/tasks/[task name]/.

The folder is git-ignored. Every worktree of the repository uses the
one in the main checkout. `taskview.py` next to the skill prints what
a step needs, so a session does not read whole files. Tools that
outlive the task go to `tools/` or `.claude/tools/` of the repository.
A project can override rules in `.claude/workflow.md`.

## Files
- PLAN.md, about 30 KB: goal, scope, done-when, verify, decide-by,
  decisions, phases and steps, inbox.
- STATUS.md, 40 lines, overwritten: branch and sha, worktree, phase
  and step, State (halted, awaiting-approval, mid-step), what got done,
  the next step, questions still unanswered.
- LOG.md, 160 characters a line, with Claude's working minutes:
  date | phase.step | [minutes] min | what | result | commit
- NOTES.md, 60 KB, read by section: task-wide findings, measurements
  with their commands, rejected options.
- notes/4.13.md, notes/4.md, 60 KB each: one file per step or phase:
  findings, research with sources, step decisions, closed plan text.
- notes/for-user.md: what waits for you in automatic sessions.
- ACTIVE: the task name when the branch does not name the task.
- .pins/, one file per Claude Code that took a task: the task it works
  on, so /clear and other sessions in the folder never change it, and
  whether it runs a turn; a session waiting for a prompt holds nothing.

## Words
- task name: the short name of the task folder, usually the branch
  name with / replaced by -.
