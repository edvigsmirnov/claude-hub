# Claude Hub

Collection of Claude Code items; layout and rules in `README.md`. Requests to install, update or remove an item
follow the flows below.

## Paths

- Item: `<category>/<item>/`; its parts are the folders `skills/<name>/` and `plugins/<name>/` and the files
  `rules/<name>.md` and `output-styles/<name>.md`. Skill and plugin folders install to
  `<claude dir>/skills/<name>/`, rule files to `<claude dir>/rules/<name>.md`, output style files to
  `<claude dir>/output-styles/<name>.md`.
- `<claude dir>`: `$CLAUDE_CONFIG_DIR` when set, else `~/.claude`, for `scope: user` (the default);
  `<project>/.claude` for `scope: project`.
- An installed item is a plain copy of the hub files; nothing records the install.

## Install `<item path>`

1. Read the item README: `requires`, `scope`, `## How to use`, `## Install notes`. Check each requirement
   (`claude --version`, tools on `PATH`) and stop on a missing one. For `scope: project`, ask for the project
   folder unless the README names it.
2. For each part whose install path exists: when `diff -rq` shows it equal to the hub part, skip it; otherwise
   list the differing files and ask before overwriting.
3. Copy each part from the hub working tree to its install path.
4. Check each plugin with `claude plugin validate <claude dir>/skills/<name>`. Skills reload in running sessions;
   plugins, mods, rules and output styles load at the next session start, so ask the user to restart Claude Code;
   plugins show as `<name>@skills-dir` in `/plugin`, rules without `paths` under Memory files in `/context all`,
   output styles in `/output-style`. Installing a style does not select it: name the `outputStyle` value from the
   item README and set it only when the user asks.
5. Name the item's commands and settings from its README.

## Update `<item path>`

1. Per part, list the files that differ between the installed part and the hub part (`diff -rq`), ignoring
   `tsconfig.json` and `.claude-plugin/types/` in a plugin folder: Claude Code writes them when it loads a mod.
2. Copy the hub part over the installed part, keeping those two, skills before plugins: a running session loads a
   replaced plugin at once, and the plugin needs the script of its own version. New parts: copy. An installed part
   the hub item no longer has: ask before deleting.
3. Check as in Install step 4.

## Remove `<item path>`

When the item README names a step to run before removal, run it first, since it needs the installed files.

Delete the item's parts, named by its hub folder, from `<claude dir>/skills/`, `<claude dir>/rules/` and
`<claude dir>/output-styles/`, and any fallback hook folder and `settings.json` hook entries that point into
`<claude dir>/hooks/<name>/`. When `outputStyle` names a removed style, ask before resetting it. Ask the user to
restart when a plugin, rule or output style was removed.

## Fallback when skills-directory plugins are blocked

When `/plugin` does not list `<name>@skills-dir` after a restart (managed settings `strictPluginOnlyCustomization`,
`strictKnownMarketplaces` or `blockedMarketplaces`):

1. Copy `plugins/<name>/hooks/` to `<claude dir>/hooks/<name>/`.
2. Add each command hook of `hooks.json` to `<claude dir>/settings.json` through the `update-config` skill. Replace
   `${CLAUDE_PLUGIN_ROOT}/hooks/` with the absolute `<claude dir>/hooks/<name>/` and `${CLAUDE_PLUGIN_ROOT}/../`
   with `<claude dir>/skills/`. Check with `python3 -m json.tool <claude dir>/settings.json`.
3. Mods (`modules` in `hooks.json`) have no fallback: name the commands that are then missing and the
   replacement the item README gives.

## Work on the hub

- Checks, tests, README rules and the steps for a new item: `README.md`.
- The root README describes the shared repository for everyone who uses or adds to it; it names no particular item
  and no personal tools.
- Audience and style guidance for the model goes in an item's skill or action files, never in its README.
- A step that changes an item ends, after its checks pass, with the Update flow for the user's installed copy, and its
  report says so: the user works with the installed copy.
- A skill that starts tests, builds, linters, browsers or other heavy commands tells Claude to look at the free memory
  first, as the note of `memory-guard` says, when the session context holds that note, and to start them as they are
  without it, since `memory-guard` is optional and never goes into another item's `requires`. Pattern: **Shared
  memory** in the `SKILL.md` of `hey-lets-work`.
- Help: an item with commands has `HELP.md` in its main skill folder, which the skill's `help` action outputs
  verbatim: a first line `<skill name>: <one sentence>`, then `## Commands` (one code block), `## Words`,
  `## Examples`, optional `## Settings` and `## More`. At most 29 lines and 76 columns, so it fits one 80x40
  terminal screen; longer help splits into `help/<topic>.md` files under the same limits.
- A skill `description` starts with a sentence of about 40 to 50 characters that is also its help row and its README
  `## How to use` row, word for word, and stays at most 75 characters so the slash menu shows it whole at 80
  columns. Trigger phrases go to `when_to_use`, which the slash menu does not show.
- Scratch installs that test an item (`HOME` or `CLAUDE_CONFIG_DIR` pointed at a probe folder) live under
  `~/.cache/claude-hub/`: Claude Code loads no rules or `CLAUDE.md` from a folder inside a session scratchpad
  (`claude/s/<digits>/scratchpad`). A probe project's plugins load only after its trust dialog, whose default
  answer is "No, exit". `claude -p` refuses writes to `.claude/tasks/` even with allow rules for it, so a headless
  trial of a skill cannot save task files; judge it by its reply and its tool calls.
- `claude -p` takes every word between `--add-dir` and the next option as a folder, the prompt too (Claude Code
  2.1.358): put the prompt right after `-p`.
