---
name: context-guard
description: Hook plugin that adds a note when the context passes a token threshold, so Claude saves the work state in time.
author: Edvig Smirnov
requires: python3
---

# context-guard

## What it does

After each tool call, a PostToolUse hook reads the context size of the last reply from the session transcript.
From `CONTEXT_GUARD_FIRST_WARNING` tokens on, it adds a note to Claude's context:

> Context guard: context is about 260k tokens. Finish the current edit and save the work state before the context
> grows further. If a check, script, server or other run you started is still going, first ask the user through
> AskUserQuestion, once per run, whether it finishes in this session or stops now; until the answer, do not stop
> it, save or clear the context, and when it is to finish, save after its result.
The note comes once per band of `CONTEXT_GUARD_WARNING_STEP` tokens: with the defaults at 250k, 300k, 350k and so
on. Skills that save state, such as a task tracker, can tell Claude what to do when this note appears.

## How to use

The hook runs on its own once the plugin is installed. Settings are environment variables in the `env` key of
`~/.claude/settings.json` or of a project's `.claude/settings.json`:

| Variable | Default | Meaning |
|---|---|---|
| `CONTEXT_GUARD_FIRST_WARNING` | `250000` | tokens at the first note |
| `CONTEXT_GUARD_WARNING_STEP` | `50000` | tokens between later notes |
