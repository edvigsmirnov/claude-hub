# Rules for every area

Read by triage, every group session and the test pass. Each area file (`areas/<id>.md`) adds its own scope, scan,
proof and severity rows on top of these rules and never contradicts them. Sources cited in brackets are listed in
`areas/sources.md`.

## Rule sources

Every convention or practice judgement takes its rule from the first source that has one:

1. Written rules: the repository's instructions, contributing guide and docs, each within the scope it states.
2. The configured formatter or linter, on violations new in the change.
3. Counted consistency, nearest scope first (the file, the module, the repository), proven by counting
   (`grep -c`, ast-grep match counts), never by taste. A mixed count is no convention.
4. The language's official style guide or the framework's docs, only with a concrete impact on correctness,
   security, resources, error handling or maintenance cost.
5. Preference is no finding.

A convention or practice finding's `impact` opens with its basis: `Repository convention (<n> of <m> <units>): ...`
or `Best practice (<source>): ...`. Every fix is written in the repository's style. A change that follows a
repository convention conflicting with established practice gets a `questions` entry, not a finding.

## Coverage

Every applied area except `tests` judges every file of every reading group and records them per group in
`groups[n].judged.<area>`. Every applied area has at least one `checked` entry naming what was found sound. Only the
five optional areas (`security`, `performance`, `compatibility`, `ux`, `tests`) may record `"applies": false`, with
the reason.

## Filing

1. A finding goes to the area of its effect: the quality a user, operator or maintainer loses when the defect acts
   [IEEE 1044 Effect; ODC Impact]. The way it was found never decides the area.
2. Several effects: the most severe effect decides. On equal severity the earlier group wins (A, then B, then C),
   and inside a group the listed order [Beller]. The `impact` names the other effects in one clause ("also slows
   the save path").
3. By artifact: assertions, coverage, isolation and determinism of test code go to Tests; duplication, dead
   helpers, one-user abstractions and complexity in test code go to Reuse and simplicity; a production defect a test
   exposes goes to the area of its effect.
4. One defect, one finding. Further places with the same defect, found by the pattern sweep, go into its `also`.

Borders between two areas are written once, in the file of the area that receives the item.

## Severity

Impact times reach; `blocker` and `should-fix` block `ship`, `nit` never does [Google; Conventional Comments;
GitLab].

| Impact, the worst proven effect | Normal path (usual input, ordinary user, main flow) | Unusual but possible path | No reach shown |
|---|---|---|---|
| High: breaks the task, loses or corrupts data, opens a security hole, breaks a caller or a budget the repository states | `blocker` | `should-fix` | no finding |
| Medium: degrades behaviour (slower than the base, worse message, extra work for the user), or a design, convention or test break with a counted maintenance cost | `should-fix` | `should-fix` | no finding |
| Low: no behaviour effect, polish | `nit` | `nit` | `nit` |

- A behaviour candidate with no path that reaches it is dropped. Maintainability findings have no runtime reach and
  use the normal-path column.
- A maintainability finding is `should-fix` only with a counted cost or a written rule it breaks; a preference with
  neither is no finding [Google].
- An area's own severity rows refine the matrix for its effect and never contradict it.
- Caps: `tests` findings are at most `should-fix`; findings proven by the `code` exceptions `missing-release` and
  `persisted-rename` are at most `should-fix`.

## Origin

- `change`: a problem on new or changed lines. It is fixed now [Google].
- `pre-existing`: a problem on untouched lines, even in a touched file. It never blocks, whatever its severity, and
  the report recommends a ticket [Google; GitLab; Clean as You Code].
- Scope `whole` uses no origin: every finding counts against the goal, and a problem the plan already names is still
  a finding, marked with its planned step.

## Applicability

- Groups A and C always apply. Tests applies by its trigger (`areas/tests.md` § Applies).
- Each group B area has a trigger list built from the diff (its file's § Applies). An empty list skips the area;
  the setup and the report show the skip in one line naming the list's kind ("no hot paths: no loops over growing
  data, no per-frame or per-request code, no queries").
- Widenings: stage `released` and Compatibility (§ Profile); kind `dependency` makes Compatibility and the
  supply-chain part of Security apply; any change to authentication, cryptography or exposure settings makes
  Security apply.
- The repository's instructions may switch an area on or off for all its reviews; the request wins over both. The
  setup names the source of each switch [ISO 25010 stakeholder goals; NIST SSDF PW.7.1].

## Profile

Triage sets one profile and shows it on the setup's **What** line in plain words ("a bug fix in released code,
brownfield"). It is stored as `profile` in `review.json`: `kinds`, `emergency`, `stage`, `field`, `greenfieldPaths`;
the scope comes from the `mode` in `state.json`. Each axis changes the review only through the knobs here and in
each area file's § Per profile; a missing axis line means no change.

- **Kind**, one or more, each adding its knobs: `feature` (new or changed behaviour the task asks for), `fix`
  (corrects behaviour; `emergency` is a flag on it), `refactor` (changes structure, claims no behaviour change; test
  restructuring included), `dependency` (adds, removes or updates a third-party package or its lock file),
  `configuration` (configuration values, feature flags, build or CI files). Source order, first match wins: the
  request's words; the task file or ticket type; the branch prefix and commit types (`bugfix/`, `feature/`, `fix:`,
  `feat:`, `refactor:`); the diff's file classes (only manifests and lock files: `dependency`; only configuration
  files: `configuration`).
