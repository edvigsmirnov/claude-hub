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

Beside the task folders, `.claude/tasks/.pins/<pid>.json` pins a running Claude Code process to its task: the task,
the checkout it works in, the tab title the hook set and whether the session runs a turn. A session is pinned when it
takes a task (`switch`, `start`, and `resume` in § Continue), never by starting in a folder. The prompt hook marks the
pin busy and the Stop hook idle; a busy pin whose turn start and transcript have not changed for 15 minutes counts as
idle. Only another session's busy pin holds the task (`Held by:`); a session that waits for a prompt holds nothing,
which matters in the desktop app, where every chat keeps its process running. When a session gets a prompt after
another took its task, the prompt hook adds a `Taken over:` line: name it in one line and run
`taskview.py resume --status` before editing. A pin whose process has ended is deleted by the next read. Never edit
pins by hand. The session names the hooks and the desktop rule set are also recorded per session id in
`~/.cache/hey-lets-work/titles/` for 30 days, so a session that takes a task of another repository, or continues in
a new process, still replaces the old task's name.

Templates: `templates/`, with `STEP.md` for a step notes file. Template headings, header lines (`Updated:`, `Worktree:`, `State:`, `First estimate:`, `Approach:`, `Autonomy:`, `Commit:`, `Sync:`, `Sessions:`) and step marks (`[ ]`, `[x]`, `[-]`) stay in English, since `taskview.py` reads them; write their content in the user's language.

**Helper:** `python3 ${CLAUDE_SKILL_DIR}/taskview.py <command>`, run from the repository (or with `--dir`); it resolves the task folder like the hook (§ Slug), or takes it from `--task <slug>`.

- `resume [--status]`: pins this Claude Code process to the task, then prints the plan header, Verify, Decide by, Decisions (first lines only when over 3k characters), the current phase in full with the other phases as one line each, inbox, last log lines, and the notes index of the current phase.
- `section <file> <heading text>`: each section of a task file whose heading contains the text, to the section end. `section <file> --outline` lists headings with line and size.
- `status`: the `STATUS.md` block the SessionStart hook injects.
- `state`: `state: none | halted | awaiting-approval | mid-step | all-done` and `stale: yes | no` (a task file changed after the last save, or this session edited, ran a command or started a subagent after it; without the session transcript, any repository file changed after it).
- `switch <slug>`: pins this Claude Code process to the task, prints a `Held by:` line per other session that runs a turn on it, then its `STATUS.md` block. Needs `CLAUDE_PID`, so it runs only through the Bash tool.
- `list [--pick]`: every task of the repository with its holder, worktree, updated time and phase, and a `! move:` line for a task folder left in a linked worktree; `--pick` prints the 4 most recently saved open tasks as `- <slug> | phase <phase> | <holder>`. The holder is `held by pid <pid>` (another session runs a turn on it), `this session`, `idle: pid <pid> since <time>` (another session pinned to it waits for a prompt) or `free`.
- `hook session-start | prompt | stop`: the plugin's hooks (`stop` serves Stop and StopFailure); they read the hook input on stdin.
- `split <map.json> [--source <file>] [--write]`: moves line ranges of `NOTES.md` (or the source) into `notes/<id>.md` files, losing no line; the original stays in `scratch/`.
- `minutes`: Claude's working time in this session since the last `LOG.md` change, read from the session transcript: tool runs count, waits for the user and background runs do not. Prints `? min` when the transcript is not found.
- `growth`: the plan's `First estimate:` line, the minutes logged in `LOG.md` with the count of entries without a time, and the phase count, for § Phases (Growth).
- `check record "<check>" "<result>" <scope paths>`: appends a run to `checks.jsonl`. `check list [<check>]`: the newest run of each check and either `unchanged` or `changed: <files>` since it; task folders and git-ignored files are never in a scope.
- `gate [--phase <n>]` (default the current phase): prints `gate: not due (open steps: ...)` while a step of the phase is open. Once every step is closed, it sizes the change since the phase's last review gate (else since its start) with `hey-review-my-work`'s `review.py estimate`, which counts code, documents, data and images together, and prints `gate: due at phase end (<s> review sessions since <base>: code ~<c>, other work ~<w> tokens)`, the reason in place of the size when there is no estimate, or `gate: not due (no code or other work ...)`. It prints `gate: none (<reason>)` for a phase that is not build or a plan whose `Approach:` places the review elsewhere. `gate record "<verdict>" <scope paths> [--phase <n>]`: records a gate as check `review gate <phase>` with the working-state tree it reviewed, kept by a `refs/hey-lets-work/<slug>/gate-<phase>-<n>` ref, so the next gate starts from it.
- `phase start <n> [--at <commit or tree>]` and `phase close <n>`: append the phase's start (commit, tree, planned step count) or close (commit, final step count, `[-]` included) to `phases.jsonl`; `--at` records a start that lay earlier. `phase close` counts the steps in `PLAN.md`, so it runs before they move to the notes; it refuses 0 steps for a phase that planned some, and `--steps <count>` gives the final count when they already moved. `resume` prints the current phase's start commit, or for a build phase without one a `! Phase:` line asking for `phase start`, and `resume` and `state` warn about an open build entry with neither `follows:` nor `research:` and a closed build phase that recorded its start but no gate; `resume` also warns when `gate` says due.
- `handoff`: with `Sessions: auto`, leaves a marker so that, when this turn ends, the plugin clears the context and runs `/hey-lets-work continue`. Needs `CLAUDE_CODE_SESSION_ID`. It refuses with `no handoff: <reason>` when sessions are manual, all phases are closed, the task waits for approval, the save is stale, no `LOG.md` line was added since the last automatic session started, or the row reached its limit; a refusal ends the row. `handoff take --session <id> --reason <reason> [--empty-answer]` is the plugin's call at the turn end: `none`, `go`, `held (<n> background run(s) still going)` or `dropped (<why>)`, which also ends the row.

