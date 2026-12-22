hey-lets-work projects: long projects with an index task.

A project without an end, such as a game or a port, keeps one index
task. Its plan holds the vision, the agreed decisions and one line per
phase, and its title ends with (index). Its Approach and Autonomy lines
are the defaults of its phase tasks.

## Layout
```
.claude/tasks/index/     the index task
.claude/tasks/phase-7/   /hey-lets-work-start phase-7
.claude/tasks/phase-8/   /hey-lets-work-start phase-8
```
A phase that needs more than one session becomes its own task and
finishes on its own.

## Several results in one request
When a request holds results that are useful without each other, setup
asks whether each becomes its own task and which comes first.

## Requests outside the current task
"The menu is wrong everywhere, plan a rework" adds one phase line to
the index plan, not to the current task's inbox. The reply quotes it:
```
Added to .claude/tasks/index/PLAN.md:42:
- 9. [ ] menu rework (user 2026-01-15)
```
