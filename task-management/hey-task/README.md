---
name: hey-task
description: Tracks large or multi-session tasks in .claude/tasks/ with a phased plan, status, log and notes, so work continues across sessions.
author: Edvig Smirnov
requires: python3, git
---

# hey-task

## What it does

Keeps the state of a task in `<repository>/.claude/tasks/<slug>/`: `PLAN.md` (goal, scope, done-when, decisions,
phases with steps and checks), `STATUS.md` (where the task stands), `LOG.md` (one line per step) and notes files.
Phases have a kind (research, design, build, review) and an autonomy level, so Claude knows when to run on and when
to stop for approval. `taskview.py` prints only the parts a step needs, so a new session starts without reading
whole files.

Add `.claude/tasks/` to the repository's `.gitignore` or `.git/info/exclude`.

The plugin `hey-task-plugin` adds the active task's `STATUS.md` to the context at every session start, clear and
compaction, and the command `/hey-task-new-session`.

## How to use

| Command | What it does |
|---|---|
| `/hey-task-start [task text, ticket key or slug]` | asks what the code cannot answer, then writes the plan |
| `/hey-task [text]` | without text: a menu of the actions that fit the task state; with text: runs the action it names or notes it in the inbox |
| `/hey-task-save` | saves where the task stands |
| `/hey-task-new-session` | saves when the task files are behind the work, clears the context and continues the task |
| `/hey-task-finish` | checks the done-when list and archives the task |
| `/hey-task-list` | lists the tasks of the repository |
| `/hey-task-help` | shows all commands, plain phrases and examples |

Plain requests such as "save progress", "where were we" or "add to plan: ..." work too. Full reference:
`/hey-task-help`.

## Install notes

`hey-task-plugin` calls `../hey-task/taskview.py`, so it is installed beside the `hey-task` skill folder.
`/hey-task-new-session` is a mod command and needs a Claude Code version with mods; without them, or when managed
settings block skills-directory plugins, use `/hey-task-save`, `/clear` and `/hey-task`.