Read task files through the helper, not with `cat` or wide `sed` ranges. Before an Edit, Read only the lines it
changes, with offset and limit from the `section` header.

**Slug:** the git branch with `/` replaced by `-` when the task has its own branch. Otherwise (outside git, or several tasks on one long-lived branch such as `dev` or `main`) a short name, and `.claude/tasks/ACTIVE` holds it. A session's task is the first match of: the slug argument (`switch`, `continue <slug>`, `--task`), the session's pin, the folder named after the branch of the checkout, then `ACTIVE`. The pin keeps a session on its task when another session in the folder changes `ACTIVE` or the branch; `ACTIVE` stays the default for sessions without a pin, and `switch` never writes it.

**Project overrides:** read `.claude/workflow.md` first when it exists. It wins over this file for verify commands, halt rules, test policy and commit format. Its `§ Worktree` sets where new tasks are worked: `New task: in a worktree | in this checkout | ask` and `Path: <pattern>` with `{repository}` and `{slug}`, for example `../{repository}-{slug}`. A repository with its own pipeline skill does not use this skill for that pipeline.

**Task folder content:** task state and throwaway scratch only. Tools that outlive the task (probes, harnesses, check scripts) live in the repository: `tools/`, or `.claude/tools/` when untracked. Large captures go to `~/.cache/<repository>/` or are deleted at finish.

**Long projects:** a project without an end (a game, a port) keeps one index task whose `PLAN.md` lists each phase in one line; its title ends with `(index)`. A phase that needs more than one session becomes its own task through `/hey-lets-work-start`, and finishes on its own; its `Ticket:` line names the index task and phase, for example `none (index phase 7)`.

## Phases

Every phase in `PLAN.md` names its kind:

