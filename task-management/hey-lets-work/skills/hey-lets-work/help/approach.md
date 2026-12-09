hey-lets-work approach: how much research and design come before code.

## Values
```
standard   research, design, build phases, review (default)
per-phase  research and design before every build phase, review last
per-step   as per-phase, and each build step writes its research and
           design notes before its code
custom: research, build, build, review
           your own phase list
```

## Review
Add `; review: in full-review (one review after the rework)` or
`; review: none (reason)` after the value to drop the review phase.

## Defaults
First match wins: your request, the index task's Approach and Autonomy
lines for its phase tasks, `.claude/workflow.md`, then standard. A
change during the task takes effect at the next phase planning.
