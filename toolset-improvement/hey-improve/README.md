---
name: hey-improve
description: Measures how Claude Code sessions on this machine went from their transcripts and proposes fixes to rules, hooks and skills.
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

The scripts use the python3 standard library only. Transcript data, reports and baselines stay in
`~/.claude/hey-improve/`; nothing is sent anywhere and no setup file is changed.

## How to use

| Command | What it does |
|---|---|
| `/hey-improve-my-workflow [days] [project]` | measures the sessions of the last days (default 14), optionally of the project folders whose name contains the text, and writes a report |

The chat answer is a plain summary of the five costliest problems, written for readers who are not engineers: per
problem one line each for `Problem`, `Possible solution` and `Other solutions`, with how often it happened,
current and proposed limits and the target for the next run. Each run writes the same
summary followed by the technical details (numbers, evidence, exact fix text) to
`~/.claude/hey-improve/reports/<date>-workflow.md`, with a baseline beside it; the next run with the same project
filter shows what changed since. The report links the built-in tools that cover the rest:
`/insights`, `/usage`, `/context` and the skill `fewer-permission-prompts`.

## Install notes

The entry skill `hey-improve-my-workflow` invokes the main skill `hey-improve`, so both are installed.
