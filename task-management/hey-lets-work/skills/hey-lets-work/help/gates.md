hey-lets-work gates: review gates, follows: and research:, phase records.

## Build entries
- Every build phase and step names follows: [file:line], the code or
  work it repeats, or research: [id], the research that settled it.
- Research comes first when no pattern settles it, a pattern meets a
  new context, its size is unknown, only trying shows cause and effect,
  a second fix hits the same symptom, or it touches a whole system.

## Review gates
- A build phase has one review of its changes, by /hey-review-my-work,
  for code and other work alike. The plan names it, in the closing step
  or as a step of its own, so the plan panel shows it.
- Steps added after the review get one of their own.
- Fixes wait for your answer unless the plan says `Review fixes: auto`.
- The review phase covers only what changed since the gates, plus where
  phases meet. `review: none (reason)` in Approach turns gates off.

## Commands (taskview.py)
```
gate [--phase N]           whether a review gate is due now
gate record VERDICT PATHS  record a gate and the tree it reviewed
phase start N [--at REF]   record phase N's start and planned steps
phase close N              record phase N's close and final steps
```

## Files
- checks.jsonl: slow check runs, and gate records with their tree.
- phases.jsonl: phase starts and closes, planned and final step counts.
