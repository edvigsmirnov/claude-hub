---
name: context-guard
description: Hook plugin that adds a note when the context passes a token threshold, so Claude saves the work state in time.
author: Edvig Smirnov
requires: python3
---

# context-guard

## What it does

After each tool call, a PostToolUse hook reads the context size of the last reply from the session transcript.
From `CONTEXT_GUARD_FIRST_WARNING` tokens on, it adds a note to Claude's context. The first note asks Claude to
finish the change in hand:

> Context guard: context is about 360k tokens. Finish the change you are making in all files it belongs to and run
> its check; start nothing after it. Then save the work state and stop. If a check, script, server or other run you
> started is still going: when the next session of this work starts by itself, ask nothing, since nobody may be there
> to answer; let a run finish whose result the work needs and save after it, keep open what the user asked to keep or
> the next step uses, and stop the rest. Otherwise first ask the user through AskUserQuestion, once per run, whether
> it finishes in this session or stops now; until the answer, do not stop it, save or clear the context, and when it
> is to finish, save after its result.

The next session starts by itself when a skill that saves the work has automatic sessions switched on.

A note comes again once per band of `CONTEXT_GUARD_WARNING_STEP` tokens, with the defaults at 400k, 450k and so on.
These later notes ask Claude to save now: "Save the work state now: finish only the current edit, then save and
stop." Skills that save state, such as a task tracker, can tell Claude what to do when a note appears.

## How to use

The hook runs on its own once the plugin is installed. Settings are environment variables in the `env` key of
`~/.claude/settings.json` or of a project's `.claude/settings.json`:

| Variable | Default | Meaning |
|---|---|---|
| `CONTEXT_GUARD_FIRST_WARNING` | `350000` | tokens at the first note |
| `CONTEXT_GUARD_WARNING_STEP` | `50000` | tokens between later notes |

## Install notes

Claude Code compacts a conversation that has been idle for about an hour once it holds 200k tokens or more. To
keep idle sessions under the first note uncompacted, set `CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS` in the same `env`
key to the value of `CONTEXT_GUARD_FIRST_WARNING` (`350000` with the default). See
<https://code.claude.com/docs/en/settings-reference#idlecompaction>.
