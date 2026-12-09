---
name: hey-lets-work
description: Tracks large or multi-session tasks in .claude/tasks/ with a phased plan, status, log and notes, so work continues across sessions.
author: Edvig Smirnov
requires: python3, git
---

# hey-lets-work

## What it does

Keeps a large task on track across sessions. The task lives in `<repository>/.claude/tasks/<slug>/`: a plan with
goal, scope, decisions and phases, a status file that says where the task stands, a log and notes. The plan's
approach sets the phases: research, design, build and review by default, research and design before every build
phase, before every build step, or your own list. Each research phase names its depth: code only, established
practice from official docs and known implementations, or papers and primary sources. Each phase sets when Claude
runs on and when it stops for your approval. Ideas and remarks that come up during the work go to the
plan's inbox; Claude sorts them in at each step end without breaking off the current step.

The plugin `hey-lets-work-plugin` adds the active task's `STATUS.md` to the context at every session start, clear
and compaction, and the command `/hey-lets-work-fresh-session`.

## How to use

Once per repository, add `.claude/tasks/` to its `.gitignore` or `.git/info/exclude`.

| Command | What it does |
|---|---|
| `/hey-lets-work-start [task text, ticket key or slug]` | asks what the code cannot answer, then writes the plan |
| `/hey-lets-work [text]` | without text: a menu of the actions that fit the task state; with text: runs the action it names or notes it in the inbox |
| `/hey-lets-work-save` | saves where the task stands |
| `/hey-lets-work-fresh-session` | saves when the task files are behind the work, clears the context and continues the task |
| `/hey-lets-work-pickup` | continues the active task in a fresh session, such as after a restart |
| `/hey-lets-work-finish` | checks the done-when list and archives the task |
| `/hey-lets-work list` | lists the tasks of the repository |
| `/hey-lets-work help` | shows all commands, plain phrases and examples |

Plain requests such as "save progress", "where were we" or "add to plan: ..." work too.

## Install notes

`/hey-lets-work-fresh-session` is a mod command and needs a Claude Code version with mods; without them, or when
managed settings block skills-directory plugins, use `/hey-lets-work-save`, `/clear` and `/hey-lets-work-pickup`.
