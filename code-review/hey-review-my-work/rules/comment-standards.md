# Comment standards

Every comment written or changed meets these criteria, in any language, and those of `writing-standards` where that
rule is installed. The repository's own comment conventions and lint win where they differ.

1. **Purpose**: a comment states what the code cannot show: why a choice was made, a workaround, an order that
   matters, a warning about code that looks removable, the contract of an interface, or what a regular expression
   or a complex algorithm computes when names cannot say it. It never restates the code.
2. **Code first**: when a better name, an extracted function or variable, or an assertion says the same, change
   the code instead of adding a comment.
3. **Truth**: a comment matches the code beside it. A change that alters behaviour updates or deletes the comments
   that describe it; every name, value and unit a comment mentions still exists and means the same. A comment
   copied or moved with code is rewritten for its new place.
4. **Clarity**: one reading only: plain words, normal word order, the subject and what holds stated, no shorthand.
5. **Brevity**: an inline comment is a few words or one line. Code that needs many lines of explanation is
   restructured instead. An interface comment is as long as its contract needs.
6. **Locality**: a comment describes the code beside it, not code elsewhere; one fact lives in one place.
7. **Interface**: an interface comment says how to use the unit (inputs, outputs, units, ranges, empty or null
   meaning, side effects, errors, preconditions and when it may be called: thread, order), and its cost only when
   callers depend on it; never how it works inside.
8. **No history**: no change logs, author names, dates or old behaviour, and no "now", "new" or "previously";
   version control keeps them. No commented-out code.
9. **Self-contained**: a comment states the fact itself and stays true without the task that wrote it. A task, plan,
   step or note file id (`4.2`, `PROJ-101 step 3`, `notes/4.2.md`) stays out even when the comment also states the
   fact: the id means nothing once the task closes. Links fit stable external
   sources: a standard, copied code, an issue on a `TODO` or workaround.
10. **Open work**: a `TODO` names an owner or issue in the repository's format and says what is missing as a task
    someone can act on. A change that does the work deletes the `TODO`.
11. **No noise**: no position markers, closing-brace labels, boilerplate docs that repeat the signature, or empty
    doc tags.
