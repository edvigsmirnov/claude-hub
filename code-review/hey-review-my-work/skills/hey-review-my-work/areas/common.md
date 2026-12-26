# Rules for every area

Read by triage, every group session and the test pass. Each area file adds its own scope, scan, proof and severity
rows on top of these rules and never contradicts them. Proof: `proof.md`; the five general areas of other work:
`general.md`; field areas: `criteria.md`. Sources cited in brackets are listed in `sources.md`.

## Lenses

Every file of the review gets one lens from its class; the lens decides which areas judge it.

| Class | Lens | Files |
|---|---|---|
| `source` | code | source code |
| `test` | code | test code; test data, a data file the tests use (a JSON fixture, a snapshot) |
| `config` | code | build and tool configuration (`package.json`, `*.csproj`, CI files); settings the code reads (`appsettings.json`, `.env.example`) |
| `prose` | work | documents (a README, a design doc, a spec) |
| `data` | work | content data (level files, balance tables, localization texts) |
| `image` | work | pictures |
| `generated`, `binary`, `link`, `submodule` | none | generated files (build output, vendored copies, lock files), other binary files, links and submodules: never read |

`init` prints each file's class with its evidence: a repository declaration, a test runner's configuration or
default, the file's content, a saved project rule, or a guess from its name or folder. Triage confirms or corrects
each guess, and corrects any other class only with its reason (balance tables under `config/balance/**` are content
data, class `data`; a YAML file the build reads is configuration, class `config`), recorded by glob.

A file of one lens also gets an area of the other when its trigger holds; that area owns the fact there. A cross
area joins only when the review has code-lens files or the file is a repository doc; User experience joins
localization files and layout assets in every review, since no work area checks their keys, placeholders and length
limits, or the layout of a screen.

| Trigger | Area added | Owns there |
|---|---|---|
| repository docs (README, `CLAUDE.md`, `AGENTS.md`, docs folders, changelogs, configuration samples) and any document naming code the change touches | Conventions and docs | each documented command, path, option and name against the code; docs updated with the change |
| stored data and configuration that code reads across versions (saves, serialized assets, configuration keys and defaults, fixtures, seed data) | Compatibility | old data on new code, version skew |
| localization files and layout assets (scenes, prefabs, UXML, styles, fonts) | User experience | key completeness, placeholder parity, length limits, shown terms, layout |
| a review of commits or a merge request; model instructions written as strings in code (prompt templates, text a hook or tool returns to a model) | Clarity | the wording of the commit messages, the merge request description and those strings |

One owner per fact two areas share; the other area points to the owner:

| Fact | Owner | Not in |
|---|---|---|
| localization keys, placeholders and length limits | User experience | Clarity; `proof.md` § By kind of work keeps only the quote for tone, terms and errors |
| data keys, ids, units and value ranges the current code reads | the seam pass, filed by effect | Fit with surroundings; Compatibility keeps only version skew |
| counted terms | Clarity in documents and data labels, User experience in shown text, Naming in identifiers | Clarity skips localization files and shown literals |
| criteria of `writing-standards` | Comments in comments, User experience in shown text of code and localization files, Clarity in documents and data labels of the work, commit messages, the merge request description and model instructions in code | each text is judged by one of the three |
| criteria of `documentation-standards` in technical documents | Clarity | Conventions and docs keeps criterion 3, True; Reuse and simplicity keeps a second document for one job and detail its reader does not need |
| a documented command, path, option or name | Conventions and docs | Evidence keeps claims about results, quality and readiness |
| consumers of the work | the seam pass for code readers, Compatibility for old versions | Fit with surroundings keeps people, teams and non-code consumers |
| one way to do one job, known building blocks first | Reuse and simplicity | Design keeps a unit placed in the wrong layer or module |

Balance values kept in source code are judged by the code areas (Correctness, duplicated values), not by field
criteria.

## Rule sources

Every convention, practice or work judgement takes its rule from the first source that has one:

1. The task: its goal, non-goals and done definition, for Task fit and every judgement of other work [Scrum
   Guide; Google design docs].
2. Written rules: the repository's instructions, contributing guide, docs and recorded decisions, each within the
   scope it states.
3. The configured formatter or linter, on violations new in the change (code lens).
4. The field criteria approved for this review, each with its opened source (work lens, `criteria.md`).
5. Counted consistency, nearest scope first (the file, the module or folder, the repository), proven by counting
   (`grep -c`, ast-grep match counts), never by taste. A mixed count is no convention.
6. The language's official style guide, the framework's docs or the field's canon, only with a concrete effect on
   correctness, security, resources, error handling, maintenance cost or the work's use.
7. Preference is no finding: rejecting work because the reviewer would have used another method is invalid [ACM
   General, Instructions to reviewers].

