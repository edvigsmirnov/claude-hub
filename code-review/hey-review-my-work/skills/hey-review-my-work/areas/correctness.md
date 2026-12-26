# Correctness (`correctness`, B)

Group A; never optional; a `depth` line only when the concurrency model applies.

## Owns

The right result for every input and state the code can meet, and working or recovering when a dependency
fails [ISO 25010 functional correctness, faultlessness, fault tolerance, recoverability; ODC; Beller]. Borders:
Task fit judges the requirement's own then-clause; inputs and states it does not name, and consistency across all
touched paths, are here.

## Model

Every review that touches an entry point, job, callback, async method or stored data writes the
concurrency model as the first `checked` entry, or its one-line skip reason ("editor-only code on the main thread,
no awaits"). When it applies, read `areas/concurrency.md` and run it as item 12.

## Scan

Each changed hunk, in this order; each item has a missing form as well as a wrong form [ODC qualifier]:

1. Slips, most frequent first [Karampatsis]: a wrong identifier where a same-type neighbour was meant; a wrong
   function or overload with more or fewer arguments; a wrong numeric literal; a wrong or missing modifier; a
   condition too broad or too narrow; a wrong binary operator; a wrong boolean literal; a wrong receiver; a wrong
   unary operator or missing negation; a wrong operand; swapped same-type arguments; a declared error added or
   removed. Compare every changed expression with the names and values around it and with its siblings in a run
   of similar lines [Juergens]. Applies in full to AI-written code [Jesse].
2. Logic and algorithm: the computation against its purpose; state left inconsistent between two updates; every
   changed loop, retry and recursion reaches its exit (the exit condition changes in the body, a retry or wait
   has a bound) [Holzmann 2; CWE-835]. Unbounded work an outside actor drives is Security.
3. Checking and edge cases: per changed condition, input, loop and collection, the equivalence classes and
   boundaries the domain produces (fixtures, configured limits, documented ranges, type limits reachable from an
   entry point): on, just below and just above each boundary; empty, one, many; absent or null; a collection whose
   only element is empty (`[""]`, `[null]`, `[{}]`), apart from the empty collection; the default value a schema,
   form or editor fills in for a field or a list item; out-of-domain values that must be rejected [SWEBOK testing
   3.1; Google]. Values no entry point, schema or editor produces are not candidates.
4. Values: overflow, truncation, division by zero, naming the operation [CERT INT32-C]; binary floating point for
   money or exact counts, and equality on floating point results [Python tutorial 15; CWE-1077]; stored and
   exchanged times in UTC, a monotonic clock for durations, daylight-saving arithmetic [.NET date and time; Go
   time]; ordinal or invariant comparison, case conversion and formatting where the value is not shown to a user
   [.NET strings]; text decoded at the input boundary and encoded at the output, encoding named [Python Unicode
   HOWTO].
5. Error handling on every new or changed failure path: a handler that ignores or only logs the error; a broad
   catch followed by abort, retry or default; a handler holding `TODO` or `FIXME` [Yuan]; an error the called
   library throws and nothing catches; a handler whose statements never ran [Yuan]; an error return or status
   discarded, unless the discard is explicit and failure would get the same response as success [CWE-252;
   Holzmann 7]; a check that must always run written as an assertion the release build removes, or an assertion
   with a side effect [Python reference 7.3; Bandit B101; Holzmann 5]. Find handlers with ast-grep over the
   catch blocks and error returns of the changed files.
6. Recoverability, per changed operation with an effect (write, send, grant, charge): what holds when it stops
   halfway (exception, timeout, killed process). Writes that must all happen are in one transaction or ordered so
   a restart repairs them; a replaced file is written to a temporary file, flushed and renamed [Pillai]; a remote
   call has a timeout; a retried call is idempotent, its request token stored atomically with its effect, retried
   at one layer with backoff [AWS]. A new long-running unit (worker, consumer, scheduled job, background loop,
   service host, subscription) handles the stop signal: stops taking work, finishes or hands back work in
   flight, exits inside the grace period [Twelve-Factor IX; Kubernetes pod termination].
7. Omissions the diff cannot show: for the data and states touched, what must also happen (a check per state the
   domain produces, cleanup on the error path, a reset, an update of every cache, index or derived value fed by
   the changed data) and the code that does it [ODC missing; An]. A switch or match over a value set the change
   extends or reads handles every value, and its default rejects unknown values [CWE-478; C++ ES.79].
8. Fix coverage, when the change fixes a bug: every path that reaches the fault is covered (other callers, the same
   pattern elsewhere), and the fix's new conditions pass item 3 [Yin; An].
9. Broken callers of a changed signature or meaning (return value, null or empty meaning, units, errors thrown)
   [ODC Interface].
10. Missed parallel changes: the top three `co-change` partners [Zimmermann], clones of the changed fragment found
    by its distinctive tokens [Juergens], siblings with the same role (other implementations of the interface,
    other platform branch, the matching handler, the test or production twin of a value).
11. Configuration and build: a new or changed value is read and validated by its consumer, and a missing or
    invalid value fails with a clear error, not a crash, hang or silent default [Xu; Yuan]; a fixed name, path or
    environment where siblings read the configured one; new files in the build or package, generated files
    regenerated [ODC Build]; a new import of a package the manifest does not declare [Twelve-Factor II; Maven
    dependency:analyze].
12. Concurrency: `areas/concurrency.md`, when the model applies.

## Results

`sections.correctness.results`, also when nothing was found:

- `earlierMisses`, in every review: a bug fixed after an earlier review covered its file shows what a review
  overlooks. Run `later-fixes` and open its commits, at most ten, the fixes first; name how many stay unopened. An entry
  says what the bug was, why the review missed it (no check for it, a check that was skipped, a state nobody reached, a
  part only read) and which check would have shown it [SRE postmortems]. Then search the files under review for the same
  pattern: a hit is a candidate. No miss: a commit that only stores work the review saw uncommitted, or that fixes what
  the review reported. Also run each check in `.claude/review-criteria/earlier-misses.md`, when the project has it. Two
  fixed texts: "No bug was fixed since the last review." and, when no review covered the files,
  "Not checked: no earlier review covered these files."
- `faultTracing`, in a whole review: can the people who run the product find the cause of a failure afterwards? Force two
  or three failures a user would report (§ Proof, fault injection), then read only what the product leaves behind: its
  log, exit message or error report. An entry names the failure and whether that record says when, where, for whom and
  what [OWASP Logging], and whether the lines of one request or session can be told from the others [Microsoft
  observability]. A failure that leaves no record is a finding here, a record without the needed values belongs to
  Conventions and docs 7, and a secret or personal data in it to Security 6.

## Leads

The repository's analysers and type checkers on base and head, compared with `new-warnings` (only warnings new on
changed lines; a clean run proves nothing [Sadowski; SpotBugs recall]); `removed-names` and an ast-grep call-site
search (item 9); `co-change` (item 10); `copies` for clones (item 10).

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

