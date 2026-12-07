# hey-task — help

Tracks work that spans sessions in `<repo>/.claude/tasks/<slug>/`:
`PLAN.md` (what and how), `STATUS.md` (where it stands), `LOG.md` (one line per step), `NOTES.md` (task-wide findings, measurements), `notes/<id>.md` (one file per step or phase).
`taskview.py` next to the skill prints what a step needs, so sessions do not read whole files.

## Commands

| Command | What it does |
|---|---|
| `/hey-task-start [task text, ticket key or slug]` | Reads the ticket or your text and the code, replies with goal, scope, out of scope and done-condition, asks through AskUserQuestion only what the code cannot answer plus autonomy and commit policy, then writes the plan. No code. Ends with "/hey-task-new-session". |
| `/hey-task [text]` | Without text: a menu of the actions that fit the task state (continue, save, review, finish, approve, start). With text: runs the action the text names, puts a note into the inbox, or shows the menu with the closest option first. Continue runs `taskview.py resume` (plan header, decisions or their first lines when over 3k characters, current phase, inbox in full, last log lines, notes index), checks git, and runs the next step. A phase without steps gets its steps planned first, then stops for your approval. |
| `/hey-task-save` | Appends a LOG line, moves findings and step-level decisions to the step's notes file, ticks the plan, moves finished phase text to `notes/<phase>.md`, moves learned preferences where your instructions say, and writes STATUS last (the menu compares file times against it). Ends with "/hey-task-new-session". |
| `/hey-task-new-session` | Saves when needed, clears the context and continues the task in the fresh session. |
| `/hey-task-finish` | Confirms every done-when check, refuses while items are open, moves lasting knowledge and tools into the repository, deletes large scratch, moves the folder to `_done/`. |
| `/hey-task-list` | Runs `taskview.py list`: tasks with phase and update time; flags finished-but-open, stale (5+ days), broken `ACTIVE`, PLAN over 30 KB, NOTES or a notes file over 60 KB. |
| `/hey-task-help` | Shows this page. |

## Plain phrases that work too

| You say | What happens |
|---|---|
| "add to plan: …", "note: …", a play report | Goes to `PLAN.md § Inbox` with the date. One-line confirmation with file and line, current step continues, nothing starts. At the step end each new item is triaged: a correction or rule for the remaining steps becomes a decision or the next step, an item for a later step moves there, new scope stays in the inbox; the report says where each went. A "from now on" rule becomes a decision at once. A new phase or an area outside the task goes to the index task's phase list instead; the reply quotes the file and line. |
| "plan the next phase" | Planning gate only: steps with checks, then stop. The report's last line says how the steps will run, e.g. "Runs halt-per-phase: 6.1–6.8 without stops; say 'per step' to change." |
| "approve", "approve, halt after each step" | Steps accepted; the reply sets how they run. |
| "where were we" | Same as `/hey-task` without running the step: report only. |
| "commit and save" | Only needed when the plan says `Commit: on request`. |

## Plan header

```
Autonomy: research, design: run-to-done; build: halt-per-step
Commit: at step end; Push: yes
Sync: at step end
```

- Autonomy values: `plan-only`, `halt-per-step`, `halt-per-phase`, `run-to-done`, set per phase kind. Under a halt, `/hey-task` starts the next step without asking for a go.
- `Commit: at step end` commits after each passed check, so you never type "commit".
- `## Decide by`: criteria Claude applies instead of asking you (e.g. "no duplication, readable, responses equal the old API", "60 fps on the target hardware").

## Phase kinds

| Kind | Does | Never |
|---|---|---|
| research | Reads code, looks up docs, papers, known implementations and repository patterns; writes the approach with references to the phase notes | edits source, runs symptom probes |
| design | Structure of the change: files, types, data flow; ends with build steps | writes code |
| build | Changes code in steps, each with its own check | starts a new feature or rework without research |
| review | Done-when, `/hey-review-my-code`, lint; stays in every plan, and skipping it marks it `[-]` with your reason | reruns checks that already passed |

