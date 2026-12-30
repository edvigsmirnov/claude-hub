---
name: hey-lets-work
description: Tracks large or multi-session tasks in .claude/tasks/ with a phased plan, status, log and notes, so work continues across sessions.
author: Edvig Smirnov
requires: python3, git
---

# hey-lets-work

## What it does

Keeps a large task on track across sessions. The task lives in `<repository>/.claude/tasks/<slug>/`: a plan
with goal, scope, decisions and phases, a status file that says where the task stands, a log and notes. The
plan's approach sets the phases: research, design, build and review by default, research and design before
every build phase, before every build step, or your own list. Each research phase names its depth: code only,
established practice from official docs and known implementations, or papers and primary sources. Each phase
sets when Claude runs on and when it stops for your approval. What you approve is shown in full in the chat or
the side panel, not only in a task file. Every build phase and step names the existing code or work it follows
or the research behind it. A design is approved from a real example of the result and the decisions that are
expensive to reverse, each with what it rests on. The design of a new project, or of a part with its own
folder, compares three or more folder structures by what three likely next changes would touch in each. The
plan keeps the first estimate of Claude's working time, and adding a phase asks you first, with that estimate,
the time spent and the new total. A request with several independent results is offered as one task per
result. Each build phase has one review gate over its changes, named in the closing step or as a step of its
own; the final review covers only what changed since the gates. Phase starts and closes, with planned and
final step counts, are recorded in the task's `phases.jsonl`. Ideas and remarks that come up during the work
go to the plan's inbox; Claude sorts them in at each step end without breaking off the current step. When the
`writing-standards` rule from `writing/writing-standard` is installed, task setup also asks who reads the
texts the task writes and records the answer in the plan.

Several tasks can run at once in one repository. Every worktree of the repository shares the task folders of the
main checkout, each Claude Code session keeps the task it was given whatever other sessions do, and
`/hey-lets-work list` shows which session holds which task in which worktree. A session holds its task only while
it runs a turn; one that waits for your prompt, such as an older chat in the desktop app, holds nothing. In the
desktop app, Claude names the session after its task when it continues the task, unless you named the session.

The plugin `hey-lets-work-plugin` adds the session's task `STATUS.md` to the context at every session start, clear
and compaction, names the terminal tab after the task once the session takes it unless you named the session,
marks whether the session runs a turn, and adds the commands `/hey-lets-work-fresh-session` and
`/hey-lets-work-plan`.

While a session works on a task with two or more phases, a side panel shows the plan: the phases, the steps of the
current phase, where the work stands and what comes next. It opens by itself once the session has taken the task and
closes when all phases are done. A terminal under 144 columns shows one line above the prompt instead. Once you close
the panel, it stays closed for that task until `/hey-lets-work-plan`, which opens it at any width.

During a long run the plugin shows its progress above the prompt, in the terminal and in the desktop app: finished and
planned count, running time, the current item and its step, failures, the last results and what comes next. A run of 20
or more items also gets a bar and an estimate of the time left. Until the first item is finished, and in a run whose
finished items cannot be counted, only the planned count shows. The terminal draws a box around it. "Less" leaves one
line per run and shows only when there are more lines to hide; the display goes away when the run ends. Within a task,
Claude starts runs over two minutes through `progress.py`, which keeps a small file per run in
`~/.cache/hey-lets-work/progress/`. Any other script can write such a file too; the head of `progress.py` lists its
fields.

## How to use

Once per repository, add `.claude/tasks/` to its `.gitignore` or `.git/info/exclude`.

| Command | What it does |
|---|---|
| `/hey-lets-work-start [task]` | Start a task and write its plan. |
| `/hey-lets-work` | Show the actions that fit the task now. |
| `/hey-lets-work continue` | Run the next step of the task. |
| `/hey-lets-work-save` | Save where the task stands. |
| `/hey-lets-work-fresh-session` | Save, clear the context, continue the task. |
| `/hey-lets-work-plan` | Show the plan of the task. |
| `/hey-lets-work-pickup [task]` | Continue the task after Claude Code starts. |
| `/hey-lets-work switch [task]` | Work on another task in this session. |
| `/hey-lets-work-finish` | Check the task is done and archive it. |
| `/hey-lets-work list` | List the tasks of this repository. |
| `/hey-lets-work help [topic]` | Show the help page, or one topic. |

`[task]` is a task name; `/hey-lets-work-start` also takes a task text or a ticket key such as `PROJ-101`. Plain
requests such as "save progress", "where were we" or "add to plan: ..." work too; `/hey-lets-work help phrases`
lists them.

Automatic sessions are off by default. With `Sessions: auto` in the plan header (or the start question's answer),
a session that fills its context while the plan's autonomy goes on saves and runs `taskview.py handoff`; when the
turn ends, the plugin clears the context and runs `/hey-lets-work continue`, in the terminal and in the desktop
app. It stops and waits for you at an approval the plan asks for, when no step can go on without your answer or
permission, after an interrupted or failed turn or a session that added no `LOG.md` line, and after `<n>` sessions
in a row when the plan says `Sessions: auto, max <n>`; Claude asks whether to set such a limit. Questions, warnings
and proposals that can wait are collected in the task's `notes/for-user.md` and shown at the next stop. When
background commands still run at the end of a session, Claude gets their list once and stops each one, keeps it open
for the next session or waits for its result; while the session waits, a notice names the commands. Handoff markers
live in `~/.cache/hey-lets-work/handoff/`.

A review inside a task that finds problems stops and asks which ones to fix, also in automatic sessions. With `Review
fixes: auto` in the plan header (or the start question's answer), it applies the fixes and goes on. Either way, the
applied fixes get one review of their own, all together, in a fresh session, before the commit and the end of the
phase; you start that session with `/hey-lets-work-fresh-session`, or it starts by itself with `Sessions: auto`.

## Install notes

`/hey-lets-work-fresh-session` is a mod command and needs a Claude Code version with mods; without them, or when
managed settings block skills-directory plugins, use `/hey-lets-work-save`, `/clear` and `/hey-lets-work-pickup`.
Automatic sessions need the plugin's mod too; without it a handoff marker is never taken and the session waits as
with `Sessions: manual`. The plan panel and the progress display are parts of the same mod.

Install `code-review/hey-review-my-work` too: review gates run it on code and other work alike, and
`taskview.py gate` sizes the change since the last gate, code, documents, data and images together, with its
`estimate` command. Without it, `gate` still asks for the gate at each build phase end.

Install `writing/writing-standard` too: task setup then asks who reads the texts the task writes, records them in
the plan's `Readers:` line, and the task's documents, comments and commit messages are written for those readers.
Without it, setup skips the readers question.

Install `context-efficiency/context-guard` too. A session stops for its context only on the guard's note, which comes
at `CONTEXT_GUARD_FIRST_WARNING` tokens (default `350000`); the skill does not measure the context itself. Without
the guard no session stops for its context, so automatic sessions never start and Claude Code compacts the
conversation when it is full.

When `toolset-improvement/memory-guard` is installed, Claude looks at the free memory before the checks and builds of a
step, and runs them with fewer workers or a memory limit when it is short.
