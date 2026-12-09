hey-lets-work helper: taskview.py, the script that reads task files.

Run it from the repository as `python3 [skill dir]/taskview.py`.
[skill dir] is ~/.claude/skills/hey-lets-work, under
$CLAUDE_CONFIG_DIR/skills/ when that is set, or under .claude/skills/
of the project for a project install.

## Commands
```
resume [--status]          what /hey-lets-work reads
section NOTES.md Findings  sections whose heading has the text
section FILE --outline     headings with line and size
status                     STATUS block of the session start hook
state                      task state and staleness for the menu
list                       /hey-lets-work list
split MAP [--write]        move line ranges into notes files
minutes                    Claude working time since the last LOG.md line
```
All take --dir PATH to find the task from another folder.

## split
MAP is a JSON list of [first line, last line, target], 1-based and
inclusive; target is NOTES.md, notes/[id].md or drop, and the list
covers every source line once. --source FILE splits another file than
NOTES.md. Without --write it prints the plan; with it, it keeps the
original in scratch/ and checks that no line is lost.

Tests: python3 -m unittest discover -s [skill dir]/tests
