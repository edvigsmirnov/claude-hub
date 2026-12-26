# Tests (`tests`, Q)

Group C; optional; no `depth` line (its stated limits are the mutation line below); `code` allowed;
severity at most `should-fix`.

## Owns

Filed by artifact (`common.md` filing): the tests themselves: whether the change brings the tests its kind
needs, whether they fail when the behaviour breaks (adequacy), whether they give the same result every run
(reliability), whether they follow `test-standards`, expected-output and snapshot files, and skipped, disabled or
deleted tests. Borders:

- A production defect a test exposes is filed by its effect. Test tooling whose effect leaves the tests (a fixture
  generator, seeding or cleanup script that writes to a developer or shared database or deletes files outside its
  own folder) is filed by that effect; Tests keeps defects whose effect stays inside the test result.
- Duplication, one-user and dead helpers and complexity in test code are Reuse and simplicity; formatting and
  idioms are Conventions and docs; comments are Comments; identifiers inside tests are Naming. Whether a test's own
  name states behaviour, condition and outcome is Focus here, and the `checked` entry lists the test names read.
- Testable structure (seams for the clock, injected dependencies) is Design; a test that cannot be written without
  one is a Tests finding only when the repository tests that kind of code. A fitness-function test is a Design fix
  and is not asked for here.
- The `fix` reproduction is Task fit; the regression test that keeps it fixed is here. Forcing a thread order to
  prove a race is Correctness; a test flaky through a race in the test itself is here.

## Applies

