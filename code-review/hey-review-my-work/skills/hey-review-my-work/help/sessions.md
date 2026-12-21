hey-review-my-work sessions: reviews larger than one session.

## Commands
```
/hey-review-my-work-fresh-session  Clear the context, continue the review.
/hey-review-my-work auto on|off    Start each next session by itself.
```

## Words
- session: a large review reads its parts over several sessions. The
  setup names how many.
- stop: a session stops between two parts before its context fills,
  and says which session it was.
- fresh-session: clears the context and continues the open review.
  Without the plugin: /clear, then /hey-review-my-work continue.
- auto on: each next session starts by itself. It stops when you are
  needed (a question, a warning, a manual check), after a session
  without progress, and after 20 sessions in a row.
- auto off: the default; you start each next session yourself.
