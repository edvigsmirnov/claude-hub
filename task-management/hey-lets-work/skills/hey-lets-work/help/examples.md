hey-lets-work examples: typical task flows.

## One ticket on one branch
```
/hey-lets-work-start PROJ-101
```
Claude proposes goal, scope and done-when, names the approach and asks
what the code cannot answer. Reply, for example: "halt per phase,
commit at step end, no push". It lists the steps of each new phase and
waits for "approve". At a stop, reply "go on" for the next phase or
step. When Claude says the context is full:
```
/hey-lets-work-fresh-session
```
When everything is done:
```
/hey-lets-work-finish
```

## Several tickets in one task
```
/hey-lets-work-start cleanup "PROJ-201, PROJ-202, PROJ-203: one cleanup"
```
One phase per ticket, so each ticket can close on its own.
## No ticket
```
/hey-lets-work-start feature-x "What the feature does, what is wrong"
```
Reply "per step" for research and design notes before each build step.