A second fix for the same symptom in one area stops the work and turns into a research step on that area.

## Examples

**Ticket, one branch**
```
/hey-task-start PROJ-101
  -> goal / scope / out / done + questions
you: halt per phase, commit at step end, no push
/hey-task-new-session   (phase 1, research: report + approach)
/hey-task-new-session   (phase 2, planning gate: steps listed, "Runs halt-per-phase: ...", stop)
you: approve, halt after each step
/hey-task-new-session   (step 2.1, check, commit, save, stop)
...
/hey-task-finish
```

**Several tickets in one task**
```
/hey-task-start cleanup "PROJ-201, PROJ-202, PROJ-203: one cleanup across three tickets"
  -> one phase per ticket, so each ticket can be closed on its own
```

**No ticket (experiment)**
```
/hey-task-start feature-x "Short description of the feature and what is wrong today"
  -> phase 1 research (how the problem is usually solved), phase 2 design, phase 3 build, phase 4 review
you: research and design run to done; build halt per step; commit and push at step end
```

**Long project (game, port)**
```
index/              index task: vision, agreed decisions, one line per phase
phase-7/            /hey-task-start phase-7  -> its own plan, finished when done
phase-8/            /hey-task-start phase-8
```

**Mid-phase note**
```
you: add to plan: <idea or remark>
  -> "Added to Inbox (<date>)." Current step continues.
```

**Request outside the current task (long project)**
```
you: <area> is wrong everywhere, plan a rework
  -> "Added to `.claude/tasks/index/PLAN.md:<line>`: `- 9. [ ] <area> rework (user <date>)`."
     Not in the current task's Inbox; the index task owns new phases.
```

**End of a session**
```
/hey-task-new-session   (saves first when the task files are behind the work, then clears and continues)
```

## Files

| File | Limit | Holds |
|---|---|---|
| `PLAN.md` | about 30 KB | goal, scope, done-when, verify, decide-by, decisions, phases and steps, inbox |
| `STATUS.md` | 40 lines, overwritten | branch and sha, phase and step, `State:` (`halted`, `awaiting-approval`, `mid-step`), done last, next step, "Blocked by" (questions already asked and unanswered) |
| `LOG.md` | 160 characters a line | `date | phase.step | what | result | commit` |
| `NOTES.md` | 60 KB, read by section | task-wide findings, measurements with commands, rejected options |
| `notes/<id>.md` | 60 KB a file, read by section | one per step (`notes/4.13.md`) or phase (`notes/4.md`): findings, research with references, step-level decisions, plan text of a closed phase |
| `ACTIVE` | one line | slug when the branch name is not the task (outside git, or several tasks on `dev`/`main`) |

## Helper

`<skill dir>` is the installed `hey-task` folder: `~/.claude/skills/hey-task` by default, under
`$CLAUDE_CONFIG_DIR/skills/` when that is set, or `<project>/.claude/skills/` for a project install.

```
python3 <skill dir>/taskview.py resume [--status]       # what /hey-task reads
python3 <skill dir>/taskview.py section NOTES.md Findings  # sections whose heading contains the text
python3 <skill dir>/taskview.py section notes/4.13.md --outline
python3 <skill dir>/taskview.py status                  # STATUS block of the SessionStart hook
python3 <skill dir>/taskview.py state                   # state class and staleness for the menu
python3 <skill dir>/taskview.py list                    # /hey-task-list
python3 <skill dir>/taskview.py split map.json [--source notes/4.md] [--write]  # move line ranges to notes files
```

`split` reads a JSON list of `[first line, last line, target]` (1-based, inclusive; target `NOTES.md`, `notes/<id>.md` or `drop`) that covers every line of the source once. Without `--write` it prints the plan; with it, it keeps the original in `scratch/` and checks that no line is lost.

All commands take `--dir <path>` to resolve the task from another folder. Tests: `python3 -m unittest discover -s <skill dir>/tests`.

Tools that outlive the task go to the repository (`tools/` or `.claude/tools/`), not the task folder. Project overrides: `.claude/workflow.md`.
