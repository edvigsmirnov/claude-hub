hey-review-my-work: review code, docs and data; report proven findings.

## Commands
```
/hey-review-my-work                Start, continue or fix a review.
/hey-review-my-work [target]       Review what the words name.
/hey-review-my-work continue       Go on with the open review.
/hey-review-my-work-fix [IDs]      Apply the fix patches of the last review.
/hey-review-my-work-fresh-session  Clear the context, continue the review.
/hey-review-my-work-finish         Archive the review, remove its copies.
/hey-review-my-work auto on|off    Start each next session by itself.
/hey-review-my-work help [topic]   Show this page or a topic.
```

## Words
- [target]: in words: my branch, all code, the structure, docs/design,
  MR 42, since a1b2c3d. Add task: PROJ-101 to check it against a ticket.
- finding: a problem the review proved: code by running it, other work
  by a run, a calculation or a quote. Its ID is area letter and number.
- [IDs]: finding IDs such as B1 D2, or all; without them it asks.
- fix patch: a saved fix of one finding; files change only once applied.

## Examples
```
/hey-review-my-work my branch, task: PROJ-101
/hey-review-my-work-fix B1 D2
```

Topics: areas, fields, sessions.
