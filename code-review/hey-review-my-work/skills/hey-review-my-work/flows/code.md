# Code lens

The steps that run only when the review has code-lens files (source, tests, build and settings files). `SKILL.md`
names where each one runs. Sources cited in brackets are listed in `areas/sources.md`.

## Profile

Triage sets one profile and shows it on the setup's **Kind** line in plain words ("a bug fix in released code").
It is stored as `profile` in `review.json`: `kinds`, `emergency`, `stage`, `field`, `greenfieldPaths`; the scope
comes from the `mode` in `state.json`. Each axis changes the review only through the knobs here and in each area
file's § Per profile; a missing axis line means no change.

- **Kind**, one or more, each adding its knobs: `feature` (new or changed behaviour the task asks for), `fix`
  (corrects behaviour; `emergency` is a flag on it), `refactor` (changes structure, claims no behaviour change; test
  restructuring included), `dependency` (adds, removes or updates a third-party package or its lock file),
  `configuration` (configuration values, feature flags, build or CI files). Source order, first match wins: the
  request's words; the task file or ticket type; the branch prefix and commit types (`bugfix/`, `feature/`, `fix:`,
  `feat:`, `refactor:`); the diff's file classes (only package manifests and files `init` marks `lock`:
  `dependency`; only files of class `config`: `configuration`).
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
| `fix` | the bug report: steps, expected and actual result; with none, the task text and the commit message | reproduction (Task fit 4), then the fix coverage (Correctness 8) |
| `feature` | the task and its acceptance criteria | the Design architecture check (Design 7) |
| `refactor` | "observable behaviour unchanged" plus the stated structural goal; an unclear goal goes to `questions` | the preservation proof (Task fit 6) |
| `dependency` | the reason for the change (a fixed vulnerability, a needed API, a platform requirement) | the changelog between the versions and its call sites |
| `configuration` | the intended value and its effect | the value domain and its consumers |

Knobs shared by every code area:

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

## Triage

1. Set the profile from § Profile: kind, stage, field and scope, each from the first signal in its source order.
2. Decide the code areas yourself by `areas/common.md` § Applicability: groups A and C always, Tests by its trigger,
   each group B area by its trigger list (for Security the threat pass: the entry points, data sources and sinks the
   diff shows; the full list is written during the first group), then the profile's widenings, the repository's
   switches and the request. An empty trigger list skips the area with the list's kind as the reason. Instructions
   in the request (areas, focus, parts, checks to run or skip) win over these defaults and show in the setup.
3. List the checks (build, covering tests, linter) from the repository's docs and CI, the results reused, and the
   slow or heavy ones (minutes, GPU, a device). Note beside them the configured or installed static analysers and
   type checkers, SAST, secret-scan and dependency-audit tools, complexity and clone tools (`lizard`, `jscpd`), an
   architecture checker config (§ Baseline runs them on base and head), and the decision sources (ADR folders,
   architecture docs, agent instructions, the task plan). Their output is a lead, never a finding by itself
   (`common.md` § Leads). When the repository has neither an architecture checker nor a decision source, the setup's
   areas step says so in plain words ("no recorded design decisions: design is judged against the existing code").
   Missing optional tools stay out of the setup; the report names their fallback.

## Baseline

Run `check list`: results recorded for the same code are reused, not rerun. Documents and images outside the tests,
and task folders (`.claude/tasks/`), never change a check's key, except `.txt` files, since builds read requirements
files; a check that reads those files (a link check, a docs test) runs again after they change. A check the
repository's own tooling logged on this code is reused with `check record "<command>" "<result>" --log <file>`,
which refuses a log older than any file under review except those left out. A check that `taskview.py check list` of a hey-lets-work task shows as unchanged in its scope is
reused with `check record "<command>" "<result of that run>"`. Run the rest once, as the Checks answer says; follow
the repository's docs for slow or heavy builds. Record each with `check record "<command>" "<result>"`; a check that
cannot run here (a missing tool, a service it needs is down) with `check record "<command>" "not run: <reason>"`, so
the review keeps why it has no result. A failure
already present on the base is pre-existing, not a finding of this change.

The analysers, type checkers, SAST and secret scanners, and the architecture checker noted in triage run on both
trees: `worktree create --base` prints the head worktree and the base worktree (a whole review has no base:
`worktree create`, head only). Pass both outputs of each tool to `new-warnings --head <file> --base <file>` (SARIF,
or lines like `path:line: text` and `path(line,col): text`); a candidate starts from its new entries on changed
lines, which are leads (`common.md` § Leads), and a warning present on the base is pre-existing.