- **research**: answer the question at the depth its plan line names (§ Research depth): read the code, measure where the question needs numbers, look up how the problem is normally solved, compare the options, and write the chosen approach with its references to the phase notes (`notes/<phase>.md`) in the layout of `templates/STEP.md § Research`. Read a large file by its outline first (with the `ast-grep-outline` skill when installed), then only the line ranges the question needs. A research step whose question covers a whole system (architecture, rework) reads every file of it, split over sessions. Every research report starts with its coverage. No source edits, no symptom probes.
- **design**: turn the research into the structure of the change: files, types, interfaces, data flow and the existing code each part attaches to, written to `notes/<phase>.md`. Its check is the user's approval. The approval report shows one real example of the result as its user meets it (a screen, a command with its output, a file with real content; for code, a call with real input and its result) and lists the expensive decisions (below). The planning gate of the next build phase turns the structure into steps.
- **build**: change the code or other work (documents, data). Every build phase and step names its pattern or its research (below).
- **review**: check the work against Done when, run the review skill for the kind of change (below, Review gates) and the repository's lint. It plans only the checks that `taskview.py check list` shows as changed or that never ran. It reviews only the files that `check list` shows as changed since their phase's last gate, plus the seams between gated parts (calls, formats and records that cross two phases) and the done-when items; a gate's review is never repeated for unchanged files. The plan keeps its review phase unless `Approach:` places the review elsewhere (§ Approach).