The change adds or changes tests, changes behaviour that tests cover, or adds behaviour of a kind the
repository tests (count the comparable tests). `applies: false` names the missing test kind ("Assembly-CSharp has
no test assembly") or that no tested behaviour changed.

## Model

Inventory, one `checked` entry before any candidate: test kinds and runners per changed file kind (unit,
functional, UI, editor), the command for each, and whether the runner shuffles with a seed; written test rules
(`test-standards` plus the repository's own, with file and line); a coverage report the repository already writes,
if any; the baseline: the covering tests run once on head before any mutation.

## Scan

Adequacy first, then reliability, then the reading criteria [Google; Luo]:

1. Expected tests, by profile (below) and by the kinds other sections expect, each where the repository has that
   kind of test (count the comparable tests) [Google "in the same CL"; LLVM]:
   - a performance fix comes with a count test (QueryRecorder style, allocation or rebuild count) [GitLab;
     Ghanavati];
   - a change to a stored format, a migration or a cross-process contract comes with a test that loads base-format
     data or replays an old request [Zhang; GitLab migrations; Pact];
   - a new surface state (loading, empty, error) or a layout rule a probe can measure comes with a UI or geometry
     test; where the repository localizes, the test asserts a key or a state, not English text [Android Compose
     testing].
   Missing ones are findings; an emergency fix lists them as follow-up instead.
2. Test map: every source file of the groups with the tests that run it, confirmed by reading the test lines;
   `untested` files where the repository tests that kind are findings [Spadini].
3. Mutations: at least one mutant per `tested` file, aimed at changed and covered lines, at most one per line,
   never on arid lines (logging, console writes, capacity hints, test-only code); operators: remove a statement or
   call, flip a relational or logical operator, return early, swap an argument or constant [Google mutation; Just].
   The `command` runs the tests the test map names for that file. A survivor is first read for equivalence (the
   mutated value is arbitrary or no behaviour reads it) and aim (the command runs a test that reads the line); an
   equivalent or mis-aimed survivor goes to `checked` with its reason, a real one is a finding.
4. Assertion strength: tests with no assertion; assertions of truth, presence, non-emptiness, positivity or type
   only; equality through a truth assertion (`assertTrue(a == b)`); expected equal to actual; comparisons of
   printed forms (`toString`, `json_encode`, `print_r`); caught exceptions without an assertion. Read each hit:
   helper objects and exact boolean results are fine [Google; Spadini; tsDetect].
5. Reliability: new and changed tests with fixed sleeps and waits, clock reads, unseeded random, network and real
   external services, order of unordered collections, files or tables not restored, statics and singletons
   changed without reset; run them alone, twice, and shuffled with a recorded seed [Luo; Fowler; Beck; Google
   ch. 11]. A difference between runs is a finding; a scan hit without a differing run is a finding only when the
   code shows the dependency (a sleep standing in for a wait, a clock read in an assertion without tolerance).
6. Contract and doubles: tests that reach private members, reflection or storage when a public read shows the
   effect; interaction checks where a state check is possible; doubles inside the repository's own code where the
   real one is fast and deterministic; a test that pins a wrong value or a bug (the bug itself goes to its effect
   section) [Google ch. 12, 13; Microsoft; Beck].
7. Reading criteria of `test-standards` (Data, Focus, Shape, Helpers, Setup, failure output): conditions and loops
   that decide which assertions run (ast-grep), several acts in one test, shared setup that builds objects some
   tests never use, magic ids and unguarded first-element picks, helpers that use what they read without checking
   it, a shared setup that hides the values a test asserts [tsDetect; Google DAMP]. Loops over fixed lists whose
   assertions all run are allowed.
8. Expected-output files: every changed line of a snapshot, golden or expected-output file follows from the task;
   the regeneration run is the proof.
9. Skipped, disabled and deleted tests: each one the change adds has a stated environment reason or a deletion
   reason in the task [Luo]; a deleted test is run on head when cheap, and a failure there is a production finding
   by its effect.
10. Changed assertions in existing tests: in a `refactor` or `fix`, every edited assertion of an existing test is
    explained by a behaviour change the task asks for; an unexplained one is a finding (weakened test) or a Task
    fit Extra (changed behaviour), by what it hides [Google ch. 12].

## Results

`sections.tests.results`, in a whole review:

- `wholeSuite`: the suite judged as one thing, in three entries.
  - The mix: count the tests by size: small (one process, no files, network or waits), medium (one machine) and large
    (the whole product, or several machines), and say which parts of the product each size covers. Compare with about
    80, 15 and 5 percent, and name an ice cream cone (many large tests, few others) or an hourglass (many small and
    large ones, few between) [Google suite]. The project's kind may justify another mix; the counts alone are no
    finding.
  - The time: the full run and its slowest tests, from the baseline run. It is a finding only against a budget the
    repository states.
  - The main task: the test that runs the product's main task from its entry point to the result a user sees. With none,
    where the repository has a way to run it, that is a finding of scan 1.

## Leads

`test-map` (scan 2), `mutate` (scan 3), ast-grep for scans 4 and 7, a coverage report when one exists.

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

`mutation` with the mutant and the passing log; `test` with the runs whose results differ (seed and order
named) or the test that fails on base and passes on head; `script` for a deleted action line or a value check
outside the runner; `code` with the test-map line and the search that finds no test, or the scan hit read and the
line that shows the dependency. An assertion finding without a survived mutant shows the defect it lets through as
a concrete mutated value or a script.

## Severity

Never `blocker` (a missing or weak test does not by itself break the task): `should-fix` for a gap
(missing test, untested file, survived mutant, weak assertion) that lets through a defect with a high or medium
effect on users, data or callers; a fix without a test that fails on the base where the repository tests that
kind; a `refactor` touching code no test and no differential run reaches; a result that differs between repeated,
alone or shuffled runs; state left behind that another test reads; a test that pins a wrong value; a skip, disable
or deletion with no reason; a condition or loop that skips assertions. `nit` for a gap whose defect would have a
low effect or that sibling tests already limit (name the sibling); a reading criterion broken without a hidden gap
(focus, shape, setup, helpers, failure output, names); an interaction check where a state check would do. No
finding: a coverage percentage [Inozemtseva]; an equivalent or mis-aimed mutant; a scan hit that reading clears; a
test the change does not need (`nit` only when it adds run time or maintenance the repository counts); speed of a
test with no repository budget [Beck].

## Per profile

`feature`: tests for the new behaviour covering valid input, rejections, boundaries and input errors
(`test-standards` Paths); existing tests unchanged. `fix`: a test that fails on the base and passes on the head
[LLVM]; existing assertions edited only where they pinned the bug. `refactor`: the covering tests pass on base and
head and reach the moved code; existing tests unchanged except for renamed or moved entry points; edited
assertions explained (scan 10). `dependency`: the full suite on base and head; new tests only where a used API
changed behaviour. `configuration`: the tests that read the changed keys run with the new value; a new key of a
tested kind gets a test. `released` and `unreleased`: same weight. Test-only change: the test map maps helpers and
constants; mutations of the application code the new tests target run in the review worktree, or with the
developer's approval when the tests run only against the developer's server; expected tests are not asked for.
`brownfield`: the repository's test base classes, helpers and fixtures are the convention (counted);
`greenfield`: `test-standards` and the framework's official testing guide. `whole`: test map over the whole code
base, untested files of tested kinds ranked by size and change frequency; mutations sampled per module with the
survivors ranked; the full suite run twice and shuffled; skipped and disabled tests listed with their reasons;
each finding names its count.

## Stated limits

The `checked` list ends with one line: mutations caught of run against `testCount`, mutants left
out as arid, whether the runner shuffled (seed) or only repeated, whether a coverage report fed the test map, and
that killed mutants do not prove every fault is caught [Just].
