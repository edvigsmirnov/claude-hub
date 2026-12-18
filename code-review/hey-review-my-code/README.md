---
name: hey-review-my-code
description: Reviews code changes in the running session and reports only findings proven by a command, each with a verified fix saved as a patch.
author: Edvig Smirnov
requires: python3, git
---

# hey-review-my-code

## What it does

Reviews code changes in the running session and reports only findings proven by a command: a failing test, a
reproducing script, a build or lint error, a mutation the tests miss, or, for design and code-quality findings, a
counted code search. Each finding comes with a fix verified in a separate worktree and saved as a patch that fix
mode applies on request.

The review checks twelve areas in three groups: what the change does (task fit, correctness), qualities that apply
only when the change has what they check (security, performance, compatibility, user experience), and the code
itself (design, reuse and simplicity, conventions and docs, tests, comments, naming). The setup names the kind of
change (feature, fix, refactor, dependency or configuration), whether the code is released, and which areas are
skipped and why. Every criterion names its source; `skills/hey-review-my-code/areas/sources.md` lists them.

Every review starts with a short setup: what will be reviewed, the goal it is checked against, and how the review
goes, with a few questions in the question dialog, each with a recommended answer. The review starts after the
answers. It ends with a report page and a chat summary whose sections are numbered, so "7.1 fix" or "fix B1"
applies one finding. A suspected security hole or data loss that cannot be proven with the tools at hand is asked
as a question, never listed as a finding.

Three rules list the criteria Claude follows in any project whenever it writes or changes code, and the review
checks the change against the same criteria: `test-standards` for tests, `comment-standards` for comments,
`naming-standards` for names. The repository's own conventions win where they differ. Claude Code loads the rules
at the start of every session, about 500 tokens of context each.

## How to use

| Command | What it does |
|---|---|
| `/hey-review-my-code` | Start, continue or fix a review. |
| `/hey-review-my-code [target]` | Review the code the words name. |
| `/hey-review-my-code continue` | Go on with the open review. |
| `/hey-review-my-code-fix [IDs]` | Apply the fix patches of the last review. |
| `/hey-review-my-code-fresh-session` | Clear the context, continue the review. |
| `/hey-review-my-code-finish` | Archive the review, remove its worktrees. |
| `/hey-review-my-code auto on\|off` | Start each next session by itself. |
| `/hey-review-my-code help` | Show the help page. |

`[target]` names what to review in words: "my branch", "the uncommitted changes", "all code", "src/auth", "MR 42";
add "task: PROJ-101" to check the change against what its ticket asks. `[IDs]` are finding IDs such as `B1 D2`, or
`all`; without them the fix command asks. "since a1b2c3d" reviews from exactly that commit, with no merge base.
The script's `estimate` command sizes a review without starting one; hey-lets-work review gates use it.

Optional tools:

| Tool | Used for | Without it |
|---|---|---|
| `ast-grep` | finding callers, siblings and repeated patterns | `grep` |
| `jscpd` | duplication across the changed files | searching distinctive lines with `grep` |
| `lizard` | complexity and duplication of changed functions, on base and head | counting nesting and branches by hand, with a second reason; `grep` of distinctive lines |
| `gh` / `glab` | target branch of a GitHub PR or GitLab MR | default branch of the remote, or `--base` |
| artifact tools in Claude | publishing the report as a page | local `report.html` in the work folder |
| the repository's build, test and lint tools | baseline checks and proofs | findings that need them are not reported |

The report names the fallback used for each missing tool.

Each review keeps its report and fix patches in a folder under `.git/hey-review-my-code/`
(`~/.cache/hey-review-my-code/` outside git), and its worktrees under `~/.cache/hey-review-my-code/worktrees/`. Your files stay untouched until fix mode, and fix mode never stages or
commits. A new review moves the earlier reviews of the same checkout to `_done/` in that folder, without their
worktrees and scratch files, and asks whether to recheck the findings an earlier review left unfixed.
`/hey-review-my-code-finish` moves the open review there at once. Delete a folder in `_done/` to drop an old review.

## Install notes

On Windows use Git Bash; when `python3` is missing, Claude runs `python` or `py -3`.

A long review runs over several sessions. A session stops before its context would pass `CONTEXT_GUARD_FIRST_WARNING`
tokens (default `350000`), the setting the `context-guard` plugin uses for its first note; set it in the `env` key
of `~/.claude/settings.json` to change both. The review measures the context itself, so it stops without the
plugin; installing `context-efficiency/context-guard` adds its note as a second stop signal.

`/hey-review-my-code-fresh-session` is a mod command and needs a Claude Code version with mods; without them, or
when managed settings block skills-directory plugins, use `/clear` and `/hey-review-my-code`.

Automatic sessions are off by default. With `auto on` (or the setup's Sessions answer), a session that reaches its
stop runs `review.py handoff`; when the turn ends, the plugin clears the context and runs
`/hey-review-my-code continue`, in the terminal and in the desktop app. It stops and waits for the user on a
question, warning or manual check, an interrupted or failed turn, a session without a marked step, and after 20
sessions in a row (`auto on --max N`). It waits for the session's background runs to end before it clears.
Handoff markers live in `~/.cache/hey-review-my-code/handoff/`. Automatic sessions need the plugin's mod; without
it a marker is never taken and the session waits as with `auto off`.
