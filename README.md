# claude-hub

Collection of Claude Code skills, hooks and plugins. Each item folder is one installable bundle with a
README that names its author, what it is for and how to use it.

## Install an item

1. Clone this repository and start Claude Code in the clone.
2. Ask Claude to install an item by its path, for example "install `task-management/hey-task`".

Claude follows `CLAUDE.md`: it copies the item's parts into your Claude folder and records the hub commit in
`~/.claude/hub-installed.json`. After a pull, ask "update `<item path>`"; to take an item out, ask
"remove `<item path>`". Your installed copy changes only through these requests.

## Structure

Categories, by usage area:

- `task-management`: large tasks across sessions.
- `code-review`: reviews of changes.
- `code-quality`: guards on the code Claude writes.
- `context-efficiency`: keeping the context small.
- `reply-language`: the language of Claude's replies.
- `toolset-improvement`: reviews of one's own Claude Code workflow and setup.
- `projects`: items for particular projects, in `projects/<repository-name>/<item>/` or `projects/shared/<item>/`.

Item folder:

```
<category>/<item>/
  README.md
  skills/<skill-name>/        SKILL.md, scripts, templates, tests/
  plugins/<plugin-name>/      .claude-plugin/plugin.json, hooks/hooks.json, hook scripts, mods, tests/
```

Each folder under `skills/` and `plugins/` installs as `<claude dir>/skills/<name>/`. `<claude dir>` is
`~/.claude` (or `$CLAUDE_CONFIG_DIR`) for `scope: user`, and the project's `.claude/` for `scope: project`. A
plugin folder under `<claude dir>/skills/` loads as a skills-directory plugin, listed by `/plugin` as
`<name>@skills-dir` ([Claude Code docs](https://code.claude.com/docs/en/plugins/publish.md)); in a project's
`.claude/skills/` it loads only after the project folder is trusted.

## Rules

- Names: lowercase words joined by hyphens, full words, "repository" never "repo". Skill and plugin folder names
  are unique across the hub and equal the `name` in their `SKILL.md` or `plugin.json`.
- Item README: frontmatter `name` (the folder name), `description` (one line) and `author`; `repositories` for
  items under `projects/`; optional `requires` and `scope` (`user` by default, or `project`). Body headings
  `## What it does` and `## How to use`, optional `## Install notes`. Template: `tools/templates/README.md`.
- Python scripts and tests use the standard library only (Python 3.10 or later). Tests are `unittest` suites in a
  `tests/` folder inside the part they test.
- No personal paths, preferences or reply styles in item files. Examples use placeholders (`PROJ-101`,
  `feature-x`), never names, tickets or details of real projects. Settings a user may want to change are
  environment variables with documented defaults, set in the `env` key of `settings.json`.
- One source per item: no file is copied between items.

`python3 tools/check-structure.py` checks the layout, names and READMEs; `python3 tools/run-tests.py`
runs every test suite. GitLab CI runs both.

## Add or change an item

1. Copy `tools/templates/README.md` into the new item folder and fill the header.
2. Add the parts under `skills/` and `plugins/`.
3. Run the check and the tests, then open a merge request.

## Third-party skills and tools

Installed from their own sources, not copied into the hub:

- ast-grep and ast-grep-outline: https://github.com/ast-grep/agent-skill
- caveman: https://github.com/JuliusBrussee/caveman
