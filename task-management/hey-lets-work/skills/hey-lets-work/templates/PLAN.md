# <Title>

Ticket: <key or link, or "none"; a phase task of a long project adds its index, e.g. "none (index phase 7)">
Autonomy: <per phase kind, e.g. "research, design: run-to-done; build: halt-per-step">
Commit: <at step end | on request>; Push: <yes | no>
Sync: <at step end | on request>

## Goal

<What is true when this is done, in user-visible terms.>

## Scope

- In: <...>
- Out: <non-goals>

## Done when

- <observable check>

## Verify

- <commands: compile, tests, diagnostics, scripted check in the app>

## Existing code it attaches to

- <file or symbol>: <how the change uses it>

## Decide by

- Good enough when: <the bar a result must meet, in the user's terms, e.g. "believable to a player", not measured targets>
- <criterion that settles choices without asking, e.g. no duplication, contract parity, 60 fps on the target GPU>

## Decisions

- <YYYY-MM-DD> <decision> — <one-line reason>

## Phases

<!-- kind: research | design | build | review; steps are added by the planning gate when a phase starts -->
1. [ ] research — <topic>: <approach and references in notes/1.md> — check: <user approves the approach>
2. [ ] build — <phase>: <outcome> — check: <how>
   - 2.1 [ ] <step> — check: <how>, about <expected duration>
3. [ ] review — done-when, `hey-review-my-code`, lint — check: findings fixed or listed

## Inbox

<!-- YYYY-MM-DD <note, play report or idea>; triaged at each step end, the rest sorted at the next phase planning -->
