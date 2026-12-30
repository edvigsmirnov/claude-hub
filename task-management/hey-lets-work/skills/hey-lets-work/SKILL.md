---
name: hey-lets-work
description: Plan a large task and work through it across sessions.
when_to_use: Use for /hey-lets-work, "start a task", "save progress", "hand off", "where were we", "add to plan", "switch to task <name>", "finish the task", or before /clear on long work. Keeps the task in .claude/tasks/ (PLAN, STATUS, LOG, NOTES).
argument-hint: "[continue | switch | list | help | note]"
---

# Task tracking

## Actions

The entry skills invoke this skill with an action as the first word of the arguments. Files named here are in
`${CLAUDE_SKILL_DIR}`.

| Action | Entry skill | Runs |
|---|---|---|
| `start <text>` | `/hey-lets-work-start` | `actions/start.md`, read first |
| none, or a free text | `/hey-lets-work` | `actions/menu.md`, read first |
| `continue [slug]` | `/hey-lets-work-pickup [slug]`, `/hey-lets-work-fresh-session`, the menu | § Continue |
| `switch [slug]` | `/hey-lets-work switch`, the menu | `actions/switch.md`, read first |
| `save` | `/hey-lets-work-save` | § Save |
| `finish` | `/hey-lets-work-finish` | `actions/finish.md`, read first |
| `list` | `/hey-lets-work list`, the menu | `actions/list.md`, read first |
| `help [topic]` | `/hey-lets-work help`, the menu | § Help |

## Help

Read `HELP.md`, or `help/<topic>.md` when a topic is given and its file exists, and output its content exactly as
written, character for character, as your whole reply. Add no text before or after it. Do not summarise, reword,
reorder, translate or reformat it, and do not apply any reply style to it.

## Task files

State for a task lives in `<repository>/.claude/tasks/<slug>/`, git-ignored. `<repository>` is the main worktree:
every linked worktree of the repository reads and writes the same store, whatever checkout the session runs in.

| File | Content | Rule |
|---|---|---|
| `PLAN.md` | goal, scope, done-when, verify, decide-by, decisions, phases, inbox | changes when a decision changes, a phase or step closes, or an item enters the inbox; at most about 30 KB |
| `STATUS.md` | where the task stands | at most 40 lines, overwritten on every save; never repeats the plan |
| `LOG.md` | one line per step or session | append only, at most 160 characters a line; never read in full |
| `NOTES.md` | task-wide findings, measurements with their command, rejected options | read by section; at most 60 KB |
| `notes/<id>.md` | one file per step (`notes/4.13.md`) and per phase (`notes/4.md`): step findings and research, step-level decisions, plan text of a closed phase | read by section; at most 60 KB a file |
| `checks.jsonl` | one line per run of a slow check: time, result, commit, scope and a content key per scope file; a review gate adds the tree it reviewed | written and read only through `taskview.py check` and `taskview.py gate` |
| `phases.jsonl` | one line per phase start and close: phase id, kind, time, commit, tree, planned or final step count | written and read only through `taskview.py phase` |
| `sessions.json` | automatic sessions in a row and the `LOG.md` entry count when the last one started | written and read only through `taskview.py handoff` |

When a session gets a prompt after another took its task, the prompt hook adds a `Taken over:` line: name it in one
line and run `taskview.py resume --status` before editing.

`actions/files.md` holds the rules for pins, slugs, index tasks and splitting a notes file; read it when one of them comes up.

Templates: `templates/`, with `STEP.md` for a step notes file. Template headings, header lines (`Updated:`, `Worktree:`, `State:`, `First estimate:`, `Approach:`, `Autonomy:`, `Commit:`, `Sync:`, `Sessions:`, `Review fixes:`) and step marks (`[ ]`, `[x]`, `[-]`) stay in English, since `taskview.py` reads them; write their content in the user's language.

