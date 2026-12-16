# Performance and resources (`performance`, P)

Group B; optional; `depth` required; `code` refused except `missing-release` (at most `should-fix`).

## Owns

Time behaviour, resource utilization (CPU, memory and allocations, I/O, network, storage, battery),
capacity, and resource lifetime (leaks and exhaustion under ordinary use) [ISO 25010]. Borders: long work or I/O on
the main thread and contention that only slows are here, a wait that never ends is Correctness (concurrency); a
leak whose effect is growth is here, a leaked subscription whose handler then fails or acts twice is Correctness
and cited here in `checked`; a missing release on an error path is here [CWE-772]; a cost caused by structure (no
pagination, a schema without the index) is filed here with the structural fix named [Yang]; duplicated work at run
time is here, duplicated code Reuse and simplicity.

## Applies

Judged by how often a unit runs and what size it scales with, not its code kind [Jin 4.5]: per frame,
tick, request, job, message, item of growing data or frequent event, and framework re-run units (Unity `Update`,
Flutter `build`, Compose recomposition, React render) with what they call; queries, requests, file and network
I/O, transactions, locks, asset loads; work on a main or UI thread, in a frame or render callback, inside a
transaction; acquired resources needing an explicit release; a workload or API change under unchanged hot code
(raised limit, new data shape, swapped call, updated dependency, changed pool, cache, batch or timeout) [Jin; Chen
and Shang]. The skip reason names the kinds checked and each changed unit's frequency ("editor bake, runs once per
rebake; no per-frame, per-request or per-item code; no acquired resources").

## Model

One `checked` entry before any candidate [GitLab; USE method]: each changed hot unit with its frequency and
the size it scales with; the realistic size from the domain (fixtures, configured limits, documented counts,
production statistics), never invented, with the input feature that reaches the branch [Jin 4.3]; the budget
(order below) or "none stated"; each acquired resource with release site, owner and matching lifetime [CA2000;
CWE-772]; the counters available for proof here (query log, allocation profiler, test counters), found by search.

Budgets, first found wins, named with their source: 1. the repository's own (frame time, response time, timeout,
query or memory limits, SLOs, performance tests with thresholds); 2. platform-enforced limits the user sees as a
failure (Android input ANR 5 s, a configured request timeout, a memory limit that kills the process); 3. guideline
thresholds when neither gives one: 16.7 ms frame at 60 Hz [Flutter; RAIL], input response 100 ms and handlers
50 ms [RAIL], INP 200 ms and LCP 2.5 s at p75 [Web Vitals]. A percentile budget is checked at that percentile [SRE].

## Scan

Root-cause shares first [Jin; Yang; Chen and Shang; Ghanavati]:

1. Per-item calls where a batch exists: a query, request, transaction, file, lock or asset load inside a loop; a
   query count that depends on collection size (N+1, missing eager loading); the same cached query run several
   times; external services called one item at a time [GitLab].
2. Skippable work: a result never used, data fetched and not read, a value recomputed although its inputs did not
   change, work for hidden, inactive, off-screen or transparent state, UI built before it is shown, work in a
   re-run unit that belongs in an event; a changed condition that runs an expensive branch more often.
3. Costly calls: allocations in per-frame code [Unity GC.Alloc], string building, reflection, lookups by name,
   regular expression compilation, where the value could be created once, reused or pooled; a parameter or
   overload that makes an API do more than needed; a cheaper equivalent (`exists` against `count`, an index
   against a scan).
4. Growth: a nested loop or linear search inside a loop over the same growing collection; all rows where a page
   or limit fits; deep offsets and untruncated total counts; a new query shape without its index, checked with the
   query plan on a substantial data set [GitLab].
5. Main thread and blocking: synchronous I/O, network or long computation on the main or UI thread or in a frame
   callback [Android ANR; RAIL]; an external call without a timeout or inside a database transaction; a new or
   wider lock on a hot path.
6. Memory and payload: whole files or responses loaded where a stream fits; payloads larger than their consumer
   reads; caches, maps, registries, static lists that only grow, with no bound or eviction.
7. Resource lifetime: each acquire released on the normal path and on every error path, by the owner whose
   lifetime matches [Ghanavati; CWE-772; CA2000]; subscriptions, timers, coroutines, threads stopped with their
   owner; loaded assets released as siblings release the same kind, counted (`<n> of <m>`).
8. Workload or API change under unchanged code: list the unchanged hot code that now gets more or different work
   and run items 1 to 6 on it.
