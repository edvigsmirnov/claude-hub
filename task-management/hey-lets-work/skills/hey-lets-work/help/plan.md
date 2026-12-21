hey-lets-work plan: the header lines of PLAN.md that set how a task runs.

## Header
```
Approach: standard
Autonomy: research, design: run-to-done; build: halt-per-step
Commit: at step end; Push: yes
Sync: at step end
Sessions: auto
Readers: developers, later readers
```

## Lines
- Approach: the shape of the phase list, see `/hey-lets-work help
  approach`. Say "per phase", "per step" or list your own phases.
- Autonomy: where the work stops, per phase kind: plan-only, halt-per-step,
  halt-per-phase or run-to-done. `/hey-lets-work` resumes without a go.
- Commit: `at step end` or `on request` (waits for "commit"); Push: yes/no
- Sync: `at step end` saves the task after each step, `on request`
  waits for `/hey-lets-work-save`.
- Sessions: `auto` starts the next session by itself when one fills its
  context; `manual` (default) waits for you. `auto, max 5` caps a row.
- Readers: who reads the documents, comments and commits the task writes;
  asked at setup when the `writing-standards` rule is installed.

## Decide by
The plan's Decide by section lists criteria Claude applies instead of
asking you, such as "no duplication". Its first line, "Good enough
when", sets the bar at which a result is done.
