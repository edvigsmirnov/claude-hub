# Conventions and docs (`conventions`, V)

Code lens, plus repository docs and any document naming code the change touches (`common.md` § Lenses); group C;
never optional; `depth` required (the stated-limits line below); `code` allowed. Owner of each documented command,
path, option and name checked against the code; Evidence keeps claims about results, quality and readiness.

## Owns

Conformance to the repository's written rules and counted conventions (formatting, file idioms, notation,
file and namespace layout rules, error reporting style), log content for operators, repository documentation
(README, docs folders, agent instructions such as `CLAUDE.md` and `AGENTS.md`, changelogs, config samples, API
descriptions), change descriptions when the review covers commits, and generated files [IEEE 1044 Standards,
Description; Chen and Jiang]. The rule sources and their order are in `common.md`. Borders:

- Reference docs generated from doc comments are here only for their regeneration; the comments they come from
  are Comments.
- Notation and parameter order against sibling APIs, and file or namespace layout rules the repository writes,
  are here; the words of names are Naming; which module a unit belongs in and the structural pattern are Design.
- Reuse, parallel structure and duplicated logging code are Reuse and simplicity.
- Dropped errors and a crash in a log line are Correctness; how a reported error is logged (level, logging object,
  message content) is here.
- A lock file out of step with its manifest is Correctness; here only that a generated file came from its
  generator.
- Suppression directives (`noqa`, `eslint-disable`, `# type: ignore`, `@SuppressWarnings`,
  `#pragma warning disable`) are here (scan 4), not Comments; "no new comments" rules do not apply to them.
- Test code follows the same conventions and is checked here; what a test checks is Tests.

## Applies

Always. A change with no code still gets the docs and stale-reference checks; a docs-only change gets
the docs scan and one `checked` line for the rest.

## Model

Inventory, one `checked` entry before any candidate: the written rules covering the changed file kinds,
with file, line and scope statement; the configured formatters and linters for those kinds (vendored configuration
excluded) and whether they run here; the docs describing the changed area (found by changed and removed names, the
feature's words, and `co-change` partners that are docs); whether a changelog exists and its format (last
entries); generated and tool-written files in the change (the files `init` classes as generated, by a declaration
or a generator's marker comment, with that evidence) with the generator command; the
logging objects and levels used for the changed file kinds, counted.

## Scan

Most frequent in past reviews first [Aghajani], then style and consistency [Google], then logging:

1. Stale references: for each identifier `removed-names` lists, and for the old value of every default, limit,
   message or flag meaning the change alters, search docs, samples, changelogs, API descriptions, config, agent
   instructions and comments outside the change; every hit that now describes wrong behaviour is a finding [Tan;
   Aghajani].
2. Docs updated with the change: when the change alters how users or developers build, test, run, configure or
   release, the docs that describe it change in the same change; a new option, command or config key is documented
   where its siblings are (count the documented siblings); docs of deleted or deprecated code are deleted; a changed
   code example in docs runs when cheap [Google; Aghajani].
3. Changelog and change description: where the repository keeps a changelog, an entry in its format and section
   [Keep a Changelog]; when the review covers commits, each message follows the repository's written commit format
   and still describes what the commit does [Google CL descriptions]; how well it reads is Clarity's.
4. Formatting and suppressions: with a configured formatter or linter, run it on the changed files and report new
   violations only; without one, written rules, then counted style, on new and touched lines only [PEP 8].
   Suppression directives: one the tool reports as unused [ESLint reportUnusedDisableDirectives; mypy
   warn_unused_ignores]; one without the reason or rule code a written rule asks for; one that silences a real
   defect (rerun without it and read the message), filed by that defect's effect. Code rewritten so the tool
   understands it beats a directive [Holzmann 10; PEP 20].
5. Idioms, notation and layout: language features, error-return style, parameter order and notation as the
   sibling code uses them, counted; file and namespace layout rules the repository writes.
6. Style mixed into functional hunks: a hunk that reformats or restyles lines beyond what the change needs,
   together with a functional change, unless the repository's formatter produced it or its written rule asks to fix
   touched statements [Google; Herzig].
7. Error reporting and logging: a new failure path reports errors the way sibling code does (logged, returned or
   raised, counted); the logging object is the one the siblings use (counted); the level matches the meaning (an
   error at debug, debugging text at info or error) [Chen and Jiang]; the message names the operation and the
   identifying values an operator needs [IEEE 1044]; dynamic content prints readably (no raw byte arrays or object
   ids) [Chen and Jiang]; release-build logging rules the repository writes are kept.
8. Generated files: a file with a generator is regenerated, not hand-edited: rerun the generator when cheap and
   diff, else compare the edit with the generator's input. A tool-written file without a generator (an
   editor-written scene or prefab) is checked for behaviour by its owning section, not regenerated. Generated and
   vendored files are not checked for style.

