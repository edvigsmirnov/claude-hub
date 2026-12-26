# Reuse and simplicity (`simplicity`, S)

Both lenses; group C on code-lens files; never optional; `depth` required when the group has code-lens files (the
stated-limits line below); `code` allowed. The scans below run on code-lens files, § Work on work-lens files, and
the duplicated-value check on both.

## Owns

Reusability and the part of analysability that code structure decides [ISO 25010]: reuse of existing code,
parallel units for one job, duplicated code, missing, wrong and premature abstraction, dead code, complexity and
size of functions, and confusing constructs. Borders:

- An existing copy the change edits while another copy keeps the old rule is Correctness 10; new copies the change
  adds are here.
- A second unit for a concern an existing unit already owns is here; a unit with no counterpart in the wrong layer
  or module is Design placement.
- Formatting is Conventions and docs, names Naming, comments Comments.
- Test code: duplication, dead helpers, one-user abstractions and complexity in test code are here, like
  production code; what a test checks and how reliably is Tests. Repeated arrange values and literal expected
  values written in each test are never a duplication finding [Google DAMP; test-standards 8]; a helper or setup
  block copied between tests is a finding only with the change-together evidence of scan 2; a shared setup that
  hides the values a test asserts is Tests.

## Applies

Always. A review with no code-lens files skips the code scans with one `checked` line naming the file
classes; data and configuration still get the duplicated-value check (a value that must change in several files).

## Model

Inventory, one `checked` entry before any candidate: new units (functions, classes, helpers, layers,
parameters, flags, configuration keys) with their caller counts on the head, test callers counted apart [Fowler];
new blocks of more than a few lines with their distinctive lines, for the copy search; paths the change replaces;
the repository's configured complexity and duplication limits or "none configured", and which tools are installed.

## Scan

Most frequent in past reviews first [Li; Fowler]:

1. Reuse and parallel structure: new code doing the job of an existing helper, type, standard-library or
   framework feature (search by verb and object words and by signature shape); a new module, service, manager,
   wrapper, layer or data path beside an existing unit owning the same concern (search by domain nouns, touched
   types and tables, sibling placement); a second library for a job an existing dependency does (count the call
   sites of each). The fix extends the existing unit.
2. New duplication: blocks inside the change that repeat each other and code copied from elsewhere, including
   copies that differ in names or literals [Kapser] or by a few statements; repeated switches on the same value
   [Fowler]. A copy is a finding when the copies must change together, shown by one of: they encode the same rule,
   format or protocol; `co-change` lists them together; the task or plan names a change that edits both. A sound
   copy (the languages cannot share a source, installed parts cannot share a file, boilerplate the framework
   requires, a specialised copy tracing to a documented formula) is a `checked` entry with its reason [Kapser].
3. Dead code: a replaced path left beside its replacement [Google]; functions, branches, flags and configuration
   with no reader; new members no code reads; a unit only tests call [Fowler]; units that only call each other
   [SCARF].
4. Premature abstraction: an abstraction with one user (an interface with one implementation, a factory for one
   type, a base class with one child, a generic parameter used once, a layer that only forwards, a class whose
   methods mostly delegate, configuration for a value that never varies) [Fowler; Google]. Justified, and listed
   in `checked`, when the task or plan names a second user, when it isolates I/O or a dependency that tests replace
   (count the tests), when the repository's convention requires it (count), or when it removes proven
   duplication; YAGNI does not apply to effort that makes the code easier to change [Fowler YAGNI].
5. Missing and wrong abstraction: the same logic in three or more places or two copies that must change together;
   a boolean or mode parameter that switches a function between two jobs; an abstraction the change grows by
   another parameter and conditional for its new caller, whose fix is to inline it into its callers [Metz].
6. Complexity, as a change against the base: a function whose cognitive complexity the change raises above the
   repository's limit, else above 15 [Sonar S3776], or cyclomatic above 10 where only that is measured (a function
   that is one multiway switch is exempt) [NIST 500-235 2.5], with base and head values. Measure with the
   configured tool, else `lizard` with its cognitive extension when installed, else count nesting and branches by
   hand. Over the limit on the base: not a finding of this change.
7. Size: a long function or deep nesting is a finding only with a second reason (several jobs, complexity over the
   limit, repeated blocks); the test is the distance between what a function does and how [Fowler]. Splitting
   into one-use helpers that only pass data along is no fix.
