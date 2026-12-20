hey-lets-work gates: review gates, follows: and research:, phase records.

## Build entries
- Every build phase and step names follows: [file:line], the code or
  work it repeats, or research: [id], the research that settled it.
- Research comes first when no pattern settles it, a pattern meets a
  new context, its size is unknown, only trying shows cause and effect,
  a second fix hits the same symptom, or it touches a whole system.

## Review gates
- A build phase ends with a review of its changes since the last gate:
  /hey-review-my-code for code, /hey-review-my-work for other work.
- A gate also runs mid-phase when the change since the last gate needs
  more than one review session by hey-review-my-code's estimate, which
  sizes code only: other work gets its gate at the phase end.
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