After a performance fix, the fixed pattern is searched across the repository [Jin]; untouched instances are
`pre-existing` (Correctness 10 files them when the task needed them).

## Leads

Configured analysers (CA2000, CA2213, framework N+1 detectors, Unity Project Auditor) on base and head; a
new warning in a changed function moves it first; a clean run is no evidence [Ghanavati]. Profilers and query logs
locate where the time goes.

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

Executed on base and head (`worktree create --base`) at the model's sizes.

- Counts first: queries (framework query log or counter, a query-recorder test), allocations, calls, I/O
  operations, rebuilds, live instances; one run at n and one at 4n per side; growing on head and constant on base
  is the proof.
- Growth: time or count at n and 4n; ratio near 4 linear, near 16 quadratic; compared with the base ratio.
- Timing only when no count shows the cost [Georges; Mytkowicz; Laaber]: same setup, alternated, warm-up
  discarded unless start-up is the question, at least 7 runs each, median with 95 % interval or min-max;
  overlapping intervals are no finding; never best-of-n; with 20 or more runs the budget's percentile; a few
  percent on a shared machine is no finding.
- Leaks: a cycle run of the user-driven acquire-release cycle n and 4n times, the resource counted after each
  (handles via `lsof`, live instances, heap snapshot after a forced collection, connections); growth on head and
  flat on base is the proof.
- `missing-release` (`code` exception): when no cycle run is possible here (no test assembly, no runnable target),
  `code` proves a missing release only when the handle a release needs is never kept or no release reaches it on
  any path, shown by searches with match counts and the count of siblings releasing the same kind; `should-fix` at
  most, proof states "growth not measured" [CWE-772; CA2000; Ghanavati].
- Unity Editor measurements say so; Editor allocation counts hold only for code the Editor runs as the build does.
- `verification` records sizes, counts, medians with intervals, machine and build.
Missing infrastructure (device, production-size database, shared system): `questions` as `Unproven risk` with the
shape, the triggering size and what was not run. Never a load test against a shared system.

## Severity

`blocker`: a repository budget broken at realistic sizes on the normal path, a platform limit reached
there (ANR, request timeout, killed process), or a leak reaching a limit within a realistic session. `should-fix`:
growth worse than base; a per-item count where base had a constant; more queries per request than base on a hot
path without the task's reason [GitLab]; a guideline threshold exceeded when no budget is stated; a leak growing
per ordinary action or proven by the `code` exception. `nit`: a measured constant-factor slowdown on a hot path
outside the interval. Not a finding: a guess, a difference inside the intervals, a cold-path cost with no budget.
Most found in untouched code is `pre-existing` [Jin]. The `impact` names unit, frequency, size and measured cost
against the budget (`Per request: 1 + n queries for n items (n = 40 in the fixture: 41 queries, base 2)`); a
leak's starts with its CWE id (CWE-401, 772, 775).

## Per profile

`fix`: a fix touching a hot unit gets its count proof on base and head [Chen and Shang]; a performance
fix's reproduction is the measurement (over budget or growing on base, within or flat on head), then the
same-pattern sweep. `feature`: data set written from task and domain; a new list gets a page or limit, a new query
its plan, new per-frame or re-run code its allocation or rebuild count. `refactor`: counts on base and head for hot
units (performance is not behaviour, so Task fit's preservation proof does not cover it). `dependency`: changelog
for performance notes and changed defaults (timeouts, pool and cache sizes, eager or lazy loading); hot call sites
of changed APIs measured on base and head. `configuration`: a changed limit, pool, cache, batch, timeout or quality
value against the data set and sibling environments, consuming hot code run with it. `released`: budgets from
recorded production data (SLOs, crash and ANR reports); a hot path that degrades for all when one user's data is
large gets a per-user limit [GitLab]; a hot path changed without a performance test is named in `questions` when
the repository has that kind of test elsewhere. `unreleased`: sizes from plan and design; with no budget only
growth and count findings. `brownfield`: the siblings' batch helper, eager loading, pool, cache and release pattern
is expected, counted. `greenfield`: hot paths with no stated budget: `questions` "record a performance budget for
<unit>". `whole`: inventory of hot units and acquired resources by search over the whole code base [USE method];
pattern sweep with ast-grep (queries or loads in loops, acquires without release, allocations in per-frame code);
top entry points or screens measured by counts at realistic sizes [Yang]; past performance fixes in the history
searched as rules [Jin]; production readiness "capacity".

## Stated limits

The `depth` line names what was counted or timed, on which machine and build (Editor or build,
device or desktop, local or production-size data), and what was only read.
