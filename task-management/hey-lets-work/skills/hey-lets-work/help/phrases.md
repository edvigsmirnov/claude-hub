hey-lets-work phrases: plain requests that work like commands.

## Notes
- "add to plan: ...", "note: ...", a play report: goes to the plan's
  inbox and the current step goes on. At the step end each note moves
  into the step or phase it belongs to; a note no phase covers is asked
  about. The step report says where each note went.
- "from now on ...": becomes a decision of the plan at once.

## Running the plan
- "plan the next phase": writes the steps with their checks, then stops.
  The last line says how they will run, for example "Runs
  halt-per-phase: 6.1-6.8 without stops; say 'per step' to change."
- "approve", "approve, halt after each step": accepts the steps; the
  reply sets how they run.
- "where were we": shows where the task stands and the next step,
  without running it. `/hey-lets-work-plan` opens the plan panel, which
  shows the same beside the chat.
- "switch to fix-login": this session works on that task from now on;
  other sessions in the folder keep theirs.
- "commit and save": needed only when the plan says
  `Commit: on request`.

## Words
- inbox: the plan's list of notes that arrived during a step.