- **Stage**: `released` when anything outside the repository depends on the code (a published version at or above
  1.0.0, a live service or shipped app, stored user data, other repositories calling it) [SemVer 4-5; Hyrum];
  otherwise `unreleased`. Signals: release tags and version, deploy configuration, changelog, the repository's agent
  instructions. With no signal, the Goal question names the guess.
- **Field**: `brownfield` when sibling code for the change's concern exists; `greenfield` when the change creates the
  first code of its concern. A brownfield repository can hold a greenfield module: list it in `greenfieldPaths`.
- **Scope**: `diff` (branch, uncommitted, ref, merge request) or `whole` (an audit of the current state).

Kind table: the requirement source for Task fit and the check that runs first in the pass. Each area's § Per profile
holds its own added checks.

| Kind | Requirement source | First in the pass |
|---|---|---|
| `fix` | the bug report: steps, expected and actual result; with none, the task text and the commit message | reproduction (Task fit 4), then the fix check (Correctness 8) |
| `feature` | the task and its acceptance criteria | the Design architecture check (Design 7) |
| `refactor` | "observable behaviour unchanged" plus the stated structural goal; an unclear goal goes to `questions` | the preservation proof (Task fit 6) |
| `dependency` | the reason for the change (a fixed vulnerability, a needed API, a platform requirement) | the changelog between the versions and its call sites |
| `configuration` | the intended value and its effect | the value domain and its consumers |

Knobs shared by every area:

- `released`: an unasked behaviour change that callers or users can observe is at least `should-fix`, even when the
  documented contract allows it [Hyrum]. A deploy that cannot be undone (a destructive migration, a stored format
  the old version cannot read) names its rollback; with none it is a Compatibility `should-fix` [SRE].
- Emergency fix (a small change for a bug that significantly affects users in production, or a major security
  hole): group A and Security findings block as usual; group C findings do not block and are listed as a follow-up
  review [Google emergencies].
- `unreleased`: earlier versions of the repository's own public interface and stored formats are no consumer, except
  consumers the repository names (another repository, fixtures or saved data the team keeps) [SemVer 4].
- `brownfield`: conventions come from the written rules, then sibling code in the same module, then the project.
- `greenfield`: convention findings need a written rule; with none, the author's consistent choice is accepted
  [Google]. A structural choice that later code will copy (module layout, error model, naming scheme) and that no
  plan, README or decision record states goes to `questions` as "record this decision" [Nygard].
- `whole`: requirements come from the project's goals, plan and release criteria; the Design architecture check
  runs first, then the groups by risk [OWASP Code Review Guide]; proofs run against the goal or the documented
  contract, with no base to compare.

## Proof

- Groups A and B need an executed proof: `test`, `script`, `run`, `build`, `mutation` or `exploit`. `code` is refused
  except through the area's own `proof.exception`: `missing-requirement` (Task fit), `shown-text` (User
  experience), `missing-release` (Performance and resources), `persisted-rename` (Compatibility).
- Group C proves with `code`: the search command, its match count and `path:line` quotes. Tests also takes
  `mutation`, `test` and `script`.
- A candidate the proof does not confirm is dropped. An unproven security, data-loss or corruption risk goes to
  `questions` as `Unproven risk: ...` and never changes the verdict.

## Stated limits

`sections.<id>.depth` holds `run` (what ran or what tools proved) and `read` (what was only read). It is required
for every applied group B area, for Design, Reuse and simplicity, and Conventions and docs, and for Correctness when
the concurrency model applies. Each area file's § Stated limits says what its line names. When a specialist part
(privacy and security, concurrency, accessibility, internationalization) has a `read` part, the page adds "a
qualified reviewer is advised" [Google].

## Leads

A tool line (`review.py` scans and listings, analysers, SAST, `lizard`, clone detectors, the architecture checker,
a coverage report) is a lead to check, never a finding by itself. A lead becomes a finding only with its own proof.
The tools that ran go into `depth.run`.