8. Readability: code a reader cannot follow quickly, with a named cause: a nested conditional expression, logic
   used as control flow (`a && b()` for a side effect), an increment inside a larger expression, an implicit type
   conversion or literal-encoding change that alters a value [Langhout and Aniche], a call chain or comprehension
   hiding a branch or side effect, an order dependency not visible at the call site, a boolean or numeric argument
   whose meaning the call site does not show; a variable reused for a second unrelated meaning, or declared in a
   wider scope than its uses where that keeps a resource or invites misuse [C++ ES.5, ES.26; Holzmann 6].

The fix: one way to do one job. Widen an existing function when the new case is the same job with a different
value; a parameter that selects a different branch is a second job and gets its own function. A wrong abstraction
is inlined first [Metz].

## Results

`sections.simplicity.results`, in a review with the overview (`structure.md`), also when nothing was found:

- `severalSolutions`: a system is easiest to work on when it follows one set of design ideas [Brooks]. List the jobs that
  the code does in several places, such as loading settings, calling a service, reporting an error, reading input or
  opening a dialog. For each job done in more than one way, an entry gives the ways with their count of places. With a
  reason for the difference, the entry names it; without one, it is a finding of scan 1 that names the way to keep: the
  one the project's rules name, else the most used.
- `unneededParts`: a part that works but serves no goal still costs reading, tests and care in every change [Fowler
  YAGNI]. Compare the features, options, modules, dependencies and supported platforms with the stated goal. An entry
  names the part, quotes the goal and counts what the part costs: lines, files, tests, dependencies. Only the user knows
  whether a part is wanted, so it goes to `questions` (keep it, or remove it, each with its consequence) and is never a
  finding or a fix before the answer. A part that nothing uses is dead code, scan 3.

## Leads

The configured or installed clone and complexity tools on the changed files (exact clones only by default,
so the copy search by distinctive lines still runs); `copies --group <n>` for added runs of code equal to code
elsewhere; `co-change`; `removed-names` for paths the change replaces; `new-names` for new members, where `uses 0`
marks a member nothing in the head uses.

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

`code` allowed, with the count each kind needs: the existing unit at `path:line` with its caller count and
the overlapping members (reuse, parallel structure); both copies side by side and the change-together evidence
(duplication); zero references by `git grep -w` on the head plus the dynamic kinds the repository uses
(reflection, string dispatch, serialized names, engine or framework callbacks, data files) and, for a cycle, the
callers inside the cycle only (dead code); the user count and the files and call levels a reader passes through
(premature abstraction); base and head values with the tool command or the hand count of nesting and branches
(complexity). A readability finding gives the rewrite as code, and the fix keeps the tests passing.

## Severity

`should-fix` for a written rule broken (the repository's lint limit, a rule in its instructions),
copies that must change together with the evidence above, a replaced path left beside its replacement, a parallel
unit beside an existing owner, a wrong abstraction the change grows; `nit` for a duplicated block without
change-together evidence beyond its similarity, a new member nothing reads, a one-user abstraction, complexity over
the default limit with no repository limit, a readability rewrite (a variable reused or scoped too wide stays `nit`
unless a defect follows, which is filed by its effect). No finding: a sound copy with its reason, a long function
without a second reason, a metric value alone.

## Per profile

`feature`: the full scan; the reuse search runs first for each new unit. `fix`: the old path a fix
replaces and the helper it duplicates are here; complexity only for functions the fix rewrites. `refactor`: when
the stated goal is simplification, compare base and head counts (copies, callers, complexity, call levels); a
refactor adding a one-user layer or raising complexity against its goal is `should-fix`. `dependency`: a library
duplicating one already in use, and hand-written helpers the new library replaces, with call-site counts.
`configuration`: a value that must stay equal in several files is a duplication finding with the files listed.
`released`: unused public code with a possible outside consumer is Compatibility; `unreleased`: it is dead code.
`brownfield`: the reuse search covers the repository first. `greenfield`: the reuse search covers the standard
library and the declared dependencies. `whole`: clone and complexity tools over the whole code base as leads,
ranked by copy count and complexity; dead code by whole-repository search, cycles included; each finding names its
count.

## Stated limits

The `checked` list ends with one line naming the clone and complexity tools run or "counted by
hand", and the dynamic-reference kinds searched for dead code.

## Work

On work-lens files, whether the work is as simple as its task allows:

- Each part has one clearly defined role and a clear interface to the others [Nolan, Complexity].
- Known building blocks of the project or the field are used before new ones [Nolan, Complexity]: a second
  document, table or asset for a job an existing one does is a parallel unit, as in scan 1.
- Detail beyond what the reader or consumer needs (a design document that is really an implementation manual) is a
  finding with its cost named [Google design docs].

Proof by `run`, `calculation` or `quote` with the criterion (`proof.md`); a copy that must change together needs
the change-together evidence of scan 2.
