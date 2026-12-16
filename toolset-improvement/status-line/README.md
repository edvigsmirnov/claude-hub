---
name: status-line
description: Status line that shows the branch, model and effort, context, subscription quotas and session time, fitted to the terminal width.
author: Edvig Smirnov
requires: bash, jq, git
---

# status-line

## What it does

Claude Code runs `statusline.sh` below the prompt and shows its line:

```
🌿 main★ │ Opus 5.5 / high │ Context: 124k / 500k ▓▓░░░░ 25% │ 5h: ▓▓░░░░ 35% ↻ 2h 15m │ Week: ▓▓▓▓░░ 66% ↻ Sun 03:00 AM │ Session: 1h 4m
```

- Branch of the working folder, with `★` for uncommitted or untracked files.
- Model and effort level.
- Context tokens against the window at which Claude Code compacts the conversation, so a full bar means compaction
  is near.
- The 5-hour and weekly subscription quotas with their reset times (Pro, Max and Ultra subscriptions).
- How long the session has been open.

Bars and percentages are green below 60%, yellow from 60% and red from 90%. The line fits the terminal width: on a
narrow terminal the labels shorten to `CTX` and `WK`, then the branch, session time, bars and weekly quota give way
in that order. It reads only the data Claude Code passes in and the local git state; it makes no network calls.

The script started from [claude-code-statusline](https://github.com/ohugonnot/claude-code-statusline) by Odilon
Hugonnot (MIT License); its license notice is in the script header.

## How to use

| Command | What it does |
|---|---|
| `/status-line` | Status line with branch, model, context and quotas. |
| `/status-line on` | Show the status line. |
| `/status-line off` | Remove the status line. |
| `/status-line set <var> <value>` | Change a setting; no value resets it. |
| `/status-line help` | Show the help page. |

Settings are environment variables in the `env` key of `~/.claude/settings.json`:

| Variable | Default | Meaning |
|---|---|---|
| `STATUSLINE_BARS` | `1` | `0` shows percentages without bars |
| `STATUSLINE_SHOW_WEEKLY` | `1` | `0` hides the weekly quota |
| `STATUSLINE_TIMEZONE` | system | time zone of the weekly reset time, such as `Europe/Berlin` |
| `STATUSLINE_RESERVE` | `0` | columns kept free at the right, for notifications beside the line |
| `NO_COLOR` | unset | any value turns colours off |

## Install notes

After installing, run `/status-line on` once. It replaces an existing `statusLine` setting only after asking.
