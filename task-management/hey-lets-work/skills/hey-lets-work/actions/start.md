# Start a task

The arguments after `start` are the task: a text, a ticket key or a slug. Without them, ask for the task.

1. When the arguments hold a Jira key and the Atlassian tools are connected, read the issue, its comments and linked issues. Otherwise use the text the user gave.
2. Read the code the task touches: grep (and ast-grep when installed) for the existing code each change attaches to. Verify every load-bearing fact.
3. Reply with four bullets: goal, scope, out of scope, done-condition. Then ask, through AskUserQuestion, only what the request and the code leave open (§ Decide by of `SKILL.md`). Ask for autonomy per phase kind and the commit and push policy unless the request already states them, naming the defaults: autonomy `halt-per-phase`, `Commit: on request`, `Push: no`, `Sync: at step end`. If the user answers without choosing, use the defaults and say so.
4. After the answers, create the folder from the templates and fill `PLAN.md`: a kind on every phase, a research phase before every build phase that adds a feature or reworks a system, one phase per ticket when the task covers several tickets, and a review phase last. Name the slug after the branch the work will live on; if that branch does not exist yet, write the slug into `.claude/tasks/ACTIVE`. When `ACTIVE` already names an existing open task, keep it and tell the user how to switch: "say: switch to `<slug>`".
5. Write `STATUS.md` with phase 1 as the next step and one `LOG.md` line. Make no code edits during start, then tell the user to run `/hey-lets-work-fresh-session`.
