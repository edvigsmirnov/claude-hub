hey-review-my-work: review non-code work and report only proven findings.

## Commands
```
/hey-review-my-work                Start, continue or fix a review.
/hey-review-my-work [target]       Review the work the words name.
/hey-review-my-work continue       Go on with the open review.
/hey-review-my-work-fix [IDs]      Apply the fix patches of the last review.
/hey-review-my-work-finish         Archive the review, remove its copies.
/hey-review-my-work help           Show this page.
```

## Words
- [target]: in words: my branch, docs/design, the whole project, since
  a1b2c3d. Add task: PROJ-101 to check it against what its ticket asks.
- field: what the work belongs to, such as level design or economy. Its
  criteria come from the field's own sources; once you approve them they
  are saved in .claude/review-criteria/ and reused.
- finding: a problem the review proved by a run, a calculation or a
  quote. Its ID is the area letter and a number, such as C1.
- needs your judgement: criteria only you can apply; never findings.
- [IDs]: finding IDs such as C1 E2, or all; without them it asks.

## Examples
```
/hey-review-my-work docs/design, task: PROJ-101
/hey-review-my-work-fix C1 E2
```
