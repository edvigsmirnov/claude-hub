# Action `workflow`

Arguments: `[days] [project]`. Days default to 14. Project is a text in the folder names under
`<claude dir>/projects/` (for example the repository name); without it all projects count.

Finds where Claude Code sessions on this machine lose context, time or the user's patience, and drafts fixes. It
changes no setup file: every fix is a draft for the user.

## 1. Collect

Run `python3 ${CLAUDE_SKILL_DIR}/scripts/workflow_facts.py --days <days>`, with `--project <project>` when given.
It prints the facts and candidates files with their sizes, the baseline it wrote, the run it compared with, and
the report path. Read both files whole; the facts are capped at about 15k tokens, the candidates hold at most about 11k.

Also run `python3 ${CLAUDE_SKILL_DIR}/scripts/estimate_facts.py`. It rewrites `<claude dir>/hey-improve/estimates.md`:
Claude's measured working time per hey-lets-work step and per session, and past estimates against it, for later
time estimates to read. The report names the file; it is not a finding.

When `refusals` has `auto mode no verdict`, also run `refusal_batch.py <window since>`: it tells single calls from
calls in a multi-call response. Both rtk scripts skip themselves without an rtk hook.

## 2. Look closer

Read only what a finding needs:

- The setup file a finding points at: the `CLAUDE.md` files, a hook script, a skill's `SKILL.md`, `settings.json`.
- For a session in the evidence: `until.py <transcript> <token cap>` lists its tool results up to a context size;
  `grep` the transcript for the excerpt. Never read a whole transcript.

## 3. Judge the signals

A finding needs numbers from at least two sessions. One-off events are not findings.

| Facts section | Finding when | Typical fix |
|---|---|---|
| `context` | high first-turn or start cost, frequent compaction | shorter `CLAUDE.md` or skill text, a hook that injects less, a skill split into actions |
| `results` | large results or rereads repeat on the same paths or tools, or one tool returns many pictures; `pictures` counts them, PDF files included, and every size leaves them out | a read rule (outline first, ranges), a hook against whole-file reads; for pictures, fewer or smaller ones |
| `refusals` | a kind or shape repeats | a rule or hook for the refused shape; allowlists come from `fewer-permission-prompts`, not from this report |
| `shell_edits` | the user's instructions ask for the file-editing tools, and source shell edits still occur in two or more sessions | a hook that enforces the existing rule for the commands in the evidence |
| `tool_errors` | the same error in many sessions | a rule or a script for the failing call; a grep without a match is normal |
| `prompt_hooks` | hook text on every prompt costs more than it adds | a shorter text, or the text moved to a session start hook |
| `follow_ups` | the same correction in two or more sessions | a rule in `CLAUDE.md` with the user's words; group the corrections by what was corrected |
| `repeated_prompts` | a prompt in many sessions | a command or skill |
| `repeated_command_sequences` | a sequence that changes or builds something | a script or skill; reading runs (`grep`, `sed -n`, `cat`) are normal |
| `closing_sections` | headings that hand decisions or open questions to the user close replies in two or more sessions, and the user's instructions or follow-up corrections reject such sections | a sharper wording of the existing rule, or a hook |

`follow_ups` and `closing_sections` in the facts only count; the candidates file holds their prompts and
headings, in any language. Judge them by meaning:

- A `follow_ups` candidate is a correction when the user rejects, repeats or reverses what the reply before it
  did or said (`previous_reply`). `after` tells why the script kept it: `interrupt`, `rejected` (a refused tool
  call) or `quick` (short and soon after the reply). Count the corrections and the sessions they come from.
- A `closing_headings` entry is a decision section when it asks the user to decide or answer, such as "Open
  questions" or "Offene Fragen"; summaries, sources, next steps and change lists are not. Add up `replies` and
  `sessions` of the decision headings.

Both counts are judged, so the baseline does not hold them: write them into the report's finding, where the
next run compares them.

## 4. Compare

When the facts have `compare`, list each metric that moved, with previous and current values, and say which
earlier fixes worked or did not. `previous_days` differs from this run's window when the user chose another one;
rates per session stay comparable, counts do not. For the judged counts of corrections and decision sections,
read the finding of the previous report beside the baseline (same name, `.md`).

## 5. Report

Write the report to the path the collector printed, in Markdown and in the user's language; headings may be
translated:

- `# Workflow report <date>`: window, project, sessions.
- `## Summary`: the plain summary of the five costliest findings, as described for the chat answer below.
- `## Since last run`, when there is a compare.
- `## Findings`, ordered by cost (tokens or user turns lost). Per finding: problem in one line; numbers; evidence
  (session id, time, excerpt); fix draft with the exact text and the file it goes into; the baseline metric the
  next run checks and the direction it should move.
- `## Built-in tools`: `/insights` (friction across sessions, judged by a model), `/usage` Stats tab (skills
  loaded but never used), `/context` (what fills the current context), `/hooks`, `/doctor`, and the skill
  `fewer-permission-prompts` (allowlist from read-only calls). Name the ones that fit a finding; do not repeat
  their output.

In chat: the plain summary and the report path. The summary is for readers who are not engineers and have little
time. Per finding, a numbered title and three labelled lines, each one short direct sentence, labels translated
into the user's language:

```
1. <title>
   Problem: <what goes wrong, how often, and the current value of any limit it names>
   Possible solution: <the fix draft, with the new value of a limit it changes and the target for the next run>
   Other solutions: <what to try if that does not help>
```

Keep the key numbers: counts and sessions affected in the window, current and proposed limits, the target. No
file names, commands, setting names or session ids; those stay in the report. Apply a fix only when the user asks
for it.
