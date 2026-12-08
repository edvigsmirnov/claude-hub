# Review areas

Each area lists what to check and what proves a finding. Every area needs at least one `checked` entry naming what was found sound; `security` and `tests` may instead say `"applies": false` with the reason from triage. Proof methods are in `SKILL.md` section 4.

Rule sources, used by every area:
- **Repository conventions**, proven by counting them (`grep -c`, ast-grep match counts), never by taste. They win for style, naming, layout and patterns, and every fix is written in the repository's style.
- **Established practice**, with the source named: the language's official style guide, the framework's docs, or a recognised standard such as OWASP. A break counts only with a concrete impact on correctness, security, resources, error handling or maintenance cost.

When the change follows a repository convention that conflicts with established practice, the change is not at fault: add a `questions` entry, not a finding. Completely new code with no conventions is judged on established practice and the goals of the project. A convention or practice finding's `problem` opens with its basis: `Repository convention (<n> of <m> <units>): ...` or `Best practice (<source>): ...`.

## Task fit and edge cases (`task`, T)

- Every requirement of the task is met; nothing outside it changed without reason; behaviour stays consistent across the paths the change touches.
- Edge cases count only when realistic: show the caller, input source or data that reaches them (empty collections, missing keys, null from a real API, concurrent calls the code allows, boundary values the domain produces).
- Whole-code reviews: judge against the project's stated goals and the plan, and say in `checked` which goals were checked.

Proof: a run, script or test that shows the missing or wrong behaviour; `code` only for a requirement with no code at all.

## Bugs and oversights (`bugs`, B)

- Logic errors, wrong conditions, off-by-one, unhandled errors on real failure paths, resource leaks, state left inconsistent.
- Broken callers of a changed signature; a parallel code path that needed the same change and did not get it.
- Concurrency: shared state written without the repository's locking or threading model, check-then-act races, async calls not awaited, re-entrancy in callbacks and events.
- Compatibility: data the base version wrote (save files, stored state, caches, database rows, config files) still loads; a changed public API, file format, protocol or config default still works for its existing users, or the task says it may break them; a migration runs forward on base-version data, and back where the repository writes down-migrations. Prove it by loading old-format data (written by the base code from `git show <base>:<file>`, or a fixture) with the new code.
- Performance only when measured: a timing, allocation count or query count from a run, compared with the base. A guess at slowness is not a finding.

Proof: a run proof (`test`, `script`, `run`, `build`, `mutation`); `code` is refused.

## Security (`security`, X)

Applies when the change touches an attack surface: external input, network, HTML or other output built from input, files and paths, processes, auth, secrets, personal data, crypto, serialization, dependencies or installers. Check, after OWASP secure code review:

- Input validation and injection: SQL, shell, path traversal, template and log injection; queries built by string joining.
- Output and browser: input written into HTML, scripts or URLs without encoding for that context (XSS); state-changing requests without CSRF protection where the framework expects it; redirects to a target taken from input.
- Authentication and authorization: every new entry point checks who calls it, the same way as its siblings.
- Secrets, personal data and crypto: no secret or personal data in code, logs, errors or analytics; standard libraries and current algorithms only.
- Deserialization of untrusted data; file and temp-file handling (permissions, predictable names, cleanup).
- Outbound requests built from input (SSRF); error handling that leaks internals or sensitive data.
- Resource exhaustion: input size, loop counts or allocations driven by input without a limit; regular expressions with catastrophic backtracking (ReDoS).
- Supply chain: new dependencies pinned, from the expected registry, and under a license the project allows; install scripts that download or run code.

Proof: `exploit` with a crafted input run against local code, a test or a script, never against a shared or production system; `code` with the matched sink and the missing check when running it needs infrastructure that is not available, and `verified` then says what was not run. Redact every secret found.

## Tests (`tests`, Q)

Applies when the change adds or changes tests, changes behaviour that tests cover, or adds behaviour of a kind the repository tests (count the comparable tests). These checks run in the test pass after the last group (`SKILL.md` § 3); the groups only note candidates for it.

- **Test map.** `test-map` lists every source file of the groups with the test files that refer to it: by its file name (`path`), on an import line (`import`), or through a test file named after it (`name`). `--coverage <file>` adds an lcov or Cobertura report the repository already writes for this code. A reference counts only after reading the test lines that use the file; a test that names it as data does not run it. Record every mapped file in `sections.tests.testMap` as `{"path", "status", "tests"}`: `tested` with the tests that run it, `untested`, or `no-test-kind` when `test-map` found no tests of that file type. An `untested` file is a finding when the repository tests that kind of code (count the comparable tests); its `location` or `also` names the file.
- **Mutations.** Mutate every `tested` file at least once (invert a condition, drop a call, return early) and run the tests that cover it. A test that still passes is a finding.
- Run mutations with `mutate <work>/scratch/<name>.json` after `worktree create`, never by hand edits. The spec is a JSON list of `{"group": "<group name>", "path": "<repository path>", "find": "<text that occurs once>", "replace": "<mutated text>", "command": "<covering tests>", "note": "<what changed>"}`. Each entry changes the worktree file, runs the command there (`--timeout` seconds, default 600), restores the file, and appends `{"group", "change", "command", "result"}` to `<work>/mutations.json`, the output to `<work>/mutation-logs/<n>.log`. Each command first runs once without a mutation; when it fails there, its entries are `Not run`. A failing command is `caught`; `find` missing or repeated, a path inside a `worktree link`, or a timeout is `Not run: <reason>`.
- Copy the results into `sections.tests.mutations` and the number of tests those runs executed into `testCount`; the report states the mutations against that count. A survived mutation is a finding with a `mutation` proof that quotes its log.
- **Test standards.** Check the test files of the groups against the `test-standards` rule (`SKILL.md` § 3 says where to find it). Scan first, then read each hit: Determinism (sleeps and waits, clock reads, unseeded random), Shape (assertions inside loops or conditions, found with ast-grep), Assertions (assertions of truth, presence, non-emptiness or type only; skips without a reason). Run the new and changed tests alone, twice, and in shuffled order where the runner supports it (Jest `--randomize`, PHPUnit `--order-by=random`, Go `-shuffle=on`, RSpec `--order random`, pytest with `pytest-randomly` installed); a result that differs between runs is a finding. Record every criterion in `sections.tests.criteria` as `{"name", "result"}`: `met`, the finding IDs, or `not applicable: <reason>`.
- State in `checked` what each test asserts and the condition under which it fails.
- No tests the task does not need; their fix is deletion.

