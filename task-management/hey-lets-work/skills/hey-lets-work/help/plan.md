hey-lets-work plan: the header lines of PLAN.md that set how a task runs.

## Header
```
Approach: standard
Autonomy: research, design: run-to-done; build: halt-per-step
Commit: at step end; Push: yes
Sync: at step end
First estimate: ~60 min in 4 phases (2026-01-15)
Sessions: auto
Review fixes: ask
Readers: developers, later readers
```

## Lines
- Approach: the phase list's shape, see `/hey-lets-work help approach`
- Autonomy: where the work stops, per phase kind: plan-only, halt-per-step,
  halt-per-phase or run-to-done. At a stop, "go on" starts the next one.
- Commit: `at step end` or `on request` (waits for "commit"); Push: yes/no
- Sync: `at step end` or `on request` (waits for `/hey-lets-work-save`)
- First estimate: written at setup; an added phase is compared with it.
- Sessions: `auto` starts the next session by itself and keeps questions
  for the next stop; `auto, max 5`: 5 in a row; `manual` (default) waits.
- Review fixes: `ask` (default) stops after a review with findings, so you
  pick what to fix; `auto` fixes them and goes on.
- Readers: who reads the texts the task writes; asked at setup when the
  `writing-standards` rule is installed.
- Decide by (a section): criteria Claude applies instead of asking you. Its
  first line, "Good enough when", sets the bar at which a result is done.
