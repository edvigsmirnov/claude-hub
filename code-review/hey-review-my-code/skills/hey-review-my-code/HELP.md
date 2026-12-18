hey-review-my-code: review code changes and report only proven findings.

## Commands
```
/hey-review-my-code                Start, continue or fix a review.
/hey-review-my-code [target]       Review the code the words name.
/hey-review-my-code continue       Go on with the open review.
/hey-review-my-code-fix [IDs]      Apply the fix patches of the last review.
/hey-review-my-code-fresh-session  Clear the context, continue the review.
/hey-review-my-code-finish         Archive the review, remove its worktrees.
/hey-review-my-code auto on|off    Start each next session by itself.
/hey-review-my-code help           Show this page.
```

## Words
- [target]: what to review, in words: my branch, all code, src/auth,
  MR 42. Add task: PROJ-101 to check it against what its ticket asks.
- finding: a problem the review proved by running code. Its ID is the
  area letter and a number, such as B1 (correctness) or D2 (design).
- [IDs]: finding IDs such as B1 D2, or all; without them it asks.
- fix patch: a saved fix of one finding; files change only once applied.
- fresh-session: for a review too large for one session; with auto on,
  each next session starts by itself and stops when you are needed.

## Examples
```
/hey-review-my-code my branch, task: PROJ-101
/hey-review-my-code-fix B1 D2
```
