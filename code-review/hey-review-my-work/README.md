---
name: hey-review-my-work
description: Reviews code, documents, data, designs and research in the running session and reports only proven findings, each with a verified fix saved as a patch.
author: Edvig Smirnov
requires: python3
---

# hey-review-my-work

## What it does

Reviews a change, or everything in a folder, in the running session and reports only proven findings. Code findings
are proven by a command: a failing test, a reproducing script, a build or lint error, a mutation the tests miss, or,
for design and code-quality findings, a counted code search. Findings in documents, data, designs and research are
proven by a command run on the work, a calculation from the work's own numbers, or a quote or capture with its
position, each against a criterion that names its source. Each finding comes with a fix verified in a separate
worktree or folder copy, tried on cases next to the reported one, reviewed by the same criteria as the change, and saved
as a patch that fix mode applies on request.

Every file gets the checks that fit it. Code is checked for what the change does (task fit, correctness), for
qualities that apply only when the change has what they check (security, performance, compatibility, user
experience), and for the code itself (design, reuse and simplicity, conventions and docs, tests, comments, naming).
Other work is checked for task fit, research adequacy, robustness, evidence, fit with surroundings, reuse and
simplicity, and clarity. A file can get both: a README is read as a document and checked against the code it names.
A review with code only shows the code sections alone.

A review of a whole project, a new project or a feature with its own folder also shows how the project is built: the
structure as it is, the one Claude would choose from scratch, two or more other structures compared on three likely
next changes, and what to keep or change for each part. "Review the structure" runs this part alone and answers in the
chat. The overview can be saved in the project's `.claude/review-criteria/structure.md`, and later reviews then check
only what moved away from it.

Every report names causes that several findings share, with the change that would have prevented them. A review of code
also names the bugs fixed after an earlier review that overlooked them. The checks that would have shown such bugs can
be saved in the project's `.claude/review-criteria/earlier-misses.md`, and later reviews run them. A review with the
overview also lists jobs the code does in several ways, and asks about parts that serve no stated goal. A review of a
whole project also follows the setup steps in a fresh clone, forces failures to see whether the log shows their cause,
and judges the test suite as one thing. When you choose it in the setup, it also uses the product like its user does. A
check that did not run is listed as "Not checked" with its reason.

Each field the work belongs to (level design, game economy, localization, ...) gets its own criteria, built from the
field's own sources and from the project's docs. You approve them before the review uses them; they are saved in the
project's `.claude/review-criteria/<field>.md`, and the next review of the field reuses them and only adds to them. A
point only you can judge, such as feel or tone, goes to a "needs your judgement" list, never to the findings.

When a file's name or folder is the only sign of its kind (source, test, settings, document, data), the setup asks
whether the guess is right. The answer can be saved in the project's `.claude/review-criteria/classes.json`, and later
reviews of the project start from it.

Every review starts with a short setup: what will be reviewed, the goal it is checked against, the fields, and how
the review goes, with a few questions in the question dialog, each with a recommended answer. It ends with a chat
summary whose sections are numbered, so "7.1 fix" or "fix B1" applies one finding, and with a report page that holds
the evidence, unless you choose the chat only in the setup. A suspected
security hole or data loss that cannot be proven with the tools at hand is asked as a question, never listed as a
finding. Every criterion names its source; `skills/hey-review-my-work/areas/sources.md` lists them.

Fixes you apply are new work, so one more review follows them: a fresh session reviews the whole applied change, with
the fixes made by hand and the changes from your answers. `/hey-review-my-work-fresh-session` starts it without setup
questions. It runs once, and its own fixes need no further review. `/hey-review-my-work-finish` asks for your reason when
you want to close a review without it. For a review that is already closed, type
`/hey-review-my-work the applied fixes`; when the fixes of several closed reviews still need a review, it asks which
one to take.

Three rules list the criteria Claude follows in any project, and the review checks the work against the same
criteria: `test-standards` for tests, `comment-standards` for comments, `naming-standards` for names. The
repository's own conventions win where they differ. Claude Code loads the rules at the start of every session, about
500 tokens of context each.

When `writing/writing-standard` is installed, the review also checks every text in its scope against that item's
`writing-standards` rule: documents, comments, commit messages, the merge request description, text shown to users and
instructions for models in code. It checks technical documents, such as READMEs, manuals and architecture documents,
also against `documentation-standards`. Without that item, the check of how clearly a document is written covers only
that terms are defined, that nothing misleads and that one term names one thing.

## How to use

| Command | What it does |
|---|---|
| `/hey-review-my-work` | Start, continue or fix a review. |
| `/hey-review-my-work [target]` | Review what the words name. |
| `/hey-review-my-work continue` | Go on with the open review. |
| `/hey-review-my-work-fix [IDs]` | Apply the fix patches of the last review. |
| `/hey-review-my-work-fresh-session` | Clear the context, continue the review. |
| `/hey-review-my-work-plan` | Show the plan of the open review. |
| `/hey-review-my-work-finish` | Archive the review, remove its copies. |
| `/hey-review-my-work auto on\|off` | Start each next session by itself. |
| `/hey-review-my-work take` | Take over a review another session holds. |
| `/hey-review-my-work help [topic]` | Show the help page or a topic: areas, fields, sessions. |