- A probe folder below the home folder reads `~/.claude/CLAUDE.md` as a project file, also with
  `--setting-sources project`. To test a skill without the user's own rules, name that file with its absolute path in
  `claudeMdExcludes` of the probe's `.claude/settings.json`.
- A plugin's `bin/` folder goes after the system folders on the Bash tool `PATH` (Claude Code 2.1.339), so it
  cannot replace a system tool such as `pkill`.
- A script that a hook or another skill starts with `python3 -I` does not find a module beside it; it adds its own
  folder to `sys.path` before the import, as `review.py` does for `review_tool/`.
- Windows facts, seen in runs on GitHub with Python 3.10 and 3.14:
  - `subprocess.run(["bash", ...])` starts the bash of WSL from the system folder; the one of Git is
    `bin/bash.exe` in a parent folder of `git.exe`.
  - `shutil.which` finds no file without an ending, such as `gradlew`, from Python 3.12 on; with `mode=os.F_OK` it
    does.
  - Python reads stdin and writes output in the code page of the computer when they are pipes: a hook reads
    `sys.stdin.buffer`, and a script that prints names or paths sets its output to UTF-8.
  - `cmd.exe` reads a `.cmd` file in the code page of the computer, so a path with a letter such as ü breaks in it;
    `%USERPROFILE%` stands for the user folder.
- Hook facts probed on Claude Code 2.1.347:
  - `CLAUDE_PID` in a hook is the `claude` process, the same value the Bash tool sees, and it holds through `/clear`
    and `/compact`; `/clear` starts a new `session_id`, `/compact` keeps it.
  - After `EnterWorktree`, hook input `cwd` is the worktree; `CLAUDE_PROJECT_DIR` stays the start folder.
  - `sessionTitle` from SessionStart or UserPromptSubmit sets the session name (tab title and prompt bar), which
    survives `/clear` and comes back as `session_title` in later hook input. An OSC 2 `terminalSequence` from
    UserPromptSubmit never shows in the tab.
  - Tests run from inside a Claude Code session inherit `CLAUDE_PID` and `CLAUDE_CODE_SESSION_ID`; tests that read
    them unset them in setup.
    A script that runs `review.py` on a sample repository drops all `CLAUDE*` variables: with them, a command such as
    `worktree remove` acts on the review the session holds in another repository when it holds none in the sample.
- Host facts probed on Claude Code 2.1.348:
  - The desktop app runs each chat as its own `claude --input-format stream-json` process and keeps it running
    after the user moves to another chat; process liveness says nothing about whether a chat is in use.
  - In a stream-json host, `$.session.load` rejects ("this session's conversation is its host's to swap");
    `$.command.run({ command: 'clear' })` clears in the same process (new session id, a `conversation_reset`
    message to the host), and later `$.command.run` and `$.prompt.submit` calls run in the cleared session.
    `$.session.surfaces()` is empty under `claude -p`.
  - The desktop app writes its generated chat title into the session as a custom title (`custom-title` lines in the
    transcript, seen on 2.1.345), so hook input `session_title` is set from the first prompt on and does not tell
    a generated title from one the user set. `mcp__ccd_session_mgmt__get_session` with `self` does: its `label`
    marks a generated title.
- Turn-end facts probed on Claude Code 2.1.352 in the terminal and the desktop app:
  - `turn.complete` reports `answer` for an answered turn and `aborted` with an empty answer after Esc or stop. A
    pending question or permission prompt keeps the turn open with no event. A dismissed question ends the turn as
    `answer` with an empty answer in the terminal and as `aborted` in the desktop app.
  - A Stop command hook fires before `turn.complete`, for answered turns only; its input `background_tasks` lists
    the running background work. A running background Bash command does not delay the turn end, so a clear at that
    point splits it. The list also holds monitors (`type` `monitor`, seen on 2.1.353); the artifacts server starts one
    on every publish and it never ends, so a hook that waits for background work skips that type.
  - The model cannot run a plugin command through the Skill tool ("runs only when you type it at the prompt").
  - `$.session.surfaces()` is `["terminal"]` in the terminal; in the desktop app `["desktop"]` for the chat in
    front and `[]` for a chat in the background and at `session.start`. A prompt submitted after a clear runs, also
    in a background desktop chat, which keeps its title and sidebar entry.
- A plugin file replaced during a turn reloads the plugin right after `turn.complete` settles (Claude Code 2.1.356):
  a call of the old version that still runs fails and its `catch` runs, but a toast from there never shows; a process
  it started runs on and its result is lost. `session.start` is raised again for the new version, which has to finish
  such work.
- Drawing facts for mods, probed on Claude Code 2.1.355:
  - `AbovePrompt` draws at every width in both hosts and updates while idle. A `Pane` that the mod opens by itself
    needs 144 terminal columns and takes almost half the window unless `$.ui.open` names `columns` (seen in the
    terminal on 2.1.356); `placement: "widget"` became a tab of the side panel.
  - `Progress` shows only text in the terminal and a bar in the desktop app. `Box` takes only a whole border. Labels
    align through a box of fixed width, since the desktop font is proportional.
  - A plugin has one `session.start` hook, and a function that receives `on` returns no value.
  - The output file of a background Bash run ends with `[exited with code <n>]` or `[killed]`; after a crash of the
    session it has no end line and the run goes on. Quitting the desktop app kills the run.
- Commit messages: one line, `<type>: <subject>`, types `dev`, `feat`, `fix`, `misc`.
- One commit per plugin (`<item>/plugins/<name>/` and its README lines), one per item's skill changes, one for
  hub-level files (`CLAUDE.md`, `.gitignore`, `tools/`); a README with hunks of several kinds is split by hunk.
