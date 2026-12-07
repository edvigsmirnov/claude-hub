# Menu

`/hey-task` without text: run `taskview.py state` and ask one AskUserQuestion with the options of its state, recommended first:

| State | Options |
|---|---|
| `none` | Start a task, List tasks, Help |
| `halted` | Continue, Save, Review the work, Finish |
| `awaiting-approval` | Approve and continue; changes come through the free-text answer |
| `all-done` | Review (while the review phase is open), Finish, Continue |
| `mid-step` | Save, Continue |

Continue runs § Continue of `SKILL.md` here when the menu is the session's first task action. Later in a session the option reads "Continue in a new session", and choosing it tells the user to type `/hey-task-new-session`. Review the work runs the open review phase, or `/hey-review-my-code` when none is open. Finish with the review phase open marks it `[-]` with the user's reason first. `stale: yes` puts Save first.

`/hey-task <text>`: a text that names an action runs it; a note or plan remark goes to the inbox; otherwise the menu shows with the closest option first.
