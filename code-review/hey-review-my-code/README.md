---
name: hey-review-my-code
description: Reviews code changes in the running session and reports only findings proven by a command, each with a verified fix saved as a patch.
author: Edvig Smirnov
requires: python3 3.9 or later, git
---

# hey-review-my-code

## What it does

Reviews code changes in the running session and reports only findings proven by a command: a failing test, a
reproducing script, a build or lint error, a mutation the tests miss, or a counted code search. Each finding
comes with a fix verified in a separate worktree and saved as a patch that fix mode applies on request.

Every review starts with a short setup: what will be reviewed, the goal it is checked against, and how the review
goes, with a few questions in the question dialog, each with a recommended answer. The review starts after the
answers. It ends with a report page and a chat summary whose sections are numbered, so "5.1 fix" or "fix B1"
applies one finding. A suspected security hole or data loss that cannot be proven with the tools at hand is asked
as a question, never listed as a finding.

## How to use

| Command | What it does |
|---|---|
| `/hey-review-my-code` | without text: a menu by review state (start a review of the branch, the uncommitted changes or all code; continue; fix; new review) |
| `/hey-review-my-code <what to review, and the task>` | reviews the target named in words: "my branch", "the uncommitted changes", "MR 42", "src/auth", "all code", optionally "task: PROJ-101" |
| `/hey-review-my-code-fix [IDs \| all]` | applies the saved fix patches; without IDs it asks |
| `/hey-review-my-code-new-session` | clears the context and continues the review in the fresh session |

A review too large for one session stops at a group boundary and continues with
`/hey-review-my-code-new-session`. The plugin `hey-review-my-code-plugin` adds that command.

Optional tools:

| Tool | Used for | Without it |
|---|---|---|
| `ast-grep` | finding callers, siblings and repeated patterns | `grep` |
| `jscpd` | duplication across the changed files | searching distinctive lines with `grep` |
| `gh` / `glab` | target branch of a GitHub PR or GitLab MR | default branch of the remote, or `--base` |
| artifact tools in Claude | publishing the report as a page | local `report.html` in the work folder |
| the repository's build, test and lint tools | baseline checks and proofs | findings that need them are not reported |

The report names the fallback used for each missing tool.

`review.py init` creates a work folder at `.git/hey-review-my-code/<date>-<time>-<commit>/` (in
`~/.cache/hey-review-my-code/` for a folder outside git) holding `state.json`, `review.json`, `fixes/*.patch`,
`mutations.json` with `mutation-logs/`, `scratch/` and `report.html`. Nothing is written to the working tree
before fix mode, and fix mode never stages or commits. Delete old work folders with
`rm -rf .git/hey-review-my-code/<name>`.

## Install notes

On Windows use Git Bash; when `python3` is missing, Claude runs `python` or `py -3`.

`/hey-review-my-code-new-session` is a mod command and needs a Claude Code version with mods; without them, or
when managed settings block skills-directory plugins, use `/clear` and `/hey-review-my-code`.

Changing the skill: keep `skills/hey-review-my-code/SKILL.md` below about 5,000 tokens, the most Claude Code
re-attaches after a compaction, and run `python3 -m unittest discover -s tests` in that folder after a change to
`review.py` or `build_report.py`.