A finding's `impact` first states the effect: who or what is affected, and the path that reaches it. Its last
sentence gives the basis in plain words: the task clause, the written rule and where it stands ("`CLAUDE.md`
§ Commits allows only the types dev, feat, fix and misc"), the field criterion by name, the count ("none of the 22
other theme folders copies pictures"), or the source of the practice. The kinds above decide whether a point is a
finding; the reader needs the basis, not the kind's name, so no impact opens with a label such as
`Project rule (<source>):`, and `build_report.py` refuses one that does. Every fix is written in the repository's
style. A change that follows a project rule conflicting with established practice gets a `questions` entry on code
and a judgement entry on other work, not a finding.

## Reading

- Read every reading unit of a group before judging it: preparation comes before the examination [IEEE 1028].
- Before counting anything in data, build the dictionary of its field names from the data's schemas or the
  project's docs (`proof.md` § Data).

## Coverage

Every applied area except `tests` judges every file of its lens in every reading group, a cross area also the files
its trigger adds, and records them for group n in `groups[n-1].judged.<area>`. Every applied area has at least one
`checked` entry naming what was found sound. Only optional areas (`security`, `performance`, `compatibility`, `ux`,
`tests`, `research` and field areas) may record `"applies": false`, with the reason. Excluded files and parts not
judged are named with their reason, so the report shows what the review did not cover [ACM General, Instructions
to reviewers].

## Filing

1. A finding goes to the area of its effect: what a user, reader, operator, maintainer or consumer loses when the
   defect acts [IEEE 1044 Effect; ODC Impact]. The way it was found never decides the area.
2. Several effects: the most severe effect decides; on equal severity the earlier area in report order wins, field
   areas last [Beller]. The `impact` names the other effects in one clause ("also slows the save path").
3. By artifact: assertions, coverage, isolation and determinism of test code go to Tests; duplication, dead
   helpers, one-user abstractions and complexity in test code go to Reuse and simplicity; a production defect a test
   exposes goes to the area of its effect.
4. One defect, one finding. Further places with the same defect, found by a sweep for the pattern, go into its
   `also`.
5. A defect where other work and code meet (a value the code reads, a key the code looks up) goes to the area of its
   effect, with the other location in `also`.

Borders between two areas are written once, in the file of the area that receives the item.

## Severity

Impact times reach; `blocker` and `should-fix` block `ship`, `nit` never does [Google; Conventional Comments;
GitLab]. Necessary changes (`blocker`, `should-fix`) and suggestions (`nit`) stay apart in the report [ACM General,
Instructions to reviewers].

| Impact, the worst proven effect | Normal path or use (usual input, ordinary user or reader, main flow) | Unusual but possible path or use | No reach shown |
|---|---|---|---|
| High: breaks the task, misleads a decision, loses or corrupts data, opens a security hole, breaks a caller, a consumer (a build, a client, a document that depends on it) or a budget the repository states | `blocker` | `should-fix` | no finding |
| Medium: degrades behaviour or use (slower than the base, worse message, extra work for the user or reader, a wrong value with a small effect), or breaks a written rule or counted consistency, or a design, convention or test break with a counted maintenance cost | `should-fix` | `should-fix` | no finding |
| Low: no effect on behaviour or use, polish | `nit` | `nit` | `nit` |

- A behaviour candidate with no path that reaches it is dropped; a path that present data does not take but the
  format, schema or specification allows is a possible path (`proof.md` § Dropping a candidate). Maintainability
  findings have no runtime reach and use the normal-path column.
- A maintainability finding is `should-fix` only with a counted cost or a written rule it breaks; a preference with
  neither is no finding [Google].
- An area's own severity rows refine the matrix for its effect and never contradict it.
- Caps: Tests, Comments and Naming findings are at most `should-fix`; findings proven by the `code` exceptions
  `missing-release` and `persisted-rename` are at most `should-fix` (`proof.md`).

## Origin

- `change`: a problem on new or changed lines or parts of the work. It is fixed now [Google].
- `pre-existing`: a problem on untouched lines or parts, even in a touched file. It never blocks, whatever its
  severity, and the report recommends a ticket [Google; GitLab; Clean as You Code].
- Scope `whole` uses no origin: every finding counts against the goal, and a problem the plan already names is still
  a finding, marked with its planned step.

## Applicability

- Lens first: an area takes part when its lens has files in the review, a cross area also by its trigger
  (§ Lenses). An area whose lens has no files has no section at all.
- Code lens: groups A and C always apply; Tests applies by its trigger (`tests.md` § Applies). Each group B area has
  a trigger list built from the diff (its file's § Applies). An empty list skips the area; the setup and the report
  show the skip in one line naming the list's kind ("no hot paths: no loops over growing data, no per-frame or
  per-request code, no queries").
- Code widenings: stage `released` and Compatibility (`flows/code.md` § Profile); kind `dependency` makes Compatibility and the
  supply-chain part of Security apply; any change to authentication, cryptography or exposure settings makes
  Security apply.
- Work lens: Robustness, Evidence, Fit with surroundings and Clarity always apply; Research adequacy only to research
  and decision records (`general.md`); one field area per field whose criteria the user approved (`criteria.md`).
- The repository's instructions may switch an area on or off for all its reviews; the request wins over both. The
  setup names the source of each switch [ISO 25010 stakeholder goals; NIST SSDF PW.7.1].

## Stated limits

`sections.<id>.depth` holds `run` (what ran or what tools proved) and `read` (what was only read). It is required
for every applied group B area, for Design and for Conventions and docs, for Reuse and simplicity when the group has
code-lens files, and for Correctness when the concurrency model applies. Each area file's § Stated limits says what its
line names. When a specialist part (privacy and security, concurrency, accessibility, internationalization) has a
`read` part, the page adds "a qualified reviewer is advised" [Google].

## Leads

A tool line (`review.py` scans and listings, analysers, SAST, `lizard`, clone detectors, the architecture checker,
a coverage report) is a lead to check, never a finding by itself. A lead becomes a finding only with its own proof.
The tools that ran go into `depth.run`.

## Verdict

`ship` when no open `blocker` or `should-fix` of origin `change` is left; `fix-first` when each of them has a local
fix; `rework` when one needs another approach, not a local fix.
