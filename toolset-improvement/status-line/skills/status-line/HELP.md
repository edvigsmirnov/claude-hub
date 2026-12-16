status-line: status line with branch, model, context and quotas.

## Commands
```
/status-line on                 Show the status line.
/status-line off                Remove the status line.
/status-line set <var> <value>  Change a setting; no value resets it.
/status-line help               Show this page.
/status-line                    Explain what the line shows.
```

## Words
- var: a setting below.

## Examples
```
/status-line on
/status-line set STATUSLINE_BARS 0
/status-line set STATUSLINE_TIMEZONE Europe/Berlin
```

## Settings
- STATUSLINE_BARS: 0 shows percentages without bars. Default 1.
- STATUSLINE_SHOW_WEEKLY: 0 hides the weekly quota. Default 1.
- STATUSLINE_TIMEZONE: time zone of the weekly reset. Default: system.
- STATUSLINE_RESERVE: columns kept free at the right. Default 0.
- NO_COLOR: any value turns colours off.
