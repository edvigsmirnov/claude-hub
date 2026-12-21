# Comments (`comments`, C)

Group C; never optional; no `depth` line (its stated limits line below); `code` allowed; never `blocker`.

## Owns

Filed by artifact (`common.md` filing): every comment in source files of any kind (code, tests, build
scripts, configuration files): implementation comments, doc comments and docstrings, task comments (`TODO`,
`FIXME`, `HACK`, `XXX`), commented-out code, links and ids inside comments; whether new comments meet
`comment-standards`; whether the change made an existing comment false; whether a comment the code needs is
missing. Borders:

- Hits of the configured linters, which Conventions and docs runs, on comment and doc-comment rules are filed here.
- A comment standing in for a better name is a Comments finding with a rename as its fix; an unclear name with no
  comment is Naming. A comment and a name that disagree are read for which one is wrong: the comment here, the
  name in Naming.
- Commented-out code is here; live code nobody calls is Reuse and simplicity.
- A comment and its code that disagree: the code is the defect, filed by its effect, when callers rely on the
  documented contract or the task states it; otherwise the comment is the defect, filed here.
- A `TODO` leaving work the task asks for undone is Task fit; its form is here.

## Applies

Always. With no comment line added and no comment in or above a changed function, the `checked` entry
says so with the `comments --group` count. A comment rule the repository writes is read through rule source 1 of
`common.md` like any written rule.

## Model

Inventory, one `checked` entry before any candidate: written comment rules (`comment-standards`, the
loaded agent instructions) with file and line; configured comment and doc rules (linter rules ERA001, TD, FIX,
S125; compiler doc checks such as `GenerateDocumentationFile` with CS1591; doc generators such as Doxygen, DocFX,
Sphinx, kernel-doc), from the Conventions and docs inventory; the repository's doc-comment format and the share of
documented siblings of the kinds the change adds, counted; the repository's `TODO` form, counted (`grep -c` of each
form).

## Scan

Truth first [PEP 8; Ibrahim; Radmanesh; Rani], then written rules, then the reading criteria:

1. Sort the lines of `comments --group` by category: directives and annotations (`@dataProvider`, `noqa`,
   `#pragma`) and license headers are counted and skipped, and files `init` classes as generated are not listed;
   commented-out code, task comments, interface docs and implementation comments are read [Steidl; Pascarella].
2. Truth of new comments: every identifier, literal, file name, unit and order a new comment names is checked
   against the code (`grep -w` each); a comment copied with code fits its new place [Wen].
3. Nearby Truth: comments inside and directly above each changed function (`comments --nearby`). Read first where
   the change edits literals, names, calls, conditions, return values or signatures, the kinds least often followed
   by a comment update [Wen]. A `TODO` or `FIXME` whose work the change did is stale [Google; Wen]. Length and style
   of nearby comments are no finding.
4. Truth elsewhere: for every identifier, constant value, file name or dependency version the change renames,
   removes or replaces, search the comment lines of the whole repository for the old form (`comments
   --stale-names`). A hit that now says something false is a finding of origin `change` [Wen].
5. Written rules: a new comment a written repository rule forbids, or that a configured comment linter or compiler
   doc check flags (new violations only, from the Conventions and docs run).
6. Reading criteria of `comment-standards` on new comments: Purpose and Code first (a comment made mostly of its
   member's name words is a trivial-comment hint [Steidl]), Interface (enough to write a call: errors, special
   cases, preconditions), Self-contained and Open work (a task id beside the fact, a bare link or id, a `TODO`
   without owner, issue or an actionable description [Wang]), No history (commented-out code, change logs,
   authors), Locality, Clarity, Brevity, No noise (doc that repeats the signature, empty doc tags).
7. Missing comments, only with proof: a probe that simplifies code which looks removable breaks a test or a run,
   and neither names nor a comment say why [Ousterhout; Spertus]. A missing interface doc is a finding only where a
   written rule or a configured check asks for it, or where the repository documents the comparable siblings
   (counted); a simple obvious member or an override needs none [Google Java 7.3].

## Leads

`comments --group` (scan 1), `comments --nearby` (scan 3), `comments --stale-names` (scan 4), the
Conventions and docs linter run (scan 5).

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

`code` and `build` : the extraction command and the comment lines; for a false comment, the comment line and
the code line it contradicts, or the `grep -w` that finds no match for the name it cites; `build` with the linter
or compiler output (CS1572 and CS1573 for doc tags that no longer match a signature); for a missing comment, the
probe run (`script` or `test`). A false comment found by scan 4 quotes the change line that renamed or removed the
name.

## Severity

Never `blocker`: `should-fix` for a comment that is now false and that a reader acts on (a wrong value,
unit, order, contract, condition or name) [PEP 8; Ibrahim; Radmanesh]; a new comment a written repository rule
forbids; a configured comment or doc linter error the change adds; a missing comment whose probe shows code that
looks removable and is not. `nit` for the other `comment-standards` breaks; a stale `TODO` or stale reference that
misleads no action; a missing interface doc where only a counted convention asks for it. No finding: legal headers,
directives and annotations, files `init` classes as generated, doc formats the repository requires; style of nearby
comments; a comment ratio [Steidl; Rani]; a missing doc on a simple obvious member or an override; an existing
comment the change did not make false, even if it was not updated [Ibrahim].

## Per profile

`feature`: new comments against every criterion; interface docs for new public members where the
repository documents comparable siblings or a rule asks. `fix`: nearby comments of the fixed lines read for the
assumption the bug came from [Wen]; a `TODO` or `FIXME` naming the bug is removed; a comment on the fix only where
the probe rule shows code that looks removable [Spertus]. `refactor`: scan 4 for every renamed, moved or replaced
name and constant; moved and copied comments fit their new place; comments describing the old structure are
updated or deleted [Wen]. `dependency`: comments naming the old version, or a workaround for it, searched and read.
`configuration`: comments beside changed keys (`#` in YAML, TOML, INI) state the new value, unit and meaning.
`released`: a doc comment of a released interface weighs as the contract (a false one is `should-fix`; a changed
contract is Compatibility); `unreleased`: same rules, no Compatibility border. Test-only change: comments in tests
under the same rules; test annotations are directives. `brownfield`: the repository's written comment rules and
counted doc-comment and `TODO` forms win over `comment-standards` where they differ; `greenfield`:
`comment-standards` and the language's official doc guide [PEP 257; Go doc comments; rustdoc; XML documentation
comments; Javadoc]. `whole`: every comment line sorted by category; leads ranked: comments naming identifiers or
files that do not exist (searched per name), commented-out code, `TODO` without owner, issue or description
(counted per form), trivial member comments; each finding names its count.

## Stated limits

The `checked` list ends with one line: comment lines listed and read, lines skipped as directives,
license or generated (counts), changed functions whose nearby comments were read, old names searched across the
repository, linters and compiler doc checks run (or "none configured"), and that links in comments were not opened
[Hata].