**Pattern or research:** every build phase and build step names, before its check, either `follows: <file:line>` (the existing code or work whose pattern it repeats) or `research: <id>` (the closed research or design entry, or the step's own `notes/<step>.md § Research` under `per-step`, that settled it). It needs research when any of these holds: no pattern in the repository settles it; it reuses a pattern in a new context (engine version, platform, scale, data shape); its size or approach is unknown, with no earlier step of the same kind; cause and effect show only by trying (the research is then a time-boxed probe); a second fix hits the same symptom (§ Cause over symptom); it touches a whole system. The planning gate writes the missing research step before the entry.

**Expensive decisions:** a decision is expensive to reverse when later steps build on it, or when a format, an interface or behaviour the user sees depends on it. A design, and a planning gate whose phase has no design phase before it, lists these decisions in its report, one line each, with the basis: a line of the goal, a measurement, a source opened in the task, or an assumption. The size or structure of the existing code is no basis alone, since the user of the result never meets it. Behaviour the user sees that the goal does not name is Claude's own choice, also when research or an earlier phase chose it: its line says so and names the other behaviour the goal allows, so the approval settles it. Any other assumption gets a trial on a real case before a step builds on it: in the design phase when the trial needs no source edit, else as the first step of the build phase. A trial that contradicts the assumption brings the decision back to the user.

**Review gates:** a build phase ends with a review gate over the changes since its last gate, or since its start: `hey-review-my-work`, which reviews code and other work alike, with findings fixed or listed. It runs once, after the phase's last step, since code reviewed earlier is often rewritten by a later step; until then each step's own check (tests, probes) covers the work. A step added before the gate moves the gate behind it; a step added after the gate gets a gate over its own changes once every step is closed again. A change larger than one review session does not bring the gate forward: `hey-review-my-work` splits it into sessions. Each gate is recorded with `taskview.py gate record`. A plan whose `Approach:` says `review: none (<reason>)` runs no gates; `review: in <task or phase>` moves them there. A gate is an action at § Step end, not a numbered step, and the step budget does not apply to it: the review skill plans its own sessions. While a gate review runs, `STATUS.md` `State:` is `mid-step` with the next step "finish the gate review of phase <n>".

**Planning gate:** when a phase starts and `PLAN.md` does not split it into steps, each with its own check and small enough for one session, first place the inbox items (§ Inbox), then write those steps into the plan, a research step with its depth (§ Research depth), report them and stop with no code. The report ends with one line on how the steps will run under the plan's autonomy, for example "Runs halt-per-phase: 6.1–6.8 without stops; say 'per step' to change." The user approves them and may change the run mode in the reply. A step's check line names, per slow check, the earlier run it reuses or the changed paths that make it run again. A phase line written at task start names what the phase must prove (done-when items), not a list of check runs. On approval, run `taskview.py phase start <n>`.

**Step budget:** a step is planned to fit one session; it may begin in one session and end in the next. A step still open at the end of its second session stops: the report names the sessions spent, what is left, and three options: accept the result as it is, cut the rest, or write the rest as new steps through the planning gate. Sub-work never grows as parts inside a notes file.

**Growth:** a phase that adds work to the task is written into the plan only after the user chose it through AskUserQuestion: go on with the new total, cut other work for it, or finish the task without it. The question shows what `taskview.py growth` prints (first estimate, time spent, phase count) and the new total: the time spent plus the minutes left with the added phase. A phase that only splits planned work is not asked; its report states the same figures. `First estimate:` is written once at setup and never changed, since growth is measured against it.

**Numbering:** phases are integers in run order, steps `<phase>.<n>`; no third level and no letter suffixes. Work inside one step that closes in the same session is an unnumbered checklist under the step. A step with more work than one session holds is replaced by new steps; a group of steps with its own goal becomes its own phase (its own task when it spans many sessions); a phase holds at most 12 steps, closed and dropped ones included (a default without a measured source; `taskview.py phase` records planned and final step counts per phase so it can be tuned). The cap holds whenever steps change, not only at planning: the planning gate splits a phase planned with more, and an added or split step that would pass the cap moves a group of steps with its own goal into a new phase instead, since single additions are how a phase grows past its size. `taskview.py resume` and `state` warn about an open phase over the cap. An added or split entry renumbers the open entries after it and updates every reference to them in `PLAN.md` and the open notes; the change is a dated decision with the old and new ids. Closed entries and their notes files keep their ids. A phase or step that is dropped or moved to another task stays in the list marked `[-]` with the reason or the new place, so the numbers stay without gaps. `taskview.py resume` prints the position and warns about open ids outside this format and about gaps; every step report and save names the position: "phase <n> of <total>: <name>, step <id>, <step name> (<k> of <count>)", for example "phase 2 of 6: research, step 2.5, text kinds (5 of 8)". A step id in a report always comes with the step's name, since the reader may not remember the plan.

**Checks:** each step runs its own check. Every check has a scope: the paths whose change can alter its result, from `.claude/workflow.md § Check scope` when it exists, else the paths its command reads (sources, tests and build configuration for a test suite; the screens' code and texts for a screen run; the document for a link check). A check that takes over a minute or needs a VM, a device or the user is recorded after each run with `taskview.py check record`. Before such a check runs or is written into a step, `taskview.py check list` decides: a check whose scope is unchanged since its last pass is cited with that run, not rerun; a changed one runs on the changed part first (the changed test files, the changed screens) and in full once at phase end. A change outside a check's scope (README, images, task files) never reruns it. The plan holds Claude's work only; manual checks for the user (play tests, QA passes) go into the step report, not into the plan. A step Claude can run itself (launch the app, pick more test cases, one more run) is run, not handed to the user. A check that runs a review on sample or seeded work (a probe of a review skill, a dry run) is a check, not a review the user acts on, since nobody reads a probe's report page or fixes a seeded copy: its report says first that it is a check, it publishes no report page and asks no questions unless the check is about them, and it applies no fixes to the reviewed project unless the user asks for them explicitly. This wins over the review skill's own setup questions, report page and fix steps; where one of its steps refuses without them, take the shortest path that satisfies it. Each step in the plan names Claude's working time for the step and its check's run time. Claude's working time is its own pace, never a human developer's, which runs 3 to 13 times longer; it comes from `<claude dir>/hey-improve/estimates.md` when that file exists (measured times per phase kind) and from the task's `LOG.md` minutes; a step that ends on the user's judgement (visual tuning, feel) names feedback rounds instead. A check expected to run over 10 minutes is announced with its duration and expected end before it starts; when a faster variant shows the same result (fewer cases, one run instead of three, a shorter cap), the faster one runs first. While a long check runs, each reply gives done and total and the expected end.

**Cause over symptom:** a second fix for the same symptom in the same area stops the work. The next step becomes a research step on that area's design, compared with established practice, ending in a rework plan. One rework research per area and phase: a fault still open after it and two tweak rounds goes to the user with its evidence (shots, numbers), not into another research step.

## Research depth

Every research phase or step names its depth on its plan line, for example `research (depth: practice) — ...`. The label stays in the task files; replies (task start, planning gate) describe the depth in its plain words below, never by the label alone, and end with how to change it: "Say 'code only' or 'go deeper' to change." The user changes it in such words ("code only", "check online", "go deeper", "proper research").

Plain words: `code` "reads the code and measures; no web lookups"; `practice` "reads the code and checks official docs and known solutions online"; `deep` "also reads papers, talks and primary sources, and compares several approaches".

- `code`: the repository's code, run history and measurements. For a bug whose cause is proven, a port, contract parity, or a choice an existing repository pattern settles.
- `practice` (default for a feature, a rework, an architecture or library choice, and any question of how something is usually done): `code`, plus the official documentation of the engine, framework or language, plus at least two established sources such as well-known implementations or maintainers' guides. Needs web lookups.
- `deep`: `practice`, plus papers, talks and primary sources, with at least three approaches compared. For realism and visual fidelity, new algorithms, and reworks of a whole system.

The user's words "research", "google", "best practice", "how it is usually done" or "proper research" mean at least `practice`. A project's mapping of its areas to depths (`CLAUDE.md`, `.claude/workflow.md`) sets the depth for those areas; the defaults above cover the rest.

**Topics first:** `practice` and `deep` research first lists every topic the question covers, taken from an overview source (an official guide, a standard checklist, a taxonomy of the field) rather than from the current code, then goes deep topic by topic.

**Sources:** a reference counts only when it was opened during the task: a fetched page, local documentation, or package and framework source. Cite it with its link or path, the section, and what it sets. A source named from memory is marked "not opened" and never carries a decision alone. Order of trust: official documentation, specifications and framework source; maintainers' guidance and well-known implementations; papers and talks; blogs and forums only as pointers to one of these. For fast-moving technology the source matches the project's version.

**Coverage:** every research report starts with topics covered of the list, files and lines read of the total, and the count of sources opened and searches run.

**Stop:** research ends when every topic has a reference and § Decide by settles the choice at its "Good enough when" bar. A topic needs no further source once two independent sources agree. Research beyond the plan's research steps goes through the planning gate as new steps.

**Without web access:** when web search or fetch is denied or unavailable, the coverage says so, the research runs at `code`, and the report names the topics left without an outside reference.

## Approach

`Approach:` in the plan header sets the shape of the phase list and how much research and design comes before code:

- `standard` (default): research and design for the whole task, then the build phases, then review.
- `per-phase`: every build phase follows its own research and design phases; review last.
- `per-step`: the phases of `per-phase`, and every build step does its own research and design before its first source edit (below).
- `custom: <kinds in order>`, for example `custom: research, build, build, review`: the user's own phase list, with the kinds of § Phases.

A review placed elsewhere is a suffix with its reason: `; review: in <task or phase> (<reason>)` or `; review: none (<reason>)`. The plan then has no review phase.

**Step research and design** (`per-step`): before the step's first source edit, `notes/<step>.md` holds `## Research` and `## Design` in the layout of `templates/STEP.md`. Research names a reference for each topic of the step (link, documentation section or `file:line`) and its coverage, at the depth of the phase's research unless the step line names its own (§ Research depth); design names files, types, data flow and the existing code it attaches to. A step whose code was written before both sections fails its check. When the research shows the step will not fit its session, the step stops and the rest goes through the planning gate as new steps. Step research and design add no halt of their own; the autonomy decides the halts.

**Defaults**, first match wins: the request, the index task's `Approach:` and `Autonomy:` header lines for its phase tasks, `.claude/workflow.md`, then `standard`. A change of approach during the task is a dated decision; the next phase planning adds the research and design phases it needs to the open phases, renumbered by the numbering rule of § Phases.

## Plan header

- `Approach:` the phase shape, § Approach.
- `Autonomy:` per phase kind, for example `research, design: run-to-done; build: halt-per-step`. Values: `plan-only`, `halt-per-step`, `halt-per-phase`, `run-to-done`. A halt ends the step or phase with its check, report and save. `/hey-lets-work` then starts the next one directly: never ask for a "go".
- `Commit:` `at step end` (after the check passes, in the repository's format) or `on request`. `Push:` `yes` or `no`.
- `Sync:` `at step end` (default) or `on request`; sync means § Save.
- `Sessions:` `manual` (default, also when the line is missing) or `auto`, optionally `auto, max <n>` (automatic sessions in a row, default 20). With `auto`, a session that stops for its context while the autonomy goes on starts the next one by itself (§ New session).
- `Readers:` who reads the texts the task writes: documents, code comments, commit messages and text shown to users. Set at task setup and only where the `writing-standards` rule is installed. Write those texts for these readers; replies and reports are for the person in the conversation.

## Decide by

`PLAN.md § Decide by` lists the criteria that settle choices (no duplication, separation of concerns, performance budget, visual fidelity, contract parity). Apply them to each open choice and record the result as a dated decision. Ask the user only when the criteria leave the choice open, and name the criterion that fails to decide it. A recorded decision and its direct consequences are never asked again.

Questions go through AskUserQuestion only, and only for what goal, scope, done-when, decisions and the code leave open. Each option names its consequence, and one is recommended. A fact or a plan correction is stated as done or to be done, never asked.

## Inbox

"Add to plan", "note", play reports and ideas that arrive during a step go to `PLAN.md § Inbox` with their date. Confirm in one line with the file, line and text written, and continue the current step unchanged; start no work on them. A bug found outside the scope goes there too (or to the task's bug list) and is not fixed without the user. A "from now on" rule skips the inbox and becomes a dated decision at once.

At every step end, place every inbox item, old and new: one that affects the remaining steps (a criterion, rule or correction) becomes a dated decision or the next step; one that belongs to a later step of this phase moves into that step; work that a later phase covers moves into that phase's entry with its date and source; scope that no phase covers is asked in the step report through AskUserQuestion, as a new phase at a recommended position, with the figures of § Phases (Growth), or dropped. The inbox is empty after every step end. The step report gives one line per item and where it went.

A request for a new phase, or for work in an area outside the current task's scope, goes to the index task instead when the project has one: one phase line in its `PLAN.md` phase list, in that list's format, with "(user <date>)" and no owning task yet. Without an index task it goes to the current Inbox, marked "outside scope". Either way the confirmation quotes the file, line number and line written, for example "Added to `.claude/tasks/index/PLAN.md:<line>`: `- 9. [ ] ...`".

## Continue

1. With a slug (`continue <slug>`), run `actions/switch.md` for it first. Then run `taskview.py resume` (`--status` when the hook did not inject `STATUS.md`). Read more only with `taskview.py section`, and only what the next step needs: first the notes section `STATUS.md` names for it. A `Held by:` line is named in one line; it does not stop the work. When `resume` exits with `No task:` and `taskview.py list --pick` prints open tasks, run `actions/switch.md` without a slug.
2. When `resume` prints a `Session name:` line (in the Claude desktop app), do what it says before anything else, loading the two tools through ToolSearch when they are deferred. It names the session after the task; a title the user set stays. The desktop app sends its generated title as the session name, so the hook's title never replaces it there.
3. Check git branch, sha and working tree against `STATUS.md`. Name any difference. When the `Worktree:` line of `STATUS.md` names another checkout than the session's (the hook then adds a `Checkout:` line), read and edit files and run commands in that checkout, by absolute path, and name it in every report.
4. If the current phase has no steps, apply the planning gate. Otherwise run the `phase start` a `! Phase:` line asks for, then state the next step in one line and run it within the autonomy in `PLAN.md`.

## Step end

After a step's check passes: tick the step, triage the inbox (§ Inbox); in a build phase, run `taskview.py gate` and run the gate it asks for (§ Phases, Review gates); commit when `Commit: at step end` (push when `Push: yes`), so the gate's fixes go into the step's commit; at the last step of a phase, after its gate, run `taskview.py phase close <n>`; save when `Sync: at step end`, then halt or continue by the autonomy. The report names the position, what changed, the check result and the next step, and the commit only when one was made or its message is due. A report or decision that adds, splits or drops steps also states the new `Remaining:` total and the old one, so the user sees an estimate grow when it grows. This report, and every other report, save message and question of this skill, meets the `writing-standards` rule where it is installed, written for the person in the conversation; help pages stay as § Help says.

## Save

Run at the end of a step or phase, when a context-size note appears, or before `/clear`.

1. `git status --short` and `git log --oneline -3`.
2. Run `taskview.py minutes`, then append one `LOG.md` line: `date | phase.step | <minutes> min | what | result | commit or uncommitted`, at most 160 characters. Details go to the notes files.
3. Move the step's findings to `notes/<step>.md`, task-wide findings and measurements to `NOTES.md`; tick finished steps and phases in `PLAN.md`; record any decision change with its date. A decision that only one step depends on goes to that step's notes file when the step closes; `PLAN.md § Decisions` keeps goal, scope, approach and decisions later steps rely on. After `taskview.py phase close`, which counts the steps in the plan, move the plan text of the finished phase from `PLAN.md` to `notes/<phase>.md`, keeping its one-line entry, so the plan stays under about 30 KB.
4. When the user's instructions say where learned preferences go at a save, move them there; otherwise leave memory files alone.
5. Overwrite `STATUS.md` last, so `taskview.py state` reads the save as fresh: updated time, branch and sha, `Worktree:` (the absolute path of the checkout the task edits), phase and step, `State:`, `Remaining:` (the sessions left per open phase, gates included, from the steps' estimates and the measured `LOG.md` sessions of earlier steps of the same kind), what got done, the one next step with the notes section it needs (`notes/<step>.md § <heading>`), and under "Blocked by" only questions already asked and still unanswered. `State:` is `awaiting-approval` when the report waits for the user's approval (planning gate, research approach), `mid-step` when the step's check has not passed yet, otherwise `halted`. No phase list and no text copied from the plan.
6. Give the commit message when one is due and `Commit: on request`. When the session stops for its context, end it as § New session says; otherwise propose no new session.

## New session

`/hey-lets-work-fresh-session` is a command of the `hey-lets-work-plugin` plugin: it saves when the task files are behind the work, clears the context and runs `/hey-lets-work continue` in the fresh session. Without the plugin: `/hey-lets-work-save`, `/clear`, `/hey-lets-work-pickup`. In a session that starts fresh, such as after a restart, `/hey-lets-work-pickup` resumes the task directly.

**Stop for the context:** only a note about the context size stops a session for its context. Until one appears, go on in this session as far as the autonomy allows, also after task setup, an approval, a commit, an answer and a step or phase end. Never propose a new session, stop or cut work short because the next step might not fit: the size of a step is known only once it is done, and a step may end in the next session.

- On a note that asks to finish the change in hand: finish that change in all files that belong to it and run its check. The next change, check or file reading belongs to the next session, since it is a clean point to continue from.
- On any other note about the context size: finish the current edit and run its check if it is short.

Then run § Save and stop. When the step is not finished, the next step in `STATUS.md` is the one action that comes next, replaced at every save; never a numbered list of parts, since such lists grow inside a step where no gate sees them. After § Save:

- `Sessions: auto`, the autonomy goes on past this point, nothing from this session waits for the user or someone else (a question, an important note or warning, a plan or scope change, a bug found on the way, a manual check), and no check or background run of this session is still going: run `taskview.py handoff` as the session's last command and post one line, `Session done at <position>; the next one starts automatically.`, and nothing else. When `handoff` refuses, post its reason and the line below instead.
- Otherwise: post what waits for the user, then one line: `Run /hey-lets-work-fresh-session to continue in a fresh context.`
