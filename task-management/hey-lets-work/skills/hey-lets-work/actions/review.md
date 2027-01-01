# Review gates and the review phase

Read this when `taskview.py gate` says due, and before a review phase runs.

## Review phase

Check the work against Done when, run the review skill for the kind of change (§ Review gates) and the repository's lint. It plans only the checks that `taskview.py check list` shows as changed or that never ran. It reviews only the files that `check list` shows as changed since their phase's last gate, plus the seams between gated parts (calls, formats and records that cross two phases) and the done-when items; a gate's review is never repeated for unchanged files. The plan keeps its review phase unless `Approach:` places the review elsewhere (§ Approach of `actions/plan.md`).

## Review gates

A build phase has a review gate over the changes since its last gate, or since its start: `hey-review-my-work`, which reviews code and other work alike, with its findings handled by § Fixes. It runs once, in the step that names it (§ Review in the plan of `actions/plan.md`), at the end of the phase, since code reviewed earlier is often rewritten by a later step; until then each step's own check (tests, probes) covers the work. A step added before the gate that changes the work goes ahead of the step that names the gate; steps added after the gate get a gate over their own changes, in a step that names it. A change larger than one review session does not bring the gate forward: `hey-review-my-work` splits it into sessions. Each gate is recorded with `taskview.py gate record`, after the review of its applied fixes (§ Review of the applied fixes). A plan whose `Approach:` says `review: none (<reason>)` runs no gates; `review: in <task or phase>` moves them there. The step that names the gate stays open until the gate is recorded, also while its fixes wait for the user or for their own review, so the plan panel shows it as the current step. The step budget does not apply to the review: the review skill plans its own sessions. While a gate review runs, `STATUS.md` `State:` is `mid-step` with the next step "finish the gate review of phase <n>" and the id of its step.

With `Sessions: auto`, a gate or the review phase sets the review up without questions: the plan already names the scope (the change since the last gate) and the goal (the phase's outcome and done-when items). Step 8 of `flows/setup.md` in the `hey-review-my-work` skill names the answer each setup question gets.

## Fixes

The review reports its findings and saves their fixes as patches; `Review fixes:` in the plan header says who decides on applying them, for gates and the review phase alike. The autonomy and `Sessions: auto` do not decide it.

- `ask`, also without the line: apply nothing. A review with findings or open questions stops the task there: § Save with `State:` `awaiting-approval`, the next step "apply the fixes the user picks from the review of phase <n>" and the findings under `Blocked by`; then post the review's chat summary, which lists each finding with its ID and effect, and ask which ones to fix. No `gate record`, no `phase close`, no commit and no `handoff` before the answer. After it, apply the picked fixes and go on with § Review of the applied fixes. When the user declines all of them, record the gate with that and go on by the autonomy.
- `auto`: apply every fix with a saved patch, rerun the checks and go on with § Review of the applied fixes. An open question of the review, a finding without a verified fix and a fix that changes the task's scope or a recorded decision still wait for the user as under `ask`; the report lists what was fixed. With `Sessions: auto` they go to the list of § For the user in `SKILL.md` instead, the gate record names them as open, and the work goes on, unless one is a blocker or a later step rests on it: then that step waits.

A review without findings and questions needs no answer: record the gate and go on.

## Review of the applied fixes

Fixes are new work, and a fault in one shows only when somebody reviews them. So after a gate review or the review phase had fixes applied, one review of the whole applied change runs before `gate record`, `step close`, `phase close`, the commit and the end of the task, under `ask` and `auto` alike. It is § 8 of the `hey-review-my-work` skill (`init --fixes`), covers the fixes of all findings and the changes from the user's answers together, and runs once: its own fixes are handled by § Fixes, and no review follows them.

1. It runs in a fresh session, since the session that wrote the fixes reads what it meant. After the fixes are applied and their checks pass, run § Save of `SKILL.md` with `State:` `mid-step` and the next step "review the applied fixes of phase <n>: `/hey-review-my-work the applied fixes`" (its `continue` would first ask about findings left open), then end the session as § New session of `SKILL.md` says after a save. A halt in the autonomy does not hold it back: the review belongs to the step that is open.
2. The next session runs that review, then § Fixes for its findings.
3. After a gate review, record the gate with the verdicts of both reviews and what was fixed and declined, over the scope of the first review and every file the fixes changed; a review phase has no gate to record. Then commit, close the step and go on by the autonomy.

When `hey-review-my-work` is not installed, another reviewer's fixes get the same: read the whole applied diff once in a fresh session before the gate is recorded.

## Helper

- `gate [--phase <n>]` (default the current phase): prints `gate: not due (phase <n> has no steps yet)` before the phase is planned and `gate: not due (open steps: ...)` while a step ahead of the one that names the review is open. Once that step is next, or every step is closed, it sizes the change since the phase's last review gate (else since its start) with `hey-review-my-work`'s `review.py estimate`, which counts code, documents, data and images together, and prints `gate: due in step <id>` or, when no open step names the review, `gate: due at phase end` with the size `(<s> review sessions since <base>: code ~<c>, other work ~<w> tokens)`, the reason in place of the size when there is no estimate, followed by the line that names this file and the line that says who decides on the fixes, or `gate: not due (no code or other work ...)`. It prints `gate: none (<reason>)` for a phase that is not build or a plan whose `Approach:` places the review elsewhere. `gate record "<verdict>" <scope paths> [--phase <n>]`: records a gate as check `review gate <phase>` with the working-state tree it reviewed, kept by a `refs/hey-lets-work/<slug>/gate-<phase>-<n>` ref, so the next gate starts from it.