`[target]` names what to review in words: "my branch", "the uncommitted changes", "all code", "docs/design", "the whole
project", "the structure", "the applied fixes", "MR 42"; add "task: PROJ-101" to check the change against what its ticket asks. `[IDs]` are
finding IDs such as `B1 D2`, or `all`; without them the fix command asks. "since a1b2c3d" reviews from exactly that
commit, with no merge base. The script's `estimate` command sizes a review of code and other work without starting one;
hey-lets-work review gates use it.

Optional tools:

| Tool | Used for | Without it |
|---|---|---|
| `git` | diffs, worktrees and patches | a whole review of the folder, checked in a folder copy |
| `ast-grep` | finding callers, siblings and repeated patterns | `grep` |
| `jscpd` | duplication across the changed files | searching distinctive lines with `grep` |
| `lizard` | complexity and duplication of changed functions, on base and head | counting nesting and branches by hand, with a second reason; `grep` of distinctive lines |
| `gh` / `glab` | target branch of a GitHub PR or GitLab MR | default branch of the remote, or `--base` |
| `pandoc`, `pdftotext`, LibreOffice (`soffice`) | reading office documents and PDFs | the files are listed as not read |
| artifact tools in Claude | publishing the report as a page | local `report.html` in the work folder |
| the repository's build, test and lint tools | baseline checks and proofs | findings that need them are not reported |

The report names the fallback used for each missing tool.

A review planned for two or more sessions shows its plan in a side panel: the findings per category, the finished
parts, the one in work with what is being done there and for how long, and those ahead with the session they are
expected in. While fixes are prepared, it shows how many findings have a ready fix, such as `3 of 8 ready`, and which
finding is being fixed. A terminal under 144 columns shows one line above the prompt instead. The panel closes with the report;
once you close it, it stays closed for that review until `/hey-review-my-work-plan`, which opens it at any width and
for a review of one session too.

Each review keeps its report and fix patches in a folder under `.git/hey-review-my-work/`
(`~/.cache/hey-review-my-work/` outside git), and its worktrees under `~/.cache/hey-review-my-work/worktrees/`. Your
files stay untouched until fix mode, and fix mode never stages or commits. A new review moves the earlier reviews of
the same checkout to `_done/` in that folder, without their worktrees and scratch files, and asks whether to recheck
the findings an earlier review left unfixed. A review that another running Claude Code session holds stays open:
each session goes on with its own review, and `/hey-review-my-work take` moves a held review to the session that
runs it. `/hey-review-my-work-finish` moves the session's open review there at once.
Delete a folder in `_done/` to drop an old review.

## Install notes

On Windows use Git Bash; when `python3` is missing, Claude runs `python` or `py -3`.

This item replaces `hey-review-my-code` and the earlier `hey-review-my-work`. When either is installed, ask Claude to
update `code-review/hey-review-my-work`, then:

1. Delete the old parts from `~/.claude/skills/` (or `$CLAUDE_CONFIG_DIR/skills/`): `hey-review-my-code/`,
   `hey-review-my-code-fix/`, `hey-review-my-code-finish/` and `hey-review-my-code-plugin/`. When its hooks were set
   up by hand in `settings.json` because skills-directory plugins are blocked, remove the entries that point into
   `hooks/hey-review-my-code-plugin/` and set up this item's plugin the same way.
2. Restart Claude Code, so the new plugin and rules load.
3. Open reviews of the old skills are not continued: finish them first, or delete their folders under
   `.git/hey-review-my-code/` and `~/.cache/hey-review-my-code/`. A review recorded by the earlier
   `hey-review-my-work` shows as `outdated` in the menu; only Finish takes it. Saved field criteria in
   `.claude/review-criteria/` stay valid.

A long review runs over several sessions. A session stops before its context would pass `CONTEXT_GUARD_FIRST_WARNING`
tokens (default `350000`), the setting the `context-guard` plugin uses for its first note; set it in the `env` key
of `~/.claude/settings.json` to change both. The review measures the context itself, so it stops without the
plugin; installing `context-efficiency/context-guard` adds its note as a second stop signal.

Install `writing/writing-standard` too, so the review can check texts against its rules, as [What it does](#what-it-does)
describes.

When `toolset-improvement/memory-guard` is installed, the review looks at the free memory before builds, tests and other
heavy checks, and runs them with fewer workers or a memory limit when it is short.

`/hey-review-my-work-fresh-session` and the plan panel are parts of a mod and need a Claude Code version with mods; without them, or
when managed settings block skills-directory plugins, use `/clear` and `/hey-review-my-work continue`.

Automatic sessions are off by default. With `auto on` (or the setup's Sessions answer), a session that reaches its stop
runs `review.py handoff`; when the turn ends, the plugin clears the context and runs `/hey-review-my-work continue`, in
the terminal and in the desktop app. It goes on while the fixes you asked for are applied and reviewed. It stops and
waits for you when the report is done, when the review cannot go on without your answer, after an interrupted or failed
turn or a session that saved nothing new, and after the number of sessions in a row that you set when Claude asks for a
limit (none by default). When background commands still run at the end of a session, Claude gets their list once and
stops each one, keeps it open for the next session or waits for its result; while the session waits, a notice names the
commands. Handoff markers live in `~/.cache/hey-review-my-work/handoff/`. A review that a `hey-lets-work` task with
automatic sessions runs takes its setup from the task's plan and asks nothing.
Automatic sessions need the plugin's mod; without it a marker is never taken and the session waits as with
`auto off`.
