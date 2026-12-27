# <Title>

Ticket: <key or link, or "none"; a phase task of a long project adds its index, e.g. "none (index phase 7)">
Approach: <standard | per-phase | per-step | custom: <kinds in order>>, optionally "; review: in <task or phase> (<reason>)" or "; review: none (<reason>)"
Autonomy: <per phase kind, e.g. "research, design: run-to-done; build: halt-per-step">
Commit: <at step end | on request>; Push: <yes | no>
Sync: <at step end | on request>
First estimate: ~<minutes> min in <n> phases (<YYYY-MM-DD>), Claude's working time; written at setup, never changed
Sessions: <manual | auto>, optionally "auto, max <n>" (automatic sessions in a row; without it no limit)
Review fixes: <ask | auto>
Worktree: <absolute path> on `<branch>`; only when the task has its own worktree
Readers: <who reads the texts the task writes, e.g. "developers, later readers">; only when the `writing-standards` rule is installed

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

<!-- kind: research | design | build | review; the phase list follows Approach; steps are added by the planning gate when a phase starts -->
<!-- per-phase and per-step: research and design phases before every build phase -->
<!-- per-step: every build step writes notes/<step>.md § Research and § Design (templates/STEP.md) before its first source edit -->
<!-- build: every build phase and step names follows: <file:line> (the pattern it repeats) or research: <id>; research comes first when actions/plan.md § Pattern or research says so; one step of each build phase holds the words "review gate" (actions/plan.md § Review in the plan) -->
1. [ ] research (depth: <code | practice | deep>) — <topic>: <approach and references in notes/1.md> — check: <user approves the approach>
2. [ ] build — <phase>: <outcome> — research: 1 — check: <how>
   - 2.1 [ ] <step> — follows: <file:line> — Claude ~<minutes or rounds> — check: <how>, run ~<minutes>
   - 2.2 [ ] Review of the phase — review gate — check: findings fixed or listed
3. [ ] review — done-when, changes since the gates and where phases meet, lint — check: findings fixed or listed

## Inbox

<!-- YYYY-MM-DD <note, play report or idea>; triaged at each step end, the rest sorted at the next phase planning -->