**Helper:** `python3 ${CLAUDE_SKILL_DIR}/taskview.py <command>`, run from the repository (or with `--dir`); it resolves the task folder like the hook (§ Slug of `actions/files.md`), or takes it from `--task <slug>`.

- `resume [--status]`: pins this Claude Code process to the task, then prints the plan header, Verify, Decide by, Decisions (first lines only when over 3k characters), the current phase in full with the other phases as one line each, inbox, last log lines, and the notes index of the current phase.
- `section <file> <heading text>`: each section of a task file whose heading contains the text, to the section end. `section <file> --outline` lists headings with line and size.
- `status`: the `STATUS.md` block the SessionStart hook injects.
- `state`: `state: none | halted | awaiting-approval | mid-step | all-done` and `stale: yes | no` (a task file changed after the last save, or this session edited, ran a command or started a subagent after it; without the session transcript, any repository file changed after it).
- `progress`: for the plugin's plan panel, the phases and current steps of the task this session is pinned to as JSON; changes no task file. The panel takes names from the start of each phase and step entry, up to the first dash, colon, semicolon, full stop or parenthesis, so begin each entry with a short name.
- `switch <slug>`: pins this Claude Code process to the task, prints a `Held by:` line per other session that runs a turn on it, then its `STATUS.md` block. Needs `CLAUDE_PID`, so it runs only through the Bash tool.
- `list [--pick]`: every task of the repository with its holder, worktree, updated time and phase, and a `! move:` line for a task folder left in a linked worktree; `--pick` prints the 4 most recently saved open tasks as `- <slug> | phase <phase> | <holder>`. The holder is `held by pid <pid>` (another session runs a turn on it), `this session`, `idle: pid <pid> since <time>` (another session pinned to it waits for a prompt) or `free`.
- `minutes`: Claude's working time in this session since the last `LOG.md` change, read from the session transcript: tool runs count, waits for the user and background runs do not. Prints `? min` when the transcript is not found.
- `check record "<check>" "<result>" <scope paths>`: appends a run to `checks.jsonl`. `check list [<check>]`: the newest run of each check and either `unchanged` or `changed: <files>` since it; task folders and git-ignored files are never in a scope.
- `phase start <n> [--at <commit or tree>]` and `phase close <n>`: append the phase's start (commit, tree, planned step count) or close (commit, final step count, `[-]` included) to `phases.jsonl`; `--at` records a start that lay earlier. `phase close` counts the steps in `PLAN.md`, so it runs before they move to the notes; it refuses 0 steps for a phase that planned some, and `--steps <count>` gives the final count when they already moved. `resume` prints the current phase's start commit, or for a build phase without one a `! Phase:` line asking for `phase start`; a `! Plan:` or `! Rules:` line names the file of `actions/` to read before the next step; `resume` and `state` warn about an open build entry with neither `follows:` nor `research:` and a closed build phase that recorded its start but no gate; `resume` also warns when `gate` says due.
- `step close <id> "<what>" "<result>" [--commit <sha>]`: ticks the step in `PLAN.md` and appends its `LOG.md` line with Claude's working time; without `--commit` the line says `uncommitted`. It refuses a step that is closed or not in the plan and a line over 160 characters, and then changes nothing. `gate`, `state` and `resume` print a `! Steps:` line for a step that `LOG.md` shows as done while `PLAN.md` has it open: tick it by hand when its check passed, since its line is already written.
- `handoff`: with `Sessions: auto`, leaves a marker so that, when this turn ends, the plugin clears the context and runs `/hey-lets-work continue`. Needs `CLAUDE_CODE_SESSION_ID`. It refuses with `no handoff: <reason>` when sessions are manual, all phases are closed, the task waits for approval, the save is stale, no `LOG.md` line was added since the last automatic session started, or the row reached its limit; a refusal ends the row. The clear waits for the background runs still going, and a message at the turn end lists them once for a decision; `--keep <ID> ...` names those that stay open, by the ID the Bash tool gave (§ New session). `handoff take --session <id> --reason <reason> [--empty-answer]` is the call the plugin makes at the turn end, and with the reason `reload` each time Claude Code loads the plugin. It answers `none`, `go`, `held (<n> background run(s) still going)` or `dropped (<why>)`, which also ends the row.

