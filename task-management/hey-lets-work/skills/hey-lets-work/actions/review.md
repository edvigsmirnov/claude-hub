# Review gates and the review phase

Read this when `taskview.py gate` says due, and before a review phase runs.

## Review phase

Check the work against Done when, run the review skill for the kind of change (§ Review gates) and the repository's lint. It plans only the checks that `taskview.py check list` shows as changed or that never ran. It reviews only the files that `check list` shows as changed since their phase's last gate, plus the seams between gated parts (calls, formats and records that cross two phases) and the done-when items; a gate's review is never repeated for unchanged files. The plan keeps its review phase unless `Approach:` places the review elsewhere (§ Approach of `actions/plan.md`).

## Review gates

A build phase ends with a review gate over the changes since its last gate, or since its start: `hey-review-my-work`, which reviews code and other work alike, with findings fixed or listed. It runs once, after the phase's last step, since code reviewed earlier is often rewritten by a later step; until then each step's own check (tests, probes) covers the work. A step added before the gate moves the gate behind it; a step added after the gate gets a gate over its own changes once every step is closed again. A change larger than one review session does not bring the gate forward: `hey-review-my-work` splits it into sessions. Each gate is recorded with `taskview.py gate record`. A plan whose `Approach:` says `review: none (<reason>)` runs no gates; `review: in <task or phase>` moves them there. A gate is an action at § Step end of `SKILL.md`, not a numbered step, and the step budget does not apply to it: the review skill plans its own sessions. While a gate review runs, `STATUS.md` `State:` is `mid-step` with the next step "finish the gate review of phase <n>".

## Helper

- `gate [--phase <n>]` (default the current phase): prints `gate: not due (phase <n> has no steps yet)` before the phase is planned and `gate: not due (open steps: ...)` while a step of the phase is open. Once every step is closed, it sizes the change since the phase's last review gate (else since its start) with `hey-review-my-work`'s `review.py estimate`, which counts code, documents, data and images together, and prints `gate: due at phase end (<s> review sessions since <base>: code ~<c>, other work ~<w> tokens)`, the reason in place of the size when there is no estimate, followed by the line that names this file, or `gate: not due (no code or other work ...)`. It prints `gate: none (<reason>)` for a phase that is not build or a plan whose `Approach:` places the review elsewhere. `gate record "<verdict>" <scope paths> [--phase <n>]`: records a gate as check `review gate <phase>` with the working-state tree it reviewed, kept by a `refs/hey-lets-work/<slug>/gate-<phase>-<n>` ref, so the next gate starts from it.
