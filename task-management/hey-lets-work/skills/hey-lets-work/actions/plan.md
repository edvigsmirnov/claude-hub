# Plan phases and steps

Read this before a phase or step is written, added, split or dropped, and when the current phase has no steps.

## Planning gate

When a phase starts and `PLAN.md` does not split it into steps, each with its own check and small enough for one session, first place the inbox items (§ Inbox of `SKILL.md`), then write those steps into the plan, a research step with its depth (§ Research depth of `actions/research.md`), show them all as § Approval of `SKILL.md` says and stop with no code. The text shown ends with one line on how the steps will run under the plan's autonomy, for example "Runs halt-per-phase: 6.1–6.8 without stops; say 'per step' to change." The user approves them and may change the run mode in the reply. A step's check line names, per slow check, the earlier run it reuses or the changed paths that make it run again. A phase line written at task start names what the phase must prove (done-when items), not a list of check runs. On approval, run `taskview.py phase start <n>`.

With `Sessions: auto`, the text shown also lists what the steps will need from the user while nobody may be there: actions that need permission (a heavy build, an install, a push, a deletion, a command an earlier session was refused) and things only the user can provide (a connected device, a login, a closed program). The approval of the steps covers the listed actions; record them as a dated decision, `Approved (user): <actions>`. A permission check may still refuse an action in a later session, which does not see this chat: for an action that will run then, offer the user the permission rule that allows exactly it.

Each step in the plan names Claude's working time for the step and its check's run time. Claude's working time is its own pace, never a human developer's, which runs 3 to 13 times longer; it comes from `<claude dir>/hey-improve/estimates.md` when that file exists (measured times per phase kind) and from the task's `LOG.md` minutes; a step that ends on the user's judgement (visual tuning, feel) names feedback rounds instead.

## Review in the plan

A build phase that gets a review gate (§ Review gates of `actions/review.md`) names it in one of its steps from the planning gate on, since the user follows the plan and its panel: a review that no step names runs while every step is ticked. Choose the place by the phase:

- In the closing step, when that step already checks the whole phase and the review is small; the review comes last in it. The step's name says both, for example "Phase check and review".
- As a step of its own after the closing step, when the review is likely to need a session of its own.
- As a step of its own before the closing step, when that step only measures or tries out the result (a coverage run, a play test) and should see the reviewed code.

The step's text holds the words "review gate" as an item of their own, set off by dashes, commas or semicolons, by which `taskview.py` tells it from a step that only mentions a review gate, for example `- 2.5 [ ] Review of the phase — review gate — check: findings fixed or listed`. Such a step needs neither `follows:` nor `research:`. No step names a review when `Approach:` places it elsewhere or drops it. `taskview.py` prints a `! Review:` line for a build phase whose steps leave the review out: add it to the plan before the next step and name the change in the next report.

## Pattern or research

Every build phase and build step names, before its check, either `follows: <file:line>` (the existing code or work whose pattern it repeats) or `research: <id>` (the closed research or design entry, or the step's own `notes/<step>.md § Research` under `per-step`, that settled it). It needs research when any of these holds: no pattern in the repository settles it; it reuses a pattern in a new context (engine version, platform, scale, data shape); its size or approach is unknown, with no earlier step of the same kind; cause and effect show only by trying (the research is then a time-boxed probe); a second fix hits the same symptom (§ Phases, Cause over symptom, of `SKILL.md`); it touches a whole system. The planning gate writes the missing research step before the entry.

## Expensive decisions

A decision is expensive to reverse when later steps build on it, or when a format, an interface or behaviour the user sees depends on it. A design, and a planning gate whose phase has no design phase before it, lists these decisions in its report, one line each, with the basis: a line of the goal, a measurement, a source opened in the task, or an assumption. The size or structure of the existing code is no basis alone, since the user of the result never meets it. Behaviour the user sees that the goal does not name is Claude's own choice, also when research or an earlier phase chose it: its line says so and names the other behaviour the goal allows, so the approval settles it. Any other assumption gets a trial on a real case before a step builds on it: in the design phase when the trial needs no source edit, else as the first step of the build phase. A trial that contradicts the assumption brings the decision back to the user.

## Growth

A phase that adds work to the task is written into the plan only after the user chose it through AskUserQuestion: go on with the new total, cut other work for it, or finish the task without it. The question shows what `taskview.py growth` prints (first estimate, time spent, phase count) and the new total: the time spent plus the minutes left with the added phase. A phase that only splits planned work is not asked; its report states the same figures. `First estimate:` is written once at setup and never changed, since growth is measured against it.

`taskview.py growth` prints the plan's `First estimate:` line, the minutes logged in `LOG.md` with the count of entries without a time, and the phase count.

## Numbering

Phases are integers in run order, steps `<phase>.<n>`; no third level and no letter suffixes. Work inside one step that closes in the same session is an unnumbered checklist under the step. A step with more work than one session holds is replaced by new steps; a group of steps with its own goal becomes its own phase (its own task when it spans many sessions); a phase holds at most 12 steps, closed and dropped ones included (a default without a measured source; `taskview.py phase` records planned and final step counts per phase so it can be tuned). The cap holds whenever steps change, not only at planning: the planning gate splits a phase planned with more, and an added or split step that would pass the cap moves a group of steps with its own goal into a new phase instead, since single additions are how a phase grows past its size. `taskview.py resume` and `state` warn about an open phase over the cap. An added or split entry renumbers the open entries after it and updates every reference to them in `PLAN.md` and the open notes; the change is a dated decision with the old and new ids. Closed entries and their notes files keep their ids. A phase or step that is dropped or moved to another task stays in the list marked `[-]` with the reason or the new place, so the numbers stay without gaps. `taskview.py resume` prints the position and warns about open ids outside this format and about gaps.

## Approach

`Approach:` in the plan header sets the shape of the phase list and how much research and design comes before code:

- `standard` (default): research and design for the whole task, then the build phases, then review.
- `per-phase`: every build phase follows its own research and design phases; review last.
- `per-step`: the phases of `per-phase`, and every build step does its own research and design before its first source edit (§ Step research and design of `actions/research.md`).
- `custom: <kinds in order>`, for example `custom: research, build, build, review`: the user's own phase list, with the kinds of § Phases of `SKILL.md`.

A review placed elsewhere is a suffix with its reason: `; review: in <task or phase> (<reason>)` or `; review: none (<reason>)`. The plan then has no review phase.

**Defaults**, first match wins: the request, the index task's `Approach:` and `Autonomy:` header lines for its phase tasks, `.claude/workflow.md`, then `standard`. A change of approach during the task is a dated decision; the next phase planning adds the research and design phases it needs to the open phases, renumbered by § Numbering.