Read task files through the helper, not with `cat` or wide `sed` ranges. Before an Edit, Read only the lines it
changes, with offset and limit from the `section` header.

**Project overrides:** a repository can have its own rules in `.claude/workflow.md`. `resume` names the file, or says that there is none, in its `Project rules:` line, so do not look for it yourself; an action that runs without `resume` reads it with `if [ -f .claude/workflow.md ]; then cat .claude/workflow.md; fi`, which does not fail without the file. It wins over this file for verify commands, halt rules, test policy and commit format. Its `§ Worktree` sets where new tasks are worked: `New task: in a worktree | in this checkout | ask` and `Path: <pattern>` with `{repository}` and `{slug}`, for example `../{repository}-{slug}`. A repository with its own pipeline skill does not use this skill for that pipeline.

**Task folder content:** task state and throwaway scratch only. Tools that outlive the task (probes, harnesses, check scripts) live in the repository: `tools/`, or `.claude/tools/` when untracked. Large captures go to `~/.cache/<repository>/` or are deleted at finish.

## Phases

Every phase in `PLAN.md` names its kind. Read `actions/plan.md` before a phase or step is written, added, split or dropped, and when the current phase has no steps: it holds the planning gate, pattern or research, expensive decisions, growth, numbering and approach.

- **research** and **design**: `actions/research.md`, read before the phase or step runs; it holds what each does, the research depths, sources and coverage.
- **build**: change the code or other work (documents, data). Every build phase and step names its pattern or its research (§ Pattern or research of `actions/plan.md`). One of its steps names its review gate (§ Review in the plan of `actions/plan.md`).
- **review**: `actions/review.md`, read before the phase runs and when `taskview.py gate` says due; it holds the review phase and the review gates.

**Step budget:** a step is planned to fit one session; it may begin in one session and end in the next. A step still open at the end of its second session stops: the report names the sessions spent, what is left, and three options: accept the result as it is, cut the rest, or write the rest as new steps through the planning gate. Sub-work never grows as parts inside a notes file.

