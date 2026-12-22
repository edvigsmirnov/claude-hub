# Menu

`/hey-lets-work` without text: run `taskview.py state` and ask one AskUserQuestion with the options of its state, recommended first:

| State | Options |
|---|---|
| `none` | Start a task, List tasks, Help |
| `halted` | Continue, Save, Review the work, Finish |
| `awaiting-approval` | Approve and continue; changes come through the free-text answer. Before the question, show what waits for approval when this session has not shown it (§ Approval of `SKILL.md`) |
| `all-done` | Review (while the review phase is open), Finish, Continue |
| `mid-step` | Save, Continue |

When `taskview.py list --pick` prints a task other than this session's own, add "Switch task" after the first option; it runs `actions/switch.md` without a slug.

Continue goes on in this session: § Continue of `SKILL.md` when the menu is the session's first task action, else the next step directly. Review the work runs the open review phase, or `/hey-review-my-work` when none is open. `stale: yes` puts Save first.

`/hey-lets-work <text>`: a text that names an action runs it; a note or plan remark goes to the inbox; otherwise the menu shows with the closest option first.
