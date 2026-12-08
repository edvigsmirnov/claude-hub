# claude-hub

Collection of Claude Code items; layout and rules in `README.md`. Requests to install, update or remove an item
follow the flows below.

## Paths

- Item: `<category>/<item>/`; its parts are the folders `skills/<name>/` and `plugins/<name>/` and the files
  `rules/<name>.md`. Skill and plugin folders install to `<claude dir>/skills/<name>/`, rule files to
  `<claude dir>/rules/<name>.md`.
- `<claude dir>`: `$CLAUDE_CONFIG_DIR` when set, else `~/.claude`, for `scope: user` (the default);
  `<project>/.claude` for `scope: project`.
- Install record: `hub-installed.json` in `$CLAUDE_CONFIG_DIR` or `~/.claude`, one entry per item:
  `{"<item path>": {"commit": "<hub sha>", "target": "<claude dir>", "parts": ["skills/<name>", "plugins/<name>",
  "rules/<name>.md"]}}`.

## Install `<item path>`

1. Read the item README: `requires`, `scope`, `## How to use`, `## Install notes`. Check each requirement
   (`claude --version`, tools on `PATH`) and stop on a missing one. For `scope: project`, ask for the project
   folder unless the README names it.
2. When `git status --short -- <item path>` lists changes, say that the install takes the committed state and
   ask whether to go on.
3. For each part: when its install path exists and the record lists it, run Update instead; when it exists
   without a record, stop and ask.
4. Export the committed item with `git archive HEAD <item path> | tar -x -C <scratch folder>` and copy each part
   to its install path.
5. Write the record entry with the commit from `git rev-parse HEAD`.
6. Check each plugin with `claude plugin validate <claude dir>/skills/<name>`. Skills reload in running sessions;
   plugins, mods and rules load at the next session start, so ask the user to restart Claude Code; plugins show
   as `<name>@skills-dir` in `/plugin`, rules without `paths` under Memory files in `/context all`.
7. Name the item's commands and settings from its README.

## Update `<item path>`

Per part, with `<old>` the recorded commit:

1. Base: `git archive <old> <item path>` extracted to a scratch folder. Hub change:
   `git diff <old> HEAD -- <part path>`. Local change: `diff -ru <base part> <installed part>`.
2. Files changed only in the hub: copy them. Changed only locally: keep them. Changed on both sides:
   `git merge-file <installed file> <base file> <hub file>`, then show each conflict to the user and resolve it
   together. New parts: copy. Parts the hub removed: ask before deleting. Keep `tsconfig.json` and
   `.claude-plugin/types/` in a plugin folder: Claude Code writes them when it loads a mod.
3. Write the new commit into the record and check as in Install step 6.

## Remove `<item path>`

Delete the recorded parts from `<target>/skills/` and `<target>/rules/`, undo the fallback entries the record
lists, drop the record entry, and ask the user to restart when a plugin or rule was removed.

## Fallback when skills-directory plugins are blocked

When `/plugin` does not list `<name>@skills-dir` after a restart (managed settings `strictPluginOnlyCustomization`,
`strictKnownMarketplaces` or `blockedMarketplaces`):

1. Copy `plugins/<name>/hooks/` to `<claude dir>/hooks/<name>/`.
2. Add each command hook of `hooks.json` to `<claude dir>/settings.json` through the `update-config` skill. Replace
   `${CLAUDE_PLUGIN_ROOT}/hooks/` with the absolute `<claude dir>/hooks/<name>/` and `${CLAUDE_PLUGIN_ROOT}/../`
   with `<claude dir>/skills/`. Check with `python3 -m json.tool <claude dir>/settings.json`.
3. Mods (`modules` in `hooks.json`) have no fallback: name the commands that are then missing and the
   replacement the item README gives.
4. Add the hook folder and the settings entries to the record's `parts`, so Remove can undo them.

## Work on the hub

- Checks, tests, README rules and the steps for a new item: `README.md`.
- The root README describes the shared repository for everyone who uses or adds to it; it names no particular item
  and no personal tools.
- Audience and style guidance for the model goes in an item's skill or action files, never in its README.
- Scratch installs that test an item (`HOME` or `CLAUDE_CONFIG_DIR` pointed at a probe folder) live under
  `~/.cache/claude-hub/`: Claude Code loads no rules or `CLAUDE.md` from a folder inside a session scratchpad
  (`claude/s/<digits>/scratchpad`). A probe project's plugins load only after its trust dialog, whose default
  answer is "No, exit".
- A plugin's `bin/` folder goes after the system folders on the Bash tool `PATH` (Claude Code 2.1.339), so it
  cannot replace a system tool such as `pkill`.
- Commit messages: one line, `<type>: <subject>`, types `dev`, `feat`, `fix`, `misc`.
- One commit per plugin (`<item>/plugins/<name>/` and its README lines), one per item's skill changes, one for
  hub-level files (`CLAUDE.md`, `.gitignore`, `tools/`); a README with hunks of several kinds is split by hunk.
