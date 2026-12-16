# Concurrency (part of Correctness, `correctness`, B)

Sub-check of Correctness; read when the Correctness model applies; `depth` line required.

## Owns

Results that depend on the timing of parties running concurrently: atomicity, order, blocking [Lu; Tu;
Wang], stored-state anomalies [Berenson; ACIDRain], thread affinity, unobserved async work. Borders: a sequential
repeat is Correctness 6; a retry overlapping the original in flight, or duplicate delivery a consumer can run
twice at once, is here.

## Model

One `checked` entry before any candidate:

- Kind, one or more: threads sharing memory; one thread interleaved at suspension points (event loop,
  `async`/`await`, coroutines, engine or UI main thread: each step between suspension points is atomic, the
  sequence is not [Wang; Cleary]); request per process or worker with shared storage (memory not shared;
  databases, caches, files, external services are [ACIDRain]); message passing [Tu].
- Parties beside the changed code, each named from the repository's code: a second request from the same client
  (retry, double tap, second device), other users on shared rows, scheduled jobs and workers, platform or SDK
  callbacks, teardown (scene unload, dispose, app suspend); and the repository's own guards (lock helper, request
  queue, retry cache, transaction helper), found by search.
- Each shared value with its writers and guard; for stored state, the reads and writes per request in order [2AD].
- For async code, the thread each continuation resumes on [Cleary; Unity manual].

## Scan

Pairs of accesses by two parties [Lu 96 %], in this order:

1. Atomicity in memory: a field, global or captured variable shared without the repository's lock or atomic
   operation [Go race detector]; check-then-act, read-modify-write; an invariant over several values under
   separate guards or none [Lu]; state read before an `await`, `yield` or callback and used after it [Cleary]; a
   lock across an `await` uses the async form.
2. Atomicity of stored state, per read-then-write pair: scope first (one transaction, one conditional statement
   with the affected-row count checked, or a unique constraint; check and act in different transactions or
   requests is a scope anomaly at any level [ACIDRain]); then the level (plain `SELECT` then write is a lost update
   under Read Committed and MySQL Repeatable Read [Berenson P4; MySQL locking reads]; accepted guards: locking
   read, atomic update, constraint, Serializable with retry [PostgreSQL 13.2.3]; write skew over two rows [A5B]);
   caches and key-value stores (`GET` then `SET`; accepted: atomic commands, `WATCH` with retry, a script
   [Redis]); files (two writers, read then replace without lock or atomic rename [Wang]).
3. Order: use before initialisation; a callback before its handler is set or after its owner is disposed or
   unsubscribed; a continuation after teardown [Unity `destroyCancellationToken`]; an assumed order of events or
   completions the API does not document [Wang].
4. Blocking: two locks in different orders [Lu]; a non-reentrant lock taken again; a lock held over I/O, an
   `await` or a callback into unknown code; `.Result` or `.Wait()` on a one-at-a-time context [Cleary]; a send,
   receive, close or wait with no partner on some path, error and cancel paths included [Tu]; an `Awaitable`
   awaited twice [Unity manual]; database rows locked in different orders by two requests.
5. Thread affinity: engine and UI APIs off their thread [Unity manual; Android], including after an `await` that
   resumes on the pool, or after `BackgroundThreadAsync` without a switch back.
6. Unobserved async work: `async void` outside event handlers [Cleary]; a task, promise or coroutine never awaited
   or observed.
7. Guard changes: a lock removed or narrowed, a transaction split or shortened, a lower isolation level, a dropped
   constraint, work moved across a thread, process or `await` boundary; list the guards per value on base and
   head.

## Leads

Lock analysers and race detectors the repository has (ThreadSanitizer, Go `-race`), base and head; a new
report on changed code is a candidate [Tu; Go]. When the pair cannot be named, a delay at the suspected call or
between a request's two accesses searches for it [TSVD]; a failure is a candidate.

A tool line is a lead to check, never a finding by itself (`common.md` § Leads).

## Proof

Executed only, by forcing one order, not repetition [Lu; Wang; PCT]. Oracle: the forced result against the
serial results in either order [PostgreSQL 13.2.3; ACIDRain]. Threads: a pause point between the accesses,
released in the bad order. Async: a fake of the awaited dependency completed in the bad order; engine frames
stepped by hand. Stored state: two sessions stepped through the statements (`r1 ... w2 c2 ... w1 c1`) or two
requests with a pause hook; final rows against the serial result; caches with two clients. Blocking: a short
timeout with both parties waiting, shown by a thread dump, stack or lock wait report. A controlled scheduler the
repository uses (Coyote, jcstress, loom) with its replay handle. A failing stress run proves; a passing one proves
nothing [PCT; Coyote]. The proof records model, parties, forced order, observed against serial result.

## Severity

Lost, duplicated or corrupt stored data (balances, inventory, currency, rewards) reachable by ordinary
concurrent use (two requests from one client, an overlapping retry, a double tap, a teardown callback, a job beside
a request) or by deliberate parallel requests is `blocker` [ACIDRain; Flexcoin]; a deadlock or hang on the normal
path `blocker`; a thread-affinity crash by the matrix; a race whose second party does not exist in the setup is
dropped (reach "none shown"), an unknown setup goes to `questions`.

## Per profile

`fix`: the reproduction is the forced order; a deadlock fix that drops or reorders a lock is checked
for the atomicity it gave, and a fix by reordering or an added condition gets the forced order for every pair on
the same value [Lu]; `feature`: full model for a new party or shared state, stored-state scan for a new endpoint
writing value data; `refactor`: item 7 in full, moved accesses across `await`, thread or transaction boundaries are
candidates; `dependency`: changelog read for thread safety, callback threads, isolation, autocommit, pooling,
retry defaults; `configuration`: worker, pool, instance count, isolation, timeout or retry changes rewrite the
model; `released`: parties include the production setup, the Goal question asks when unknown; `unreleased`:
parties the design states; `greenfield`: an unstated concurrency model goes to `questions` as "record this
decision"; `whole`: model over all entry points, jobs and threads, a pattern sweep (read-then-write without a
guard in the data layer, `async void`, `.Result`, `.Wait()`, nested locks, threads touching engine objects),
serial-result oracle.

## Stated limits

The `depth` line names which pairs were forced, which only read, which tools ran; "a qualified
reviewer is advised" when a pair on stored value data was only read.
