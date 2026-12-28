hey-review-my-work sessions: long reviews and parallel sessions.

## Commands
```
/hey-review-my-work-fresh-session  Clear the context, continue the review.
/hey-review-my-work-plan           Show the plan of the open review.
/hey-review-my-work auto on|off    Start each next session by itself.
/hey-review-my-work take           Take over a review another session holds.
```

## Words
- session: a large review reads its parts over several sessions. The
  setup names how many.
- stop: a session stops between two parts before its context fills,
  and says which session it was.
- fresh-session: clears the context and continues the open review.
  Without the plugin: /clear, then /hey-review-my-work continue.
- auto on: each next session starts by itself, also while fixes are
  applied. It stops when it cannot go on without you, after a session
  that saved nothing new, and at your limit (`auto on 5`: 5 in a row).
- auto off: the default; you start each next session yourself.
- plan panel: the parts done, in work and ahead, and how many fixes are
  ready, beside the chat. Opens by itself from two sessions on; under
  144 columns it is one line.
- fixes review: once fixes are applied, a fresh session reviews them all.
- held: a review another Claude Code session in this folder works on.
  Each session sees only its own review, and a new one leaves it open.
- take: moves a held review to this session, for example from a chat
  you left open. The other session no longer sees it.
