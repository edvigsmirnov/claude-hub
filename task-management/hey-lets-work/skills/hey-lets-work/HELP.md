# hey-lets-work — help

Tracks work that spans sessions in `<repository>/.claude/tasks/<slug>/`:
`PLAN.md` (what and how), `STATUS.md` (where it stands), `LOG.md` (one line per step), `NOTES.md` (task-wide findings, measurements), `notes/<id>.md` (one file per step or phase).
`taskview.py` next to the skill prints what a step needs, so sessions do not read whole files.

## Commands

| Command | What it does |
|---|---|
| `/hey-lets-work-start [task text, ticket key or slug]` | Proposes goal, scope and done-condition, asks what the code cannot answer, then writes the plan. No code. |
| `/hey-lets-work [text]` | Without text: a menu of the actions that fit the task state. With text: runs the action the text names, or files the text as a note. Continue runs the next step; a phase without steps gets them planned first and waits for your approval. |
| `/hey-lets-work-save` | Records where the task stands, so a fresh session can continue it. |
| `/hey-lets-work-fresh-session` | Saves when needed, clears the context and continues the task in the fresh session. |
| `/hey-lets-work-pickup` | Continues the active task in this session, for a session that starts fresh, such as after a restart. |
| `/hey-lets-work-finish` | Confirms every done-when check, refuses while items are open, moves lasting knowledge and tools into the repository, deletes large scratch, moves the folder to `_done/`. |
| `/hey-lets-work list` | Runs `taskview.py list`: tasks with phase and update time; flags finished-but-open, stale (5+ days), broken `ACTIVE`, PLAN over 30 KB, NOTES or a notes file over 60 KB. |
| `/hey-lets-work help` | Shows this page. |

## Plain phrases that work too

| You say | What happens |
|---|---|
| "add to plan: …", "note: …", a play report | Goes to the plan's inbox; the current step continues. At the step end the report says where each note went. A "from now on" rule becomes a decision at once. |
| "plan the next phase" | Planning gate only: steps with checks, then stop. The report's last line says how the steps will run, e.g. "Runs halt-per-phase: 6.1–6.8 without stops; say 'per step' to change." |
| "approve", "approve, halt after each step" | Steps accepted; the reply sets how they run. |
| "where were we" | Shows where the task stands and the next step, without running it. |
| "commit and save" | Only needed when the plan says `Commit: on request`. |

## Plan header

```
Approach: standard
Autonomy: research, design: run-to-done; build: halt-per-step
Commit: at step end; Push: yes
Sync: at step end
```

- `Approach:` the shape of the phase list, see Approaches below. `/hey-lets-work-start` names it with its phase list before writing the plan; say "per phase", "per step" or list your own phases to change it.
- Autonomy values: `plan-only`, `halt-per-step`, `halt-per-phase`, `run-to-done`, set per phase kind. Under a halt, `/hey-lets-work` starts the next step without asking for a go.
- `Commit: at step end` commits after each passed check, so you never type "commit".
- `## Decide by`: criteria Claude applies instead of asking you (e.g. "no duplication, readable, responses equal the old API", "60 fps on the target hardware"). Its first line, "Good enough when", sets the bar at which a result is done.

## Phase kinds

| Kind | Does | Never |
|---|---|---|
| research | Reads code, measures, looks up docs, papers, known implementations and repository patterns at the depth on its plan line; writes the approach with references to the phase notes | edits source, runs symptom probes, rests a decision on a source it did not open |
| design | Structure of the change: files, types, interfaces, data flow; you approve it, and the next phase planning turns it into steps | writes code |
| build | Changes code in steps, each with its own check | starts a new feature or rework without research |
| review | Done-when, `/hey-review-my-code`, lint; last phase unless `Approach:` places the review elsewhere | reruns checks that already passed |

## Research depth

Claude picks how deep each research phase or step goes and tells you in plain words at task start and at the
planning gate, for example "Research: reads the code and checks official docs and known solutions online." Change it
in your reply: "code only", "check online", "go deeper". The plan file keeps a short label,
`research (depth: practice)`.

| Depth | Reads | Default for |
|---|---|---|
| `code` | code, run history, measurements | proven bug cause, port, contract parity, a choice an existing pattern settles |
| `practice` | `code` plus official docs and at least two established sources (web) | feature, rework, architecture or library choice, "how is it usually done" |
| `deep` | `practice` plus papers, talks, primary sources; three or more approaches compared | realism and visual fidelity, new algorithms, whole-system rework |

Saying "research", "google", "best practice" or "proper research" means at least `practice`. A project can map its
areas to depths in `CLAUDE.md` or `.claude/workflow.md`. Research first lists the topics the question covers from an
overview source, cites only sources it opened, and stops when every topic has a reference and "Good enough when"
settles the choice; more research than planned comes to you as new steps.

## Approaches

| `Approach:` | Phase list | Before each build step's code |
|---|---|---|
| `standard` (default) | research, design, build phases, review | nothing extra |
| `per-phase` | research and design before every build phase, review last | nothing extra |
| `per-step` | as `per-phase` | `notes/<step>.md` gets `## Research` (a reference per aspect) and `## Design` (files, types, data flow) |
| `custom: research, build, build, review` | your own list | nothing extra |

