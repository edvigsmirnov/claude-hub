---
name: hey-review-my-work
description: Reviews non-code work (documents, data, designs, research, any field) in the running session and reports only findings proven by a run, a calculation or a quote.
author: Edvig Smirnov
requires: python3, the hey-review-my-code item
---

# hey-review-my-work

## What it does

Reviews work that is not code, such as documents, data tables, level and economy designs or research reports, in
the running session. It reports only findings that are proven: by a command run on the work, by a calculation shown
from the work's own numbers, or by a quote or capture with its position, each against a criterion that names its
source. A criterion that only judgement can apply goes to a "needs your judgement" list, never to the findings.

Every review starts with a short setup: what will be reviewed, the goal it is checked against, which fields the
work belongs to, and how the review is split into groups and sessions, with a few questions in the question dialog.
It works on a branch, uncommitted changes, a path, a whole project or a folder outside git, with or without a task.
Code inside the work is passed to `hey-review-my-code`; this review checks where code and data meet.

Each field gets its own review criteria, built from the field's own sources (an overview of the field for the
topics, then its canon and its failure reports) and from the project's docs when it has them. You approve them
before the review uses them; they are saved in the project's `.claude/review-criteria/<field>.md` with their
sources, and the next review of the same field reuses them and only adds to them.

The review ends with a report page and a chat summary whose sections are numbered, so "2.1 fix" or "fix C1"
applies one finding.

## How to use

| Command | What it does |
|---|---|
| `/hey-review-my-work` | Start, continue or fix a review. |
| `/hey-review-my-work [target]` | Review the work the words name. |
| `/hey-review-my-work continue` | Go on with the open review. |
| `/hey-review-my-work-fix [IDs]` | Apply the fix patches of the last review. |
| `/hey-review-my-work-finish` | Archive the review, remove its copies. |
| `/hey-review-my-work help` | Show the help page. |

`[target]` names what to review in words: "my branch", "the uncommitted changes", "docs/design", "the whole
project", "since a1b2c3d"; add "task: PROJ-101" to check the work against what its ticket asks. `[IDs]` are finding
IDs such as `C1 E2`, or `all`; without them the fix command asks.

## Install notes

Install `code-review/hey-review-my-code` too: this skill uses its `review.py` and report page from the sibling skill
folder.

Each review keeps its report and fix patches in a folder under `.git/hey-review-my-work/`
(`~/.cache/hey-review-my-work/` outside git). Your files stay untouched until fix mode, and fix mode never stages or
commits.

`work.py estimate` sizes a review of documents, data and images without starting one; hey-lets-work's review gates
add it to hey-review-my-code's estimate for code.

A long review runs over several sessions: when a session reaches its stop, it says so, and `/clear` followed by
`/hey-review-my-work continue` goes on.