Executed only (`test`, `script`, `run`, `build`, `mutation`); `code` is refused. Every finding states the
counterexample: input or state, expected result with its source (task clause, base behaviour, property,
documented contract), observed result [Jin and Chen 5.3]. The input is one the domain produces; with none, reach
is "none shown" and the candidate is dropped. Forms that need no expected value:

- Differential: the same probe on base and head; a difference the task does not ask for is a regression; a probe
  failing on both makes the finding `pre-existing`.
- Generated inputs: a property with the repository's property library or a seeded loop; the shrunk input and the
  seed or replay handle in the proof [Hypothesis]; a property failing on the base is dropped.
- Fault injection: the dependency fails at the point in question (a raising test double, a hook stopping after the
  first write, a killed process, a dropped connection, the stop signal during work), then the result and the
  state after restart or retry are checked; a handler's run reaches each of its statements [Yuan 12]. Item 2: a
  run with a time limit; item 5 assertions: the run with optimisation on; item 11 imports: the build tool's
  dependency analysis or an install into a clean environment.
An unproven data-loss or corruption risk goes to `questions` as `Unproven risk`.

## Severity

A wrong result, crash or hang on the normal path `blocker`; on a boundary, error path or other unusual
but possible path `should-fix`. Lost or corrupt stored data is high impact; an interruption the platform produces
in ordinary use (network timeout and the client's retry, app closed or suspended, process restart on deploy)
counts as the normal path, so a partial write or duplicate effect reachable that way is `blocker`.

## Per profile

`fix`: item 8 always runs, after the Task fit reproduction; `refactor`: moved code compared token by
token with its origin (item 1), `removed-names` and callers (item 9); `configuration`: each changed value against
its domain (type, range, unit, referenced target exists), against the same key in sibling environments, and the
consumer run with it [Tang] (item 11); `dependency` and `feature`: item 11 imports; `released` services and jobs:
a lost or duplicated job on stop is `blocker` (item 6); `whole`: no differential proof, generated inputs and fault
injection instead.

## Stated limits

No `depth` line for B itself; concurrency writes its own (concurrency file).