Proof: `mutation` with the mutation and the passing test output; `test` with the runs whose results differ; `code` with the `test-map` line and the search that finds no test, or with the scan hits.

## Design and architecture (`design`, D)

First classify the change and record the class with its reason as the first `checked` entry: feature work (new behaviour across modules or layers, a new module, service, component or public API) or a local change (a fix, tweak or refactor inside one unit). Every change gets the separation-of-concerns check; feature work also gets the architecture check.

- Separation of concerns: each new or changed function, class and module has one job and one reason to change. Flag units that mix I/O (network, files, database, engine calls), domain rules, presentation and configuration where the repository keeps them apart, and logic in a layer that should not own it. Proof: the unit's line ranges per concern, and the repository's existing split, counted.
- Architecture, feature work only: the feature sits where the repository's architecture expects it; dependencies point in the repository's direction and add no cycles; state has one owner and one source of truth; the public surface is no wider than its callers need; core logic is testable without real I/O; extension points match known requirements and no more. Proof: import listings, call graphs, counts of where similar features live.
- Planned work: when the task or plan names next steps, check whether the structure is one those steps must undo or work around. Name the planned step in the finding.
- Optimal structure: sketch at least one alternative and compare both on concrete costs: files touched by a likely next change named in the task or plan, places holding the same knowledge, dependencies a unit needs to be tested. Report only when the alternative wins on these counts.
- A design fix spanning many files gives the target structure (file layout and key signatures as code) and the steps to get there. Verify it by building a skeleton in the worktree when that is cheap; otherwise `verified` starts with `Not run:`.

## Integration, conventions and docs (`integration`, I)

- New code reuses existing helpers, types and framework features instead of reimplementing them. Proof: the existing helper at `path:line` and the reimplementation.
- The change follows the file's idioms and the repository's naming, layout, error handling, logging and test style (rule sources above).
- New failure paths report errors the way sibling code does (logged, returned or raised, counted across the siblings).
- A name that says something the code does not do (a `get` that writes, an `isValid` that also saves, a count named as an index) is a finding without a counted convention. Proof: the name and the lines that contradict it.
- Docs, changelogs, config samples and API descriptions that describe changed behaviour are updated in the same change.
- Style or formatting changes are not mixed into functional changes of the same hunks, unless the repository's formatter produced them. Proof: the hunk with both kinds and the formatter run.
- Generated files are regenerated, not hand-edited: rerun the generator when cheap and diff.

## Duplication and simplicity (`simplicity`, S)

- Duplication: blocks inside the change that repeat each other, and code copied from elsewhere in the repository, including near copies that differ only in names or literals. Search the distinctive lines and patterns of each new block across the repository; run `jscpd` on the changed files when installed. Two copies are a finding when they must change together (same rule, format or protocol). Proof: both `path:line` ranges side by side.
- Premature abstraction: an abstraction with one user (an interface with one implementation, a factory building one type, a base class with one child, a generic parameter used once, a layer that only forwards calls, configuration for a value that never varies). It is justified, and listed in `checked`, when the task or plan names a second user, when it isolates I/O or a dependency that tests replace (count those tests), when the repository's convention requires it (count), or when it removes proven duplication.
- Missing abstraction: the same logic in three or more places, two copies that must change together, the same type switch repeated across files, or a boolean flag that switches a function between two jobs.
- Size and shape: structure sized to the feature, long functions, deep nesting, deep inheritance.
- The fix itself leaves one way to do one job: prefer widening the existing function (an optional parameter) over a second function or a shared private helper beside it.

Proof: counts of implementations, call sites, copies, function length, nesting depth.

## Comments (`comments`, C)

Comments are judged by how close they are to the change:

- **New:** comments the change adds or rewrites, docstrings in new code, and every comment of a new file; with `init --whole`, every comment in the target. Take them from the added lines of `git diff -U0 <base>` (lines starting with `+` and a comment marker) and from new untracked files in full. Judged fully against the rules below: content, length and style.
- **Nearby:** existing comments inside a changed function or directly above a changed line, taken from the unchanged lines with a comment marker in `git diff --function-context <base>`. Judged for content only: the comment is still true for the changed code and still fits it. Length and style are no finding here.
- Existing comments away from the change are out of scope.

Rules and fixes:

- The rules come from the loaded agent instructions and the repository's lint config. When none exist: a comment is kept only when it marks real follow-up work (`TODO`) or states something the code cannot show, and it is short and plain, without history or ticket references.
- Run the repository's own comment or doc lint when it has one, and keep only hits on new comments.
- For a new comment that breaks the rules, the fix is a rename, an extracted function, a clearer structure or deletion, shown as code. For a nearby comment that the change made wrong, the fix is the corrected text, or deletion when the code now says it.

Proof: `code` with the extraction command and the comment lines, or `build` with the lint output. A wrong nearby comment quotes the comment and the changed line that contradicts it.