`; review: in full-review (one review after the rework)` or `; review: none (<reason>)` after the value drops the
review phase. Defaults, first match wins: your request, the index task's `Approach:` and `Autonomy:` for its phase
tasks, `.claude/workflow.md`, `standard`. Changing the approach mid-task takes effect at the next phase planning.

A second fix for the same symptom in one area stops the work and turns into a research step on that area. One such
research per area and phase; a fault still open after it and two tweak rounds comes to you with its evidence.

A step fits one session. A step still open after its second session stops and offers: accept it as it is, cut the
rest, or plan the rest as new steps. Phases are numbered `1, 2, 3`, steps `2.1, 2.2`; an insert renumbers the open
entries after it, and a dropped or moved entry stays marked `[-]`. Checks state their expected duration; one over
10 minutes is announced with its expected end.

## Examples

**Ticket, one branch**
```
/hey-lets-work-start PROJ-101
  -> goal / scope / out / done, "Approach: standard (research, design, build, review)" + questions
you: halt per phase, commit at step end, no push
/hey-lets-work-fresh-session   (phase 1, research: report + approach)
/hey-lets-work-fresh-session   (phase 2, planning gate: steps listed, "Runs halt-per-phase: ...", stop)
you: approve, halt after each step
/hey-lets-work-fresh-session   (step 2.1, check, commit, save, stop)
...
/hey-lets-work-finish
```

**Several tickets in one task**
```
/hey-lets-work-start cleanup "PROJ-201, PROJ-202, PROJ-203: one cleanup across three tickets"
  -> one phase per ticket, so each ticket can be closed on its own
```

**No ticket (experiment)**
```
/hey-lets-work-start feature-x "Short description of the feature and what is wrong today"
  -> phase 1 research (how the problem is usually solved), phase 2 design, phase 3 build, phase 4 review
you: research and design run to done; build halt per step; commit and push at step end
```

**Research and design for every step**
```
/hey-lets-work-start weather "Rain and storms seen through the glass roof"
you: per step; research and design run to done; build run to done
  -> Approach: per-step; phases research, design, build, review
  -> each build step: notes/<step>.md § Research and § Design first, then code and its check
```

**Long project (game, port)**
```
index/              index task: vision, agreed decisions, one line per phase;
                    its Approach: and Autonomy: lines are the defaults of its phase tasks
phase-7/            /hey-lets-work-start phase-7  -> its own plan, finished when done
phase-8/            /hey-lets-work-start phase-8
```

**Mid-phase note**
```
you: add to plan: <idea or remark>
  -> "Added to `.claude/tasks/<slug>/PLAN.md:<line>`: `- <date> <idea or remark>`." Current step continues.
```

**Request outside the current task (long project)**
```
you: <area> is wrong everywhere, plan a rework
  -> "Added to `.claude/tasks/index/PLAN.md:<line>`: `- 9. [ ] <area> rework (user <date>)`."
     Not in the current task's Inbox; the index task owns new phases.
```

**End of a session**
```
/hey-lets-work-fresh-session   (saves first when the task files are behind the work, then clears and continues)
```

**Start of a fresh session (after a restart)**
```
/hey-lets-work-pickup   (reads the saved status and runs the next step)
```

## Files

| File | Limit | Holds |
|---|---|---|
| `PLAN.md` | about 30 KB | goal, scope, done-when, verify, decide-by, decisions, phases and steps, inbox |
| `STATUS.md` | 40 lines, overwritten | branch and sha, phase and step, `State:` (`halted`, `awaiting-approval`, `mid-step`), done last, next step, "Blocked by" (questions already asked and unanswered) |
| `LOG.md` | 160 characters a line | `date | phase.step | what | result | commit` |
| `NOTES.md` | 60 KB, read by section | task-wide findings, measurements with commands, rejected options |
| `notes/<id>.md` | 60 KB a file, read by section | one per step (`notes/4.13.md`, layout `templates/STEP.md`) or phase (`notes/4.md`): findings, research with references, step-level decisions, plan text of a closed phase |
| `ACTIVE` | one line | slug when the branch name is not the task (outside git, or several tasks on `dev`/`main`) |

## Helper

`<skill dir>` is the installed `hey-lets-work` folder: `~/.claude/skills/hey-lets-work` by default, under
`$CLAUDE_CONFIG_DIR/skills/` when that is set, or `<project>/.claude/skills/` for a project install.

```
python3 <skill dir>/taskview.py resume [--status]       # what /hey-lets-work reads
python3 <skill dir>/taskview.py section NOTES.md Findings  # sections whose heading contains the text
python3 <skill dir>/taskview.py section notes/4.13.md --outline
python3 <skill dir>/taskview.py status                  # STATUS block of the SessionStart hook
python3 <skill dir>/taskview.py state                   # state class and staleness for the menu
python3 <skill dir>/taskview.py list                    # /hey-lets-work list
python3 <skill dir>/taskview.py split map.json [--source notes/4.md] [--write]  # move line ranges to notes files
```

`split` reads a JSON list of `[first line, last line, target]` (1-based, inclusive; target `NOTES.md`, `notes/<id>.md` or `drop`) that covers every line of the source once. Without `--write` it prints the plan; with it, it keeps the original in `scratch/` and checks that no line is lost.

All commands take `--dir <path>` to resolve the task from another folder. Tests: `python3 -m unittest discover -s <skill dir>/tests`.

Tools that outlive the task go to the repository (`tools/` or `.claude/tools/`), not the task folder. Project overrides: `.claude/workflow.md`.
