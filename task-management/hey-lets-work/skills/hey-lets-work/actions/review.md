# Review gates and the review phase

Read this when `taskview.py gate` says due, and before a review phase runs.

## Review phase

Check the work against Done when, run the review skill for the kind of change (§ Review gates) and the repository's lint. It plans only the checks that `taskview.py check list` shows as changed or that never ran. It reviews only the files that `check list` shows as changed since their phase's last gate, plus the seams between gated parts (calls, formats and records that cross two phases) and the done-when items; a gate's review is never repeated for unchanged files. The plan keeps its review phase unless `Approach:` places the review elsewhere (§ Approach of `actions/plan.md`).

## Review gates

A build phase ends with a review gate over the changes since its last gate, or since its start: `hey-review-my-work`, which reviews code and other work alike, with its findings handled by § Fixes. It runs once, after the phase's last step, since code reviewed earlier is often rewritten by a later step; until then each step's own check (tests, probes) covers the work. A step added before the gate moves the gate behind it; a step added after the gate gets a gate over its own changes once every step is closed again. A change larger than one review session does not bring the gate forward: `hey-review-my-work` splits it into sessions. Each gate is recorded with `taskview.py gate record`. A plan whose `Approach:` says `review: none (<reason>)` runs no gates; `review: in <task or phase>` moves them there. A gate is an action at § Step end of `SKILL.md`, not a numbered step, and the step budget does not apply to it: the review skill plans its own sessions. While a gate review runs, `STATUS.md` `State:` is `mid-step` with the next step "finish the gate review of phase <n>".

## Fixes

The review reports its findings and saves their fixes as patches; `Review fixes:` in the plan header says who decides on applying them, for gates and the review phase alike. The autonomy and `Sessions: auto` do not decide it.

- `ask`, also without the line: apply nothing. A review with findings or open questions stops the task there: § Save with `State:` `awaiting-approval`, the next step "apply the fixes the user picks from the review of phase <n>" and the findings under `Blocked by`; then post the review's chat summary, which lists each finding with its ID and effect, and ask which ones to fix. No `gate record`, no `phase close`, no commit and no `handoff` before the answer. After it, apply the picked fixes, record the gate with what was fixed and what was declined, and go on by the autonomy.
- `auto`: apply every fix with a saved patch, rerun the checks, record the gate and go on. An open question of the review, a finding without a verified fix and a fix that changes the task's scope or a recorded decision still wait for the user as under `ask`; the report lists what was fixed.

A review without findings and questions needs no answer: record the gate and go on.

## Helper

- `gate [--phase <n>]` (default the current phase): prints `gate: not due (phase <n> has no steps yet)` before the phase is planned and `gate: not due (open steps: ...)` while a step of the phase is open. Once every step is closed, it sizes the change since the phase's last review gate (else since its start) with `hey-review-my-work`'s `review.py estimate`, which counts code, documents, data and images together, and prints `gate: due at phase end (<s> review sessions since <base>: code ~<c>, other work ~<w> tokens)`, the reason in place of the size when there is no estimate, followed by the line that names this file and the line that says who decides on the fixes, or `gate: not due (no code or other work ...)`. It prints `gate: none (<reason>)` for a phase that is not build or a plan whose `Approach:` places the review elsewhere. `gate record "<verdict>" <scope paths> [--phase <n>]`: records a gate as check `review gate <phase>` with the working-state tree it reviewed, kept by a `refs/hey-lets-work/<slug>/gate-<phase>-<n>` ref, so the next gate starts from it.
