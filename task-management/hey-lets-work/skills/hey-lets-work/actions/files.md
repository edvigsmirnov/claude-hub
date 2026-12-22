# Pins, slugs, index tasks and splitting notes

Read this when a task is named or found under an unexpected name, when a pin or holder needs explaining, when a project
gets an index task, and before a notes file is split.

## Pins

Beside the task folders, `.claude/tasks/.pins/<pid>.json` pins a running Claude Code process to its task: the task,
the checkout it works in, the tab title the hook set and whether the session runs a turn. A session is pinned when it
takes a task (`switch`, `start`, and `resume` in § Continue of `SKILL.md`), never by starting in a folder. The prompt
hook marks the pin busy and the Stop hook idle; a busy pin whose turn start and transcript have not changed for 15
minutes counts as idle. Only another session's busy pin holds the task (`Held by:`); a session that waits for a prompt
holds nothing, which matters in the desktop app, where every chat keeps its process running. A pin whose process has
ended is deleted by the next read. Never edit pins by hand. The session names the hooks and the desktop rule set are
also recorded per session id in `~/.cache/hey-lets-work/titles/` for 30 days, so a session that takes a task of
another repository, or continues in a new process, still replaces the old task's name.

## Slug

The git branch with `/` replaced by `-` when the task has its own branch. Otherwise (outside git, or several tasks on one long-lived branch such as `dev` or `main`) a short name, and `.claude/tasks/ACTIVE` holds it. A session's task is the first match of: the slug argument (`switch`, `continue <slug>`, `--task`), the session's pin, the folder named after the branch of the checkout, then `ACTIVE`. The pin keeps a session on its task when another session in the folder changes `ACTIVE` or the branch; `ACTIVE` stays the default for sessions without a pin, and `switch` never writes it.

## Long projects

A project without an end (a game, a port) keeps one index task whose `PLAN.md` lists each phase in one line; its title ends with `(index)`. A phase that needs more than one session becomes its own task through `/hey-lets-work-start`, and finishes on its own; its `Ticket:` line names the index task and phase, for example `none (index phase 7)`.

## Helper

- `hook session-start | prompt | stop`: the plugin's hooks (`stop` serves Stop and StopFailure); they read the hook input on stdin.
- `split <map.json> [--source <file>] [--write]`: moves line ranges of `NOTES.md` (or the source) into `notes/<id>.md` files, losing no line; the original stays in `scratch/`.
