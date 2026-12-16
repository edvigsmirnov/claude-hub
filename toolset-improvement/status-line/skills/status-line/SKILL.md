---
name: status-line
description: Status line with branch, model, context and quotas.
when_to_use: Use for /status-line, "turn on the status line", "turn off the status line", "status line without bars", "hide the weekly quota in the status line", "status line timezone", "what does the status line show". Sets up and adjusts the status line script in this skill's folder.
argument-hint: "[on | off | set variable value | help]"
---

# Status line

`statusline.sh` in this skill's folder is a Claude Code status line. It shows the git branch, the model and effort,
the context against the auto-compact window, the 5-hour and weekly quotas and the session time, and fits the line to
the terminal width.

All changes go to `<claude dir>/settings.json`, where `<claude dir>` is `$CLAUDE_CONFIG_DIR` when set, else
`~/.claude`. Edit it through the `update-config` skill, then check it with `python3 -m json.tool <file>`. Claude Code
applies a changed `statusLine` without a restart; changed `env` values apply in new sessions.

## Actions

The first word of the arguments picks the action; with none, explain what the status line shows and the actions.

- `on`: set `statusLine` to
  `{"type": "command", "command": "bash <absolute path of this skill's folder>/statusline.sh", "refreshInterval": 60}`.
  When a different `statusLine` is already set, show it and ask before replacing it.
- `off`: remove the `statusLine` key.
- `set <variable> <value>`: set one of the variables below in the `env` key. `set <variable>` without a value
  removes it, which restores the default.
- `help`: output `HELP.md` from this skill's folder verbatim, nothing else.

## Variables

| Variable | Default | Meaning |
|---|---|---|
| `STATUSLINE_BARS` | `1` | `0` shows percentages without bars |
| `STATUSLINE_SHOW_WEEKLY` | `1` | `0` hides the weekly quota |
| `STATUSLINE_TIMEZONE` | system | time zone of the weekly reset time, such as `Europe/Berlin` |
| `STATUSLINE_RESERVE` | `0` | columns kept free at the right, for notifications beside the line |
| `NO_COLOR` | unset | any value turns colours off |

## Reading the line

Explain a part from this list when asked:

- `🌿 <branch>★`: the branch of the working folder; `★` means uncommitted or untracked files; `@<sha>` is a
  detached HEAD.
- `<model> / <effort>`: the session's model and effort level.
- `Context: <used> / <window> <bar> <percent>`: tokens in the context against the window at which Claude Code
  compacts. The window comes from `CLAUDE_CODE_AUTO_COMPACT_WINDOW`, `autoCompactWindow` settings or the model's
  default; `~` marks an estimate when none of them matches Claude Code's own percentage, as after
  `--autocompact`.
- `5h:` and `Week:`: the share of the 5-hour and weekly subscription quotas used, with the time until or the moment
  of the next reset. Shown only to Pro, Max and Ultra subscribers.
- `Session:`: how long the session has been open; it starts at 0 after `/clear`.
- Colours: green below 60%, yellow from 60%, red from 90%.
- Narrow terminals: the labels shorten to `CTX` and `WK`, then the branch, session time, bars and weekly quota give
  way in that order.