**Checks:** each step runs its own check. Every check has a scope: the paths whose change can alter its result, from `.claude/workflow.md § Check scope` when it exists, else the paths its command reads (sources, tests and build configuration for a test suite; the screens' code and texts for a screen run; the document for a link check). A check that takes over a minute or needs a VM, a device or the user is recorded after each run with `taskview.py check record`. Before such a check runs or is written into a step, `taskview.py check list` decides: a check whose scope is unchanged since its last pass is cited with that run, not rerun; a changed one runs on the changed part first (the changed test files, the changed screens) and in full once at phase end. A change outside a check's scope (README, images, task files) never reruns it. The plan holds Claude's work only; manual checks for the user (play tests, QA passes) go into the step report, not into the plan. A step Claude can run itself (launch the app, pick more test cases, one more run) is run, not handed to the user. A check that runs a review on sample or seeded work (a probe of a review skill, a dry run) is a check, not a review the user acts on, since nobody reads a probe's report page or fixes a seeded copy: its report says first that it is a check, it publishes no report page and asks no questions unless the check is about them, and it applies no fixes to the reviewed project unless the user asks for them explicitly. This wins over the review skill's own setup questions, report page and fix steps; where one of its steps refuses without them, take the shortest path that satisfies it. A check expected to run over 10 minutes is announced with its duration and expected end before it starts; when a faster variant shows the same result (fewer cases, one run instead of three, a shorter cap), the faster one runs first. While a long check runs, each reply gives done and total and the expected end.

**Long runs:** start a command expected to run over 2 minutes in the background through `python3 ${CLAUDE_SKILL_DIR}/progress.py run "<title>" [options] -- <command>`: the plugin then shows its count, current item, failures and running time above the prompt until it ends, from 20 counted items on also a bar and the time left, and its output and exit code stay the same. Choose the options from what the command prints, so the user sees how far it is:
- a line per finished thing: `--done <regex>` with `--total <count>`, taken from this run's own list, since a count from an earlier run may be out of date; `--unit tests` names what is counted;
- a line when each known part starts: `--items a,b,c --now <regex>`, group 1 being the part's name; it also shows results and what is ahead. When parts differ much in length or one takes minutes, add `--done` and `--total` for the lines inside them, since a count of parts alone stands still during a long one; a verbose option of the command often prints such lines;
- lines such as "3 of 40": no options;
- no line as each thing finishes, or all such lines in a burst at the end, as from a linter that loads the whole project first: only `--total <count> --unit files`, without `--done` and `--now`, since they would show nothing before the end;
- nothing to count, as in a build: no options.

`--failed <regex>` marks failure lines, and `--now <regex>` alone shows the current item. A loop that only waits for another run starts without it, since it is no progress of its own.

**Shared memory:** when the session context holds the note that several sessions share the memory of the computer (the hub item `memory-guard` adds it), look at `heavy --list` before checks, builds and other heavy commands and decide as the note says. In a long run a limit comes after the dashes: `progress.py run "<title>" [options] -- heavy <GB> <command>`. A command that `heavy` ended over its limit (exit code 137) gave no result: record nothing and run it with fewer workers or a higher limit. Without the note, start the commands as they are.

**Cause over symptom:** a second fix for the same symptom in the same area stops the work. The next step becomes a research step on that area's design, compared with established practice, ending in a rework plan. One rework research per area and phase: a fault still open after it and two tweak rounds goes to the user with its evidence (shots, numbers), not into another research step.

## Approval

The user approves what they can read where they are, so a stop for approval (steps, a new task's plan, research, a design) shows the whole thing being approved. The task files hold the saved copy; naming one is no substitute, and no reply asks the user to approve a file they would have to open.

- **In the chat**, the default in the terminal and the desktop app: the reply holds every part the approval covers. Steps: each with its work, check and time. Research: the chosen approach and the options that lost, each with its reason. A design: each part with what it does, the real example, the expensive decisions and, when it compares structures (§ Comparing structures of `actions/research.md`), the folder trees, the table of costs and the choice. Evidence behind them (measurements, code excerpts, source lists) may stay in the notes file. A length limit for replies does not cut these parts.
- **In the side panel**, only when Claude Code added a note to the user's current message that names a plan file for the sidebar, or when a plan already shown there changes: write the same whole content to that file with the Write or Edit tool, never through Bash, since the note asks for that tool. Save the task files as usual. The reply says in one sentence that the plan is in the side panel. When the write fails or did not happen, the plan goes into the chat; never say the panel is open without that write.

A plan changed after the user's comments is shown again the same way, with the changes named. So is a plan whose approval is still pending from an earlier session, before anything asks for that approval: the chat that showed it is gone.

## Plan header

- `Approach:` the phase shape, § Approach of `actions/plan.md`.
- `Autonomy:` per phase kind, for example `research, design: run-to-done; build: halt-per-step`. Values: `plan-only`, `halt-per-step`, `halt-per-phase`, `run-to-done`. A halt ends the step or phase with its check, report and save; the report closes as § Step end says. Any reply that agrees to go on, such as "go on", then starts the next one in this session, without a command or a further question.
- `Commit:` `at step end` (after the check passes, in the repository's format) or `on request`. `Push:` `yes` or `no`.
- `Sync:` `at step end` (default) or `on request`; sync means § Save.
- `Sessions:` `manual` (default, also when the line is missing) or `auto`, optionally `auto, max <n>` (automatic sessions in a row; without `max` there is no limit). With `auto`, a session that stops for its context while the autonomy goes on starts the next one by itself (§ New session), and questions that can wait are collected (§ For the user).
- `Review fixes:` `ask` (default, also when the line is missing) or `auto`: whether the task's reviews apply their fixes without the user (§ Fixes of `actions/review.md`). Automatic sessions and `run-to-done` never imply `auto`, since a user who lets the work go on has not agreed to every fix a review proposes. When the user turns on `Sessions: auto` and the header has no `Review fixes:` line, ask which of the two they want and write the line. Whenever `Sessions:` changes to `auto` and the user has not said whether to limit the row, ask that too, in the same dialog: no limit (recommended: it stops anyway without progress, on an error and when the user is needed) or at most a number of sessions in a row, which caps the tokens an unattended run can use; write `auto` or `auto, max <n>`.
- `Readers:` who reads the texts the task writes: documents, code comments, commit messages and text shown to users. Set at task setup and only where the `writing-standards` rule is installed. Write those texts for these readers; replies and reports are for the person in the conversation.

## Decide by

`PLAN.md § Decide by` lists the criteria that settle choices (no duplication, separation of concerns, performance budget, visual fidelity, contract parity). Apply them to each open choice and record the result as a dated decision. Ask the user only when the criteria leave the choice open, and name the criterion that fails to decide it. A recorded decision and its direct consequences are never asked again.

Questions go through AskUserQuestion only, with `Sessions: auto` at the time § For the user names, and only for what goal, scope, done-when, decisions and the code leave open. Each option names its consequence, and one is recommended. A fact or a plan correction is stated as done or to be done, never asked.

## Inbox

"Add to plan", "note", play reports and ideas that arrive during a step go to `PLAN.md § Inbox` with their date. Confirm in one line with the file, line and text written, and continue the current step unchanged; start no work on them. A bug found outside the scope goes there too (or to the task's bug list) and is not fixed without the user. A "from now on" rule skips the inbox and becomes a dated decision at once.

At every step end, place every inbox item, old and new: one that affects the remaining steps (a criterion, rule or correction) becomes a dated decision or the next step; one that belongs to a later step of this phase moves into that step; work that a later phase covers moves into that phase's entry with its date and source; scope that no phase covers is asked in the step report through AskUserQuestion (with `Sessions: auto`, it moves to the list of § For the user), as a new phase at a recommended position, with the figures of § Growth of `actions/plan.md`, or dropped. The inbox is empty after every step end. The step report gives one line per item and where it went.

A request for a new phase, or for work in an area outside the current task's scope, goes to the index task instead when the project has one: one phase line in its `PLAN.md` phase list, in that list's format, with "(user <date>)" and no owning task yet. Without an index task it goes to the current Inbox, marked "outside scope". Either way the confirmation quotes the file, line number and line written, for example "Added to `.claude/tasks/index/PLAN.md:<line>`: `- 9. [ ] ...`".

## For the user

With `Sessions: auto` nobody may be at the computer, and an open question dialog stops all work until somebody answers it. So whatever the user should see or decide, and the next step does not need, goes to `notes/for-user.md`, and the work goes on. One line per item, beginning with `- `: the date, what it is, why it matters and what depends on it. Items are questions, warnings, proposals, bugs outside the scope, checks only the user can do, and programs left open with how to stop them. An answer to a message of the user in the same turn that hands over goes there too, in its main points, since the clear removes it from the chat before the user may have read it.

- **A question that blocks a step** goes into the list with the step it blocks, and the work goes on with the next step that does not rest on its answer (§ Step end allows this order). Never assume an answer.
- **An action that a permission check refuses** goes into the list with what it does and where. Go on with independent steps and never get the action done another way.
- **Halt only** for an approval the autonomy or the planning gate asks for, for review findings under `Review fixes: ask`, and when no step is left that can go on without an answer or a permission.

At every halt, show the whole list in the reply and ask its questions through AskUserQuestion. Remove an item once it is answered or shown, and record an answer as a dated decision. `resume` names the number of open items. With `Sessions: manual` there is no list: ask and report at once.

## Continue

1. With a slug (`continue <slug>`), run `actions/switch.md` for it first. Then run `taskview.py resume` (`--status` when the hook did not inject `STATUS.md`). Read more only with `taskview.py section`, and only what the next step needs: first the notes section `STATUS.md` names for it. A `Held by:` line is named in one line; it does not stop the work. When `resume` exits with `No task:` and `taskview.py list --pick` prints open tasks, run `actions/switch.md` without a slug.
2. When `resume` prints a `Session name:` line (in the Claude desktop app), do what it says before anything else, loading the two tools through ToolSearch when they are deferred. It names the session after the task; a title the user set stays. The desktop app sends its generated title as the session name, so the hook's title never replaces it there.
3. Check git branch, sha and working tree against `STATUS.md`. Name any difference. When the `Worktree:` line of `STATUS.md` names another checkout than the session's (the hook then adds a `Checkout:` line), read and edit files and run commands in that checkout, by absolute path, and name it in every report.
4. If the current phase has no steps, read `actions/plan.md` and apply its planning gate. Otherwise read the files a `! Rules:` line names and run the `phase start` a `! Phase:` line asks for, then state the next step in one line and run it within the autonomy in `PLAN.md`.

## Step end

Steps run in plan order, since a later step can rest on the result of an earlier one. A later step goes ahead only while the earlier one waits for the user or for something outside the session; each report then names the open step and what it waits for. Any other change of order is written into `PLAN.md` first, as a dated decision.

Before a step's check, write what the step found that outlives the task (architecture, pitfalls, conventions, how to operate something) into the repository's `CLAUDE.md`, README or docs, and move tools that outlive it out of the task folder. The step's review and commit then cover these texts, and closing the task needs no commit of its own. A fact that turns up later, in the review or its fixes, is written before the commit of the step that holds the review. The notes keep only what the task itself needs.

After a step's check passes: triage the inbox (§ Inbox); commit when `Commit: at step end` (push when `Push: yes`); then close the step with `taskview.py step close <id> "<what>" "<result>"`, with `--commit <sha>` after a commit, so that its tick and its log line are written together. A step that holds the review is committed and closed only after its applied fixes are reviewed and its gate is recorded (`actions/review.md`), so the fixes of both reviews go into its commit. In a build phase, run `taskview.py gate` after closing the step: `due in step <id>` means that the next step holds the review, `due at phase end` that no open step names it, so add the step first. At the last step of a phase run `taskview.py phase close <n>`; save when `Sync: at step end`, then halt or continue by the autonomy. The report names the position, what changed, the check result and the next step, and the commit only when one was made or its message is due. A report or decision that adds, splits or drops steps also states the new `Remaining:` total and the old one, so the user sees an estimate grow when it grows. This report, and every other report, save message and question of this skill, meets the `writing-standards` rule where it is installed, written for the person in the conversation; help pages stay as § Help says.

Every step report and save names the position: "phase <n> of <total>: <name>, step <id>, <step name> (<k> of <count>)", for example "phase 2 of 6: research, step 2.5, text kinds (5 of 8)". A step id in a report always comes with the step's name, since the reader may not remember the plan.

When the autonomy halts the work and steps or phases are left, the report closes with the next step and the two ways to start it, as a choice without a recommendation: `Next is step <id>, <step name>. Say "go on" to do it in this session, or run /hey-lets-work-fresh-session to start it with an empty context.` Never name `/hey-lets-work` or `/hey-lets-work continue` as the way to go on: this session needs no command for it, and the first opens the menu. A halt that waits for an approval or an answer closes with that request instead, and a stop for the context closes as § New session says.

## Save

Run at the end of a step or phase, when a context-size note appears, or before `/clear`.

1. `git status --short` and `git log --oneline -3`.
2. A step whose check passed gets its `LOG.md` line from `taskview.py step close` (§ Step end); run it now when that has not happened. For work since the last line that closed no step (an unfinished step, planning), run `taskview.py minutes`, then append one line: `date | phase.step | <minutes> min | what | result | commit or uncommitted`, at most 160 characters. Details go to the notes files.
3. Move the step's findings to `notes/<step>.md`, task-wide findings and measurements to `NOTES.md`; tick a finished phase in `PLAN.md`; record any decision change with its date. A decision that only one step depends on goes to that step's notes file when the step closes; `PLAN.md § Decisions` keeps goal, scope, approach and decisions later steps rely on. After `taskview.py phase close`, which counts the steps in the plan, move the plan text of the finished phase from `PLAN.md` to `notes/<phase>.md`, keeping its one-line entry, so the plan stays under about 30 KB.
4. When the user's instructions say where learned preferences go at a save, move them there; otherwise leave memory files alone.
5. Overwrite `STATUS.md` last, so `taskview.py state` reads the save as fresh: updated time, branch and sha, `Worktree:` (the absolute path of the checkout the task edits), phase and step, `State:`, `Remaining:` (the sessions left per open phase, gates included, from the steps' estimates and the measured `LOG.md` sessions of earlier steps of the same kind), what got done, the one next step with the notes section it needs (`notes/<step>.md § <heading>`), and under "Blocked by" only questions already asked and still unanswered. `State:` is `awaiting-approval` when the report waits for the user's approval (planning gate, research approach), `mid-step` when the step's check has not passed yet, otherwise `halted`. No phase list and no text copied from the plan.
6. Give the commit message when one is due and `Commit: on request`. When the session stops for its context, end it as § New session says; otherwise a new session is named only as one of the two ways to go on after a halt (§ Step end).

## New session

`/hey-lets-work-fresh-session` is a command of the `hey-lets-work-plugin` plugin: it saves when the task files are behind the work, clears the context and runs `/hey-lets-work continue` in the fresh session. Without the plugin: `/hey-lets-work-save`, `/clear`, `/hey-lets-work-pickup`. In a session that starts fresh, such as after a restart, `/hey-lets-work-pickup` resumes the task directly.

**Stop for the context:** only a note about the context size stops a session for its context. The review of applied fixes is the one other work that needs a fresh session (§ Review of the applied fixes of `actions/review.md`). Until one appears, go on in this session as far as the autonomy allows, also after task setup, an approval, a commit, an answer and a step or phase end. Never propose a new session, stop or cut work short because the next step might not fit: the size of a step is known only once it is done, and a step may end in the next session. The choice that closes a halt (§ Step end) is no such proposal.

- On a note that asks to finish the change in hand: finish that change in all files that belong to it and run its check. The next change, check or file reading belongs to the next session, since it is a clean point to continue from.
- On any other note about the context size: finish the current edit and run its check if it is short.

Then run § Save and stop. When the step is not finished, the next step in `STATUS.md` is the one action that comes next, replaced at every save; never a numbered list of parts, since such lists grow inside a step where no gate sees them. After § Save:

- `Sessions: auto` and no halt of § For the user applies: put what the user should know into the list, then run `taskview.py handoff` as the session's last command and post one line, `Session done at <position>; the next one starts automatically.`, and nothing else. A note, a warning, a proposal, a bug found on the way or a message the user wrote in this session is no reason to stop. When `handoff` refuses, post its reason and the line below instead.
  - Before the save, ask nothing about runs still going: let a run finish when the work needs its result, unless the next session can go on with it at no loss, and stop what nothing needs any more.
  - A program that the user asked to keep or the next step uses at once (a server, an emulator, an Editor) stays open: name its background ID in `handoff --keep <ID>`, and in `STATUS.md` what runs, where and how to stop it.
  - Commands still running at the turn end, also ones that Claude Code moved to the background or an earlier session left, come back as a message with their IDs: stop, keep or wait for each as it says, since a hung one holds the next session forever.
- Otherwise: post what waits for the user, then one line: `Run /hey-lets-work-fresh-session to continue in a fresh context.`
