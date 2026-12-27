# Claude Hub

Shared collection of Claude Code skills, hooks and plugins. Anyone can install items from it and add new
ones.

## Use an item

1. Clone this repository (`git clone https://github.com/edvigsmirnov/claude-hub.git`) and
   start Claude Code in the clone.
2. Ask Claude to install an item by its folder path: "install `<category>/<item>`".

Each item's README says what it does, what it needs and how to use it. After a pull, ask "update `<item path>`"
to get the new version; Claude lists your own changes to the installed copy before it replaces them. Ask "remove `<item path>`" to take it out.
An item installed into a project loads only after you trust that project folder in Claude Code.

The items are under the [MIT License](LICENSE).

## Layout

Items sit in category folders by usage area:

- `task-management`: work that spans sessions.
- `code-review`: reviewing changes.
- `context-efficiency`: keeping the context small.
- `toolset-improvement`: improving one's Claude Code setup and workflow.
- `writing`: how Claude writes the texts people and models read.
- `projects`: items for particular projects, in `projects/<repository-name>/<item>/` or `projects/shared/<item>/`.

A new category goes into this list and into `CATEGORIES` in `tools/check-structure.py`.

Item folder:

```
<category>/<item>/
  README.md
  skills/<skill-name>/           SKILL.md, scripts, templates, tests/
  plugins/<plugin-name>/         .claude-plugin/plugin.json, hooks/hooks.json, hook scripts, mods, tests/
  rules/<rule-name>.md           Claude Code rule, installed into the rules/ folder of the Claude folder
  output-styles/<style-name>.md  output style, installed into the output-styles/ folder of the Claude folder
```

A rule without `paths` frontmatter loads into every session and costs context there; a rule with `paths` loads only
when Claude reads or edits a matching file. Format:
[Claude Code rules](https://code.claude.com/docs/en/memory#organize-rules-with-claude/rules/).

An output style applies only in sessions where the user picks it, with `/output-style` or `outputStyle` in
`settings.json`. Format: [Claude Code output styles](https://code.claude.com/docs/en/output-styles).

## Add an item

1. Copy `tools/templates/README.md` into `<category>/<item>/README.md` and fill in the header.
2. Add the parts under `skills/`, `plugins/`, `rules/` and `output-styles/`.
3. Add tests for every script and hook you add or change, in a `tests/` folder inside that skill or plugin folder.
   `tools/run-tests.py` finds the folder on its own.
4. Run `python3 tools/check-structure.py` (layout, names, READMEs, tests present) and
   `python3 tools/run-tests.py` (all test suites, several processes at once; add an item folder to run only its
   suites). Run the tests with `python3.10` too, the oldest version the hub supports. For a plugin with a mod, also run
   `claude plugin test <plugin folder>`. An item whose code differs by operating system gets a workflow in
   `.github/workflows/`, which runs its tests on the systems you do not have.
5. Open a pull request.

## Rules

- Names: lowercase words joined by hyphens. Skill and plugin folder names
  are unique across the hub and equal the `name` in their `SKILL.md` or `plugin.json`. Rule file names are unique
  across the hub, and so are output style file names and the style names users pick (the frontmatter `name`, else
  the file name).
- Item README: frontmatter `name` (the folder name), `description` (one line) and `author`; `repositories` for
  items under `projects/`; optional `requires` and `scope` (`user` by default, or `project`). Body headings
  `## What it does` and `## How to use`, optional `## Install notes`. It addresses the people who install and use
  the item: what they run and what they get.
- Python scripts and their tests use the standard library only (Python 3.10 or later), plus the skill scripts of
  another hub item that the README's `requires` names; installed, that item's skills sit beside the item's own.
  Every skill or plugin folder with Python code has a `tests/` folder with `unittest` suites (`test_*.py`) that cover
  its scripts and hooks. A change to a script comes with a test that fails without the change.
- No personal paths, preferences or reply styles in item files. A reply style for everyone ships as an output style,
  which applies only when a user picks it; a rule may set criteria for all text, replies included. Examples use
  placeholders (`PROJ-101`,
  `feature-x`), never names, tickets or details of real projects. Settings a user may want to change are
  environment variables with documented defaults, set in the `env` key of `settings.json`.
- One source per item: no file is copied between items. Tools from elsewhere are named with their source in the
  README of the item that uses them, not copied in.
