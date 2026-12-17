hey-lets-work plan: the header lines of PLAN.md that set how a task runs.

## Header
```
Approach: standard
Autonomy: research, design: run-to-done; build: halt-per-step
Commit: at step end; Push: yes
Sync: at step end
Sessions: auto
```

## Lines
- Approach: the shape of the phase list, see `/hey-lets-work help
  approach`. Say "per phase", "per step" or list your own phases.
- Autonomy: where the work stops, per phase kind: plan-only,
  halt-per-step, halt-per-phase or run-to-done. After a stop,
  `/hey-lets-work` starts the next step without asking for a go.
- Commit: `at step end` commits after each passed check, `on request`
  waits for "commit". Push: yes or no.
- Sync: `at step end` saves the task after each step, `on request`
  waits for `/hey-lets-work-save`.
- Sessions: `auto` starts the next session by itself when one fills its
  context; `manual` (default) waits for you. `auto, max 5` caps a row.

## Decide by
The plan's Decide by section lists criteria Claude applies instead of
asking you, such as "no duplication" or "60 fps on the target
hardware". Its first line, "Good enough when", sets the bar at which a
result is done.
