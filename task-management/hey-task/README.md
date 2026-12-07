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

## How to use

| Command | What it does |
|---|---|
| `/hey-task-start [task text, ticket key or slug]` | asks what the code cannot answer, then writes the plan |
| `/hey-task` | continues the active task with its next step |
| `/hey-task-save` | saves where the task stands |
| `/hey-task-finish` | checks the done-when list and archives the task |
| `/hey-task-list` | lists the tasks of the repository |
| `/hey-task-help` | shows all commands, plain phrases and examples |

Plain requests such as "save progress", "where were we" or "add to plan: ..." work too. Full reference:
`/hey-task-help`.