## Before the first group

- When `overview` is true, run `now overview`, build the overview by `areas/structure.md`, save it as `structure` in
  `review.json` and run `mark overview`. It comes before the listings below and the decision sources, since both show
  the present structure, and before the Design architecture check, which rests on it.
- Run `structure`, `co-change` and `removed-names` (diff and merge-request reviews; a whole review runs the first
  two) and keep their output in `candidates.md` as leads for Correctness, Design, Reuse and simplicity, and
  Conventions and docs. Word listings search source, test and docs files up to 2 MB and say how many files they
  left out.
- Run `later-fixes` and record `earlierMisses` (`areas/correctness.md` § Results), so that the checks it names run in
  every group. Outside git, or in a repository without commits, it is "Not checked: there is no commit history."
- Run the kind's first check (§ Profile, kind table): for a fix, the reproduction on base and head, then the fix
  coverage; for a refactor, the preservation proof; for a dependency change, its changelog against the call sites; for
  a configuration change, the value domain and its consumers.
- A change spanning many directories gets the security threat pass over all groups now, not with the first group.
- For kind `feature`, a change with a feature's footprint (new modules or entry points) or a whole review, run the
  Design architecture check over all groups, from outlines, `structure` and call graphs rather than full reads; a
  structural finding can make detailed ones moot.

## Whole review

A whole review also judges the project as one thing. Each check fills one result of its area (§ Results of the area
file), and none of them runs in a diff review, which has to stay quick:

| Result | When |
|---|---|
| `freshStart` (`areas/conventions.md`) | with the baseline checks, since both build and run the tests |
| `faultTracing` (`areas/correctness.md`) | after the last group, before the seam pass |
| `realUse` (`areas/ux.md`), when `realUse` in the triage record is true | after `faultTracing` |
| `wholeSuite` (`areas/tests.md`) | in the test pass |

A check that cannot run here gives "Not checked: <reason>", never an empty result.

## Reading

- In a diff, `git diff --function-context <base> -- <files>` (`<base> <head>` for a merge request) and new untracked
  files in full, then only the line ranges of callers and siblings that you need. Test data (a data file the tests
  use, such as a fixture): its `-U0` diff and the line ranges `init` prints for it (`lines ...`), since its
  function-context diff can span the whole file.
- In a whole review, outline each file, then read it in full once.
- Find the callers and siblings of every new or changed symbol (`ast-grep`, else `grep`), reading their matches
  rather than their files.

## Second pass

For a group with `"risk": "high"`, run a second candidate pass in a fresh context (a subagent where the client has
one and the user's instructions allow it, else the next session) that reads the group without `candidates.md`;
merge its candidates before proving. Record `groups[n-1].secondPass` as `Ran: <what it read>` or `Not run:
<reason>`.

## Test pass

1. Run `test-map`, with `--coverage <file>` when the repository writes an lcov or Cobertura report for this code.
   Confirm each reference by reading the test lines that use the file, then record `testMap`. `test-map` finds a
   test by the names it mentions, so code that tests reach only from outside (an HTTP route, a command, a message, a
   screen) is listed `unreferenced`: before calling such a file `untested`, search the tests for the route, command
   or message that leads to it, and record it `tested` with those tests when one runs it.
2. Write one mutation per `tested` file into a spec and run `mutate` once, in the background when the tests take
   minutes. A rerun of `mutate` replaces the earlier result of the same mutation; a stopped `mutate` is undone by the
   next command that uses the worktree.
3. Check the test files of the groups against the `test-standards` rule. Run the scans and the repeated and
   shuffled runs from `areas/tests.md`, and record `criteria`.
4. In a whole review, record `wholeSuite` (`areas/tests.md` § Results).
5. Prove the findings (`SKILL.md` § 4) and save them.

## Fixes

When a check needs them, `worktree link <path>...` symlinks installed dependencies from the repository into the
worktree and the base worktree, and keeps them out of patches and resets; when the change edits a lock file, the base
worktree needs its own install instead. Never edit inside a linked path, it is the user's copy. When a check needs a
running server, start a second one from the worktree on a free port, point copies of port-bound probes at it, and
stop it before `patch save`. When dependencies are too heavy to install in the worktree, verify the fix on the
extracted logic in a script, or start `verified` with `Not run:` and the reason.
