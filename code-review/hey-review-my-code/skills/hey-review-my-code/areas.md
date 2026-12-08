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
- The change follows the file's idioms and the repository's layout, error handling, logging and test style (rule sources above). Names are the Naming area's.
- New failure paths report errors the way sibling code does (logged, returned or raised, counted across the siblings).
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

- **New:** comments the change adds or rewrites, docstrings in new code, and every comment of a new file; with `init --whole`, every comment in the target. Take them from the added lines of `git diff -U0 <base>` (lines starting with `+` and a comment marker) and from new untracked files in full. Judged against every criterion of the `comment-standards` rule: content, length and style.
- **Nearby:** existing comments inside a changed function or directly above a changed line, taken from the unchanged lines with a comment marker in `git diff --function-context <base>`. Judged for Truth only: every identifier, literal, file name and unit the comment names still exists and means the same in the changed code (`grep -w` each); the condition, order or value it describes matches the changed lines; a comment moved or copied with code fits its new place. Length and style are no finding here.
- Existing comments away from the change are out of scope.

The loaded agent instructions, the repository's lint config and its documented conventions win over `comment-standards` where they differ. Breaks and their fixes, shown as code:

| Criterion | Break | Fix |
|---|---|---|
| Purpose | restates the code | delete |
| Code first | explains what a name, an extracted function or variable, or an assertion could say | rename, extract or assert |
| Truth, Clarity | contradicts the code, or reads two ways | correct the text, or delete when the code now says it |
| Brevity | many lines explaining a block | restructure; an interface contract may take what it needs |
| Locality | describes code elsewhere, or repeats a comment kept elsewhere | move it to that code, or name it |
| Interface | an interface comment describes the implementation | move it into the implementation, or delete |
| No history | change log, author, date, old behaviour, commented-out code | delete |
| Self-contained | only a pointer to a plan, spec or discussion | state the fact; an issue id may stay on a `TODO` or workaround |
| Open work | a `TODO` without owner or issue, or without what is missing | add them in the repository's format |
| No noise | position markers, closing-brace labels, boilerplate docs that repeat the signature | delete; shorten the function |

- Missing comments: a finding only with proof. A probe that simplifies code which looks removable breaks a test or a run, and neither the names nor a comment say why. The fix is a name first, else a short why comment. Missing interface docs count only as a repository convention break, with the count.
- Not findings: legal headers, tool directives (`noqa`, `eslint-disable`, pragmas), generated and vendored files, doc formats the repository requires.
- Run the repository's own comment or doc lint when configured (examples: Ruff `ERA001`, Sonar `S125`, clang-tidy `google-readability-todo`), and keep only hits on new comments.
- Severity: a wrong or misleading comment is `should-fix`; the other breaks are `nit`.

Proof: `code` with the extraction command and the comment lines; `build` with the lint output; for a wrong nearby comment, the comment and the changed line that contradicts it; for a missing comment, the probe run.

## Naming (`naming`, N)

Names are judged by how close they are to the change, as comments are:

- **New:** names the change declares or renames: types, functions, parameters, fields, variables, constants, files, config keys. In a diff or merge request, `new-names` lists the identifiers on added lines of source and test files that the base tree does not contain, each with its first `path:line`; run it once per review and take each group's lines from it. Config keys and file names come from the diff. With `init --whole`, every name in the target is new. Judged against every criterion of the `naming-standards` rule.
- **Nearby:** existing names whose thing the change altered (a function now does more, a variable now holds another unit or kind). Judged for Honest only: does the name still say what the thing is or does.
- Existing names away from the change are out of scope.

Form (case, prefixes and suffixes, file names, domain abbreviations) follows the repository, counted as in the rule sources above; consistency inside the file and module counts most. The meaning criteria hold in every repository (Clean Code ch. 2, A Philosophy of Software Design ch. 14, The Art of Readable Code ch. 2-3, the Google, .NET and Swift naming guidelines, PEP 8). Naming is subjective, so a finding needs a criterion and its proof, never taste:

| Criterion | Break | Proof |
|---|---|---|
| Honest | a `get` that writes or returns nothing, an `is` that returns more than a boolean, a name that promises less than the function does, a plural for one value, a singular for a collection | the name and the lines that contradict it |
| Precise | a vague word where the scope is wider than a few lines | the name, its scope (uses, files), and the precise name the code supports |
| Consistent | a second word for a concept the repository already names, or one word for two meanings | counts of both words for that concept |
| Distinct | near-identical names in one scope | both declarations |
| Readable | an abbreviation neither widely known nor used in the repository, letters dropped inside a word | counts of the abbreviation and the full word in the repository |
| Role, not type | the type or an encoding in the name | the declaration with its type |
| Units and bounds | a quantity without its unit when the type does not carry it; a limit without inclusive or exclusive meaning | the declaration and a use that needs the unit |
| Grammar of use | a side-effect function named as a noun, a query named as a command, a boolean not read as an assertion, a negated boolean | the call site |
| Length follows scope | a one-letter or cryptic name with wide scope; a long name in a three-line scope | the scope |
| One job | no precise name fits because the unit has several jobs | goes to Design as a separation-of-concerns finding |

- A local convention that breaks a meaning criterion (the repository abbreviates the same word everywhere) is no finding: add a `questions` entry.
- Severity: a dishonest name is `should-fix` (misleading names hurt comprehension more than meaningless ones, Avidan and Feitelson 2017), and so is a form break against a counted convention; the other criteria are `nit`. A rename of a public or exported name lists its callers and follows the compatibility check of Bugs.
- The fix is the new name, applied to the declaration and every use, with the `grep -w` count before and after.
- Run the repository's naming lint when configured (examples: Ruff `N` rules, ESLint `@typescript-eslint/naming-convention`, Checkstyle naming checks), and keep only hits on new names.

Proof: `code` with the `new-names` line or the search, and the lines the criterion names; `build` with the lint output.
