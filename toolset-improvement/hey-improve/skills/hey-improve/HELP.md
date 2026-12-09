hey-improve: measure how sessions and the setup are used, and propose fixes.

## Commands
```
/hey-improve-my-workflow [days] [project]  Measure recent sessions and
                                           propose fixes to the setup.
/hey-improve-my-setup [days] [claude dir]  Review plugins, skills, hooks
                                           and settings: keep, fix or
                                           remove.
/hey-improve help                          Show this page.
```

## Words
- days: how many days back to read; 14 for sessions, 30 for the setup.
- project: only projects whose folder name contains this text.
- claude dir: the Claude Code settings folder to review; unless given,
  $CLAUDE_CONFIG_DIR when set, else ~/.claude.

## Examples
```
/hey-improve-my-workflow 7
/hey-improve-my-workflow 30 my-app
/hey-improve-my-setup
```

## More
The chat shows the five main problems; the full report goes to
~/.claude/hey-improve/reports/. Run a command again later, with the
same project, to see what changed.
