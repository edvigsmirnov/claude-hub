---
name: hey-improve
description: Measures how Claude Code sessions on this machine went from their transcripts and proposes fixes to rules, hooks and skills; reviews the installed setup against its use.
author: Edvig Smirnov
requires: python3
---

# hey-improve

## What it does

Reads the Claude Code transcripts of this machine (`~/.claude/projects/`) over a window of days and finds where
sessions lose context, time or the user's patience: first-turn and peak context, large tool results and rereads,
refused calls, shell edits instead of the file tools, tool errors, hook text on every prompt, repeated
corrections, prompts and command sequences, and replies that end in a decision section. Each finding comes with
numbers, evidence from the sessions, a fix draft and the metric the next run checks.

The setup review lists every settings layer, permission rule, MCP server, plugin, skill, command, agent, hook and
instruction file of the machine and its projects, counts how often each was used in the window, and flags what is
unused, redundant, harmful or broken, plus size and test gaps in the user's own skills. Each flagged item gets a
verdict: keep, disable, remove, fix or merge.

The scripts use the python3 standard library only. Transcript data, reports and baselines stay in
`~/.claude/hey-improve/`; nothing is sent anywhere, and no setup file is changed unless the user asks after the
setup report, with a backup first.

## How to use

| Command | What it does |
|---|---|
| `/hey-improve-my-workflow [days] [project]` | measures the sessions of the last days (default 14), optionally of the project folders whose name contains the text, and writes a report |
| `/hey-improve-my-setup [days] [claude dir]` | reviews the setup against its use in the last days (default 30) and writes a report with a verdict per flagged item; ask afterwards to apply chosen verdicts. A claude dir other than the running one is reviewed when given |

In chat you get a short summary of the five most important problems: for each, what goes wrong and how often, a
possible solution and what else to try. The full report, with numbers, evidence and the exact changes, is saved
to `~/.claude/hey-improve/reports/<date>-workflow.md` or `<date>-setup.md`. Run the workflow command again later
with the same project filter to see what changed; run the setup command again to see what is left. The reports
point to the built-in commands that cover the rest: `/insights`, `/usage`, `/context`, `/doctor`, `/plugin`,
`/mcp`, `/hooks` and the skill `fewer-permission-prompts`.

## Install notes

The entry skills `hey-improve-my-workflow` and `hey-improve-my-setup` invoke the main skill `hey-improve`, so all
three are installed.
