# Naming (`naming`, N)

Group C; never optional; no `depth` line (its stated limits line below); `code` allowed; never `blocker`.

## Owns

Filed by artifact (`common.md` filing): every name the change declares, renames or leaves standing over
changed behaviour, in source and test files of any kind: types, functions and methods, parameters, fields and
properties, variables, constants, enum members, modules, packages and namespaces, files and folders of code,
configuration keys, environment variables, command-line flags and route segments; whether new names meet
`naming-standards`; whether the change made an existing name false; whether a rename reached every use in code.
Borders:

- A test's own name (does it state behaviour, condition and outcome) is Tests Focus, and Naming's `checked` entry
  excludes test names. Identifiers inside tests (helpers, fixtures, providers, constants) and the form of test
  names (case, `test` prefix, `DataProvider` suffix) are here.
- No precise name fits because the unit has several jobs: Design. A vague module or package name (`util`,
  `common`, `helper`) is here; the grab-bag content behind it is Design.
- Old names left in docs, samples and data are Conventions and docs; in code, here; in comments, Comments.
- A dishonest name that made a caller wrong is filed by its effect in Correctness; the name is evidence and its
  rename part of the fix.
- Names users type (configuration keys, flags, environment variables, routes) are here for form and meaning.
- Two functions doing one job under two names are Reuse and simplicity; two words for one concept are here.
- Counted terms: Naming owns them in identifiers, User experience in shown text, Clarity in documents and data
  labels (`common.md` § Lenses).

## Applies

Always. With no new or renamed name and no changed function whose name could have become false, the
`checked` entry says so with the `new-names --group` count.

## Model

Inventory, one `checked` entry before any candidate: written naming rules (`naming-standards`, the loaded
agent instructions: case per kind, folder and namespace rules, domain abbreviations, glossary) with file and line;
configured naming lints from the Conventions and docs inventory (Ruff or flake8 `N`, typescript-eslint
`naming-convention`, `.editorconfig` `dotnet_naming_rule` with the `IDE1006` severity, clang-tidy
`readability-identifier-naming`, Checkstyle naming checks, `revive` `var-naming`); counted forms per kind the change
adds, in the module first (case, prefixes and suffixes such as `I`, `_`, `Async`, `DataProvider`, acronym casing,
getter form, test name form), and the language's idiom where the repository has no count.

## Scan

Honest first [Avidan and Feitelson; Arnaoudova], then written rules, then Consistent, then the reading
criteria:

1. List the names: `new-names --group <n>` per group with its declaration kind (diff, merge request), or the
   declared names (whole), plus config keys and file names from the diff. Count and skip external names whose
   form an outside party fixes (OS and library API mirrors, protocol and serialized field names, framework
   overrides and event handlers, generated code) and names moved unchanged from the base.
2. Honest on new names, by the antipattern families [Arnaoudova]: accessors and predicates (a `get` or bare-noun
   query that writes or returns no attribute; an `is`, `has` or `can` returning more than a boolean or nothing; a
   `set` that returns); single against multiple (a plural for one value, a singular for a collection, by declared
   or returned type); validation and transformation (a `validate` or `check` that reports nothing, a `to`,
   `convert` or `build` that returns nothing); antonyms between name and type; a name promising less or other than
   the body does (`SetX` that appends); language conversion idioms [Rust C-CONV]. Read the declaration and its
   body; for parameters, a boolean argument that makes the name false.
3. Nearby Honest: for each changed function (`new-names --nearby`), its name and its parameters' and result's names
   against the new body; for each changed variable or field, whether it now holds another unit, kind or number. A
   name the change made false is a finding of origin `change`.
4. Written rules and lint: new names a written repository rule forbids, and new hits of a configured naming lint
   on new names (from the Conventions and docs run).
5. Consistent: for each concept word in a new name, `grep -c` the repository for the words already used for that
   concept (synonyms, spelling variants such as `Center` and `Centre`) and for other meanings of the same word
   [Deissenboeck and Pizka]. A mixed count is no finding.
6. The other criteria on new names: Precise, Distinct, Readable (abbreviations counted in the repository, dropped
   letters, needless words and member markers), Role not type, Units and bounds, Grammar of use, Length follows
   scope. Parameters and public names first [Avidan; Google Java].
7. Renames: every use of the old name in code is gone (`grep -w <old>` 0 in source and tests, or each hit read),
   with old and new paired from the rename list; the new name passes scans 2 to 6.

## Leads

`new-names --group` with kinds and callers (scans 1, 2), `new-names --nearby` (scan 3), rename pairs and
`removed-names` (scan 7), the Conventions and docs lint run (scan 4).

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

`code` and `build` : the `new-names` line or the search, and the lines the criterion names: for Honest, the
name and the body or type lines that contradict it; for Consistent, Readable and form, the counts of both forms;
for Units, the declaration and a use that needs the unit; `build` with the lint output. A finding names the broken
criterion and its contradicting line or count; a name the reviewer would have chosen differently is no finding and
no `questions` entry [Feitelson]. The fix is the new name, applied to the declaration and every use, with the
`grep -w` count before and after.

## Severity

Never `blocker`: `should-fix` for a dishonest name, new or made false by the change; a name a written
repository rule forbids; a configured naming lint error the change adds. `nit` for the other criteria and a form
break against a counted convention with no written rule. No finding: external names; unchanged names away from
the change; a mixed count; a local convention that breaks a meaning criterion (a `questions` entry); a single
letter in a scope of a line or two, loop indexes, type parameters and customary receiver names [Google C++; Go]; a
preference with no criterion.

## Per profile

`feature`: new names against every criterion, public names and parameters first. `fix`: nearby Honest
of the fixed function: a name whose promise led to the bug joins the Correctness fix; a fix that changes what a
function does renames it when the name no longer fits. `refactor`: every rename complete in code; moved code keeps
one word per concept with its new module; a parallel new version of an API keeps a similar name with a meaningful
suffix, never `Ex` or `2` alone [.NET]. `dependency`: names mirroring the dependency's API are external; wrappers
follow the repository's form. `configuration`: new keys, flags and environment variables follow the counted form of
their siblings and carry the unit when the value has one. `released`: a renamed released name goes to
Compatibility; `unreleased`: free to rename, same rules. Test-only change: identifiers inside tests under the same
rules. `brownfield`: counted repository forms and written rules win over `naming-standards` form; `greenfield`: the
language's official guide for form [PEP 8; Google style guides; .NET; Swift; Rust API guidelines; Go decisions]
and `naming-standards` for meaning. `whole`: declared names of the target; leads ranked: Honest patterns findable by
search (a `get` or `is` function with no return, an `is` returning a non-boolean), synonyms for one concept across
the target (counted), vague module and package names, then the reading criteria; each finding names its count.

## Stated limits

The `checked` list ends with one line: names listed and read, external and moved names skipped
(counts), changed functions whose names were read for Honest, concept words counted, renamed names searched, and
naming lints run (or "none configured").