## Results

`sections.conventions.results`, in a whole review:

- `freshStart`: can a new colleague get from a clone to a running product with the documented steps alone [GitHub
  scripts]? Clone the head into an empty folder of the session's own temp folder, since the user's checkout holds
  installed packages, caches and local settings that hide a missing step. Follow the README word for word up to the
  first run and the first test run; of several documented ways, take the one for developers and name the others as not
  checked. Entries name the steps done with their time, the step where it stopped, and each thing that was needed and
  not written down. A wrong or missing step is a finding of scan 2. Keep installs inside the clone (a virtual
  environment, a local package folder, a container). A step that changes the user's machine, needs an account or a
  licence, or takes long and was not agreed in the setup is not run: go up to it and end with "Not checked: <the rest
  and the reason>". When the review includes uncommitted files, copy them over the clone and say so.

## Leads

`removed-names` (scan 1), `co-change` doc partners (scan 2), the configured formatters and linters on base
and head (scan 4).

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

`code` allowed, with the count each kind needs: the written rule at `path:line` and the violating line;
the formatter or linter command and its new violation, base against head; both counts in the named scope
(convention); the doc line and the removed name's `git grep -w` count on the head, or the old value next to the
new one (stale reference); the changed behaviour and the doc that describes it, with the sibling count for a
missing doc; the generator command and its diff, or `Not run:` with the generator input compared; the hunk with
both kinds and the formatter run (mixed style); the rerun without the directive and its message (suppression). A
doc example finding runs the example (`run`). A logging finding quotes the line and the sibling counts.

## Severity

`should-fix` for a written rule broken; a configured linter error the change adds; a doc, agent
instruction or config sample that now tells its reader something wrong the reader acts on (a command, path,
default or method that no longer exists or behaves otherwise) [Google]; a hand edit to a generated file the next
regeneration loses; an error logged at a level the repository's release builds drop, or a new failure path with no
report where all siblings report; a suppression without the reason or rule code a written rule asks for. `nit` for
a counted convention broken with no written rule; formatting outside a formatter's reach; a doc incomplete for new
behaviour; a changelog entry missing or in the wrong section; a log message without the operation or values; style
mixed into a functional hunk; an unused suppression. No finding: preference without a rule, a tool or a count; a
mixed count; style of untouched lines; style of generated and vendored files; an outside style guide's
recommendation that the local code consistently does otherwise (a `questions` entry when it has a concrete
impact).

## Per profile

`feature`: the docs scan in full. `fix`: docs that described the wrong behaviour as correct are
updated; the changelog entry under Fixed where one is kept. `refactor`: stale references first (renames and moves
produce them); formatting-only refactors are checked against the formatter, and a behaviour change in restyled
hunks is the mixing finding. `dependency`: docs and samples naming the old version or its removed options;
generated lock and client files produced by their tools. `configuration`: config samples, docs of defaults and the
old-value search for every changed key. `released`: user docs and changelog entries for every observable change;
a stale public doc is at least `should-fix`. `unreleased`: docs follow the change; changelog only where the
repository keeps one for unreleased work. `brownfield`: written rules, then counts; restyling untouched code is not
asked for. `greenfield`: written rules and the language's official style guide; a count needs the same form in at
least the changed files. `whole`: formatter and linter over the whole code base as leads ranked by count; docs
checked against the code for every documented command, path, option and name [DOCER]; each finding names its
count.

## Stated limits

The `checked` list ends with one line naming the formatters and linters run (or "none
configured"), the docs folders and file kinds searched for stale references, and whether a changelog exists.
