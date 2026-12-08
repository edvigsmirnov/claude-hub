# Action `setup`

Arguments: `[days] [claude dir]`. Days default to 30. Claude Code deletes transcripts after `cleanupPeriodDays`
(default 30), so a longer window only helps when that setting is higher. The claude dir defaults to the running
one (`$CLAUDE_CONFIG_DIR` when set, else `~/.claude`); another one is reviewed when given, and the facts, report
and backups still go to the running one.

Reviews the Claude Code setup of this machine: every setting, permission rule, MCP server, plugin, skill,
command, agent, hook and instruction file, with its use in the transcripts of the window. It changes no setup file
unless the user asks for a change after the report.

## 1. Collect

Run `python3 ${CLAUDE_SKILL_DIR}/scripts/setup_facts.py --days <days>`, with `--claude-dir <claude dir>` when
given; pass the same option to `setup_inventory.py` below. It prints the facts file with its size and
the skills with zero uses. Read the facts file whole; it is capped at about 15k tokens.

The facts hold one row per item, grouped by kind, rows with hits first:
`name | layer, origin[, project] | uses | details | hits <category>: <text>; ...`. Layers are `managed`, `user`,
`project`, `local` and `plugin`; origins are `own`, `hub:<item path>` (installed from a hub, recorded in
`hub-installed.json`), `marketplace:<name>`, `skill-lock:<source>` (`~/.agents/.skill-lock.json`) and `synced`
(claude.ai skills). `findings` holds overlapping description pairs and claude.ai connectors waiting for
authentication; `unmatched_usage` holds used names with no item: built-in commands, mod commands of plugins,
renamed or removed skills, claude.ai connectors.

## 2. Look closer

Read only what a verdict needs:

- Full item details (descriptions, file paths): `python3 ${CLAUDE_SKILL_DIR}/scripts/setup_inventory.py --output
  <scratch file>`, then search that file for the item.
- Both `SKILL.md` descriptions of an overlapping pair; the script of a hook with blocks; the settings files of a
  redundant permission rule.
- Block messages of a hook: `grep` the transcripts for `hook_blocking_error` lines with its command. Never read a
  whole transcript.

## 3. Judge

Give each item with hits one verdict: keep, disable, remove, fix or merge, with its reason in one line.

| Hit | Check before the verdict | Typical verdict |
|---|---|---|
| `unused` | renamed items show their uses under the old name in `unmatched_usage`; a plugin's mod commands show there too; a user-invocable skill may be rare by design; a project item's project may have had no sessions | remove or disable when nothing explains it; for plugin skills, judge the plugin, not each skill |
| `redundant` same rule | which layer needs it | keep it in one layer |
| `redundant` name | which one runs when both exist | rename the custom item |
| overlapping pair | the two descriptions side by side | merge, or sharpen both descriptions so they trigger on different requests |
| `harmful` blocks | do the blocks repeat the same false positive, or catch real mistakes | fix the hook's rule for false positives; keep a guard that catches real ones |
| `harmful` prompt text | what the text adds to each prompt | shorten it, or move it to a session start hook |
| `harmful` size | which parts load every session | split into imported files, rules files or skills |
| `broken` | the path, link or plugin the hit names | fix the path, reinstall, remove the link; authenticate in `/mcp` or disconnect the connector |
| `own` | the skill's own files | move long parts to reference files, shorten the description, add tests for the scripts |

Hooks have no `unused` hit: Claude Code records a hook run only when the hook prints output.

## 4. Report

Write `<running claude dir>/hey-improve/reports/<date>-setup.md`, where the running claude dir is
`$CLAUDE_CONFIG_DIR` when set, else `~/.claude`, in the user's language; headings may be translated:

- `# Setup report <date>`: window, sessions, item counts per kind.
- `## Summary`: the plain summary described for the chat answer below.
- `## Verdicts`, grouped by verdict (remove, disable, fix, merge, keep). Per item: name, kind, layer, file, the
  hits with their numbers, the reason, and the exact change (the lines to delete or the new text).
- `## Findings without an item`: overlapping pairs and connectors waiting for authentication, with a verdict
  each.
- `## Built-in tools`: `/usage` Stats tab (skills loaded but never used and their listing cost, last 7 days),
  `/doctor`, `/plugin`, `/mcp`, `/hooks`, `/permissions`. Name the ones that fit a verdict; do not repeat their
  output.

There is no baseline: the facts describe the current setup, so the next run shows what is left.

In chat: the plain summary and the report path. Use the summary format of `actions/workflow.md` § 5 for the five
verdicts that save the most (context every session first, then blocks and broken items, then unused items), with
counts, sizes and the target state.

## 5. Apply on request

Change the setup only when the user asks, and only the verdicts they name:

1. Copy each file the change touches to `<running claude dir>/hey-improve/backups/<date>/`, keeping its path
   below the home folder, and name the backup in the reply.
2. Use the owning tool where one exists: `/plugin` to disable or uninstall a plugin, `/mcp` for servers, the hub's
   Remove flow for `hub:` items, the installer named in `~/.agents/.skill-lock.json` for `skill-lock:` items,
   claude.ai settings for `synced` skills. Edit settings files only for rules, hooks and env.
3. Check JSON files with `python3 -m json.tool <file>` after an edit, then rerun the collector and show which hits
   are gone. Plugins and hooks change at the next session start.
