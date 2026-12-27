hey-lets-work helper: taskview.py, the script that reads task files.

Run it from the repository as `python3 [skill dir]/taskview.py`, where
[skill dir] is the folder of the installed hey-lets-work skill.

## Commands
```
resume [--status]          what /hey-lets-work reads
section NOTES.md Findings  sections whose heading has the text
section FILE --outline     headings with line and size
status                     STATUS block of the session start hook
state                      task state and staleness for the menu
list [--pick]              /hey-lets-work list; --pick: the picker's 4
switch TASK                this Claude Code session works on TASK
hook EVENT                 session-start, prompt or stop: plugin hooks
split MAP [--write]        move line ranges into notes files
minutes                    Claude working time since the last LOG.md line
growth                     first estimate, minutes logged, phase count
step close N.M WHAT RESULT tick step N.M and write its LOG.md line
handoff                    next session by itself; counted in sessions.json
```
All but hook take --dir PATH (start folder) and --task TASK. Beside it,
`progress.py run "TITLE" -- COMMAND` shows a long run above the prompt.

## split
MAP is a JSON list of [first line, last line, target], 1-based and
inclusive; target is NOTES.md, notes/[id].md or drop, and the list
covers every source line once. --source FILE splits another file than
NOTES.md. Only --write writes; it keeps the original in scratch/.
