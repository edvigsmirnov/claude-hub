---
name: hey-improve
description: Measures how Claude Code sessions on this machine went from their transcripts and proposes fixes to rules, hooks and skills; reviews the installed setup against its use.
author: Edvig Smirnov
requires: python3
---

# hey-improve

## What it does

The workflow review reads the Claude Code transcripts of this machine over a window of days. It finds where
sessions lose context, time or the user's patience: large context, rereads, refused calls, tool errors and
repeated corrections. Each finding comes with numbers, evidence from the sessions, a fix draft and the metric the
next run checks.

The setup review lists the settings, permissions, MCP servers, plugins, skills, hooks and instruction files of the
machine and its projects, and counts how often each was used. It flags what is unused, redundant, harmful or
broken, and gives each flagged item a verdict: keep, disable, remove, fix or merge.

Transcript data, reports and baselines stay in `~/.claude/hey-improve/`. Nothing is sent anywhere.

## How to use

| Command | What it does |
|---|---|
| `/hey-improve-my-workflow [days] [project]` | reviews the sessions of the last days (default 14), optionally only projects whose folder name contains the text |
| `/hey-improve-my-setup [days] [claude dir]` | reviews the setup against its use in the last days (default 30); the running Claude folder unless one is given |

What you get:

- In chat, the five most important problems: what goes wrong and how often, a possible solution and what else to
  try.
- The full report with numbers, evidence and exact changes in `~/.claude/hey-improve/reports/`.
- After the setup report, ask to apply the verdicts you choose; setup files are backed up first and never changed
  without that request.
- Run a command again later, with the same project filter, to see what changed.

The reports point to the built-in commands that cover the rest, such as `/insights`, `/context` and `/doctor`.
