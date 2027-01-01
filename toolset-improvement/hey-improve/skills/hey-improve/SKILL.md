---
name: hey-improve
description: Measure how sessions and the setup are used, and propose fixes.
when_to_use: Use for /hey-improve-my-workflow, /hey-improve-my-setup, "improve my workflow", "what slows my sessions down", "where do my sessions waste context", "review my setup", "which skills or plugins do I not use". Measures how Claude Code sessions on this machine went from their transcripts and proposes fixes to rules, hooks and skills; reviews the installed setup against its use.
argument-hint: "[workflow | setup | help]"
---

# Workflow and setup improvement

## Actions

The entry skills invoke this skill with an action as the first word of the arguments. Files named here are in
`${CLAUDE_SKILL_DIR}`.

| Action | Entry skill | Runs |
|---|---|---|
| `workflow [days] [project folder]` | `/hey-improve-my-workflow` | `actions/workflow.md`, read first |
| `setup [days] [claude dir]` | `/hey-improve-my-setup` | `actions/setup.md`, read first |
| `help` | `/hey-improve help` | § Help |

## Help

Read `HELP.md` and output its content exactly as written, character for character, as your whole reply. Add no text
before or after it. Do not summarise, reword, reorder, translate or reformat it, and do not apply any reply style to
it.

## Scripts

The scripts read Claude Code setup files and the transcripts in `<claude dir>/projects/*/*.jsonl`, where `<claude dir>` is
`$CLAUDE_CONFIG_DIR` when set, else `~/.claude`. Run them as `python3 ${CLAUDE_SKILL_DIR}/scripts/<script>`. Times
are UTC ISO strings (`2026-12-04T16:20`).

| Script | Arguments | Output |
|---|---|---|
| `workflow_facts.py` | `[--days N] [--project TEXT] [--output PATH] [--candidates PATH] [--reports PATH]` | baseline `<claude dir>/hey-improve/reports/<date>-workflow[-<project>].json` and its compare with the newest earlier baseline of the same project filter; `<claude dir>/hey-improve/facts.json` with the sessions started in the window: context and start cost, large results and rereads, pictures by tool (left out of every size), refused calls by kind and shape, shell edits, tool errors, hook text added to every prompt, follow-up prompts and interrupts counted, prompts and Bash command sequences repeated in three or more sessions, replies that end in a headed list counted; each group with up to three evidence entries (session id, time, excerpt), newest first. Lists are cut until the file fits about 15k tokens; `window.list_limit` names the cut. `<claude dir>/hey-improve/candidates.json`, uncut, at most about 11k tokens, one entry per line: the newest follow-up prompt of each of the 40 newest sessions that have one, with the reply before it, and the 30 most frequent closing headings, each with an example and the prompt after it |
| `session_stats.py` | `<since> [<until>]` | per session: project, first-turn context, peak context, turns, tool-result characters without pictures, results over 20k, pictures, characters read before the first Edit/Write, first prompt |
| `first_usage.py` | `<project folder>` | last 40 sessions of one project folder: start, first-turn context, assistant records, first prompt |
| `until.py` | `<transcript> <token cap>` | every tool result of one session with its size without pictures, its call and the number of its pictures, until the context passes the cap |
| `shell_edits.py` | `<since> <cut> [--samples N]` | Bash file writes (`sed -i`, redirects, `tee`, inline Python) split into source, task state and temporary, against Edit/Write calls, before and after the cut |
| `rewrite_rate.py` | `[<since>]` | rtk-rewritten Bash calls refused by auto mode, per permission mode and command shape; runs only when an rtk hook is installed, and calls `rtk hook check` per command, so it is slow over many days |
| `refusal_batch.py` | `[<since>]` | refused against run Bash calls, single or in a multi-call response; runs only when an rtk hook is installed |
| `setup_inventory.py` | `[--claude-dir PATH] [--output PATH]` | every setup item with kind, name, file, layer and origin, from the settings layers, `~/.claude.json` and its projects, `.mcp.json`, plugin records, skill folders and `~/.agents/.skill-lock.json`; prints counts per kind and layer, writes the items as JSON with `--output` |
| `setup_facts.py` | `[--days N] [--claude-dir PATH] [--output PATH]` | `<claude dir>/hey-improve/setup-facts.json`: the inventory joined with command runs, Skill and Agent calls, MCP calls, hook runs with output and hook blocks of the window (default 30 days, subagent transcripts included), one row per item with the rules it hits (unused, redundant, harmful, broken, own); overlapping descriptions; connectors waiting for authentication; used names with no item. Same cap as `workflow_facts.py` |

## Harness facts the numbers depend on

- First-turn context includes the text of a skill started by the first prompt.
- `/context` lists deferred MCP and system tools as "tokens if all were loaded"; they are not sent. Its total line
  matches real usage.
- Transcripts record a hook run only when the hook prints output (`hook_success`, `hook_additional_context`) or
  blocks; Stop hooks are listed per run in `stop_hook_summary`.
- Claude Code deletes transcripts older than `cleanupPeriodDays` (default 30).
- With an rtk hook, auto mode refuses a Bash call whose input the hook changed after review in about 1% of
  rewritten calls; a parallel Bash call in the same response is refused far more often.
